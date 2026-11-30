"""Provide shared table operations apart from the upsert strategy.

Flow of a write, implemented by `_stamp_and_validate`:

    DataFrame -> reject audit columns -> validate/coerce (pandera)
              -> normalize values (`_prepare_df`) -> reject duplicate keys
              -> rows + audit values

Subclasses declare their columns and implement `upsert()`; see
`TableType1` (staging table + MERGE) and `TableType2` (placeholder).
"""

from __future__ import annotations

import datetime as dt
import getpass
from collections.abc import Sequence
from typing import Any, ClassVar, Literal, NamedTuple

import pandas as pd
import pandera.pandas as pa
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Float,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    String,
    Table,
    select,
)
from sqlalchemy.dialects import mssql
from sqlalchemy.dialects.mssql import DATETIME2
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.types import TypeEngine

from .validation import ValidationError, derive_schema, validate_frame

AUDIT_CREATED_AT = "audit_created_at"
AUDIT_CREATED_BY = "audit_created_by"
AUDIT_UPDATED_AT = "audit_updated_at"
AUDIT_UPDATED_BY = "audit_updated_by"
AUDIT_COLUMN_NAMES = (AUDIT_CREATED_AT, AUDIT_CREATED_BY, AUDIT_UPDATED_AT, AUDIT_UPDATED_BY)

# Nullable pandas dtype per SQLAlchemy integer type; most specific type first.
_INTEGER_DTYPES: list[tuple[type[TypeEngine[Any]], Literal["Int64", "Int16", "Int32"]]] = [
    (BigInteger, "Int64"),
    (SmallInteger, "Int16"),
    (Integer, "Int32"),
]

_IDENTIFIER_PREPARER = mssql.dialect().identifier_preparer  # type: ignore[no-untyped-call]


def quote_identifier(name: str) -> str:
    """Bracket-quote a T-SQL identifier, escaping any `]` inside it.

    Args:
        name: Unquoted identifier, such as a table or column name.

    Returns:
        The identifier wrapped in square brackets.
    """
    return str(_IDENTIFIER_PREPARER.quote_identifier(name))


class Batch(NamedTuple):
    """Hold a validated, write-ready batch of rows and audit values.

    Attributes:
        columns: Business column names present in the batch.
        rows: One dict per row, keyed by column name.
        audit: Audit column values shared by every row; empty for an empty batch.
    """

    columns: tuple[str, ...]
    rows: list[dict[str, Any]]
    audit: dict[str, Any]


def _integer_dtype(sql_type: TypeEngine[Any]) -> Literal["Int64", "Int16", "Int32"]:
    return next(dtype for cls, dtype in _INTEGER_DTYPES if isinstance(sql_type, cls))


