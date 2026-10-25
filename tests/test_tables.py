from __future__ import annotations

from unittest.mock import MagicMock

import pandas as pd
import pytest

from util.db import (
    TableType1,
    UsEquitiesArchivedTable,
    UsEquitiesIngestStatusTable,
    UsEquitiesTable,
    UsTickersTable,
    ValidationError,
)

ALL_TABLES = [
    UsEquitiesTable,
    UsEquitiesArchivedTable,
    UsEquitiesIngestStatusTable,
    UsTickersTable,
]


@pytest.mark.parametrize("table_cls", ALL_TABLES)
def test_every_table_is_a_table_type1(table_cls: type[TableType1]) -> None:
    table = table_cls(MagicMock())
    assert isinstance(table, TableType1)
    assert table.primary_keys


def test_primary_keys() -> None:
    assert UsEquitiesTable(MagicMock()).primary_keys == ("symbol", "exchange", "date")
    assert UsTickersTable(MagicMock()).primary_keys == ("symbol", "exchange")
    assert UsEquitiesIngestStatusTable(MagicMock()).primary_keys == ("symbol", "exchange")


def test_archived_table_reuses_the_columns_under_its_own_name() -> None:
    live, archived = UsEquitiesTable(MagicMock()), UsEquitiesArchivedTable(MagicMock())
    assert archived.table.name == "us_equities_archived"
    assert live.table.name == "us_equities"
    assert [c.name for c in live.table.columns] == [c.name for c in archived.table.columns]


def _equities_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "symbol": "aapl",
        "exchange": "us",
        "date": "2026-07-15",
        "open": 193.5,
        "high": 196.0,
        "low": 193.1,
        "close": 195.12,
        "adjusted_close": 195.1234567,
        "volume": 52_314_000,
    }
    row.update(overrides)
    return row


def test_us_equities_rows_are_normalized() -> None:
    batch = UsEquitiesTable(MagicMock())._stamp_and_validate(pd.DataFrame([_equities_row()]))
    (row,) = batch.rows
    assert row["symbol"] == "AAPL"
    assert row["adjusted_close"] == 195.123457
    assert row["volume"] == 52_314_000


def test_us_equities_requires_the_exchange_column() -> None:
    row = _equities_row()
    del row["exchange"]
    with pytest.raises(ValidationError):
        UsEquitiesTable(MagicMock())._stamp_and_validate(pd.DataFrame([row]))


def test_us_tickers_archived_flag_is_optional() -> None:
    row = {
        "symbol": "AAPL",
        "exchange": "US",
        "name": "Apple",
        "country": "USA",
        "currency": "USD",
        "type": "Common Stock",
        "isin": None,
        "delisted": False,
    }
    batch = UsTickersTable(MagicMock())._stamp_and_validate(pd.DataFrame([row]))
    assert "archived" not in batch.columns
    assert batch.rows[0]["isin"] is None


def test_ingest_status_rows_validate() -> None:
    row = {
        "symbol": "AAPL",
        "exchange": "US",
        "start_date": "2000-01-03",
        "end_date": "2026-07-15",
        "delisted": False,
    }
    batch = UsEquitiesIngestStatusTable(MagicMock())._stamp_and_validate(pd.DataFrame([row]))
    assert batch.rows[0]["delisted"] == 0
    assert type(batch.rows[0]["delisted"]) is int
