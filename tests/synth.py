"""Synthetic schema-v1 log lines for tests."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

T0 = datetime(2026, 12, 9, 12, 0, 0, tzinfo=UTC)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def record(when: datetime, /, **over: Any) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "schema": 1,
        "ts": when.isoformat(timespec="milliseconds"),
        "release": "r0-fixed",
        "request_id": "req0001",
        "parent": "web.checkout",
        "route": "/checkout/{user}",
        "function": "pricing.apply_discount",
        "code_loc": "bookshop/pricing.py:42",
        "event": "call",
        "facts": {"user_id": "u0001", "subtotal": "100.00", "discount_rate": "0.10", "total": "90.00"},
    }
    rec.update(over)
    return rec


def line(when: datetime, /, **over: Any) -> str:
    return json.dumps(record(when, **over))
