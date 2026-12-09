"""Event-time tumbling windows, aligned to the UTC epoch, closed by watermark."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import cast

from sbm.event import Event

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class ClosedWindow:
    size_s: int
    start: datetime
    end: datetime
    events: tuple[Event, ...]


@dataclass(frozen=True)
class Late:
    event: Event
    size_s: int
    window_start: datetime


def window_start(ts: datetime, size_s: int) -> datetime:
    size = timedelta(seconds=size_s)
    return EPOCH + ((ts - EPOCH) // size) * size


class Windower:
    """Watermark = max accepted event ts - lateness. A window closes when the watermark reaches its end.

    Sizes must nest (each divides the next): then every event in an open window is also in an open window of the
    largest size, so a snapshot stores each event once.
    """

    def __init__(self, sizes_s: tuple[int, ...] = (10, 60, 300), lateness_s: int = 5) -> None:
        sizes = tuple(sorted(sizes_s))
        if any(b % a for a, b in pairwise(sizes)):
            raise ValueError(f"window sizes must nest: {sizes}")
        self.sizes_s, self.lateness = sizes, timedelta(seconds=lateness_s)
        self._open: dict[tuple[int, datetime], list[Event]] = {}
        self._max_ts: datetime | None = None

    @property
    def watermark(self) -> datetime | None:
        return None if self._max_ts is None else self._max_ts - self.lateness

    def _place(self, ev: Event) -> list[Late]:
        late = []
        wm = self.watermark
        for size in self.sizes_s:
            start = window_start(ev.ts, size)
            if wm is not None and start + timedelta(seconds=size) <= wm:
                late.append(Late(ev, size, start))
            else:
                self._open.setdefault((size, start), []).append(ev)
        return late

    def _close(self, keys: list[tuple[int, datetime]]) -> list[ClosedWindow]:
        return [
            ClosedWindow(size, start, start + timedelta(seconds=size), tuple(self._open.pop((size, start))))
            for size, start in sorted(keys, key=lambda k: (k[1], k[0]))
        ]

    def add(self, ev: Event) -> tuple[list[ClosedWindow], list[Late]]:
        late = self._place(ev)
        if self._max_ts is None or ev.ts > self._max_ts:
            self._max_ts = ev.ts
        wm = cast(datetime, self.watermark)
        due = [(s, st) for s, st in self._open if st + timedelta(seconds=s) <= wm]
        return self._close(due), late

    def flush(self) -> list[ClosedWindow]:
        return self._close(list(self._open))

    def snapshot(self) -> dict[str, object]:
        top = self.sizes_s[-1]
        events = [e.to_dict() for (s, st), evs in sorted(self._open.items()) if s == top for e in evs]
        return {"max_ts": None if self._max_ts is None else self._max_ts.isoformat(), "events": events}

    def restore(self, state: dict[str, object]) -> None:
        max_ts = state["max_ts"]
        self._open = {}
        self._max_ts = None if max_ts is None else datetime.fromisoformat(cast(str, max_ts))
        for d in cast(list[dict[str, object]], state["events"]):
            self._place(Event.from_dict(d))  # closed windows of smaller sizes come back as Late: dropped here