class BaseTable:
    """Provide shared operations for a SQL Server table backed by pandas DataFrames.

    Subclasses set `table_name`, implement `define_columns()` (fresh Column
    objects on every call, at least one with `primary_key=True`) and
    inherit reading, validation and audit stamping. The pandera schema is
    derived from the columns; set `validation_schema` only to override it.

    The four `audit_*` columns are managed entirely by this class: they are
    appended to the table, filled by `_audit_values()`, and a DataFrame that
    contains any of them is rejected.
    """

    table_name: ClassVar[str] = ""
    table_schema: ClassVar[str | None] = None
    validation_schema: ClassVar[pa.DataFrameSchema | None] = None
    float_precision: ClassVar[int] = 8

    def __init__(
        self,
        engine: Engine,
        schema: str | None = None,
        create_if_missing: bool = False,
        chunksize: int | None = None,
    ) -> None:
        """Initialize the table definition and its validation schema.

        Args:
            engine: Engine used for reads and writes.
            schema: Database schema that holds the table. Defaults to the class-level
                `table_schema`.
            create_if_missing: Create the table (including audit columns) if it does not
                exist.
            chunksize: Rows per staging insert for strategies that stage rows. `None`
                selects the strategy's default.

        Raises:
            ValueError: If `table_name` is not set, `define_columns()` returns no columns,
                a column name is reserved for audit columns, or no column is a primary key.
        """
        if not self.table_name:
            raise ValueError(f"{type(self).__name__} must set table_name")
        business_columns = self.define_columns()
        if not business_columns:
            raise ValueError(f"{type(self).__name__}.define_columns() returned no columns")
        clashes = {c.name.lower() for c in business_columns} & set(AUDIT_COLUMN_NAMES)
        if clashes:
            raise ValueError(f"Column name(s) {sorted(clashes)} are reserved for audit columns")

        self.engine = engine
        self.chunksize = chunksize
        self.table = Table(
            self.table_name,
            MetaData(),
            *business_columns,
            *self._audit_columns(),
            schema=schema if schema is not None else self.table_schema,
        )
        self.primary_keys = tuple(c.name for c in self.table.primary_key.columns)
        if not self.primary_keys:
            raise ValueError(f"{type(self).__name__} needs at least one primary_key=True column")
        self.business_column_names = tuple(c.name for c in business_columns)
        self._schema = self.validation_schema or derive_schema(
            self.table, exclude=AUDIT_COLUMN_NAMES
        )
        if create_if_missing:
            self._create_table()

    @classmethod
    def define_columns(cls) -> list[Column[Any]]:
        """Return the table's business columns (no audit columns).

        Returns:
            Fresh `Column` objects, at least one with `primary_key=True`.

        Raises:
            NotImplementedError: If the subclass does not override this method.
        """
        raise NotImplementedError(f"{cls.__name__} must implement define_columns()")

    @staticmethod
    def _audit_columns() -> list[Column[Any]]:
        return [
            Column(AUDIT_CREATED_AT, DATETIME2, nullable=False),
            Column(AUDIT_CREATED_BY, String(128), nullable=False),
            Column(AUDIT_UPDATED_AT, DATETIME2, nullable=True),
            Column(AUDIT_UPDATED_BY, String(128), nullable=True),
        ]

    def _create_table(self) -> None:
        self.table.metadata.create_all(self.engine, checkfirst=True, tables=[self.table])

    def _audit_values(self) -> dict[str, Any]:
        """Return one UTC timestamp and OS user to stamp on all rows in a write."""
        now = dt.datetime.now(dt.UTC).replace(tzinfo=None)
        user = getpass.getuser()
        return {
            AUDIT_CREATED_AT: now,
            AUDIT_CREATED_BY: user,
            AUDIT_UPDATED_AT: now,
            AUDIT_UPDATED_BY: user,
        }

    def _prepare_df(self, df: pd.DataFrame) -> pd.DataFrame:
        """Return a copy of a validated DataFrame that is safe to hand to the driver.

        Normalize each column by its SQLAlchemy type:
        - String: strip whitespace; primary keys are also uppercased.
        - Boolean: 1/0 (SQL Server `bit`).
        - Integer: nullable `Int16`/`Int32`/`Int64` matching SmallInteger/Integer/BigInteger.
        - Float/Numeric: rounded (a Numeric column's own scale wins; `float_precision`
          is the fallback for plain Float).
        Float/Numeric infinities become null.
        Nulls become None in an object frame, so no NaN/NaT/pd.NA reaches the driver.

        Args:
            df: DataFrame that already passed schema validation.

        Returns:
            A normalized copy; `df` is not modified.

        Raises:
            ValidationError: If a column cannot be converted to its SQL type.
        """
        prepared = df.copy()
        for name in prepared.columns.intersection(self.table.c.keys()):
            sql_type = self.table.c[name].type
            try:
                prepared[name] = self._normalize_series(prepared[name], name, sql_type)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValidationError(
                    f"Column {name!r} of table {self.table.name!r} cannot be converted to "
                    f"{sql_type!r}: {exc}"
                ) from exc
        return prepared.astype(object).where(prepared.notna(), None)

    def _normalize_series(
        self, series: pd.Series, name: str, sql_type: TypeEngine[Any]
    ) -> pd.Series:
        if isinstance(sql_type, String):
            series = series.astype("string").str.strip()  # None -> <NA>
            return series.str.upper() if name in self.primary_keys else series
        if isinstance(sql_type, Boolean):
            return series.astype("boolean").astype("Int8")
        if isinstance(sql_type, Integer):
            return series.astype(_integer_dtype(sql_type))
        if isinstance(sql_type, (Float, Numeric)):
            scale = getattr(sql_type, "scale", None)
            rounded = series.round(scale if scale is not None else self.float_precision)
            # SQL Server rejects +/-inf; store them as NULL.
            return rounded.mask(rounded.isin([float("inf"), float("-inf")]))
        return series

    def _stamp_and_validate(self, df: pd.DataFrame) -> Batch:
        """Validate a DataFrame and turn it into a write-ready `Batch`.

        Args:
            df: Rows to write, with business columns only.

        Returns:
            The batch, or an empty batch if `df` is empty.

        Raises:
            ValidationError: If `df` has audit columns, violates the schema, or repeats a
                primary-key value.
        """
        is_audit = df.columns.astype(str).str.lower().isin(AUDIT_COLUMN_NAMES)
        if is_audit.any():
            raise ValidationError(
                f"Audit column(s) {list(df.columns[is_audit])} are managed by the backend and "
                f"must not be supplied for table {self.table.name!r}."
            )
        if df.empty:
            return Batch((), [], {})

        prepared = self._prepare_df(validate_frame(self.table.name, df, self._schema))

        duplicated = prepared.duplicated(subset=list(self.primary_keys), keep=False)
        if duplicated.any():
            keys = (
                prepared.loc[duplicated, list(self.primary_keys)]
                .drop_duplicates()
                .to_dict(orient="records")
            )
            raise ValidationError(
                f"Duplicate primary key value(s) {keys} (primary keys: "
                f"{list(self.primary_keys)}) in the DataFrame for table {self.table.name!r}."
            )

        columns = tuple(prepared.columns.intersection(list(self.business_column_names), sort=False))
        rows = [
            {name: record[name] for name in columns}
            for record in prepared.to_dict(orient="records")
        ]
        return Batch(columns, rows, self._audit_values())

    def upsert(self, df: pd.DataFrame, connection: Connection | None = None) -> None:
        """Write a DataFrame into the table; each table type implements its own strategy.

        Args:
            df: Rows to write, with business columns only.
            connection: Connection whose transaction the write joins. `None` lets the
                implementation open its own.

        Raises:
            NotImplementedError: If the subclass does not override this method.
        """
        raise NotImplementedError(f"{type(self).__name__} does not implement upsert()")

    def read(self, limit: int | None = None) -> pd.DataFrame:
        """Read table rows, optionally limited to a maximum count.

        Args:
            limit: Maximum number of rows to return. `None` returns all rows.

        Returns:
            The rows, including audit columns.
        """
        return self._read(limit=limit)

    def read_date_range(
        self,
        date_column: str,
        start_date: dt.date | None = None,
        end_date: dt.date | None = None,
        filters: dict[str, Any] | None = None,
        limit: int | None = None,
    ) -> pd.DataFrame:
        """Read rows with `start_date <= date_column <= end_date`; either bound is optional.

        Args:
            date_column: Name of the column to range-filter.
            start_date: Inclusive lower bound. `None` leaves the range open below.
            end_date: Inclusive upper bound. `None` leaves the range open above.
            filters: Equality filters keyed by column name. A list, tuple or set value
                matches any of its members.
            limit: Maximum number of rows to return. `None` returns all rows.

        Returns:
            The matching rows, including audit columns.

        Raises:
            ValueError: If `date_column` or a filter key is not a column of the table.
        """
        date_expr = self._resolve_column(date_column)
        conditions: list[ColumnElement[bool]] = []
        if start_date is not None:
            conditions.append(date_expr >= start_date)
        if end_date is not None:
            conditions.append(date_expr <= end_date)
        return self._read(filters=filters, conditions=conditions, limit=limit)

    def _read(
        self,
        filters: dict[str, Any] | None = None,
        conditions: Sequence[ColumnElement[bool]] = (),
        limit: int | None = None,
    ) -> pd.DataFrame:
        stmt = select(self.table)
        for column_name, value in (filters or {}).items():
            column = self._resolve_column(column_name)
            if isinstance(value, (list, tuple, set, frozenset)):
                stmt = stmt.where(column.in_(value))
            else:
                stmt = stmt.where(column == value)
        for condition in conditions:
            stmt = stmt.where(condition)
        if limit is not None:
            stmt = stmt.limit(limit)
        return pd.read_sql(stmt, self.engine)

    def _resolve_column(self, column_name: str) -> Column[Any]:
        if column_name not in self.table.c:
            raise ValueError(
                f"Unknown column {column_name!r} for table {self.table.name!r}. "
                f"Available columns: {[c.name for c in self.table.columns]}."
            )
        return self.table.c[column_name]

    def _qualified_name(self) -> str:
        """Return the bracket-quoted `[schema].[table]` name for raw T-SQL."""
        if self.table.schema:
            return f"{quote_identifier(self.table.schema)}.{quote_identifier(self.table.name)}"
        return quote_identifier(self.table.name)
