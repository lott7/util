"""Configure application logging with console and rotating file handlers."""

from __future__ import annotations

import logging
import logging.config
import os
from pathlib import Path
from typing import Any

# Overridable via the UTIL_LOG_ROOT environment variable.
EXTERNAL_LOG_ROOT = Path(os.environ.get("UTIL_LOG_ROOT", r"C:\logs"))

# Shared library logger. Obtaining it has no side effects; handlers are only
# attached when an application calls configure_logging("util", ...).
logger = logging.getLogger("util")
DEFAULT_LOG_DIR = EXTERNAL_LOG_ROOT
DEFAULT_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
DEFAULT_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def build_logging_config(
    app_name: str,
    log_dir: Path | str = DEFAULT_LOG_DIR,
    level: str = "INFO",
    max_bytes: int = 5_000_000,
    backup_count: int = 5,
) -> dict[str, Any]:
    """Build a `logging.config.dictConfig`-compatible dict for an application.

    Give each application its own `app_name` to write to a separate rotating
    log file at `<log_dir>/<app_name>.log`. Creates `log_dir` if it does not exist.

    Args:
        app_name: Logger name and log file stem.
        log_dir: Directory for the log file.
        level: Logging level name for the console and file handlers.
        max_bytes: Size at which the log file rotates.
        backup_count: Number of rotated log files to keep.

    Returns:
        The dictConfig mapping.
    """
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)
    log_file = log_path / f"{app_name}.log"

    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "default": {
                "format": DEFAULT_LOG_FORMAT,
                "datefmt": DEFAULT_DATE_FORMAT,
            },
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": "default",
                "level": level,
            },
            "file": {
                "class": "logging.handlers.RotatingFileHandler",
                "formatter": "default",
                "level": level,
                "filename": str(log_file),
                "maxBytes": max_bytes,
                "backupCount": backup_count,
                "encoding": "utf-8",
            },
        },
        "loggers": {
            app_name: {
                "handlers": ["console", "file"],
                "level": level,
                "propagate": False,
            },
        },
    }


def configure_logging(
    app_name: str,
    log_dir: Path | str = DEFAULT_LOG_DIR,
    level: str = "INFO",
    max_bytes: int = 5_000_000,
    backup_count: int = 5,
) -> logging.Logger:
    """Apply a dictConfig-based logging setup and return the application's logger.

    Example (called once from a repo's own config module):

        logger = configure_logging("etf_rep_strat", log_dir=EXTERNAL_LOG_ROOT)
        logger.info("started")

    Args:
        app_name: Logger name and log file stem.
        log_dir: Directory for the log file.
        level: Logging level name for the console and file handlers.
        max_bytes: Size at which the log file rotates.
        backup_count: Number of rotated log files to keep.

    Returns:
        The logger named `app_name`.
    """
    config = build_logging_config(app_name, log_dir, level, max_bytes, backup_count)
    logging.config.dictConfig(config)
    return logging.getLogger(app_name)


def get_logger(level: str = "INFO") -> logging.Logger:
    r"""Configure and return the util logger.

    Logs to <external_log_root>\util\util.log (rotating) plus the console.
    Applications call this once at startup; the library itself only logs through
    `util.logging_config.logger` and never configures logging on import.

    Args:
        level: Logging level name for the console and file handlers.

    Returns:
        The `util` logger.
    """
    return configure_logging("util", log_dir=EXTERNAL_LOG_ROOT / "util", level=level)
