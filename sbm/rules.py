"""SQL rule files: header parsing, the per-window ``events`` relation, and the per-window rule runner."""

import re
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal, cast, get_args

import duckdb
import pyarrow as pa

from sbm.schema_v1 import BASE_COLUMNS, FACT_COLUMNS, FACT_KINDS, SCHEMA_VERSION
from sbm.store import AGG_SCHEMA, AggRow, Flag
from sbm.windows import ClosedWindow

Kind = Literal["invariant", "shift", "classic"]
Severity = Literal["high", "low"]

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
WINDOWS = {"10s": 10, "60s": 60, "300s": 300}
AGG_WINDOW_S = 60  # windows_agg holds 60 s aggregates only (plan D4)
REQUIRED = ("key", "route", "function", "code_loc", "release", "n", "sample_ids")
MAX_SAMPLES = 5
_HEADER = re.compile(r"^--\s*(\w+)\s*:\s*(.*?)\s*$")
_ARROW = {"DECIMAL(18,6)": pa.decimal128(18, 6), "BIGINT": pa.int64(), "DOUBLE": pa.float64(), "VARCHAR": pa.string()}
_Q = Decimal("0.000001")


@dataclass(frozen=True)
class Rule:
    name: str
    window_s: int
    kind: Kind
    severity: Severity
    schema: int
    consecutive: int
    sql: str


@dataclass(frozen=True)
class RuleError:
    rule: str
    message: str


def parse_rule(path: Path) -> Rule | RuleError:
    name, sql = path.stem, path.read_text()
    head: dict[str, str] = {}
    for ln in sql.splitlines():
        if not ln.strip():
            continue
        m = _HEADER.match(ln)
        if not m:
            break
        head[m[1]] = m[2]

    def err(msg: str) -> RuleError:
        return RuleError(name, msg)

    missing = [k for k in ("window", "kind", "severity", "schema") if k not in head]
    if missing:
        return err(f"missing header: {', '.join(missing)}")
    if head["window"] not in WINDOWS:
        return err(f"window must be one of {', '.join(WINDOWS)}, got {head['window']!r}")
    if head["kind"] not in get_args(Kind):
        return err(f"kind must be one of {get_args(Kind)}, got {head['kind']!r}")
    if head["severity"] not in get_args(Severity):
        return err(f"severity must be one of {get_args(Severity)}, got {head['severity']!r}")
    if head["schema"] != str(SCHEMA_VERSION):
        return err(f"schema {head['schema']!r} not supported; the engine reads schema {SCHEMA_VERSION}")
    default = "3" if head["kind"] == "shift" else "1"
    if not head.get("consecutive", default).isdigit() or int(head.get("consecutive", default)) < 1:
        return err(f"consecutive must be an integer >= 1, got {head['consecutive']!r}")
    return Rule(
        name,
        WINDOWS[head["window"]],
        cast(Kind, head["kind"]),
        cast(Severity, head["severity"]),
        SCHEMA_VERSION,
        int(head.get("consecutive", default)),
        sql,
    )


def load_rules(directory: Path) -> tuple[list[Rule], list[RuleError]]:
    parsed = [parse_rule(p) for p in sorted(directory.glob("*.sql"))]
    return [r for r in parsed if isinstance(r, Rule)], [r for r in parsed if isinstance(r, RuleError)]


def window_relation(con: duckdb.DuckDBPyConnection, win: ClosedWindow) -> None:
    """Register ``events``: base columns + every fact as a typed column (a missing fact is NULL, plan D2)."""
    evs = win.events
    cols: dict[str, pa.Array] = {"ts": pa.array([e.ts for e in evs], pa.timestamp("us", tz="UTC"))}
    for name in BASE_COLUMNS:
        if name != "ts":
            cols[name] = pa.array([getattr(e, name) for e in evs], pa.string())
    for name, typ in FACT_COLUMNS.items():
        vals = [e.facts.get(name) for e in evs]
        if FACT_KINDS[name] == "money":
            vals = [None if v is None else Decimal(cast(str, v)).quantize(_Q) for v in vals]
        cols[name] = pa.array(vals, _ARROW[typ])
    con.register("events", pa.table(cols))


def _window_aggs(con: duckdb.DuckDBPyConnection, win: ClosedWindow) -> list[AggRow]:
    if win.size_s != AGG_WINDOW_S:
        return []
    rows = con.execute((SQL_DIR / "window_agg.sql").read_text()).fetchall()
    return [AggRow(win.start, win.size_s, *r) for r in rows]


def _flags(rule: Rule, win: ClosedWindow, cols: list[str], rows: list[tuple[object, ...]]) -> list[Flag]:
    missing = [c for c in REQUIRED if c not in cols]
    if missing:
        raise ValueError(f"missing output column(s): {', '.join(missing)}")
    out: dict[str, Flag] = {}
    for r in rows:
        d = dict(zip(cols, r, strict=True))
        if d["key"] is None:
            raise ValueError("key is NULL")
        key = str(d["key"])
        samples = cast(list[object], d["sample_ids"] or [])
        out.setdefault(
            key,
            Flag(
                rule=rule.name,
                window_s=win.size_s,
                window_start=win.start,
                key=key,
                kind=rule.kind,
                severity=rule.severity,
                route=cast(str | None, d["route"]),
                function=cast(str | None, d["function"]),
                code_loc=cast(str | None, d["code_loc"]),
                release=cast(str | None, d["release"]),
                n=int(cast(int, d["n"] or 0)),
                sample_ids=[str(s) for s in samples[:MAX_SAMPLES]],
            ),
        )
    return list(out.values())


def run_rules(
    con: duckdb.DuckDBPyConnection,
    win: ClosedWindow,
    rules: list[Rule],
    consecutive: dict[str, list[object]],
) -> tuple[list[Flag], list[AggRow], list[RuleError]]:
    """Run every rule of this window size on ``win``. A failing rule gives a RuleError; the others still run.

    ``consecutive`` maps ``rule<US>key`` -> ``[last violating window start, run length]``; it is mutated here and
    belongs in the engine checkpoint. A key flags once its run length reaches ``rule.consecutive``; a window in
    which the key does not violate (or a missing window) resets the run.
    """
    window_relation(con, win)
    aggs = _window_aggs(con, win)
    con.register("current_agg", pa.Table.from_pylist([a.__dict__ for a in aggs], schema=AGG_SCHEMA))
    con.execute((SQL_DIR / "release_baseline.sql").read_text())
    flags: list[Flag] = []
    errors: list[RuleError] = []
    prev = (win.start - timedelta(seconds=win.size_s)).isoformat()
    for rule in rules:
        if rule.window_s != win.size_s:
            continue
        try:
            cur = con.execute(rule.sql)
            cols = [d[0] for d in cur.description or []]
            found = _flags(rule, win, cols, cur.fetchall())
        except (duckdb.Error, ValueError) as e:
            errors.append(RuleError(rule.name, str(e).splitlines()[0]))
            continue
        for f in found:
            k = f"{rule.name}\x1f{f.key}"
            last, run = consecutive.get(k, [None, 0])
            run = cast(int, run) + 1 if last == prev else 1
            consecutive[k] = [win.start.isoformat(), run]
            if run >= rule.consecutive:
                flags.append(f)
    return flags, aggs, errors
