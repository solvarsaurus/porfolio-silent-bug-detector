"""DuckDB store: flags, window aggregates, late events, bad lines and the checkpoint, written in ONE transaction."""

import json
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from pathlib import Path

import duckdb
import pyarrow as pa

from sbm.event import BadLine
from sbm.windows import Late

SCHEMA_SQL = Path(__file__).with_name("store_schema.sql")
TS = pa.timestamp("us", tz="UTC")


@dataclass(frozen=True)
class Flag:
    rule: str
    window_s: int
    window_start: datetime
    key: str
    kind: str
    severity: str
    route: str | None
    function: str | None
    code_loc: str | None
    release: str | None
    n: int
    sample_ids: list[str]


@dataclass(frozen=True)
class AggRow:
    window_start: datetime
    window_s: int
    release: str
    route: str
    function: str
    segment: str
    metric: str
    value: float | None
    n: int


FLAG_SCHEMA = pa.schema(
    [
        ("rule", pa.string()),
        ("window_s", pa.int32()),
        ("window_start", TS),
        ("key", pa.string()),
        ("kind", pa.string()),
        ("severity", pa.string()),
        ("route", pa.string()),
        ("function", pa.string()),
        ("code_loc", pa.string()),
        ("release", pa.string()),
        ("n", pa.int64()),
        ("sample_ids", pa.list_(pa.string())),
    ]
)
AGG_SCHEMA = pa.schema(
    [
        ("window_start", TS),
        ("window_s", pa.int32()),
        ("release", pa.string()),
        ("route", pa.string()),
        ("function", pa.string()),
        ("segment", pa.string()),
        ("metric", pa.string()),
        ("value", pa.float64()),
        ("n", pa.int64()),
    ]
)
LATE_SCHEMA = pa.schema([("ts", TS), ("window_s", pa.int32()), ("window_start", TS), ("raw", pa.string())])
BAD_SCHEMA = pa.schema([("offset", pa.int64()), ("reason", pa.string()), ("raw", pa.string())])


class Store:
    def __init__(self, path: Path) -> None:
        self.con = duckdb.connect(str(path))
        self.con.execute("SET TimeZone = 'UTC'")
        self.con.execute(SCHEMA_SQL.read_text())

    def _insert(self, table: str, rows: list[dict[str, object]], schema: pa.Schema, conflict: str = "") -> None:
        if not rows:
            return
        self.con.register("_batch", pa.Table.from_pylist(rows, schema=schema))
        cols = ", ".join(f'"{n}"' for n in schema.names)
        self.con.execute(f"INSERT INTO {table} ({cols}) SELECT {cols} FROM _batch {conflict}")
        self.con.unregister("_batch")

    def commit_window(
        self,
        flags: list[Flag],
        aggs: list[AggRow],
        late: list[Late],
        bad: list[BadLine],
        offset: int,
        engine_state: dict[str, object],
    ) -> None:
        con = self.con
        con.begin()
        try:
            self._insert("flags", [asdict(f) for f in flags], FLAG_SCHEMA, "ON CONFLICT DO NOTHING")
            self._insert("windows_agg", [asdict(a) for a in aggs], AGG_SCHEMA, "ON CONFLICT DO NOTHING")
            late_rows: list[dict[str, object]] = [
                {
                    "ts": x.event.ts,
                    "window_s": x.size_s,
                    "window_start": x.window_start,
                    "raw": json.dumps(x.event.to_dict()),
                }
                for x in late
            ]
            self._insert("late_events", late_rows, LATE_SCHEMA)
            self._insert("bad_lines", [asdict(b) for b in bad], BAD_SCHEMA)
            con.execute(
                'INSERT INTO checkpoint (id, "offset", windower_state, updated_at) VALUES (1, ?, ?, current_timestamp) '
                'ON CONFLICT (id) DO UPDATE SET "offset" = excluded."offset", '
                "windower_state = excluded.windower_state, updated_at = excluded.updated_at",
                [offset, json.dumps(engine_state)],
            )
            con.commit()
        except BaseException:
            con.rollback()
            raise

    def load_checkpoint(self) -> tuple[int, dict[str, object]] | None:
        rows = self.con.execute('SELECT "offset", windower_state FROM checkpoint WHERE id = 1').fetchall()
        return (rows[0][0], json.loads(rows[0][1])) if rows else None

    def flags(self) -> list[Flag]:
        names = [f.name for f in fields(Flag)]
        rows = self.con.execute(
            f"SELECT {', '.join(names)} FROM flags ORDER BY window_start, window_s, rule, key"
        ).fetchall()
        return [Flag(**dict(zip(names, r, strict=True))) for r in rows]
