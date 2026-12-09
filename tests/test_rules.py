from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from sbm.event import Event, parse_line
from sbm.rules import Rule, load_rules, run_rules
from sbm.store import AggRow, Store
from sbm.windows import ClosedWindow
from synth import at, line

FIX = Path(__file__).parent / "fixtures"


def ev(seconds: float, **over: Any) -> Event:
    e = parse_line(line(at(seconds), **over), at(100_000))
    assert isinstance(e, Event)
    return e


def window(size: int, start_s: float, *events: Event) -> ClosedWindow:
    return ClosedWindow(size, at(start_s), at(start_s + size), events)


def checkout(seconds: float, rid: str, total: str = "90.00", release: str = "r0-fixed", **facts: Any) -> Event:
    f = {"subtotal": "100.00", "discount_amount": "10.00", "discount_rate": "0.10", "total": total, **facts}
    return ev(seconds, request_id=rid, release=release, facts=f)


def rule_file(tmp_path: Path, name: str, header: str, sql: str = "SELECT 1") -> Path:
    d = tmp_path / "rules"
    d.mkdir(exist_ok=True)
    (d / f"{name}.sql").write_text(header + sql + "\n")
    return d


HEADER = "-- window: 60s\n-- kind: shift\n-- severity: low\n-- schema: 1\n"
OUT = "SELECT request_id AS key, route, function, code_loc, release, 1 AS n, [request_id] AS sample_ids FROM events"


def test_header_parsed(tmp_path: Path) -> None:
    rules, errors = load_rules(rule_file(tmp_path, "mean_total", HEADER, OUT))
    assert errors == []
    assert rules == [Rule("mean_total", 60, "shift", "low", 1, 3, HEADER + OUT + "\n")]
    rules, _ = load_rules(rule_file(tmp_path, "inv", HEADER.replace("shift", "invariant") + "-- consecutive: 2\n"))
    assert [(r.name, r.consecutive) for r in rules] == [("inv", 2), ("mean_total", 3)]


def test_missing_header_is_rule_error(tmp_path: Path) -> None:
    rules, errors = load_rules(rule_file(tmp_path, "nohdr", "-- window: 10s\n-- kind: invariant\n"))
    assert rules == []
    assert [e.rule for e in errors] == ["nohdr"]
    assert "severity" in errors[0].message


@pytest.mark.parametrize(
    ("header", "needle"),
    [
        (HEADER.replace("60s", "30s"), "window"),
        (HEADER.replace("shift", "magic"), "kind"),
        (HEADER.replace("low", "mid"), "severity"),
        (HEADER.replace("schema: 1", "schema: 2"), "schema"),
        (HEADER + "-- consecutive: 0\n", "consecutive"),
    ],
)
def test_bad_header_value_is_rule_error(tmp_path: Path, header: str, needle: str) -> None:
    rules, errors = load_rules(rule_file(tmp_path, "r", header))
    assert rules == []
    assert needle in errors[0].message


def test_unknown_window_is_rule_error(tmp_path: Path) -> None:
    rules, errors = load_rules(rule_file(tmp_path, "w", HEADER.replace("60s", "15s")))
    assert (rules, [e.rule for e in errors]) == ([], ["w"])


def test_broken_rule_isolated(tmp_path: Path) -> None:
    ok, e1 = load_rules(FIX / "rules_ok")
    bad, e2 = load_rules(FIX / "rules_bad")
    assert e1 == e2 == []
    store = Store(tmp_path / "s.duckdb")
    win = window(10, 0, checkout(1, "good"), checkout(2, "off", total="90.01"))
    flags, _, errors = run_rules(store.con, win, ok + bad, {})
    assert [(f.rule, f.key) for f in flags] == [("ok", "off")]
    assert sorted(e.rule for e in errors) == ["missing_column", "syntax_error"]
    assert "code_loc" in next(e.message for e in errors if e.rule == "missing_column")


