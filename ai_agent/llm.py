"""Chat model: a hosted OpenAI-compatible endpoint, or Qwen3 through local Ollama."""
from __future__ import annotations

import re
import time

import httpx
from langchain_ollama import ChatOllama

from .config import AgentSettings

_THINK = re.compile(r"<think>.*?</think>", re.S)


class LLMUnavailable(RuntimeError):
    pass


def build_llm(s: AgentSettings):
    if s.hosted:
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=s.llm_model, base_url=s.llm_base_url or None, api_key=s.llm_api_key, temperature=s.temperature,
                          max_tokens=s.num_predict, timeout=min(60, s.llm_timeout_s), max_retries=0, include_response_headers=True)   # quota.py retries, so that every attempt is counted
    # Low temperature for reliable tool calls; thinking off (non-thinking mode is faster and
    # Qwen3 still calls tools well); the seed is fixed unless OLLAMA_SEED=random.
    return ChatOllama(model=s.ollama_model, base_url=s.ollama_base_url, temperature=s.temperature, top_p=s.top_p,
                      top_k=20, num_ctx=s.num_ctx, num_predict=s.num_predict, keep_alive=s.keep_alive, reasoning=False,
                      seed=s.seed, client_kwargs={"timeout": s.llm_timeout_s})


def clean(text: str | None) -> str:
    return _THINK.sub("", text or "").replace("<think>", "").replace("</think>", "").strip()


_hosted_health: dict[str, tuple[float, dict]] = {}


async def _check_hosted(s: AgentSettings) -> dict:
    """Reachability and key check, cached so container health checks do not spend quota."""
    key = f"{s.llm_base_url}|{s.llm_model}"
    cached = _hosted_health.get(key)
    if cached and time.monotonic() - cached[0] < 60:
        return cached[1]
    base = (s.llm_base_url or "https://api.openai.com/v1").rstrip("/")
    message = None
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(f"{base}/models", headers={"Authorization": f"Bearer {s.llm_api_key}"})
        if r.status_code in (401, 403):
            message = "The hosted model rejected the API key."
        elif r.status_code >= 500:
            message = f"The hosted model endpoint returned HTTP {r.status_code}."
    except httpx.HTTPError:
        message = "The hosted model endpoint is not reachable."
    result = {"provider": "hosted", "ollama": False, "model": message is None, "message": message}
    _hosted_health[key] = (time.monotonic(), result)
    return result


async def health(s: AgentSettings) -> dict:
    """Is the configured model usable?"""
    if s.hosted:
        return await _check_hosted(s)
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            tags = (await c.get(f"{s.ollama_base_url}/api/tags")).json()
    except Exception:
        return {"ollama": False, "model": False, "message": f"Ollama is not reachable at {s.ollama_base_url}."}
    names = {m.get("name", "").split(":latest")[0] for m in tags.get("models", [])} | {m.get("name", "") for m in tags.get("models", [])}
    ok = s.ollama_model in names
    return {"ollama": True, "model": ok, "message": None if ok else f"Model '{s.ollama_model}' is not installed in Ollama."}
