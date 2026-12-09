import json
from datetime import UTC, timedelta

from sbm.event import BadLine, Event, parse_line
from synth import T0, at, line, record

NOW = T0


def test_parse_valid_line() -> None:
    ev = parse_line(line(at(1.5)), NOW)
    assert isinstance(ev, Event)
    assert ev.ts == at(1.5)
    assert ev.ts.utcoffset() == timedelta(0)
    assert ev.ts.tzinfo is UTC
    assert (ev.release, ev.request_id, ev.parent, ev.route) == (
        "r0-fixed",
        "req0001",
        "web.checkout",
        "/checkout/{user}",
    )
    assert (ev.function, ev.code_loc, ev.event) == ("pricing.apply_discount", "bookshop/pricing.py:42", "call")
    assert ev.facts["total"] == "90.00"


def test_ts_in_other_zone_is_converted_to_utc() -> None:
    ev = parse_line(line(at(0), ts="2026-12-09T09:00:00.000-03:00"), NOW)
    assert isinstance(ev, Event)
    assert ev.ts == T0
    assert ev.ts.tzinfo is UTC


def test_bad_json_is_badline() -> None:
    assert parse_line('{"schema": 1,', NOW) == BadLine(0, "json", '{"schema": 1,')
    assert isinstance(parse_line("[1, 2]", NOW), BadLine)


def test_wrong_schema_version_is_badline() -> None:
    bad = parse_line(line(at(0), schema=2), NOW)
    assert isinstance(bad, BadLine)
    assert bad.reason == "schema"


def test_missing_field_is_badline() -> None:
    rec = record(at(0))
    del rec["code_loc"]
    bad = parse_line(json.dumps(rec), NOW)
    assert isinstance(bad, BadLine)
    assert bad.reason == "field"


def test_unknown_event_or_missing_parent_is_badline() -> None:
    rec = record(at(0))
    del rec["parent"]
    for raw in (line(at(0), event="teleport"), json.dumps(rec), line(at(0), schema=True)):
        bad = parse_line(raw, NOW)
        assert isinstance(bad, BadLine), raw
        assert bad.reason in ("field", "schema"), raw


def test_naive_ts_is_badline() -> None:
    bad = parse_line(line(at(0), ts="2026-12-09T12:00:00.000"), NOW)
    assert isinstance(bad, BadLine)
    assert bad.reason == "field"


def test_wrong_fact_kind_is_badline() -> None:
    for facts in ({"total": 90.0}, {"total": "abc"}, {"qty": "2"}, {"qty": True}, {"user_id": 7}, {"total": "NaN"}):
        bad = parse_line(line(at(0), facts=facts), NOW)
        assert isinstance(bad, BadLine), facts
        assert bad.reason == "field", facts


def test_null_fact_is_accepted() -> None:
    ev = parse_line(line(at(0), facts={"promo_code": None, "duration_ms": 3}), NOW)
    assert isinstance(ev, Event)


def test_future_ts_is_badline() -> None:
    bad = parse_line(line(at(61)), NOW)
    assert isinstance(bad, BadLine)
    assert bad.reason == "future_ts"
    assert isinstance(parse_line(line(at(59)), NOW), Event)
