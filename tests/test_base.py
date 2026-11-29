from __future__ import annotations

import datetime as dt
from typing import Any
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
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
)
from sqlalchemy.dialects import mssql
from sqlalchemy.dialects.mssql import DATETIME2

from util.db.base import AUDIT_COLUMN_NAMES, BaseTable
from util.db.validation import ValidationError


class PricesTable(BaseTable):
    table_name = "prices"

    @classmethod
    def define_columns(cls) -> list[Column[Any]]:
        return [
            Column("symbol", String(10), primary_key=True),
            Column("price", Numeric(12, 4), nullable=False),
            Column("amount", Float, nullable=False),
            Column("note", String(20), nullable=True),
        ]


def _table(**kwargs: Any) -> PricesTable:
    return PricesTable(MagicMock(), **kwargs)


def _good_df(**overrides: Any) -> pd.DataFrame:
    row = {"symbol": " aapl ", "price": 1.23456, "amount": 2.0, "note": "x"}
    row.update(overrides)
    return pd.DataFrame([row])


def _sql(stmt: Any) -> str:
    dialect = mssql.dialect()  # type: ignore[no-untyped-call]
    return str(stmt.compile(dialect=dialect, compile_kwargs={"literal_binds": True}))


# --- construction -----------------------------------------------------------


def test_missing_table_name_raises() -> None:
    class Nameless(PricesTable):
        table_name = ""

    with pytest.raises(ValueError, match="table_name"):
        Nameless(MagicMock())


def test_missing_define_columns_raises() -> None:
    class Bare(BaseTable):
        table_name = "bare"

    with pytest.raises(NotImplementedError, match="define_columns"):
        Bare(MagicMock())


def test_empty_columns_raise() -> None:
    class Empty(BaseTable):
        table_name = "empty"

        @classmethod
        def define_columns(cls) -> list[Column[Any]]:
            return []

    with pytest.raises(ValueError, match="no columns"):
        Empty(MagicMock())


def test_missing_primary_key_raises() -> None:
    class NoPk(BaseTable):
        table_name = "no_pk"

        @classmethod
        def define_columns(cls) -> list[Column[Any]]:
            return [Column("a", String(5))]

    with pytest.raises(ValueError, match="primary_key"):
        NoPk(MagicMock())


def test_reserved_audit_column_name_raises() -> None:
    class Reserved(BaseTable):
        table_name = "reserved"

        @classmethod
        def define_columns(cls) -> list[Column[Any]]:
            return [
                Column("id", String(5), primary_key=True),
                Column("Audit_Created_By", String(5)),
            ]

    with pytest.raises(ValueError, match="reserved"):
        Reserved(MagicMock())


def test_primary_keys_are_derived_from_columns() -> None:
    assert _table().primary_keys == ("symbol",)


def test_audit_columns_are_appended_with_datetime2() -> None:
    table = _table().table
    assert [c.name for c in table.columns][-4:] == list(AUDIT_COLUMN_NAMES)
    assert isinstance(table.c.audit_created_at.type, DATETIME2)
    assert isinstance(table.c.audit_updated_at.type, DATETIME2)
    assert not table.c.audit_created_at.nullable
    assert not table.c.audit_created_by.nullable
    assert table.c.audit_updated_at.nullable
    assert table.c.audit_updated_by.nullable


def test_each_instance_gets_its_own_table() -> None:
    assert _table().table is not _table().table


def test_schema_argument_is_applied_and_quoted() -> None:
    table = _table(schema="market")
    assert table.table.schema == "market"
    assert table._qualified_name() == "[market].[prices]"
    assert _table()._qualified_name() == "[prices]"


def test_qualified_name_escapes_closing_brackets() -> None:
    class Odd(PricesTable):
        table_name = "we]ird"

    assert Odd(MagicMock())._qualified_name() == "[we]]ird]"


