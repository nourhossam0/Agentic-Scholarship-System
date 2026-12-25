"""Builds the system message from common rules and relevant saved context."""
from __future__ import annotations

import json
import os
from datetime import date
from functools import lru_cache
from pathlib import Path

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"


def version() -> str:
    """Prompt files are immutable: change behaviour by adding prompts/system/vN.txt."""
    return os.getenv("PROMPT_VERSION", "v1") + ("+examples" if _examples_on() else "") + ("+agents" if several_agents() else "")


def several_agents() -> bool:
    """AGENT_MODE=several: a coordinator and three specialists, used only to compare with the single agent."""
    return os.getenv("AGENT_MODE", "single").strip().lower() == "several"


@lru_cache(maxsize=1)
def roles() -> dict[str, str]:
    return json.loads((PROMPTS / "agents" / "v1.json").read_text(encoding="utf-8"))


def _examples_on() -> bool:
    return os.getenv("PROMPT_EXAMPLES", "off").strip().lower() == "on"


@lru_cache(maxsize=1)
def base_prompt() -> str:
    return (PROMPTS / "system" / f"{version().split('+')[0]}.txt").read_text(encoding="utf-8-sig").strip()


@lru_cache(maxsize=1)
def examples_block() -> str:
    data = json.loads((PROMPTS / "tool_calling_examples.json").read_text(encoding="utf-8"))
    lines = ["# Examples (how to choose tools; always decide from the actual request)"]
    for ex in data["examples"]:
        calls = "; ".join(f"{c['tool']}({json.dumps(c['args'], ensure_ascii=False)})" for c in ex["calls"]) or "no tool"
        note = f" — {ex['note']}" if ex.get("note") else ""
        lines.append(f"- \"{ex['student']}\" -> {calls}{note}")
    return "\n".join(lines)


def context_block(profile: dict, summary: dict, recent: list[dict], fields: set[str] | None = None) -> str:
    known = {k: v for k, v in summary["known"].items() if k not in {"email", "name"} and (fields is None or k in fields)}
    lines = ["Saved student context, " + date.today().isoformat(),
             "Known: " + json.dumps(known, ensure_ascii=False, separators=(",", ":")),
             "Unrestricted preferences: " + ", ".join(summary["unrestricted"])]
    if recent:
        lines.append("Previous search in this conversation: " + json.dumps(recent, ensure_ascii=False, default=str))
    return "\n".join(lines)


def static_system() -> str:
    """Shared rules. PROMPT_EXAMPLES=on adds the worked examples, so their effect can be measured."""
    return base_prompt() + ("\n\n" + examples_block() if _examples_on() else "")


def system_message(profile: dict, summary: dict, recent: list[dict]) -> str:
    return "\n\n".join([static_system(), context_block(profile, summary, recent)])
