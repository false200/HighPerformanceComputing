from __future__ import annotations

import json
from enum import Enum
from typing import Any, Dict, Optional

MAX_MESSAGE_BYTES = 32 * 1024 * 1024


class MessageType(str, Enum):
    REGISTER = "REGISTER"
    REGISTER_OK = "REGISTER_OK"
    HEARTBEAT = "HEARTBEAT"
    HEARTBEAT_OK = "HEARTBEAT_OK"
    TASK_ASSIGN = "TASK_ASSIGN"
    TASK_RESULT = "TASK_RESULT"
    TASK_ACK = "TASK_ACK"
    TASK_CANCEL = "TASK_CANCEL"
    JOB_CANCEL = "JOB_CANCEL"
    PAUSE = "PAUSE"
    RESUME = "RESUME"
    LEAVE = "LEAVE"
    LEAVE_OK = "LEAVE_OK"
    USER_HELLO = "USER_HELLO"
    USER_HELLO_OK = "USER_HELLO_OK"
    USER_BYE = "USER_BYE"
    PACKAGE_PUT = "PACKAGE_PUT"
    PACKAGE_OK = "PACKAGE_OK"
    JOB_SUBMIT = "JOB_SUBMIT"
    JOB_SUBMIT_OK = "JOB_SUBMIT_OK"
    JOB_STATUS = "JOB_STATUS"
    METRICS = "METRICS"
    AI_ASSIST = "AI_ASSIST"
    AI_ASSIST_OK = "AI_ASSIST_OK"
    FORCE_BURST = "FORCE_BURST"
    ERROR = "ERROR"


def make(mtype: MessageType | str, **fields: Any) -> Dict[str, Any]:
    t = mtype.value if isinstance(mtype, MessageType) else str(mtype)
    msg = {"type": t}
    msg.update(fields)
    return msg


def encode(msg: Dict[str, Any]) -> bytes:
    raw = json.dumps(msg, separators=(",", ":"), default=str).encode("utf-8")
    if len(raw) > MAX_MESSAGE_BYTES:
        raise ValueError(f"message too large: {len(raw)} bytes")
    return raw + b"\n"


def decode(line: bytes | str | None) -> Optional[Dict[str, Any]]:
    if line is None:
        return None
    if isinstance(line, bytes):
        line = line.decode("utf-8", errors="replace")
    line = line.strip()
    if not line:
        return None
    return json.loads(line)