def test_create_if_missing_creates_only_this_table() -> None:
    engine = MagicMock()
    with patch.object(MetaData, "create_all") as create_all:
        table = PricesTable(engine, create_if_missing=True)
    create_all.assert_called_once_with(engine, checkfirst=True, tables=[table.table])


def test_table_is_not_created_by_default() -> None:
    with patch.object(MetaData, "create_all") as create_all:
        _table()
    create_all.assert_not_called()


# --- _prepare_df ------------------------------------------------------------


def test_prepare_df_strips_and_uppercases_string_primary_keys() -> None:
    prepared = _table()._prepare_df(_good_df(symbol="  aapl "))
    assert prepared.loc[0, "symbol"] == "AAPL"


def test_prepare_df_strips_non_key_strings_without_changing_case() -> None:
    prepared = _table()._prepare_df(_good_df(note=" mixed Case "))
    assert prepared.loc[0, "note"] == "mixed Case"


def test_prepare_df_rounds_numeric_to_its_own_scale() -> None:
    assert _table()._prepare_df(_good_df(price=1.23456789)).loc[0, "price"] == 1.2346


def test_prepare_df_uses_float_precision_for_plain_float() -> None:
    assert _table()._prepare_df(_good_df(amount=1.234567891)).loc[0, "amount"] == 1.23456789


def test_prepare_df_turns_nulls_into_none() -> None:
    prepared = _table()._prepare_df(_good_df(note=float("nan")))
    assert prepared.loc[0, "note"] is None


def test_prepare_df_does_not_mutate_its_input() -> None:
    df = _good_df()
    snapshot = df.copy()
    _table()._prepare_df(df)
    pd.testing.assert_frame_equal(df, snapshot)


class TypedTable(BaseTable):
    table_name = "typed"

    @classmethod
    def define_columns(cls) -> list[Column[Any]]:
        return [
            Column("id", String(10), primary_key=True),
            Column("small", SmallInteger, nullable=True),
            Column("regular", Integer, nullable=True),
            Column("big", BigInteger, nullable=True),
            Column("flag", Boolean, nullable=True),
        ]


def test_prepare_df_hands_the_driver_plain_python_ints() -> None:
    df = pd.DataFrame({"id": ["a", "b"], "small": [1, 2], "regular": [3, 4], "big": [5, 6]})
    prepared = TypedTable(MagicMock())._prepare_df(df)
    for name in ("small", "regular", "big"):
        assert all(type(value) is int for value in prepared[name])


def test_prepare_df_keeps_integer_nulls_as_none() -> None:
    df = pd.DataFrame({"id": ["a", "b"], "big": pd.array([7, None], dtype="Int64")})
    prepared = TypedTable(MagicMock())._prepare_df(df)
    assert prepared["big"].tolist() == [7, None]


def test_prepare_df_rejects_integers_that_do_not_fit_the_column() -> None:
    df = pd.DataFrame({"id": ["a"], "small": [70_000]})
    with pytest.raises(ValidationError, match="'small'"):
        TypedTable(MagicMock())._prepare_df(df)


def test_prepare_df_maps_booleans_to_bit_values() -> None:
    df = pd.DataFrame(
        {"id": ["a", "b", "c"], "flag": pd.array([True, False, None], dtype="boolean")}
    )
    prepared = TypedTable(MagicMock())._prepare_df(df)
    assert prepared["flag"].tolist() == [1, 0, None]
    assert type(prepared.loc[0, "flag"]) is int


def test_prepare_df_strips_string_columns_and_keeps_missing_as_none() -> None:
    prepared = _table()._prepare_df(_good_df(note=pd.NA))
    assert prepared.loc[0, "note"] is None


# --- _stamp_and_validate ----------------------------------------------------


def test_stamp_and_validate_returns_normalized_rows_and_audit_values() -> None:
    batch = _table()._stamp_and_validate(_good_df())
    assert batch.columns == ("symbol", "price", "amount", "note")
    assert batch.rows == [{"symbol": "AAPL", "price": 1.2346, "amount": 2.0, "note": "x"}]
    assert set(batch.audit) == set(AUDIT_COLUMN_NAMES)


