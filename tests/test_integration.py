"""Opt-in tests against the real SQL Server from the connection config.

Run with: UTIL_RUN_INTEGRATION=1 pytest -m integration
They create a uniquely named scratch table and always drop it afterwards.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pandas as pd
import pytest
from sqlalchemy import BigInteger, Boolean, Column, Date, Numeric, String, insert, select, text
from sqlalchemy.schema import CreateTable, DropTable

from util.config import BACKEND_PYODBC, load_db_config
from util.db import TableType1, get_sql_engine
from util.db.connection import create_db_engine

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("UTIL_RUN_INTEGRATION") != "1",
        reason="set UTIL_RUN_INTEGRATION=1 to run tests against the real database",
    ),
]


class ScratchTable(TableType1):
    @classmethod
    def define_columns(cls) -> list[Column[Any]]:
        return [
            Column("symbol", String(32), primary_key=True),
            Column("day", Date, primary_key=True),
            Column("price", Numeric(12, 4), nullable=False),
            Column("note", String(50), nullable=True),
            Column("qty", BigInteger, nullable=True),
            Column("active", Boolean, nullable=True),
        ]


@pytest.fixture
def table() -> Iterator[ScratchTable]:
    class Scratch(ScratchTable):
        table_name = f"util_it_{uuid.uuid4().hex[:12]}"

    engine = get_sql_engine()
    scratch = Scratch(engine, create_if_missing=True)
    try:
        yield scratch
    finally:
        scratch.table.drop(engine, checkfirst=True)
        engine.dispose()


def test_upsert_inserts_then_updates_only_supplied_columns(table: ScratchTable) -> None:
    table.upsert(
        pd.DataFrame(
            [
                {
                    "symbol": " a ",
                    "day": "2026-01-02",
                    "price": 1.23456,
                    "note": "  keep  ",
                    "qty": 5_000_000_000,
                    "active": True,
                },
                {
                    "symbol": "b",
                    "day": "2026-01-02",
                    "price": 2.0,
                    "note": None,
                    "qty": None,
                    "active": False,
                },
            ]
        )
    )
    first = table.read().set_index("symbol")
    assert first.loc["A", "price"] == 1.2346
    assert first.loc["A", "note"] == "keep"
    assert first.loc["A", "qty"] == 5_000_000_000
    assert bool(first.loc["A", "active"]) is True
    assert bool(first.loc["B", "active"]) is False
    assert pd.isna(cast(Any, first.loc["B", "qty"]))
    assert first["audit_updated_at"].isna().all()

    table.upsert(pd.DataFrame([{"symbol": "A", "day": "2026-01-02", "price": 9.5}]))
    second = table.read().set_index("symbol")
    assert second.loc["A", "price"] == 9.5
    assert second.loc["A", "note"] == "keep"
    assert pd.notna(cast(Any, second.loc["A", "audit_updated_at"]))
    assert cast(Any, second.loc["A", "audit_created_at"]) == first.loc["A", "audit_created_at"]


def test_audit_columns_are_datetime2(table: ScratchTable) -> None:
    with table.engine.connect() as conn:
        types: dict[str, str] = dict(
            conn.execute(
                text(
                    "select column_name, data_type from information_schema.columns "
                    "where table_name = :t and column_name like 'audit_%at'"
                ),
                {"t": table.table_name},
            ).all()
        )
    assert types == {"audit_created_at": "datetime2", "audit_updated_at": "datetime2"}


def test_pyodbc_staging_preserves_small_numeric_values() -> None:
    config_path = os.environ.get("DB_CONNECTION_CONFIG_PATH")
    if not config_path:
        pytest.skip("set DB_CONNECTION_CONFIG_PATH to run the pyodbc staging test")

    class StagingTestTable(TableType1):
        table_name = "util_pyodbc_numeric_test"

        @classmethod
        def define_columns(cls) -> list[Column[Any]]:
            return [
                Column("id", String(10), primary_key=True),
                Column("price", Numeric(18, 6), nullable=False),
            ]

    config = replace(load_db_config(Path(config_path)), backend=BACKEND_PYODBC)
    engine = create_db_engine(config)
    try:
        staging = StagingTestTable(engine)._staging_table(("id", "price"))
        with engine.begin() as conn:
            conn.execute(CreateTable(staging))
            conn.execute(
                insert(staging), [{"id": "A", "price": 0.0981}, {"id": "B", "price": 0.093}]
            )
            prices: Sequence[Decimal] = (
                conn.execute(select(staging.c.price).order_by(staging.c.id)).scalars().all()
            )
            assert prices == [Decimal("0.098100"), Decimal("0.093000")]
            conn.execute(DropTable(staging))
    finally:
        engine.dispose()
