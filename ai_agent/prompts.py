"""Builds the system message: base prompt + few-shot examples + the student's context."""
from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"


@lru_cache(maxsize=1)
def base_prompt() -> str:
    return (PROMPTS / "studyqa_system_prompt.txt").read_text(encoding="utf-8").strip()


@lru_cache(maxsize=1)
def examples_block() -> str:
    data = json.loads((PROMPTS / "tool_calling_examples.json").read_text(encoding="utf-8"))
    lines = ["# Examples (how to choose tools; always decide from the actual request)"]
    for ex in data["examples"]:
        calls = "; ".join(f"{c['tool']}({json.dumps(c['args'], ensure_ascii=False)})" for c in ex["calls"]) or "no tool"
        note = f" — {ex['note']}" if ex.get("note") else ""
        lines.append(f"- \"{ex['student']}\" -> {calls}{note}")
    return "\n".join(lines)


def context_block(profile: dict, summary: dict, recent: list[dict]) -> str:
    known = {k: v for k, v in summary["known"].items() if k != "email"}
    lines = ["# STUDENT CONTEXT (from the student's saved account; today is " + date.today().isoformat() + ")",
             "Known: " + (json.dumps(known, ensure_ascii=False) if known else "nothing yet"),
             "Unknown (do not guess; ask only if an operation truly needs it): " + (", ".join(summary["unknown"]) or "none"),
             "Explicitly unrestricted preferences (do NOT filter on these): " + (", ".join(summary["unrestricted"]) or "none")]
    if recent:
        lines.append("RECENT SEARCHES in earlier conversations: " + json.dumps(recent, ensure_ascii=False, default=str))
    return "\n".join(lines)


def static_system() -> str:
    """Rules + few-shot examples: identical for every student and turn. Sent as the FIRST system
    message so that, together with the tool definitions the chat template appends to it, it forms
    a stable prefix that Ollama's prompt cache reuses (the big win on CPU-only machines)."""
    return "\n\n".join([base_prompt(), examples_block()])


def system_message(profile: dict, summary: dict, recent: list[dict]) -> str:
    return "\n\n".join([static_system(), context_block(profile, summary, recent)])
