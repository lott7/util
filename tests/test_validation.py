from __future__ import annotations

import pandas as pd
import pandera.pandas as pa
import pytest
from sqlalchemy import Boolean, Column, Date, Integer, MetaData, String, Table, text
from sqlalchemy.dialects.mssql import DATETIME2

from util.db.validation import ValidationError, derive_schema, validate_frame


def _table() -> Table:
    return Table(
        "t",
        MetaData(),
        Column("id", Integer, primary_key=True),
        Column("name", String(20), nullable=False),
        Column("nickname", String(20), nullable=True),
        Column("active", Boolean, nullable=False, server_default=text("1")),
        Column("seen", DATETIME2, nullable=True),
        Column("day", Date, nullable=True),
        Column("audit_created_by", String(20), nullable=False),
    )


def _schema() -> pa.DataFrameSchema:
    return derive_schema(_table(), exclude=("audit_created_by",))


def test_derive_schema_excludes_requested_columns() -> None:
    assert "audit_created_by" not in _schema().columns


def test_required_means_not_nullable_and_no_default() -> None:
    columns = _schema().columns
    assert columns["id"].required
    assert columns["name"].required
    assert not columns["nickname"].required
    assert not columns["active"].required


def test_datetime2_maps_to_datetime64() -> None:
    columns = _schema().columns
    assert columns["seen"].dtype == pa.Column("datetime64[ns]").dtype
    assert columns["day"].dtype == pa.Column("datetime64[ns]").dtype


def test_valid_rows_are_coerced() -> None:
    df = pd.DataFrame([{"id": "7", "name": "a", "day": "2026-01-02"}])
    validated = validate_frame("t", df, _schema())
    assert validated.loc[0, "id"] == 7
    assert validated.loc[0, "day"] == pd.Timestamp("2026-01-02")


def test_validation_does_not_mutate_the_input() -> None:
    df = pd.DataFrame([{"id": "7", "name": "a"}])
    validate_frame("t", df, _schema())
    assert df.loc[0, "id"] == "7"


def test_nullable_column_accepts_missing_values() -> None:
    df = pd.DataFrame([{"id": 1, "name": "a", "nickname": None}])
    validate_frame("t", df, _schema())


def test_non_nullable_column_rejects_missing_values() -> None:
    with pytest.raises(ValidationError, match="'t'"):
        validate_frame("t", pd.DataFrame([{"id": 1, "name": None}]), _schema())


def test_missing_required_column_raises() -> None:
    with pytest.raises(ValidationError):
        validate_frame("t", pd.DataFrame([{"id": 1}]), _schema())


def test_unknown_column_raises() -> None:
    with pytest.raises(ValidationError):
        validate_frame("t", pd.DataFrame([{"id": 1, "name": "a", "extra": 1}]), _schema())


def test_excluded_column_is_treated_as_unknown() -> None:
    df = pd.DataFrame([{"id": 1, "name": "a", "audit_created_by": "me"}])
    with pytest.raises(ValidationError):
        validate_frame("t", df, _schema())