def test_stamp_and_validate_is_empty_for_empty_input() -> None:
    batch = _table()._stamp_and_validate(pd.DataFrame())
    assert batch.rows == []


def test_optional_columns_may_be_omitted() -> None:
    df = _good_df().drop(columns=["note"])
    assert "note" not in _table()._stamp_and_validate(df).columns


@pytest.mark.parametrize("name", ["audit_created_by", "AUDIT_UPDATED_AT", "Audit_Created_At"])
def test_caller_supplied_audit_columns_are_rejected(name: str) -> None:
    df = _good_df()
    df[name] = "someone"
    with pytest.raises(ValidationError, match="managed by the backend"):
        _table()._stamp_and_validate(df)


def test_audit_check_runs_even_for_empty_frames() -> None:
    with pytest.raises(ValidationError):
        _table()._stamp_and_validate(pd.DataFrame(columns=["symbol", "audit_created_by"]))


def test_unknown_column_is_rejected() -> None:
    df = _good_df()
    df["surprise"] = 1
    with pytest.raises(ValidationError):
        _table()._stamp_and_validate(df)


def test_missing_required_column_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _table()._stamp_and_validate(_good_df().drop(columns=["price"]))


def test_duplicate_keys_are_rejected_after_normalisation() -> None:
    df = pd.concat([_good_df(symbol="aapl"), _good_df(symbol=" AAPL")], ignore_index=True)
    with pytest.raises(ValidationError, match="Duplicate primary key"):
        _table()._stamp_and_validate(df)


# --- audit values -----------------------------------------------------------


def test_audit_values_use_one_naive_utc_timestamp_and_the_os_user() -> None:
    with patch("util.db.base.getpass.getuser", return_value="tester"):
        values = _table()._audit_values()
    now = dt.datetime.now(dt.UTC).replace(tzinfo=None)
    assert values["audit_created_at"] == values["audit_updated_at"]
    assert values["audit_created_at"].tzinfo is None
    assert abs((now - values["audit_created_at"]).total_seconds()) < 5
    assert values["audit_created_by"] == values["audit_updated_by"] == "tester"


# --- reads ------------------------------------------------------------------


@patch("util.db.base.pd.read_sql")
def test_read_applies_limit(read_sql: MagicMock) -> None:
    _table().read(limit=5)
    assert "TOP 5" in _sql(read_sql.call_args.args[0])


@patch("util.db.base.pd.read_sql")
def test_read_date_range_applies_inclusive_bounds_and_filters(read_sql: MagicMock) -> None:
    class Dated(BaseTable):
        table_name = "dated"

        @classmethod
        def define_columns(cls) -> list[Column[Any]]:
            from sqlalchemy import Date

            return [Column("symbol", String(10), primary_key=True), Column("day", Date)]

    Dated(MagicMock()).read_date_range(
        "day",
        start_date=dt.date(2026, 1, 1),
        end_date=dt.date(2026, 1, 31),
        filters={"symbol": ["A", "B"]},
    )
    sql = _sql(read_sql.call_args.args[0])
    assert "dated.day >= '2026-01-01'" in sql
    assert "dated.day <= '2026-01-31'" in sql
    assert "dated.symbol IN ('A', 'B')" in sql


@patch("util.db.base.pd.read_sql")
def test_read_supports_equality_filters(read_sql: MagicMock) -> None:
    _table().read_date_range("symbol", filters={"note": "x"})
    assert "prices.note = 'x'" in _sql(read_sql.call_args.args[0])


def test_unknown_column_is_rejected_on_read() -> None:
    with pytest.raises(ValueError, match="Unknown column"):
        _table().read_date_range("nope")


def test_base_upsert_is_not_implemented() -> None:
    with pytest.raises(NotImplementedError):
        _table().upsert(_good_df())
