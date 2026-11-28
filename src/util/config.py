"""Environment and database connection configuration.

Nothing here runs at import time: the `.env` file is only loaded when
`load_env()` is called, and the connection config file is only read by
`load_db_config()`.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# util/src/util/config.py -> parents[2] is the util repo root.
ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
CONNECTION_CONFIG_ENV_VAR = "DB_CONNECTION_CONFIG_PATH"

BACKEND_PYODBC = "pyodbc"
BACKEND_MSSQL_PYTHON = "mssql-python"
BACKENDS = (BACKEND_PYODBC, BACKEND_MSSQL_PYTHON)
DEFAULT_ODBC_DRIVER = "ODBC Driver 18 for SQL Server"


def load_env() -> None:
    """Load the central `.env` file (util repo root) into the process environment."""
    load_dotenv(ENV_PATH)


@dataclass(frozen=True)
class DbConfig:
    """Validated database connection settings.

    `backend` selects the Python driver (`pyodbc` or `mssql-python`). `driver`
    is the ODBC driver name and only applies to the `pyodbc` backend.
    `trust_server_certificate` bypasses certificate validation for local
    dev instances (ODBC Driver 18+ encrypts by default and rejects
    self-signed certificates).
    """

    server: str
    database: str
    backend: str = BACKEND_MSSQL_PYTHON  # BACKEND_PYODBC
    driver: str = DEFAULT_ODBC_DRIVER
    trusted_connection: bool = True
    trust_server_certificate: bool = True
    username: str | None = None
    password: str | None = None

    def __post_init__(self) -> None:
        if self.backend not in BACKENDS:
            raise ValueError(f"Unknown backend {self.backend!r}; expected one of {BACKENDS}.")
        if not self.trusted_connection and not (self.username and self.password):
            raise ValueError("username and password are required when trusted_connection is false.")

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> DbConfig:
        missing = [key for key in ("server", "database") if not data.get(key)]
        if missing:
            raise ValueError(f"Database connection config is missing required key(s): {missing}.")
        optional = {
            key: data[key]
            for key in (
                "backend",
                "driver",
                "trusted_connection",
                "trust_server_certificate",
                "username",
                "password",
            )
            if key in data
        }
        return cls(server=data["server"], database=data["database"], **optional)


def resolve_config_path(path: Path | None = None) -> Path:
    """Return the connection config path: the explicit argument, else the env var."""
    if path is not None:
        return path
    load_env()
    env_value = os.environ.get(CONNECTION_CONFIG_ENV_VAR)
    if not env_value:
        raise RuntimeError(
            f"{CONNECTION_CONFIG_ENV_VAR} is not set. Point it at the connection config "
            "JSON file (see util/.env) or pass a path explicitly."
        )
    return Path(env_value)


def load_db_config(path: Path | None = None) -> DbConfig:
    """Read and validate the connection config JSON kept outside the repo."""
    config_path = resolve_config_path(path)
    if not config_path.exists():
        raise FileNotFoundError(
            f"Database connection config not found at {config_path}. "
            "Expected keys: server, database, trusted_connection "
            "(plus username/password if not trusted); optional: backend, driver, "
            "trust_server_certificate."
        )
    return DbConfig.from_mapping(json.loads(config_path.read_text(encoding="utf-8")))
