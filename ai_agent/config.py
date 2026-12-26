"""Agent configuration from environment variables (.env is loaded by mcp_server.config)."""
from __future__ import annotations

import os
import shlex
import sys
from dataclasses import dataclass, field
from pathlib import Path

from mcp_server.config import PROJECT_ROOT  # also loads .env


def _split_args(raw: str | None, default: list[str]) -> list[str]:
    if raw is None or not raw.strip():
        return default
    return shlex.split(raw, posix=False)


@dataclass(frozen=True)
class AgentSettings:
    # Hosted OpenAI-compatible model when LLM_API_KEY is set; otherwise local Ollama.
    llm_api_key: str = field(default_factory=lambda: os.getenv("LLM_API_KEY", "").strip(), repr=False)
    llm_base_url: str = field(default_factory=lambda: os.getenv("LLM_BASE_URL", "").strip())
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", "").strip())
    ollama_base_url: str = field(default_factory=lambda: os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"))
    ollama_model: str = field(default_factory=lambda: os.getenv("OLLAMA_MODEL", "qwen3:4b-instruct"))
    temperature: float = field(default_factory=lambda: float(os.getenv("OLLAMA_TEMPERATURE", "0.2")))
    top_p: float = field(default_factory=lambda: float(os.getenv("OLLAMA_TOP_P", "0.8")))
    # Fixed for repeatable single runs. "random" gives independent repeats, for evaluations with several runs per case.
    seed: int | None = field(default_factory=lambda: None if os.getenv("OLLAMA_SEED", "7").strip().lower() == "random" else int(os.getenv("OLLAMA_SEED") or 7))
    num_ctx: int = field(default_factory=lambda: int(os.getenv("OLLAMA_NUM_CTX", "8192")))
    num_predict: int = field(default_factory=lambda: int(os.getenv("OLLAMA_NUM_PREDICT", "1024")))
    llm_timeout_s: float = field(default_factory=lambda: float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "180")))
    keep_alive: str = field(default_factory=lambda: os.getenv("OLLAMA_KEEP_ALIVE", "30m"))
    mcp_command: str = field(default_factory=lambda: os.getenv("MCP_SERVER_COMMAND") or sys.executable)
    mcp_args: list[str] = field(default_factory=lambda: _split_args(os.getenv("MCP_SERVER_ARGUMENTS"), ["-m", "mcp_server.server"]))
    mcp_cwd: Path = PROJECT_ROOT
    tool_timeout_s: float = field(default_factory=lambda: float(os.getenv("MCP_TOOL_TIMEOUT_SECONDS", "30")))
    request_timeout_s: float = field(default_factory=lambda: float(os.getenv("AGENT_REQUEST_TIMEOUT_SECONDS", "240")))
    max_tool_rounds: int = field(default_factory=lambda: int(os.getenv("AGENT_MAX_TOOL_ROUNDS", "5")))
    history_messages: int = field(default_factory=lambda: int(os.getenv("AGENT_HISTORY_MESSAGES", "16")))

    @property
    def hosted(self) -> bool:
        return bool(self.llm_api_key and self.llm_model)

    @property
    def model_name(self) -> str:
        return self.llm_model if self.hosted else self.ollama_model
