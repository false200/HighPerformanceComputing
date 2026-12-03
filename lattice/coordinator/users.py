from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass
class UserInfo:
    user_id: str
    name: str = ""
    status: str = "online"
    last_seen: float = field(default_factory=time.time)
    peer: str = ""


class UserRegistry:
    def __init__(self, timeout_sec: float = 8.0):
        # Short TTL so Topology drops submitters quickly after User.bat exits
        self.timeout_sec = timeout_sec
        self.users: Dict[str, UserInfo] = {}

    def hello(self, user_id: str, name: str = "", peer: str = "") -> UserInfo:
        u = self.users.get(user_id) or UserInfo(user_id=user_id)
        u.name = name or u.name or user_id
        u.status = "online"
        u.last_seen = time.time()
        u.peer = peer or u.peer
        self.users[user_id] = u
        return u

    def touch(self, user_id: str, status: Optional[str] = None) -> None:
        u = self.users.get(user_id)
        if not u:
            return
        u.last_seen = time.time()
        if status:
            u.status = status

    def bye(self, user_id: str) -> Optional[UserInfo]:
        return self.users.pop(user_id, None)

    def prune(self) -> list:
        """Drop timed-out submitters. Returns removed user_ids."""
        now = time.time()
        dead = [uid for uid, u in self.users.items() if now - u.last_seen > self.timeout_sec]
        for uid in dead:
            self.users.pop(uid, None)
        return dead

    def list(self) -> list:
        self.prune()
        return [
            {
                "user_id": u.user_id,
                "name": u.name,
                "status": u.status,
                "last_seen": u.last_seen,
            }
            for u in self.users.values()
        ]
