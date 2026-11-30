"""Load environment variables and database connection settings on demand."""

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
    """Represent validated database connection settings.

    Attributes:
        server: SQL Server host name, with instance or port if needed.
        database: Database name.
        backend: Python driver, `pyodbc` or `mssql-python`.
        driver: ODBC driver name. Only applies to the `pyodbc` backend.
        trusted_connection: Use Windows integrated authentication instead of a
            username and password.
        trust_server_certificate: Skip certificate validation for local dev
            instances (ODBC Driver 18+ encrypts by default and rejects
            self-signed certificates).
        username: SQL login. Required when `trusted_connection` is false.
        password: SQL login password. Required when `trusted_connection` is false.
    """

    server: str
    database: str
    backend: str = BACKEND_MSSQL_PYTHON
    driver: str = DEFAULT_ODBC_DRIVER
    trusted_connection: bool = True
    trust_server_certificate: bool = True
    username: str | None = None
    password: str | None = None

    def __post_init__(self) -> None:
        """Validate the backend and authentication settings.

        Raises:
            ValueError: If `backend` is unknown, or a login is missing while
                `trusted_connection` is false.
        """
        if self.backend not in BACKENDS:
            raise ValueError(f"Unknown backend {self.backend!r}; expected one of {BACKENDS}.")
        if not self.trusted_connection and not (self.username and self.password):
            raise ValueError("username and password are required when trusted_connection is false.")

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> DbConfig:
        """Build a database configuration from a mapping.

        Args:
            data: Settings keyed by field name. `server` and `database` are required;
                other keys fall back to the field defaults. Unknown keys are ignored.

        Returns:
            The validated configuration.

        Raises:
            ValueError: If `server` or `database` is missing or empty, or the values
                fail validation.
        """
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
    """Return the connection config path: the explicit argument, else the env var.

    Args:
        path: Explicit config path. Skips the environment lookup when given.

    Returns:
        The config file path.

    Raises:
        RuntimeError: If `path` is `None` and `DB_CONNECTION_CONFIG_PATH` is unset or empty.
    """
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
    """Read and validate the connection config JSON kept outside the repo.

    Args:
        path: Config file path. Defaults to the file named by `DB_CONNECTION_CONFIG_PATH`.

    Returns:
        The validated configuration.

    Raises:
        RuntimeError: If `path` is `None` and `DB_CONNECTION_CONFIG_PATH` is unset or empty.
        FileNotFoundError: If the config file does not exist.
        ValueError: If the file is not valid JSON or the settings fail validation.
    """
    config_path = resolve_config_path(path)
    if not config_path.exists():
        raise FileNotFoundError(
            f"Database connection config not found at {config_path}. "
            "Expected keys: server, database, trusted_connection "
            "(plus username/password if not trusted); optional: backend, driver, "
            "trust_server_certificate."
        )
    return DbConfig.from_mapping(json.loads(config_path.read_text(encoding="utf-8")))
