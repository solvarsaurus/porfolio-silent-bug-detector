"""Synthetic schema-v1 log lines for tests."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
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


def write_log(path: Path, n_lines: int, seed: int = 1, future_after: int | None = None) -> list[str]:
    """A deterministic synthetic log: ~0.4 s per line, jitter within lateness, some late lines and bad lines.

    About 1 in 15 checkouts is a cent off; about 1 in 10 refunds is above the paid amount. With ``future_after``,
    one line with ``ts`` = T0 + 1 day is written after line ``future_after``.
    """
    import random

    rng = random.Random(seed)
    out: list[str] = []
    i = 0
    while len(out) < n_lines:
        i += 1
        t = i * 0.4 + rng.uniform(-1.5, 1.5)
        if rng.random() < 0.01:
            t -= 40  # late
        rid = f"q{i:05d}"
        kind = rng.random()
        if kind < 0.02:
            out.append('{"schema": 1, "ts": ')  # a broken line
        elif kind < 0.6:
            sub = Decimal(rng.randint(5000, 20000)) / 100
            total = sub - Decimal("10.00") + (Decimal("0.01") if rng.random() < 1 / 15 else 0)
            facts = {"subtotal": str(sub), "discount_amount": "10.00", "total": str(total)}
            out.append(line(at(t), request_id=rid, facts=facts))
        elif kind < 0.75:
            paid = Decimal(rng.randint(1000, 5000)) / 100
            refund = paid + (Decimal("1.00") if rng.random() < 0.1 else -paid / 2)
            facts = {"refund_amount": str(refund), "paid_amount": str(paid)}
            out.append(line(at(t), request_id=rid, route="/refund/{order_id}", function="pricing.refund", facts=facts))
        else:
            facts = {"status_code": 200, "duration_ms": rng.uniform(1, 50), "error": None}
            out.append(line(at(t), request_id=rid, parent=None, function="web.checkout", event="checkout", facts=facts))
        if future_after is not None and len(out) == future_after:
            out.append(line(at(86_400), request_id="future"))
    path.write_text("\n".join(out) + "\n")
    return out
