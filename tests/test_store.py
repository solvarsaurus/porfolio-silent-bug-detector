from dataclasses import replace
from pathlib import Path

import pytest

from sbm.event import BadLine, Event, parse_line
from sbm.store import AggRow, Flag, Store
from sbm.windows import Late
from synth import at, line

FLAG = Flag(
    rule="total_equals_lines_minus_discount",
    window_s=10,
    window_start=at(0),
    key="req0001",
    kind="invariant",
    severity="high",
    route="/checkout/{user}",
    function="pricing.apply_discount",
    code_loc="bookshop/pricing.py:42",
    release="r1-bug_07",
    n=1,
    sample_ids=["req0001"],
)
AGG = AggRow(
    at(0), 60, "r0-fixed", "/checkout/{user}", "pricing.apply_discount", "vip|SAVE10|-|1", "mean_total", 9.5, 3
)


def event() -> Event:
    e = parse_line(line(at(1)), at(100))
    assert isinstance(e, Event)
    return e


def count(store: Store, table: str) -> int:
    row = store.con.execute(f"SELECT count(*) FROM {table}").fetchone()
    assert row is not None
    return row[0]


def test_commit_window_is_atomic(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.duckdb")
    store.commit_window([FLAG], [AGG], [], [], 10, {"windower": {}, "consecutive": {}})
    bad_flag = replace(FLAG, rule=None, key="other")  # pyright: ignore[reportArgumentType]
    with pytest.raises(Exception, match="NOT NULL"):
        store.commit_window(
            [replace(FLAG, key="new"), bad_flag],
            [replace(AGG, metric="count")],
            [Late(event(), 10, at(0))],
            [BadLine(5, "json", "x")],
            20,
            {"windower": {"x": 1}, "consecutive": {}},
        )
    assert store.flags() == [FLAG]
    assert (count(store, "windows_agg"), count(store, "late_events"), count(store, "bad_lines")) == (1, 0, 0)
    assert store.load_checkpoint() == (10, {"windower": {}, "consecutive": {}})


def test_duplicate_flag_ignored(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.duckdb")
    store.commit_window([FLAG, FLAG], [AGG, AGG], [], [], 1, {})
    store.commit_window([FLAG], [AGG], [], [], 2, {})
    assert store.flags() == [FLAG]
    assert count(store, "windows_agg") == 1


def test_checkpoint_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "s.duckdb"
    assert Store(path).load_checkpoint() is None
    store = Store(path)
    state = {"windower": {"max_ts": "2026-12-09T12:00:00+00:00", "events": []}, "consecutive": {"r\x1fk": ["t", 2]}}
    store.commit_window([], [], [Late(event(), 10, at(0))], [BadLine(5, "json", "x")], 1234, state)
    store.con.close()
    again = Store(path)
    assert again.load_checkpoint() == (1234, state)
    assert (count(again, "late_events"), count(again, "bad_lines")) == (1, 1)


def test_flags_come_back_in_utc(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.duckdb")
    store.commit_window([FLAG], [], [], [], 1, {})
    [got] = store.flags()
    assert got.window_start == at(0)
    assert got.window_start.utcoffset() is not None
    assert got.window_start.utcoffset().total_seconds() == 0  # pyright: ignore[reportOptionalMemberAccess]
