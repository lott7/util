from __future__ import annotations

from unittest.mock import MagicMock

import pandas as pd
import pytest

from util.db import (
    NO_BENCHMARK,
    NO_INT,
    NO_STRATEGY,
    BacktestResultsTable,
    TableType1,
    UsEquitiesArchivedTable,
    UsEquitiesIngestStatusTable,
    UsEquitiesTable,
    UsTickersTable,
    ValidationError,
)

ALL_TABLES = [
    BacktestResultsTable,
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
    assert BacktestResultsTable(MagicMock()).primary_keys == (
        "strategy",
        "benchmark",
        "test_year",
        "rank",
        "top_n",
        "target_symbol_count",
        "lambda_fac",
    )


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


def test_backtest_results_strategy_and_benchmark_rows_validate() -> None:
    strategy_row = {
        "strategy": "cov_eigh",
        "benchmark": NO_BENCHMARK,
        "test_year": 2025,
        "rank": 3,
        "top_n": 20,
        "target_symbol_count": 2000,
        "train_start": "2023-12-01",
        "train_end": "2024-12-01",
        "test_start": "2025-01-01",
        "test_end": "2026-01-01",
        "annualized_return": 0.1234567891,
        "sharpe_ratio": 1.5,
        "weights": '{"AAPL": 0.1}',
        "lambda_fac": 5.0,
        "performance_attr": '{"AAPL": 0.1234567891}',
        "stock_returns": '{"AAPL": 1.234567891}',
    }
    benchmark_row = {
        "strategy": NO_STRATEGY,
        "benchmark": "spy",
        "test_year": 2025,
        "rank": NO_INT,
        "top_n": NO_INT,
        "target_symbol_count": NO_INT,
        "train_start": None,
        "train_end": None,
        "test_start": "2025-01-01",
        "test_end": "2026-01-01",
        "annualized_return": 0.1,
        "sharpe_ratio": float("nan"),
        "weights": None,
        "lambda_fac": NO_INT,
        "performance_attr": None,
        "stock_returns": None,
    }
    batch = BacktestResultsTable(MagicMock())._stamp_and_validate(
        pd.DataFrame([strategy_row, benchmark_row])
    )
    strategy, benchmark = batch.rows
    assert strategy["strategy"] == "COV_EIGH"
    assert strategy["annualized_return"] == 0.12345679
    assert strategy["lambda_fac"] == 5.0
    assert strategy["performance_attr"] == '{"AAPL": 0.1234567891}'
    assert strategy["stock_returns"] == '{"AAPL": 1.234567891}'
    assert benchmark["benchmark"] == "SPY"
    assert benchmark["rank"] == NO_INT
    assert benchmark["train_start"] is None
    assert benchmark["sharpe_ratio"] is None
    assert benchmark["weights"] is None
    assert benchmark["lambda_fac"] == NO_INT
    assert benchmark["performance_attr"] is None
    assert benchmark["stock_returns"] is None

    with pytest.raises(ValidationError, match="lambda_fac"):
        BacktestResultsTable(MagicMock())._stamp_and_validate(
            pd.DataFrame([strategy_row | {"lambda_fac": None}])
        )
