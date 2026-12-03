"""Console-facing access to the shared accounts / consent SQLite store."""
from __future__ import annotations

from lattice.accounts_db import AccountsDB, DEFAULT_DB, db_path

__all__ = ["AccountsDB", "DEFAULT_DB", "db_path"]
