"""Define the archived US equity price table."""

from __future__ import annotations

from .us_equities import UsEquitiesTable


class UsEquitiesArchivedTable(UsEquitiesTable):
    """Archive equity rows with the same columns as the source table."""

    table_name = "us_equities_archived"
