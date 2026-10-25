"""Compatibility shim: importing this module loads the central `.env` file.

New code should call `util.config.load_env()` explicitly instead. This module
only exists so downstream repos that import `util.env.ENV_PATH` for its
side effect keep working until they are updated.
"""

from __future__ import annotations

from util.config import ENV_PATH, load_env

load_env()

__all__ = ["ENV_PATH"]
