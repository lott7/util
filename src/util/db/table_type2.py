"""Provide a placeholder for an alternative upsert strategy."""

from __future__ import annotations

import pandas as pd
from sqlalchemy.engine import Connection

from .base import BaseTable


class TableType2(BaseTable):
    """Represent an alternative upsert strategy that is not implemented yet.

    Inherits everything shared (columns, audit handling, validation, reads)
    from `BaseTable`; only `upsert()` is missing.
    """

    def upsert(self, df: pd.DataFrame, connection: Connection | None = None) -> None:
        """Reject writes until the alternative strategy is implemented.

        Args:
            df: Rows that would be written. Ignored.
            connection: Connection that would carry the write. Ignored.

        Raises:
            NotImplementedError: Always.
        """
        raise NotImplementedError("TableType2.upsert() is not implemented yet")
