"""Bulk upsert rows through a temporary staging table and one MERGE."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Sequence
from typing import Any

import pandas as pd
from sqlalchemy import Column, MetaData, Table, insert, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.schema import CreateTable, DropTable

from ..logging_config import EXTERNAL_LOG_ROOT, logger
from .base import (
    AUDIT_CREATED_AT,
    AUDIT_CREATED_BY,
    AUDIT_UPDATED_AT,
    AUDIT_UPDATED_BY,
    BaseTable,
    Batch,
    quote_identifier,
)

# Rows per executemany call into the staging table. Each row is a separate
# parameter set, so SQL Server's 2100-parameter limit does not apply.
DEFAULT_CHUNKSIZE = 10_000


class TableType1(BaseTable):
    """Stage rows in a temporary table, then merge them into the target.

    Only the columns present in the DataFrame are written: absent columns keep
    their stored value on update and take their server default on insert.
    """

    def upsert(self, df: pd.DataFrame, connection: Connection | None = None) -> None:
        """Bulk-upsert a DataFrame through a staging table and one MERGE.

        Args:
            df: Rows to write, with business columns only. An empty frame is a no-op.
            connection: Connection whose transaction the write joins. `None` opens a new
                transaction that commits on success.

        Raises:
            ValidationError: If `df` fails validation (see `BaseTable._stamp_and_validate`).
            RuntimeError: If the database rejects the write. The failed batch is dumped to
                a JSON file whose path is added to the message when the dump succeeds.
        """
        batch = self._stamp_and_validate(df)
        if not batch.rows:
            return

        try:
            if connection is not None:
                self._stage_and_merge(connection, batch)
            else:
                with self.engine.begin() as new_connection:
                    self._stage_and_merge(new_connection, batch)
        except SQLAlchemyError as exc:
            dump_path = self._write_failure_dump(batch, exc)
            detail = f" Failure dump: {dump_path}" if dump_path else ""
            raise RuntimeError(
                f"Upsert failed for table {self.table.name!r}: {exc}{detail}"
            ) from exc

        logger.info("Upserted %d row(s) into %s", len(batch.rows), self._qualified_name())

    def _stage_and_merge(self, connection: Connection, batch: Batch) -> None:
        staging = self._staging_table(batch.columns)
        chunksize = max(1, self.chunksize or DEFAULT_CHUNKSIZE)

        connection.execute(CreateTable(staging))
        for start in range(0, len(batch.rows), chunksize):
            connection.execute(insert(staging), batch.rows[start : start + chunksize])
        connection.execute(text(self._merge_sql(staging.name, batch.columns)), batch.audit)
        connection.execute(DropTable(staging, if_exists=True))

    def _staging_table(self, columns: Sequence[str]) -> Table:
        return Table(
            f"#upsert_{self.table.name}",
            MetaData(),
            *[Column(name, self.table.c[name].type) for name in columns],
        )

    def _merge_sql(self, staging_name: str, columns: Sequence[str]) -> str:
        quote = quote_identifier
        update_columns = [c for c in columns if c not in self.primary_keys]

        on_clause = " AND ".join(
            f"target.{quote(c)} = source.{quote(c)}" for c in self.primary_keys
        )
        set_parts = [f"target.{quote(c)} = source.{quote(c)}" for c in update_columns]
        set_parts += [
            f"target.{quote(AUDIT_UPDATED_AT)} = :{AUDIT_UPDATED_AT}",
            f"target.{quote(AUDIT_UPDATED_BY)} = :{AUDIT_UPDATED_BY}",
        ]
        insert_columns = [*columns, AUDIT_CREATED_AT, AUDIT_CREATED_BY]
        insert_values = [
            *(f"source.{quote(c)}" for c in columns),
            f":{AUDIT_CREATED_AT}",
            f":{AUDIT_CREATED_BY}",
        ]

        return (
            f"MERGE {self._qualified_name()} WITH (HOLDLOCK) AS target "
            f"USING {quote(staging_name)} AS source "
            f"ON {on_clause} "
            f"WHEN MATCHED THEN UPDATE SET {', '.join(set_parts)} "
            f"WHEN NOT MATCHED THEN INSERT ({', '.join(quote(c) for c in insert_columns)}) "
            f"VALUES ({', '.join(insert_values)});"
        )

    def _write_failure_dump(self, batch: Batch, exc: SQLAlchemyError) -> str | None:
        """Write the failed batch to disk for debugging without masking the original error.

        Args:
            batch: Batch that failed to write.
            exc: Database error that caused the failure.

        Returns:
            The dump file path, or `None` if the file could not be written.
        """
        payload: dict[str, Any] = {
            "table": self.table.name,
            "schema": self.table.schema,
            "columns": list(batch.columns),
            "row_count": len(batch.rows),
            "rows": batch.rows,
            "error": str(exc),
        }
        stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
        path = EXTERNAL_LOG_ROOT / "util" / "upsert_failures" / f"{self.table.name}_{stamp}.json"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload, default=str, indent=2), encoding="utf-8")
        except OSError:
            logger.exception("Could not write upsert failure dump to %s", path)
            return None
        return str(path)
