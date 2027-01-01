"""Define the US equity ingest coverage table."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Boolean, Column, Date, DateTime, String, Text

from ..table_type1 import TableType1


class UsEquitiesIngestStatusTable(TableType1):
    """Store per-symbol coverage and history-scan results.

    For delisted symbols, `last_trading_date` is the latest price observed, not an official
    delisting date. It is null for active symbols.
    """

    table_name = "us_equities_ingest_status"

    @classmethod
    def define_columns(cls) -> list[Column[Any]]:
        """Define per-symbol ingest coverage columns.

        Returns:
            Fresh `Column` objects, keyed by symbol and exchange.
        """
        return [
            Column("symbol", String(32), nullable=False, primary_key=True),
            Column("exchange", String(32), nullable=False, primary_key=True),
            Column("start_date", Date, nullable=True),
            Column("end_date", Date, nullable=True),
            Column("delisted", Boolean, nullable=False),
            Column("last_trading_date", Date, nullable=True),
            Column("history_checked_from", Date, nullable=True),
            Column("history_checked_to", Date, nullable=True),
            Column("history_result", String(32), nullable=True),
            Column("last_attempted_at", DateTime, nullable=True),
            Column("last_error", Text, nullable=True),
        ]
