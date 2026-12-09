import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
import pytest

from sbm.engine import RunStats, run
from sbm.rules import Rule, RuleError, load_rules, run_rules
from sbm.source import ReplaySource, TailSource
from sbm.store import AggRow, Flag, Store
from sbm.windows import ClosedWindow, Windower
from synth import T0, at, write_log

RULES_DIR = Path(__file__).parent / "fixtures" / "rules_engine"
NOW = at(100_000)


def now() -> datetime:
    return NOW


def rules() -> list[Rule]:
    r, errors = load_rules(RULES_DIR)
    assert errors == []
    return r


def replay(log: Path, store: Store, **kw: Any) -> RunStats:
    return run(lambda off: ReplaySource(log, off, now), store, rules(), Windower(), now, **kw)


def table(store: Store, sql: str) -> list[tuple[Any, ...]]:
    return store.con.execute(sql).fetchall()


def snapshot(store: Store) -> tuple[list[Flag], Any, Any, Any]:
    return (
        store.flags(),
        table(store, "SELECT * FROM windows_agg ORDER BY ALL"),
        table(store, "SELECT ts, window_s, window_start FROM late_events ORDER BY ALL"),
        table(store, 'SELECT "offset", reason FROM bad_lines ORDER BY ALL'),
    )


def test_replay_flags_something(tmp_path: Path) -> None:
    log = tmp_path / "a.jsonl"
    lines = write_log(log, 2000)
    store = Store(tmp_path / "a.duckdb")
    stats = replay(log, store)
    assert stats.events + stats.bad == len(lines)
    assert stats.bad > 0
    assert stats.late > 0
    assert {f.rule for f in store.flags()} == {"total_10s", "big_totals_60s", "refund_300s"}
    assert stats.flags == len(store.flags())
    assert stats.rule_errors == ()


@pytest.mark.parametrize("how", ["stop", "crash"])
def test_restart_same_flags(tmp_path: Path, how: str) -> None:
    full = tmp_path / "full.jsonl"
    lines = write_log(full, 2000)
    a = Store(tmp_path / "a.duckdb")
    replay(full, a)

    part = tmp_path / "part.jsonl"
    b = Store(tmp_path / "b.duckdb")
    if how == "stop":  # the tail stops after line 900, mid-window; no flush
        part.write_text("\n".join(lines[:900]) + "\n")
        run(lambda off: TailSource(part, off, now, lambda: True, 0), b, rules(), Windower(), now, flush_at_end=False)
        assert b.load_checkpoint() is not None
        with part.open("a") as f:
            f.write("\n".join(lines[900:]) + "\n")
    else:  # the rule runner dies on its 40th window: that batch is rolled back
        part.write_text(full.read_text())
        calls = []

        def dying(*args: Any) -> tuple[list[Flag], list[AggRow], list[RuleError]]:
            calls.append(1)
            if len(calls) == 40:
                raise RuntimeError("power cut")
            return run_rules(*args)

        with pytest.raises(RuntimeError, match="power cut"):
            run(lambda off: ReplaySource(part, off, now), b, rules(), Windower(), now, runner=dying)
        assert 0 < len(b.flags()) < len(a.flags())
    b.con.close()
    b2 = Store(tmp_path / "b.duckdb")  # a new engine process
    replay(part, b2)
    assert snapshot(b2) == snapshot(a)


def test_replay_equals_tail(tmp_path: Path) -> None:
    log = tmp_path / "a.jsonl"
    write_log(log, 1500)
    a, b = Store(tmp_path / "a.duckdb"), Store(tmp_path / "b.duckdb")
    replay(log, a)
    run(lambda off: TailSource(log, off, now, lambda: True, 0), b, rules(), Windower(), now)
    assert snapshot(a) == snapshot(b)
    assert a.flags()


def test_queue_bounded(tmp_path: Path) -> None:
    log = tmp_path / "a.jsonl"
    lines = write_log(log, 1500)

    def slow(con: duckdb.DuckDBPyConnection, win: ClosedWindow, rs: list[Rule], c: dict[str, list[object]]) -> Any:
        time.sleep(0.005)
        return run_rules(con, win, rs, c)

    stats = replay(log, Store(tmp_path / "a.duckdb"), queue_max=8, runner=slow)
    assert stats.max_queue <= 8
    assert stats.max_queue == 8  # the reader did wait on a full queue
    assert stats.events + stats.bad == len(lines)  # nothing dropped


def test_engine_ignores_future_for_watermark(tmp_path: Path) -> None:
    plain, future = tmp_path / "plain.jsonl", tmp_path / "future.jsonl"
    write_log(plain, 1200)
    write_log(future, 1200, future_after=300)
    nowish = T0.replace(minute=30)  # after every normal line, far before the future line

    def go(log: Path, db: str) -> tuple[RunStats, Store]:
        store = Store(tmp_path / db)
        clock = lambda: nowish  # noqa: E731
        return run(lambda off: ReplaySource(log, off, clock), store, rules(), Windower(), clock), store

    s1, a = go(plain, "a.duckdb")
    s2, b = go(future, "b.duckdb")
    assert s2.bad == s1.bad + 1
    assert (s2.windows, s2.late) == (s1.windows, s1.late)
    assert a.flags() == b.flags()


def test_broken_rule_disabled_for_the_run(tmp_path: Path) -> None:
    log = tmp_path / "a.jsonl"
    write_log(log, 600)
    bad, _ = load_rules(Path(__file__).parent / "fixtures" / "rules_bad")
    stats = run(lambda off: ReplaySource(log, off, now), Store(tmp_path / "a.duckdb"), rules() + bad, Windower(), now)
    assert sorted(e.rule for e in stats.rule_errors) == ["missing_column", "syntax_error"]  # once each, not per window
    assert stats.flags > 0


def test_cli_replay_smoke(tmp_path: Path) -> None:
    log = tmp_path / "a.jsonl"
    write_log(log, 400)
    db = tmp_path / "c.duckdb"
    cmd = [sys.executable, "-m", "sbm", "run", "--source", "replay", "--log", log, "--db", db, "--rules", RULES_DIR]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    assert out.returncode == 0, out.stderr
    assert out.stdout.startswith("RunStats(events=")
