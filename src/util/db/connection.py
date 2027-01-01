"""Build SQL Server URLs and engines from database settings."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine

from util.config import BACKEND_MSSQL_PYTHON, BACKEND_PYODBC, DbConfig, load_db_config

_DIALECTS = {
    BACKEND_PYODBC: "mssql+pyodbc",
    BACKEND_MSSQL_PYTHON: "mssql+mssqlpython",
}


def build_url(config: DbConfig) -> URL:
    """Build the SQLAlchemy URL for a connection config.

    Args:
        config: Connection settings. `URL` escapes the credentials.

    Returns:
        A URL for the config's backend. Username and password are omitted for a trusted
        connection.
    """
    query: dict[str, str] = {
        "TrustServerCertificate": "yes" if config.trust_server_certificate else "no",
    }
    if config.backend == BACKEND_PYODBC:
        query["driver"] = config.driver
        # Use legacy metadata discovery for temporary table compatibility.
        query["UseFMTONLY"] = "Yes"
    if config.trusted_connection:
        query["trusted_connection"] = "yes"
    return URL.create(
        _DIALECTS[config.backend],
        username=None if config.trusted_connection else config.username,
        password=None if config.trusted_connection else config.password,
        host=config.server,
        database=config.database,
        query=query,
    )


def create_db_engine(config: DbConfig) -> Engine:
    """Create an Engine for a connection config.

    With pyodbc, `fast_executemany=True` sends executemany-style statements
    (the staging-table insert in `TableType1.upsert`) as one ODBC array call
    instead of one round trip per row.

    Args:
        config: Connection settings.

    Returns:
        An Engine for the config's backend.
    """
    if config.backend == BACKEND_PYODBC:
        return create_engine(build_url(config), fast_executemany=True)
    return create_engine(build_url(config))


def get_sql_engine(path: Path | None = None) -> Engine:
    """Build an Engine from the connection config file.

    Args:
        path: Config JSON file. Defaults to the file named by `DB_CONNECTION_CONFIG_PATH`.

    Returns:
        An Engine for the configured backend.

    Raises:
        RuntimeError: If `path` is `None` and `DB_CONNECTION_CONFIG_PATH` is not set.
        FileNotFoundError: If the config file does not exist.
        ValueError: If the config is missing keys or has invalid values.
    """
    return create_db_engine(load_db_config(path))
