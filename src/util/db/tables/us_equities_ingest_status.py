"""Define the US equity ingest coverage table."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Boolean, Column, Date, String

from ..table_type1 import TableType1


class UsEquitiesIngestStatusTable(TableType1):
    """Store per-symbol coverage for pulled EOD price ranges.

    The `delisted` flag is True once a symbol has been confirmed delisted and
    pulled one final time.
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
            Column("start_date", Date, nullable=False),
            Column("end_date", Date, nullable=False),
            Column("delisted", Boolean, nullable=False),
        ]
