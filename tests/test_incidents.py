from dataclasses import replace
from typing import Any

from sbm.incidents import group_flags, render_issue
from sbm.rules import Rule
from sbm.store import Flag
from synth import at, record

F = Flag(
    rule="total_equals_lines_minus_discount",
    window_s=10,
    window_start=at(0),
    key="k",
    kind="invariant",
    severity="high",
    route="/checkout/{user}",
    function="pricing.apply_discount",
    code_loc="bookshop/pricing.py:42",
    release="r1-bug_07",
    n=1,
    sample_ids=["req0001"],
)
RULE = Rule(F.rule, 10, "invariant", "high", 1, 1, "-- window: 10s\nSELECT 1 AS key")


def at_windows(*starts: int, **over: Any) -> list[Flag]:
    return [replace(F, window_start=at(s), key=f"k{s}", **over) for s in starts]


def test_consecutive_flags_one_incident() -> None:
    flags = [*at_windows(0, 10, 20), replace(F, key="other")]  # two keys in window 0 count as two flags
    [inc] = group_flags(flags)
    assert (inc.start_ts, inc.end_ts, inc.n_flags, inc.status) == (at(0), at(30), 4, "closed")
    assert (inc.rule, inc.function, inc.code_loc, inc.release) == (F.rule, F.function, F.code_loc, F.release)


def test_gap_splits_incident() -> None:
    incs = group_flags(at_windows(0, 10, 40, 80))  # 20, 30 missing (gap 2): same; 50..70 missing (gap 3): new
    assert [(i.start_ts, i.end_ts, i.n_flags) for i in incs] == [(at(0), at(50), 3), (at(80), at(90), 1)]
    assert len({i.id for i in incs}) == 2


def test_other_release_other_incident() -> None:
    incs = group_flags(at_windows(0, 10) + at_windows(10, 20, release="r2"))
    assert sorted((i.release, i.n_flags) for i in incs) == [("r1-bug_07", 2), ("r2", 2)]


def test_open_until_the_gap_has_passed() -> None:
    flags = at_windows(0, 10)  # last window ends at 20; open while windows 20..49 may still flag
    [inc] = group_flags(flags, now=at(49))
    assert (inc.status, inc.end_ts) == ("open", None)
    [inc] = group_flags(flags, now=at(50))
    assert (inc.status, inc.end_ts) == ("closed", at(20))


def test_ids_are_stable() -> None:
    assert [i.id for i in group_flags(at_windows(0, 10))] == [i.id for i in group_flags(at_windows(10, 0))]


def test_issue_has_all_sections() -> None:
    [inc] = group_flags(at_windows(0, 10))
    samples = [record(at(i), request_id=f"req{i}", facts={"user_id": "u0007", "total": "90.01"}) for i in range(8)]
    samples[0]["facts"] = {"user_id": "alice@example.com", "owner_id": "u0001", "total": "90.01", "promo_code": None}
    md = render_issue(inc, RULE, samples)
    assert md.splitlines()[0] == f"# Silent bug suspected: {F.rule} in {F.function} since release {F.release}"
    for heading in ("What broke", "Where", "Since", "Rule (SQL)", "Sample rows", "How to reproduce"):
        assert f"\n## {heading}\n" in md
    assert md.rstrip().endswith("Found by portfolio-silent-bug-monitor from logs only.")
    assert "bookshop/pricing.py:42" in md
    assert RULE.sql in md
    assert sum(1 for ln in md.splitlines() if ln.startswith("- `req")) == 5
    assert "alice" not in md
    assert "u0001" in md
    assert "u0007" in md
