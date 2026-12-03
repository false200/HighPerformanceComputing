"""Hard-gate helpers: which workers may run a consent-bound job."""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Set

from lattice.accounts_db import AccountsDB


class ConsentGate:
    def __init__(self, db_path: Optional[str | Path] = None):
        self.db = AccountsDB(db_path)

    def eligible_account_ids(self, request_id: str) -> Set[str]:
        return set(self.db.accepted_donor_ids(request_id))

    def eligible_usernames(self, request_id: str) -> Set[str]:
        return {u.lower() for u in self.db.accepted_donor_usernames(request_id)}

    def resolve_username(self, username: str) -> Optional[str]:
        user = self.db.get_user_by_username(username)
        return user["id"] if user else None
