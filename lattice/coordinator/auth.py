from __future__ import annotations

import os
from typing import Any, Dict, Optional


def resolve_join_token(cfg: Dict[str, Any]) -> str:
    env = (os.environ.get("HPC_JOIN_TOKEN") or "").strip()
    if env:
        return env
    auth = cfg.get("auth") or {}
    return str(auth.get("join_token") or "").strip()


def token_required(cfg: Dict[str, Any]) -> bool:
    auth = cfg.get("auth") or {}
    return bool(auth.get("require_token", True))


def token_ok(cfg: Dict[str, Any], msg: Dict[str, Any]) -> bool:
    if not token_required(cfg):
        return True
    expected = resolve_join_token(cfg)
    if not expected:
        return True
    got = str(msg.get("token") or "").strip()
    return got == expected
