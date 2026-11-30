"""Define the daily US equity price table."""

from __future__ import annotations

from typing import Any

from sqlalchemy import BigInteger, Column, Date, Numeric, String

from ..table_type1 import TableType1

# Raw quotes never need more than cent-level precision; adjusted_close gets
# extra scale because cumulative split/dividend adjustment factors on
# long-lived, deeply-split symbols can produce many decimal digits.
_PRICE = Numeric(12, 4)
_ADJUSTED_PRICE = Numeric(18, 6)


class UsEquitiesTable(TableType1):
    """Store daily equity OHLCV prices."""

    table_name = "us_equities"

    @classmethod
    def define_columns(cls) -> list[Column[Any]]:
        """Define equity price and volume columns.

        Returns:
            Fresh `Column` objects, keyed by symbol, exchange and date.
        """
        return [
            Column("symbol", String(32), nullable=False, primary_key=True),
            Column("exchange", String(32), nullable=False, primary_key=True),
            Column("date", Date, nullable=False, primary_key=True),
            Column("open", _PRICE, nullable=False),
            Column("high", _PRICE, nullable=False),
            Column("low", _PRICE, nullable=False),
            Column("close", _PRICE, nullable=False),
            Column("adjusted_close", _ADJUSTED_PRICE, nullable=False),
            Column("volume", BigInteger, nullable=False),
        ]
