"""Define the curated US ticker table."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Boolean, Column, String, text

from ..table_type1 import TableType1


class UsTickersTable(TableType1):
    """Store a curated NYSE/NASDAQ ticker universe.

    Populated by eodhd_client's periodic ticker-list sync. `delisted` records
    whether EODHD marks the ticker inactive. `archived` defaults to 0 on
    insert and may be omitted from the DataFrame.
    """

    table_name = "us_tickers"

    @classmethod
    def define_columns(cls) -> list[Column[Any]]:
        """Define ticker identity and status columns.

        Returns:
            Fresh `Column` objects, keyed by symbol and exchange.
        """
        return [
            Column("symbol", String(32), nullable=False, primary_key=True),
            Column("exchange", String(32), nullable=False, primary_key=True),
            Column("name", String(255), nullable=False),
            Column("country", String(64), nullable=False),
            Column("currency", String(16), nullable=False),
            Column("type", String(64), nullable=False),
            Column("isin", String(32), nullable=True),
            Column("delisted", Boolean, nullable=False),
            Column("archived", Boolean, nullable=False, server_default=text("0")),
        ]
