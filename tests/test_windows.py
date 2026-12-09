import json
from datetime import datetime

from sbm.event import Event, parse_line
from sbm.windows import ClosedWindow, Windower
from synth import at, line


def ev(seconds: float, rid: str = "r") -> Event:
    e = parse_line(line(at(seconds), request_id=rid), at(10_000))
    assert isinstance(e, Event)
    return e


def starts(wins: list[ClosedWindow]) -> list[tuple[int, datetime]]:
    return [(w.size_s, w.start) for w in wins]


def test_tumbling_alignment() -> None:
    w = Windower()
    w.add(ev(7.5))
    closed = w.flush()
    assert starts(closed) == [(10, at(0)), (60, at(0)), (300, at(0))]
    assert closed[0].end == at(10)


def test_window_closes_on_watermark() -> None:
    w = Windower(sizes_s=(10,))
    assert w.add(ev(1)) == ([], [])
    closed, late = w.add(ev(14.999))  # watermark 9.999 < 10: still open
    assert closed == []
    closed, late = w.add(ev(16))  # watermark 11 >= 10
    assert starts(closed) == [(10, at(0))]
    assert [e.ts for e in closed[0].events] == [at(1)]
    assert late == []
    assert w.watermark == at(11)


def test_out_of_order_within_lateness_accepted() -> None:
    w = Windower(sizes_s=(10,))
    w.add(ev(12, "a"))
    closed, late = w.add(ev(8, "b"))
    assert (closed, late) == ([], [])
    closed = w.flush()
    assert [[e.request_id for e in c.events] for c in closed] == [["b"], ["a"]]


def test_late_event_recorded_not_dropped() -> None:
    w = Windower(sizes_s=(10, 60))
    w.add(ev(1))
    w.add(ev(20))  # watermark 15: [0,10) closed; [0,60) open
    closed, late = w.add(ev(5, "late"))
    assert closed == []
    assert [(x.size_s, x.window_start, x.event.request_id) for x in late] == [(10, at(0), "late")]
    sixty = [c for c in w.flush() if c.size_s == 60]
    assert "late" in [e.request_id for e in sixty[0].events]


def test_snapshot_restore_roundtrip() -> None:
    events = [ev(s, f"r{i}") for i, s in enumerate([1, 12, 9, 33, 61, 64, 58, 125, 301, 299, 400])]
    one = Windower()
    expect = []
    for e in events:
        expect += one.add(e)[0]
    expect += one.flush()

    a = Windower()
    got = []
    for e in events[:3]:
        got += a.add(e)[0]
    b = Windower()
    b.restore(json.loads(json.dumps(a.snapshot())))
    for e in events[3:]:
        got += b.add(e)[0]
    got += b.flush()
    assert got == expect


def test_empty_gap_closes_windows() -> None:
    w = Windower()
    w.add(ev(1))
    closed, _ = w.add(ev(300))  # 12:05:00, watermark 12:04:55
    assert starts(closed) == [(10, at(0)), (60, at(0))]
    assert starts(w.flush()) == [(300, at(0)), (10, at(300)), (60, at(300)), (300, at(300))]


def test_sizes_must_nest() -> None:
    try:
        Windower(sizes_s=(10, 45))
    except ValueError:
        return
    raise AssertionError("expected ValueError")
