from pathlib import Path

import duckdb

from sbm import schema_v1

STORE_SQL = Path(schema_v1.__file__).with_name("store_schema.sql")


def test_store_schema_applies_twice(tmp_path: Path) -> None:
    con = duckdb.connect(str(tmp_path / "s.duckdb"))
    ddl = STORE_SQL.read_text()
    con.execute(ddl)
    con.execute(ddl)
    tables = {r[0] for r in con.execute("SELECT table_name FROM duckdb_tables()").fetchall()}
    assert {"flags", "windows_agg", "incidents", "late_events", "bad_lines", "checkpoint", "run_meta"} <= tables


def test_fact_columns_are_duckdb_types() -> None:
    con = duckdb.connect()
    for name, typ in schema_v1.FACT_COLUMNS.items():
        assert con.execute(f"SELECT typeof(CAST(NULL AS {typ}))").fetchone() == (typ,), name


def test_money_is_exact_decimal() -> None:
    kinds = schema_v1.FACT_KINDS
    assert {n for n, k in kinds.items() if k == "money"} >= {"total", "subtotal", "discount_rate", "refund_amount"}
    assert schema_v1.FACT_COLUMNS["total"] == "DECIMAL(18,6)"
    assert set(schema_v1.SEGMENT_FACTS) <= set(kinds)
