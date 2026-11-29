"""Opt-in tests against the real SQL Server from the connection config.

Run with: UTIL_RUN_INTEGRATION=1 pytest -m integration
They create a uniquely named scratch table and always drop it afterwards.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from typing import Any, cast

import pandas as pd
import pytest
from sqlalchemy import BigInteger, Boolean, Column, Date, Numeric, String, text

from util.db import TableType1, get_sql_engine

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
