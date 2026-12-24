"""python -m evals.usage        requests and tokens used in the last 24 hours, per model and purpose, and what is left"""
from __future__ import annotations

import json
import time
from collections import Counter

import mcp_server.config  # noqa: F401 - loads .env

from ai_agent import quota


def report() -> list[dict]:
    recent = [r for r in quota.entries() if r["at"] > time.time() - quota.DAY]
    out = []
    for where, model in sorted({(r["provider"], r["model"]) for r in recent}):
        rows = [r for r in recent if (r["provider"], r["model"]) == (where, model)]
        out.append({"provider": where, "model": model, "by_purpose": dict(Counter(r["purpose"] for r in rows)), "failed": sum(not r["ok"] for r in rows),
                    "retries": sum(r["retry"] for r in rows), "tokens_in": sum(r["tokens_in"] for r in rows), "tokens_out": sum(r["tokens_out"] for r in rows)}
                   | ({} if where == "ollama" else {"limit": quota.state(where, model)}))
    return out


if __name__ == "__main__":
    print(json.dumps(report(), indent=1) if report() else "No request to a model in the last 24 hours.")
