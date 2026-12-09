"""The streaming loop: Source -> bounded queue -> Windower -> rules per closed window -> Store (checkpointed)."""

import math
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import cast

import duckdb

from sbm.event import BadLine, Event
from sbm.rules import Rule, RuleError, run_rules
from sbm.source import Item, Source
from sbm.store import AggRow, Flag, Store
from sbm.windows import ClosedWindow, Late, Windower

Runner = Callable[
    [duckdb.DuckDBPyConnection, ClosedWindow, list[Rule], dict[str, list[object]]],
    tuple[list[Flag], list[AggRow], list[RuleError]],
]
_END = object()


@dataclass(frozen=True)
class RunStats:
    events: int
    bad: int
    late: int
    windows: int
    flags: int
    max_queue: int
    p95_delay_ms: float
    rule_errors: tuple[RuleError, ...] = field(default=())


def _p95(xs: list[float]) -> float:
    return sorted(xs)[math.ceil(0.95 * len(xs)) - 1] if xs else 0.0


def run(
    open_source: Callable[[int], Source],
    store: Store,
    rules: list[Rule],
    windower: Windower,
    now: Callable[[], datetime],
    queue_max: int = 10000,
    runner: Runner = run_rules,
    flush_at_end: bool = True,
) -> RunStats:
    """Consume the source from the store's checkpoint until it ends.

    Each batch of windows closed by one event is committed in ONE transaction with the offset after that event and
    the engine state, so a restart from the checkpoint gives the same flags (duplicate flag keys are ignored).
    ``flush_at_end`` closes the still-open windows when the source ends (end of a replay); a stopped tail leaves
    them open in the checkpoint. A rule that errors is disabled for the rest of the run and reported once.

    ponytail: aggregates of windows closed in the same batch are not yet in windows_agg when the next window's rules
    run; a batch holds two 60 s windows only after a traffic gap. Commit per window if baselines need them.
    """
    offset, consecutive = 0, cast(dict[str, list[object]], {})
    ck = store.load_checkpoint()
    if ck is not None:
        offset, state = ck
        windower.restore(cast(dict[str, object], state["windower"]))
        consecutive = cast(dict[str, list[object]], state["consecutive"])

    q: queue.Queue[object] = queue.Queue(maxsize=queue_max)
    abort = threading.Event()

    def put(x: object) -> None:
        while not abort.is_set():
            try:
                q.put(x, timeout=0.1)
                return
            except queue.Full:
                pass

    def reader() -> None:
        try:
            for item in open_source(offset).read():
                if abort.is_set():
                    return
                put(item)
        except BaseException as e:
            put(e)
        finally:
            put(_END)

    active = list(rules)
    errors: list[RuleError] = []
    late_pending: list[Late] = []
    bad_pending: list[BadLine] = []
    delays: list[float] = []
    n_events = n_bad = n_late = n_windows = n_flags = max_q = 0
    dirty = False

    def commit(closed: list[ClosedWindow], at_offset: int) -> None:
        nonlocal active, n_windows, n_flags, dirty
        flags: list[Flag] = []
        aggs: list[AggRow] = []
        for w in closed:
            f, a, errs = runner(store.con, w, active, consecutive)
            if errs:
                errors.extend(errs)
                dead = {e.rule for e in errs}
                active = [r for r in active if r.name not in dead]
            t = now()
            delays.extend([(t - w.end).total_seconds() * 1000] * len(f))
            flags += f
            aggs += a
        state: dict[str, object] = {"windower": windower.snapshot(), "consecutive": consecutive}
        store.commit_window(flags, aggs, late_pending, bad_pending, at_offset, state)
        late_pending.clear()
        bad_pending.clear()
        n_windows += len(closed)
        n_flags += len(flags)
        dirty = False

    thread = threading.Thread(target=reader, name="sbm-source", daemon=True)
    thread.start()
    try:
        while True:
            max_q = max(max_q, q.qsize())
            got = q.get()
            if got is _END:
                break
            if isinstance(got, BaseException):
                raise got
            obj, offset = cast(Item, got)
            dirty = True
            if isinstance(obj, BadLine):
                n_bad += 1
                bad_pending.append(obj)
                continue
            n_events += 1
            closed, late = windower.add(cast(Event, obj))
            n_late += len(late)
            late_pending.extend(late)
            if closed:
                commit(closed, offset)
        if flush_at_end or dirty:
            closed = windower.flush() if flush_at_end else []
            if closed or dirty:
                commit(closed, offset)
    finally:
        abort.set()
        thread.join()
    return RunStats(n_events, n_bad, n_late, n_windows, n_flags, max_q, _p95(delays), tuple(errors))
