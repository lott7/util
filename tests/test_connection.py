from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from util import config
from util.config import DbConfig, load_db_config, resolve_config_path
from util.db import connection


@pytest.fixture(autouse=True)
def _no_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "load_env", lambda: None)


def _write(path: Path, **data: object) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# --- DbConfig / loading -----------------------------------------------------


def test_defaults_are_pyodbc_with_trusted_connection() -> None:
    cfg = DbConfig(server="srv", database="db")
    assert cfg.backend == "pyodbc"
    assert cfg.trusted_connection
    assert cfg.trust_server_certificate


def test_unknown_backend_is_rejected() -> None:
    with pytest.raises(ValueError, match="backend"):
        DbConfig(server="srv", database="db", backend="odbc-magic")


def test_sql_authentication_requires_credentials() -> None:
    with pytest.raises(ValueError, match="username and password"):
        DbConfig(server="srv", database="db", trusted_connection=False, username="u")


def test_from_mapping_requires_server_and_database() -> None:
    with pytest.raises(ValueError, match="server"):
        DbConfig.from_mapping({"database": "db"})


def test_from_mapping_ignores_unknown_keys() -> None:
    cfg = DbConfig.from_mapping({"server": "s", "database": "d", "something_else": 1})
    assert cfg.server == "s"


def test_load_db_config_reads_the_given_file(tmp_path: Path) -> None:
    path = _write(tmp_path / "c.json", server="s", database="d", backend="mssql-python")
    assert load_db_config(path).backend == "mssql-python"


def test_missing_config_file_has_a_helpful_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="not found"):
        load_db_config(tmp_path / "missing.json")


def test_config_path_falls_back_to_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DB_CONNECTION_CONFIG_PATH", str(tmp_path / "c.json"))
    assert resolve_config_path() == tmp_path / "c.json"


def test_unset_config_path_is_an_explicit_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DB_CONNECTION_CONFIG_PATH", raising=False)
    with pytest.raises(RuntimeError, match="DB_CONNECTION_CONFIG_PATH"):
        resolve_config_path()


# --- URL / engine -----------------------------------------------------------


def test_pyodbc_trusted_url() -> None:
    url = connection.build_url(DbConfig(server=r"host\SQLEXPRESS", database="db"))
    assert url.drivername == "mssql+pyodbc"
    assert url.host == r"host\SQLEXPRESS"
    assert url.database == "db"
    assert url.username is None
    assert url.query == {
        "TrustServerCertificate": "yes",
        "driver": "ODBC Driver 18 for SQL Server",
        "trusted_connection": "yes",
    }


def test_certificate_trust_can_be_disabled() -> None:
    url = connection.build_url(DbConfig(server="s", database="d", trust_server_certificate=False))
    assert url.query["TrustServerCertificate"] == "no"


def test_special_characters_in_credentials_are_escaped() -> None:
    cfg = DbConfig(
        server="s", database="d", trusted_connection=False, username="us@er", password="p@ss:w/rd"
    )
    rendered = connection.build_url(cfg).render_as_string(hide_password=False)
    assert "us%40er:p%40ss%3Aw%2Frd@s/d" in rendered
    assert "trusted_connection" not in rendered


def test_mssql_python_url_has_no_odbc_driver() -> None:
    url = connection.build_url(DbConfig(server="s", database="d", backend="mssql-python"))
    assert url.drivername == "mssql+mssqlpython"
    assert "driver" not in url.query


def test_pyodbc_engine_enables_fast_executemany() -> None:
    with patch.object(connection, "create_engine", return_value=MagicMock()) as create:
        connection.create_db_engine(DbConfig(server="s", database="d"))
    assert create.call_args.kwargs == {"fast_executemany": True}


def test_mssql_python_engine_does_not_pass_pyodbc_options() -> None:
    with patch.object(connection, "create_engine", return_value=MagicMock()) as create:
        connection.create_db_engine(DbConfig(server="s", database="d", backend="mssql-python"))
    assert create.call_args.kwargs == {}


def test_get_sql_engine_uses_the_config_file(tmp_path: Path) -> None:
    path = _write(tmp_path / "c.json", server="s", database="d")
    with patch.object(connection, "create_engine", return_value=MagicMock()) as create:
        connection.get_sql_engine(path)
    assert create.call_args.args[0].host == "s"
