from __future__ import annotations

from .us_equities import UsEquitiesTable


class UsEquitiesArchivedTable(UsEquitiesTable):
    """Archive of us_equities rows: same columns, different table."""

    table_name = "us_equities_archived"
