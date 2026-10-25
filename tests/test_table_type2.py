from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pandas as pd
import pytest
from sqlalchemy import Column, String

from util.db import BaseTable, TableType2, ValidationError


class ThingTable(TableType2):
    table_name = "things"

    @classmethod
    def define_columns(cls) -> list[Column[Any]]:
        return [Column("id", String(10), primary_key=True), Column("label", String(20))]


def test_table_type2_is_a_base_table() -> None:
    assert issubclass(TableType2, BaseTable)


def test_upsert_is_not_implemented_yet() -> None:
    with pytest.raises(NotImplementedError):
        ThingTable(MagicMock()).upsert(pd.DataFrame([{"id": "a", "label": "x"}]))


def test_shared_helpers_are_inherited() -> None:
    table = ThingTable(MagicMock())
    assert table.primary_keys == ("id",)
    with pytest.raises(ValidationError, match="managed by the backend"):
        table._stamp_and_validate(pd.DataFrame([{"id": "a", "audit_created_by": "me"}]))