def test_null_key_is_rule_error(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.duckdb")
    [rule], _ = load_rules(
        rule_file(tmp_path, "nullkey", HEADER.replace("60s", "10s"), OUT.replace("request_id AS key", "NULL AS key"))
    )
    flags, _, errors = run_rules(store.con, window(10, 0, checkout(1, "a")), [rule], {})
    assert (flags, [e.rule for e in errors]) == ([], ["nullkey"])


def test_window_without_refunds(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.duckdb")
    rules, _ = load_rules(FIX / "rules_ok")
    refund = [r for r in rules if r.name == "refund_not_above_paid"]
    flags, _, errors = run_rules(store.con, window(10, 0, checkout(1, "a"), checkout(2, "b")), refund, {})
    assert (flags, errors) == ([], [])


def test_rule_sees_only_its_window_size(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.duckdb")
    [rule], _ = load_rules(rule_file(tmp_path, "every", HEADER.replace("shift", "invariant"), OUT))
    events = (checkout(1, "a"),)
    assert run_rules(store.con, window(10, 0, *events), [rule], {})[0] == []
    assert [f.key for f in run_rules(store.con, window(60, 0, *events), [rule], {})[0]] == ["a"]


def test_consecutive_shift(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.duckdb")
    sql = OUT.replace("request_id AS key", "'all' AS key") + " WHERE total > 95"
    [rule], _ = load_rules(rule_file(tmp_path, "big_totals", HEADER, sql))
    state: dict[str, Any] = {}

    def flagged(start: float, total: str) -> bool:
        flags, _, _ = run_rules(
            store.con, window(60, start, checkout(start + 1, f"r{start}", total=total)), [rule], state
        )
        return bool(flags)

    assert [flagged(0, "99"), flagged(60, "99"), flagged(120, "99"), flagged(180, "99")] == [False, False, True, True]
    assert [flagged(240, "10"), flagged(300, "99"), flagged(360, "99")] == [
        False,
        False,
        False,
    ]  # a quiet window resets
    assert [flagged(480, "99"), flagged(540, "99")] == [False, False]  # a gap (no window 420) resets too


def test_window_agg_rows(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.duckdb")
    seg = {"customer_segment": "vip", "promo_code": "SAVE10", "cart_size_bucket": "1"}
    events = [
        checkout(1, "a", total="90.00", **seg),
        checkout(2, "b", total="80.00", discount_rate="0.20", **seg),
        ev(
            3,
            request_id="c",
            parent=None,
            function="web.checkout",
            event="checkout",
            facts={"status_code": 200, "duration_ms": 10.0, "error": None, **seg},
        ),
        ev(
            4,
            request_id="d",
            parent=None,
            function="web.checkout",
            event="checkout",
            facts={"status_code": 500, "duration_ms": 30.0, "error": "ValueError", **seg},
        ),
        ev(5, request_id="e", route="/login", function="auth.login", facts={"auth_result": "bad_password"}),
        ev(6, request_id="f", route="/login", function="auth.login", facts={"auth_result": "ok"}),
        ev(
            7,
            request_id="g",
            route="/refund/{order_id}",
            function="pricing.refund",
            facts={"refund_amount": "5.00", "paid_amount": "20.00"},
        ),
    ]
    _, aggs, errors = run_rules(store.con, window(60, 0, *events), [], {})
    assert errors == []
    got = {(a.route, a.function, a.segment, a.metric): (a.value, a.n) for a in aggs}
    co, s = "/checkout/{user}", "vip|SAVE10|-|1"
    assert got[(co, "pricing.apply_discount", s, "count")] == (2, 2)
    assert got[(co, "pricing.apply_discount", s, "mean_total")] == (85.0, 2)
    assert got[(co, "pricing.apply_discount", s, "mean_discount_rate")] == pytest.approx((0.15, 2))
    assert got[(co, "web.checkout", s, "error_rate")] == (0.5, 2)
    assert got[(co, "web.checkout", s, "p95_latency_ms")] == pytest.approx((29.0, 2))
    assert got[("/login", "auth.login", "-|-|-|-", "login_fail_rate")] == (0.5, 2)
    assert got[("/refund/{order_id}", "pricing.refund", "-|-|-|-", "refund_rate")] == (0.25, 1)
    assert all(a.window_start == at(0) and a.window_s == 60 and a.release == "r0-fixed" for a in aggs)
    assert (co, "pricing.apply_discount", s, "error_rate") not in got  # no request facts there: no row
    assert run_rules(store.con, window(10, 0, *events), [], {})[1] == []  # aggregates only on 60 s windows


def test_money_keeps_sub_cent_error(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.duckdb")
    rules, _ = load_rules(FIX / "rules_ok")
    ok = [r for r in rules if r.name == "ok"]
    win = window(10, 0, checkout(1, "x", total="89.995"), checkout(2, "y", total="89.9999999"))
    flags, _, _ = run_rules(store.con, win, ok, {})
    # 89.995 (a missing quantize) is visible. Ceiling: money is DECIMAL(18,6), so 89.9999999 rounds to 90.000000.
    assert [f.key for f in flags] == ["x"]
    assert Decimal("89.9999999").quantize(Decimal("0.000001")) == Decimal("90.000000")


def test_release_baseline(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.duckdb")
    key = ("/checkout/{user}", "pricing.apply_discount", "-|-|-|-", "mean_total")
    hist = [AggRow(at(60 * i), 60, "r0-fixed", *key, v, 10) for i, v in enumerate([10.0, 12.0, 11.0, 30.0, 11.0])]
    store.commit_window([], hist, [], [], 1, {})
    probe = (
        "-- window: 60s\n-- kind: shift\n-- severity: low\n-- schema: 1\n"
        "SELECT c.metric AS key, c.route, c.function, 'x' AS code_loc, c.release, c.n, ['s'] AS sample_ids "
        "FROM current_agg c JOIN release_baseline b USING (release, window_s, route, function, segment, metric) "
        "WHERE b.base_median = 11 AND b.base_mad = 1 AND b.base_windows = 5"
    )
    [rule], _ = load_rules(rule_file(tmp_path, "probe", "", probe))
    rule = Rule(rule.name, 60, "shift", "low", 1, 1, rule.sql)
    win = window(60, 600, checkout(601, "a", release="r1-bug_07", total="50.00"))
    flags, _, errors = run_rules(store.con, win, [rule], {})
    assert errors == []
    assert [(f.key, f.release) for f in flags] == [("mean_total", "r1-bug_07")]
    assert timedelta(0) == flags[0].window_start - at(600)
