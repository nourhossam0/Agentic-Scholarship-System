"""Counts every model request that leaves this program and keeps a reserve of the free daily limit.

Each attempt, failed or repeated, is one line in LLM_USAGE_FILE: time, provider, model, purpose, tokens
and result. No message text and no key is written. The provider's own "remaining" number is stored too,
and the lower of the two counts is trusted.

Purposes: "manual" is a person using the app; "test" and "judge" may only use 1 - LLM_RESERVE_SHARE of
each limit. Limits are per model and count over the last 24 hours. Local models have no limit.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DAY = 86_400
_memory: list[dict] = []   # used when the file cannot be written
_in_flight: dict[tuple[str, str], int] = {}   # requests sent but not recorded yet


class QuotaPaused(RuntimeError):
    """The share of the limit that tests may use is spent."""


class RateLimited(RuntimeError):
    """The provider refused the request because of its limit."""


def _file() -> Path:
    return Path(os.getenv("LLM_USAGE_FILE") or ROOT / "outputs" / "usage" / "llm_usage.jsonl")


def _number(name: str, default: float) -> float:
    return float(os.getenv(name) or default)


def limits() -> dict:
    return {"requests": int(_number("LLM_DAILY_REQUESTS", 100)), "tokens_per_minute": int(_number("LLM_TOKENS_PER_MINUTE", 8000)),
            "tokens": int(_number("LLM_DAILY_TOKENS", 0)), "reserve": min(1.0, max(0.0, _number("LLM_RESERVE_SHARE", .25)))}


def provider(base_url: str) -> str:
    host = urlsplit(base_url or "https://api.openai.com").hostname or "unknown"
    if host == "localhost" or host.replace(".", "").isdigit():
        return "local"
    return host.removeprefix("api.").split(".")[0]


def entries() -> list[dict]:
    try:
        lines = _file().read_text(encoding="utf-8").splitlines()
    except OSError:
        return list(_memory)
    out = list(_memory)
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def record(where: str, model: str, purpose: str, *, ok: bool, tokens_in: int = 0, tokens_out: int = 0, retry: bool = False,
           code: str | None = None, remaining: str | None = None) -> None:
    row = {"at": math.floor(time.time() * 1000) / 1000, "provider": where, "model": model, "purpose": purpose, "ok": ok, "code": code, "retry": retry,
           "tokens_in": tokens_in or 0, "tokens_out": tokens_out or 0, "remaining": int(remaining) if str(remaining or "").isdigit() else None}
    try:
        _file().parent.mkdir(parents=True, exist_ok=True)
        with _file().open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except OSError:
        _memory.append(row)


def state(where: str, model: str) -> dict:
    """Requests and tokens used in the last 24 hours, and what tests and people may still use."""
    now, cap = time.time(), limits()
    rows = sorted((r for r in entries() if r["provider"] == where and r["model"] == model and r["at"] > now - DAY), key=lambda r: r["at"])
    used = len(rows) + _in_flight.get((where, model), 0)
    # The provider also sees requests made elsewhere with the same key. Its number refills over the day.
    seen = next((r for r in reversed(rows) if r["remaining"] is not None), None)
    if seen:
        later = sum(r["at"] > seen["at"] for r in rows)
        refilled = max(0, now - seen["at"]) * cap["requests"] / DAY
        used = max(used, math.ceil(cap["requests"] - seen["remaining"] - refilled + later) + _in_flight.get((where, model), 0))
    tokens = sum(r["tokens_in"] + r["tokens_out"] for r in rows)
    left = max(0, cap["requests"] - used)
    for_tests = int(cap["requests"] * (1 - cap["reserve"]))
    test_left = max(0, for_tests - used)
    if cap["tokens"]:
        left = left if tokens < cap["tokens"] else 0
        test_left = test_left if tokens < cap["tokens"] * (1 - cap["reserve"]) else 0
    wait = 0
    if not test_left and for_tests:
        over = len(rows) - for_tests   # this many old requests must leave the 24 hours before one is free
        wait = int(max(1, rows[over]["at"] + DAY - now if over >= 0 else (used - for_tests + 1) * DAY / max(1, cap["requests"])))
    return {"provider": where, "model": model, "requests_used": used, "requests_limit": cap["requests"], "tokens_used": tokens,
            "left_for_tests": test_left, "left_in_total": left, "tokens_last_minute": sum(r["tokens_in"] + r["tokens_out"] for r in rows if r["at"] > now - 60),
            "next_test_request_in_s": wait, "reserve_share": cap["reserve"]}


def _pause_needed(where: str, model: str, expected: int) -> float:
    """Seconds until `expected` more tokens fit into the minute limit."""
    cap, now = limits()["tokens_per_minute"], time.time()
    if not cap:
        return 0
    rows = sorted((r["at"], r["tokens_in"] + r["tokens_out"]) for r in entries() if r["provider"] == where and r["model"] == model and r["at"] > now - 60)
    total, wait = sum(t for _, t in rows) + min(expected, cap), 0.0
    for at, tokens in rows:   # the oldest requests leave the minute first
        if total <= cap:
            break
        total, wait = total - tokens, at + 60 - now
    return max(0.0, wait)


def _status(exc: Exception) -> int | None:
    return getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)


def _retry_after(exc: Exception) -> float:
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    try:
        return float(headers.get("retry-after"))
    except (TypeError, ValueError):
        found = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", str(exc))
        return int(found[1] or 0) * 60 + float(found[2]) if found else 5


async def call(send, *, where: str, model: str, purpose: str, expected_tokens: int, time_left, usage: dict):
    """Run `send()` within the limits, at most twice. `usage` collects requests, tokens and waiting time."""
    for attempt in (1, 2):
        status = state(where, model)
        if purpose != "manual" and status["left_for_tests"] <= 0:
            raise QuotaPaused(f"test budget used; next request in {status['next_test_request_in_s']} s")
        if status["left_in_total"] <= 0:
            raise RateLimited("daily limit reached")
        pause = _pause_needed(where, model, expected_tokens)
        if pause and pause < time_left() - 5:
            usage["waited_s"] = round(usage.get("waited_s", 0) + pause, 1)
            await asyncio.sleep(pause)
        usage["requests"] = usage.get("requests", 0) + 1
        _in_flight[where, model] = _in_flight.get((where, model), 0) + 1
        try:
            reply = await asyncio.wait_for(send(), timeout=max(1, time_left()))
        except asyncio.CancelledError:   # the student left; the provider has counted the request all the same
            record(where, model, purpose, ok=False, retry=attempt == 2, code="cancelled")
            raise
        except Exception as exc:
            status_code = _status(exc)
            headers = getattr(getattr(exc, "response", None), "headers", None) or {}
            record(where, model, purpose, ok=False, retry=attempt == 2, code=str(status_code or type(exc).__name__), remaining=headers.get("x-ratelimit-remaining-requests"))
            wait = _retry_after(exc) if status_code == 429 else 1.0
            again = attempt == 1 and (status_code == 429 or (status_code or 0) >= 500) and wait < min(65, time_left() - 5)
            if again:
                usage["waited_s"] = round(usage.get("waited_s", 0) + wait, 1)
                await asyncio.sleep(wait)
                continue
            if status_code == 429:
                raise RateLimited("provider limit reached") from exc
            raise
        finally:
            _in_flight[where, model] -= 1
        counted, meta = getattr(reply, "usage_metadata", None) or {}, getattr(reply, "response_metadata", None) or {}
        tokens_in, tokens_out = counted.get("input_tokens") or 0, counted.get("output_tokens") or 0
        usage["tokens_in"], usage["tokens_out"] = usage.get("tokens_in", 0) + tokens_in, usage.get("tokens_out", 0) + tokens_out
        record(where, model, purpose, ok=True, tokens_in=tokens_in, tokens_out=tokens_out, retry=attempt == 2,
               remaining=(meta.get("headers") or {}).get("x-ratelimit-remaining-requests"))
        return reply
