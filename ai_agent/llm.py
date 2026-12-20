"""Qwen3 through Ollama (langchain-ollama)."""
from __future__ import annotations

import re

import httpx
from langchain_ollama import ChatOllama

from .config import AgentSettings

_THINK = re.compile(r"<think>.*?</think>", re.S)


class LLMUnavailable(RuntimeError):
    pass


def build_llm(s: AgentSettings) -> ChatOllama:
    # Low temperature for reliable tool calls; thinking off (non-thinking mode is faster and
    # Qwen3 still calls tools well); fixed seed for repeatable evaluations.
    return ChatOllama(model=s.ollama_model, base_url=s.ollama_base_url, temperature=s.temperature, top_p=s.top_p,
                      top_k=20, num_ctx=s.num_ctx, num_predict=s.num_predict, keep_alive=s.keep_alive, reasoning=False,
                      seed=7, client_kwargs={"timeout": s.llm_timeout_s})


def clean(text: str | None) -> str:
    return _THINK.sub("", text or "").replace("<think>", "").replace("</think>", "").strip()


async def health(s: AgentSettings) -> dict:
    """Is Ollama running and is the configured model present?"""
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            tags = (await c.get(f"{s.ollama_base_url}/api/tags")).json()
    except Exception:
        return {"ollama": False, "model": False, "message": f"Ollama is not reachable at {s.ollama_base_url}."}
    names = {m.get("name", "").split(":latest")[0] for m in tags.get("models", [])} | {m.get("name", "") for m in tags.get("models", [])}
    ok = s.ollama_model in names
    return {"ollama": True, "model": ok, "message": None if ok else f"Model '{s.ollama_model}' is not installed in Ollama."}
