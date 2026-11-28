"""obs-websocket v5 protocol constants and helpers.

Reference: https://github.com/obsproject/obs-websocket/blob/master/docs/generated/protocol.md
OBS Studio Rust (https://obs-rust.com) implements the same v5 protocol, so
everything here works against upstream OBS (>= 28) and OBS Studio Rust.
"""
from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

RPC_VERSION = 1


class Op:
    HELLO = 0
    IDENTIFY = 1
    IDENTIFIED = 2
    REIDENTIFY = 3
    EVENT = 5
    REQUEST = 6
    REQUEST_RESPONSE = 7
    REQUEST_BATCH = 8
    REQUEST_BATCH_RESPONSE = 9


class Sub:
    """EventSubscription bit flags (Identify.eventSubscriptions)."""
    GENERAL = 1 << 0
    CONFIG = 1 << 1
    SCENES = 1 << 2
    INPUTS = 1 << 3
    TRANSITIONS = 1 << 4
    FILTERS = 1 << 5
    OUTPUTS = 1 << 6
    SCENE_ITEMS = 1 << 7
    MEDIA_INPUTS = 1 << 8
    VENDORS = 1 << 9
    UI = 1 << 10
    ALL = 0x7FF                    # all low-volume events
    INPUT_VOLUME_METERS = 1 << 16  # high volume: ~20 events/s


class Status:
    """RequestStatus codes used by this project."""
    SUCCESS = 100
    MISSING_REQUEST_TYPE = 203
    UNKNOWN_REQUEST_TYPE = 204
    MISSING_REQUEST_FIELD = 300
    RESOURCE_NOT_FOUND = 600
    RESOURCE_ALREADY_EXISTS = 601
    OUTPUT_RUNNING = 500
    OUTPUT_NOT_RUNNING = 501


def auth_string(password: str, salt: str, challenge: str) -> str:
    """Compute the Identify.authentication string.

    secret = base64(sha256(password + salt))
    auth   = base64(sha256(secret + challenge))
    """
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


def msg(op: int, d: dict[str, Any]) -> str:
    return json.dumps({"op": op, "d": d})


def parse(raw: str | bytes) -> tuple[int, dict[str, Any]]:
    m = json.loads(raw)
    return int(m["op"]), m.get("d", {})
