from datetime import datetime
from pathlib import Path

from sbm.event import BadLine, Event
from sbm.source import ReplaySource, TailSource
from synth import T0, at, line

NOW = T0


def now() -> datetime:
    return NOW


def write(path: Path, *lines: str) -> None:
    with path.open("a") as f:
        for ln in lines:
            f.write(ln + "\n")


def test_tail_waits_for_full_line(tmp_path: Path) -> None:
    log = tmp_path / "a.jsonl"
    full = line(at(1), request_id="r2")
    log.write_text(line(at(0), request_id="r1") + "\n" + full[:8])
    calls = []

    def stop() -> bool:
        calls.append(1)
        if len(calls) == 1:  # the sandbox finishes its write while the source waits
            with log.open("a") as f:
                f.write(full[8:] + "\n")
            return False
        return True

    items = list(TailSource(log, 0, now, stop, poll_s=0).read())
    assert [type(i) for i, _ in items] == [Event, Event]
    assert [i.request_id for i, _ in items if isinstance(i, Event)] == ["r1", "r2"]
    assert items[-1][1] == log.stat().st_size


def test_tail_does_not_emit_partial_line_at_stop(tmp_path: Path) -> None:
    log = tmp_path / "a.jsonl"
    log.write_text(line(at(0)) + "\n" + '{"sche')
    items = list(TailSource(log, 0, now, lambda: True, poll_s=0).read())
    assert len(items) == 1
    assert isinstance(items[0][0], Event)


def test_replay_resumes_at_offset(tmp_path: Path) -> None:
    log = tmp_path / "a.jsonl"
    write(log, *(line(at(i), request_id=f"r{i}") for i in range(5)))
    items = list(ReplaySource(log, 0, now).read())
    assert len(items) == 5
    off2 = items[1][1]
    rest = list(ReplaySource(log, off2, now).read())
    assert [i.request_id for i, _ in rest if isinstance(i, Event)] == ["r2", "r3", "r4"]


def test_badline_carries_its_start_offset(tmp_path: Path) -> None:
    log = tmp_path / "a.jsonl"
    write(log, line(at(0)), "not json", line(at(1)))
    items = list(ReplaySource(log, 0, now).read())
    bad = items[1][0]
    assert isinstance(bad, BadLine)
    assert bad.offset == items[0][1]
    assert bad.raw == "not json"


def test_non_utf8_is_badline(tmp_path: Path) -> None:
    log = tmp_path / "a.jsonl"
    log.write_bytes(b"\xff\xfe\n")
    [(bad, off)] = list(ReplaySource(log, 0, now).read())
    assert isinstance(bad, BadLine)
    assert bad.reason == "json"
    assert off == 3


def test_tail_survives_truncation(tmp_path: Path) -> None:
    log = tmp_path / "a.jsonl"
    write(log, *(line(at(i), request_id=f"old{i}") for i in range(5)))
    big_offset = log.stat().st_size
    log.write_text(line(at(9), request_id="new0") + "\n")  # rotated: shorter than the offset
    items = list(TailSource(log, big_offset, now, lambda: True, poll_s=0).read())
    assert [i.request_id for i, _ in items if isinstance(i, Event)] == ["new0"]
