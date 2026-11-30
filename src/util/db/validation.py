"""Validate DataFrames against a SQLAlchemy table with pandera."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

import pandas as pd
import pandera.pandas as pa
from pandera.errors import SchemaErrors
from sqlalchemy import Boolean, Date, DateTime, Float, Integer, Numeric, String, Table
from sqlalchemy.types import TypeEngine

# Ordered so more specific SQLAlchemy types are matched before their bases.
# DATETIME2 is a DateTime subclass, so it resolves through the DateTime entry.
_SQLALCHEMY_TO_PANDERA: list[tuple[type[TypeEngine[Any]], Any]] = [
    (Boolean, bool),
    (Integer, "Int64"),
    (Numeric, float),
    (Float, float),
    (DateTime, "datetime64[ns]"),
    (Date, "datetime64[ns]"),
    (String, str),
]


class ValidationError(ValueError):
    """Report row data that does not match the target table's schema."""


def _pandera_dtype(sa_type: TypeEngine[Any]) -> Any:
    for sa_cls, pandera_dtype in _SQLALCHEMY_TO_PANDERA:
        if isinstance(sa_type, sa_cls):
            return pandera_dtype
    return object


def derive_schema(table: Table, exclude: Collection[str] = ()) -> pa.DataFrameSchema:
    """Build a strict pandera schema from a table's columns.

    A column is required unless it is nullable or has a default. `strict=True`
    rejects any column that is not in the schema.

    Args:
        table: Table whose columns and SQL types define the schema.
        exclude: Column names to leave out of the schema, such as audit columns.

    Returns:
        The schema, with coercion enabled.
    """
    columns: dict[str, pa.Column] = {}
    for column in table.columns:
        if column.name in exclude:
            continue
        nullable = bool(column.nullable)
        columns[column.name] = pa.Column(
            _pandera_dtype(column.type),
            nullable=nullable,
            required=not nullable and column.default is None and column.server_default is None,
            coerce=True,
        )
    return pa.DataFrameSchema(columns, strict=True, coerce=True)


def validate_frame(table_name: str, df: pd.DataFrame, schema: pa.DataFrameSchema) -> pd.DataFrame:
    """Validate and coerce a DataFrame against a schema, reporting every failure at once.

    Args:
        table_name: Table name used in the error message.
        df: Frame to validate. It is not modified.
        schema: Schema to validate against.

    Returns:
        A coerced copy of `df`.

    Raises:
        ValidationError: If any row or column violates the schema.
    """
    try:
        return schema.validate(df.copy(), lazy=True)
    except SchemaErrors as exc:
        raise ValidationError(
            f"Row validation failed for table {table_name!r}:\n{exc.failure_cases}"
        ) from exc
