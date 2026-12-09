"""Schema-v1 log events and the line parser."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Literal

from sbm.schema_v1 import EVENTS, FACT_KINDS, SCHEMA_VERSION

FUTURE_LIMIT = timedelta(seconds=60)
_STR_FIELDS = ("release", "request_id", "route", "function", "code_loc", "event")


@dataclass(frozen=True)
class Event:
    ts: datetime
    release: str
    request_id: str
    parent: str | None
    route: str
    function: str
    code_loc: str
    event: str
    facts: dict[str, object]

    def to_dict(self) -> dict[str, object]:
        d = dict(self.__dict__)  # shallow: asdict() deep-copies and dominated the checkpoint cost
        d["ts"] = self.ts.isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict[str, object]) -> "Event":
        return cls(**{**d, "ts": datetime.fromisoformat(str(d["ts"]))})  # pyright: ignore[reportArgumentType]


@dataclass(frozen=True)
class BadLine:
    offset: int
    reason: Literal["json", "schema", "field", "future_ts"]
    raw: str


def _fact_ok(kind: str, v: object) -> bool:
    if v is None:
        return True
    if kind == "str":
        return isinstance(v, str)
    if kind == "int":
        return isinstance(v, int) and not isinstance(v, bool)
    if kind == "float":
        return isinstance(v, int | float) and not isinstance(v, bool)
    # money: the exact Decimal string; finite and inside DECIMAL(18,6)
    if not isinstance(v, str):
        return False
    try:
        d = Decimal(v)
    except InvalidOperation:
        return False
    return d.is_finite() and abs(d) < 10**12


def parse_line(line: str, now: datetime, offset: int = 0) -> Event | BadLine:
    try:
        rec = json.loads(line)
    except json.JSONDecodeError:
        return BadLine(offset, "json", line)
    if not isinstance(rec, dict):
        return BadLine(offset, "json", line)
    if rec.get("schema") != SCHEMA_VERSION or isinstance(rec.get("schema"), bool):
        return BadLine(offset, "schema", line)
    facts = rec.get("facts")
    parent = rec.get("parent", 0)  # absent -> 0 -> field error; null is valid (request line)
    if (
        not all(isinstance(rec.get(k), str) for k in (*_STR_FIELDS, "ts"))
        or not (parent is None or isinstance(parent, str))
        or rec["event"] not in EVENTS
        or not isinstance(facts, dict)
        or not all(_fact_ok(FACT_KINDS[k], v) for k, v in facts.items() if k in FACT_KINDS)
    ):
        return BadLine(offset, "field", line)
    try:
        ts = datetime.fromisoformat(rec["ts"])
    except ValueError:
        return BadLine(offset, "field", line)
    if ts.tzinfo is None:
        return BadLine(offset, "field", line)
    ts = ts.astimezone(UTC)
    if ts > now + FUTURE_LIMIT:
        return BadLine(offset, "future_ts", line)
    return Event(
        ts,
        rec["release"],
        rec["request_id"],
        parent,
        rec["route"],
        rec["function"],
        rec["code_loc"],
        rec["event"],
        facts,
    )
