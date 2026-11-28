from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pandas as pd
import pytest
from sqlalchemy import Column, Date, Numeric, String
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.schema import CreateTable, DropTable
from sqlalchemy.sql.dml import Insert
from sqlalchemy.sql.elements import TextClause

from util.db import table_type1
from util.db.table_type1 import TableType1
from util.db.validation import ValidationError


class QuotesTable(TableType1):
    table_name = "quotes"

    @classmethod
    def define_columns(cls) -> list[Column[Any]]:
        return [
            Column("symbol", String(10), primary_key=True),
            Column("day", Date, primary_key=True),
            Column("price", Numeric(12, 4), nullable=False),
            Column("note", String(20), nullable=True),
        ]


def _engine_and_conn() -> tuple[MagicMock, MagicMock]:
    engine, conn = MagicMock(), MagicMock()
    engine.begin.return_value.__enter__.return_value = conn
    return engine, conn


def _df(n: int = 3, **extra: Any) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": [f"S{i}" for i in range(n)],
            "day": ["2026-01-02"] * n,
            "price": [1.5] * n,
            **extra,
        }
    )


def _kinds(conn: MagicMock) -> list[str]:
    names = {CreateTable: "create", Insert: "insert", TextClause: "merge", DropTable: "drop"}
    return [
        next(label for cls, label in names.items() if isinstance(call.args[0], cls))
        for call in conn.execute.call_args_list
    ]


def _merge_sql(conn: MagicMock) -> str:
    return next(
        c.args[0].text for c in conn.execute.call_args_list if isinstance(c.args[0], TextClause)
    )


def test_upsert_stages_merges_and_drops_in_order() -> None:
    engine, conn = _engine_and_conn()
    QuotesTable(engine).upsert(_df())
    assert _kinds(conn) == ["create", "insert", "merge", "drop"]


def test_staging_insert_is_one_executemany_of_plain_rows() -> None:
    engine, conn = _engine_and_conn()
    QuotesTable(engine).upsert(_df(n=3))
    rows = conn.execute.call_args_list[1].args[1]
    assert [r["symbol"] for r in rows] == ["S0", "S1", "S2"]
    assert set(rows[0]) == {"symbol", "day", "price"}


def test_upsert_batches_staging_inserts_by_chunksize() -> None:
    engine, conn = _engine_and_conn()
    QuotesTable(engine, chunksize=2).upsert(_df(n=5))
    sizes = [len(c.args[1]) for c in conn.execute.call_args_list if isinstance(c.args[0], Insert)]
    assert sizes == [2, 2, 1]


def test_merge_receives_the_audit_values() -> None:
    engine, conn = _engine_and_conn()
    QuotesTable(engine).upsert(_df())
    merge_call = next(c for c in conn.execute.call_args_list if isinstance(c.args[0], TextClause))
    assert set(merge_call.args[1]) == {
        "audit_created_at",
        "audit_created_by",
        "audit_updated_at",
        "audit_updated_by",
    }


def test_merge_sql_is_quoted_and_keyed_on_the_primary_key() -> None:
    engine, conn = _engine_and_conn()
    QuotesTable(engine, schema="market").upsert(_df(note="x"))
    sql = _merge_sql(conn)
    assert sql.startswith("MERGE [market].[quotes] WITH (HOLDLOCK) AS target")
    assert "USING [#upsert_quotes] AS source" in sql
    assert "ON target.[symbol] = source.[symbol] AND target.[day] = source.[day]" in sql
    assert "target.[price] = source.[price]" in sql
    assert "target.[symbol] = source.[symbol], " not in sql.split("SET")[1]
    assert "target.[audit_updated_at] = :audit_updated_at" in sql
    assert "[audit_created_at], [audit_created_by]) VALUES" in sql


def test_columns_absent_from_the_dataframe_are_not_written() -> None:
    engine, conn = _engine_and_conn()
    QuotesTable(engine).upsert(_df())
    sql = _merge_sql(conn)
    assert "[note]" not in sql
    assert "note" not in conn.execute.call_args_list[1].args[1][0]


def test_upsert_is_a_no_op_for_an_empty_dataframe() -> None:
    engine, conn = _engine_and_conn()
    QuotesTable(engine).upsert(pd.DataFrame())
    engine.begin.assert_not_called()
    conn.execute.assert_not_called()


def test_duplicate_primary_keys_raise_before_touching_the_engine() -> None:
    engine, conn = _engine_and_conn()
    df = pd.concat([_df(n=1), _df(n=1)], ignore_index=True)
    with pytest.raises(ValidationError, match="Duplicate primary key"):
        QuotesTable(engine).upsert(df)
    engine.begin.assert_not_called()


def test_caller_supplied_audit_columns_raise_before_touching_the_engine() -> None:
    engine, _ = _engine_and_conn()
    with pytest.raises(ValidationError, match="managed by the backend"):
        QuotesTable(engine).upsert(_df(audit_created_by="me"))
    engine.begin.assert_not_called()


def test_a_supplied_connection_is_reused() -> None:
    engine, _ = _engine_and_conn()
    own = MagicMock()
    QuotesTable(engine).upsert(_df(), connection=own)
    engine.begin.assert_not_called()
    assert _kinds(own) == ["create", "insert", "merge", "drop"]


def test_upsert_logs_row_count_and_target(caplog: pytest.LogCaptureFixture) -> None:
    engine, _ = _engine_and_conn()
    with caplog.at_level(logging.INFO, logger="util"):
        QuotesTable(engine, schema="market").upsert(_df(n=2))
    assert "Upserted 2 row(s) into [market].[quotes]" in caplog.text


def test_sqlalchemy_failure_writes_a_dump_and_raises_runtime_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(table_type1, "EXTERNAL_LOG_ROOT", tmp_path)
    engine, conn = _engine_and_conn()
    conn.execute.side_effect = [None, SQLAlchemyError("boom")]
    with pytest.raises(RuntimeError, match="Upsert failed for table 'quotes'") as info:
        QuotesTable(engine).upsert(_df(n=2))
    assert isinstance(info.value.__cause__, SQLAlchemyError)
    (dump,) = (tmp_path / "util" / "upsert_failures").glob("quotes_*.json")
    payload = json.loads(dump.read_text(encoding="utf-8"))
    assert payload["row_count"] == 2
    assert payload["error"] == "boom"
    assert str(dump) in str(info.value)


def test_an_unwritable_dump_location_does_not_mask_the_original_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    monkeypatch.setattr(table_type1, "EXTERNAL_LOG_ROOT", blocker)
    engine, conn = _engine_and_conn()
    conn.execute.side_effect = SQLAlchemyError("boom")
    with pytest.raises(RuntimeError, match="boom") as info:
        QuotesTable(engine).upsert(_df())
    assert "Failure dump" not in str(info.value)
