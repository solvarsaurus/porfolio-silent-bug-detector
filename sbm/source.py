"""Line sources: tail a live log, or replay a recorded one. Both share one reader."""

import os
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Protocol

from sbm.event import BadLine, Event, parse_line

Item = tuple[Event | BadLine, int]  # int = byte offset AFTER the line


class Source(Protocol):
    def read(self) -> Iterator[Item]: ...


def _read(
    path: Path,
    start_offset: int,
    now: Callable[[], datetime],
    stop: Callable[[], bool],
    poll_s: float,
    chunk: int = 1 << 16,
) -> Iterator[Item]:
    """Yield complete lines from ``start_offset``. At EOF ask ``stop()``; else wait ``poll_s`` and read again.

    A partial last line stays in the buffer until its newline arrives. A file shorter than the read position
    (rotated or truncated) restarts at offset 0.
    """
    f = path.open("rb")
    try:
        pos = start_offset if start_offset <= os.fstat(f.fileno()).st_size else 0
        f.seek(pos)
        buf = b""
        while True:
            data = f.read(chunk)
            if data:
                buf += data
                *lines, buf = buf.split(b"\n")
                for raw in lines:
                    start, pos = pos, pos + len(raw) + 1
                    try:
                        text = raw.decode("utf-8")
                    except UnicodeDecodeError:
                        yield BadLine(start, "json", raw.decode("utf-8", "replace")), pos
                        continue
                    yield parse_line(text, now(), start), pos
                continue
            if stop():
                return
            # ponytail: detects truncation in place only; a rename-and-recreate rotation needs an inode check
            if os.stat(path).st_size < pos + len(buf):
                f.close()
                f = path.open("rb")
                pos, buf = 0, b""
            time.sleep(poll_s)
    finally:
        f.close()


class TailSource:
    def __init__(
        self,
        path: Path,
        start_offset: int,
        now: Callable[[], datetime],
        stop: Callable[[], bool],
        poll_s: float = 0.2,
    ) -> None:
        self.path, self.start_offset, self.now, self.stop, self.poll_s = path, start_offset, now, stop, poll_s

    def read(self) -> Iterator[Item]:
        return _read(self.path, self.start_offset, self.now, self.stop, self.poll_s)


class ReplaySource:
    def __init__(self, path: Path, start_offset: int, now: Callable[[], datetime]) -> None:
        self.path, self.start_offset, self.now = path, start_offset, now

    def read(self) -> Iterator[Item]:
        return _read(self.path, self.start_offset, self.now, lambda: True, 0)
