"""Deliberate faults for the traffic simulator and the "break a tool" demo.

Disabled unless ENABLE_FAULT_INJECTION=true. A fault applies to one turn (request header) or to
every turn until it is cleared or expires (/api/demo/faults).
"""
from __future__ import annotations

import os
import time

SLOW_SECONDS = 8
KINDS = {"tool_slow", "tool_timeout", "tool_error", "bad_result", "model_down", "model_timeout"}
_global: dict[str, tuple[str, float]] = {}   # target ("*" or a tool name) -> (kind, expires)


def enabled() -> bool:
    return os.getenv("ENABLE_FAULT_INJECTION", "false").lower() == "true"


def parse(header: str | None) -> dict | None:
    """'tool_error:program_search' -> {'kind': ..., 'target': ...}"""
    if not header or not enabled():
        return None
    kind, _, target = header.partition(":")
    return {"kind": kind, "target": target or "*"} if kind in KINDS else None


def set_global(kind: str | None, target: str = "*", ttl_s: float = 600) -> None:
    if not enabled():
        raise PermissionError("fault injection is disabled")
    if kind is None:
        _global.clear()
    elif kind in KINDS:
        _global[target] = (kind, time.monotonic() + ttl_s)
    else:
        raise ValueError(f"kind must be one of {sorted(KINDS)}")


def current() -> dict[str, str]:
    now = time.monotonic()
    for key in [k for k, (_, expires) in _global.items() if expires < now]:
        del _global[key]
    return {k: kind for k, (kind, _) in _global.items()}


def _active(turn: dict | None, target: str, kinds: set[str]) -> str | None:
    if not enabled():
        return None
    if turn and turn["kind"] in kinds and turn["target"] in ("*", target):
        return turn["kind"]
    shared = current()
    kind = shared.get(target) or shared.get("*")
    return kind if kind in kinds else None


def tool_fault(turn: dict | None, name: str) -> str | None:
    return _active(turn, name, {"tool_slow", "tool_timeout", "tool_error", "bad_result"})


def model_fault(turn: dict | None) -> str | None:
    return _active(turn, "model", {"model_down", "model_timeout"})
