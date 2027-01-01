"""Define the backtest results table."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Column, Date, Float, Integer, String

from ..table_type1 import TableType1

# SQL Server primary keys cannot hold NULL, so key columns that do not apply to
# a row carry these sentinels: benchmark rows use NO_STRATEGY / NO_INT, strategy
# rows use NO_BENCHMARK.
NO_STRATEGY = "-"
NO_BENCHMARK = "-"
NO_INT = -1


class BacktestResultsTable(TableType1):
    """Store one row per strategy run and one per benchmark and test year.

    Strategy rows store weights, performance attribution and stock returns as
    ticker-keyed JSON objects in bounded VARCHAR columns. Benchmark rows use
    sentinels for strategy keys, including `lambda_fac`, and NULL for other
    strategy values. String keys are uppercased by the base table.
    """

    table_name = "backtest_results"

    @classmethod
    def define_columns(cls) -> list[Column[Any]]:
        """Define columns for strategy and benchmark results.

        Returns:
            Fresh `Column` objects, including the composite primary key.
        """
        return [
            Column("strategy", String(64), nullable=False, primary_key=True),
            Column("benchmark", String(32), nullable=False, primary_key=True),
            Column("test_year", Integer, nullable=False, primary_key=True),
            Column("rank", Integer, nullable=False, primary_key=True),
            Column("top_n", Integer, nullable=False, primary_key=True),
            Column("target_symbol_count", Integer, nullable=False, primary_key=True),
            Column("train_start", Date, nullable=True),
            Column("train_end", Date, nullable=True),
            Column("test_start", Date, nullable=False),
            Column("test_end", Date, nullable=False),
            Column("annualized_return", Float, nullable=True),
            Column("sharpe_ratio", Float, nullable=True),
            Column("lambda_fac", Float, nullable=False, primary_key=True),
            Column("weights", String(8000), nullable=True),
            Column("performance_attr", String(8000), nullable=True),
            Column("stock_returns", String(8000), nullable=True),
        ]
