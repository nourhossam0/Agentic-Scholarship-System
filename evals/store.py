"""One result file per run, saved after every case, so that a stop or a used-up limit loses nothing.

evals/results/{provider}/{model}/        runs that used a language model
evals/results/                           runs that did not
A resumed run continues the newest file only if provider, model, prompt, guards, code and data are all the same.
Inside it a case is skipped only if its content is unchanged and it has a real result; limit and runner errors are repeated.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import platform
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"
NOT_A_RESULT = {"runner_error", "quota_paused", "rate_limited", "llm_unavailable"}
SAME = ("provider", "model", "prompt_version", "guards", "code", "data")


class Pause(RuntimeError):
    """Stop here without an error; the run continues later with --resume."""


def version_of(health: dict, *, no_model: bool = False) -> dict:
    return {k: None if no_model and k in ("provider", "model") else health.get(k) for k in SAME}


def slug(text: str | None) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", (text or "unknown").split("/")[-1].lower()).strip("-")


def fingerprint(case: dict) -> str:
    return hashlib.sha256(json.dumps(case, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def machine() -> dict:
    memory = None
    try:
        if os.name == "nt":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), *((n, ctypes.c_ulonglong) for n in ("total", "free", "a", "b", "c", "d", "e"))]
            s = Status(length=ctypes.sizeof(Status))
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
            memory = s.total
        else:
            memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (OSError, ValueError, AttributeError):
        pass
    return {"system": platform.system(), "processor": platform.machine(), "threads": os.cpu_count(), "in_docker": Path("/.dockerenv").exists(), "memory_gb": round(memory / 2**30, 1) if memory else None}


class Store:
    def __init__(self, kind: str, meta: dict, version: dict, *, resume: bool = False, root: Path | None = None):
        root = root or RESULTS
        folder = root / slug(version["provider"]) / slug(version["model"]) if version.get("model") else root
        folder.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        self.path, n = folder / f"{now:%Y%m%dT%H%M%SZ}-{kind}.json", 1
        while self.path.exists():   # never write over another run
            n += 1
            self.path = folder / f"{now:%Y%m%dT%H%M%SZ}.{n}-{kind}.json"
        self.body = {"started_at": now.isoformat(timespec="seconds"), "complete": False, **version, "machine": machine(), **meta, "records": []}
        if resume:
            for old in sorted(folder.glob(f"*-{kind}.json"), reverse=True):
                body = json.loads(old.read_text(encoding="utf-8"))
                if all(body.get(k) == version.get(k) for k in SAME):
                    self.path = old
                    self.body = body | {"records": [r for r in body["records"] if (r.get("error") or {}).get("code") not in NOT_A_RESULT]}
                    break

    @property
    def records(self) -> list[dict]:
        return self.body["records"]

    def has(self, **key) -> bool:
        return any(all(r.get(k) == v for k, v in key.items()) for r in self.records)

    def add(self, record: dict) -> None:
        self.records.append(record)
        self.save()

    def save(self, **more) -> None:
        self.body |= more
        part = self.path.with_suffix(".tmp")
        part.write_text(json.dumps(self.body, ensure_ascii=False, indent=1), encoding="utf-8")
        for attempt in range(5):   # Windows refuses for a moment when a virus scanner has the file open
            try:
                return os.replace(part, self.path)
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.2)


async def budget(probe, requests: int) -> None:
    """Pause before a case that the test share of the limit cannot finish. `probe` reads the app's health."""
    limits = (await probe()).get("quota")
    if limits and limits["left_for_tests"] < requests:
        raise Pause(when(limits["next_test_request_in_s"], limits))


def when(seconds: int, limits: dict | None = None) -> str:
    used = f"{limits['requests_used']} of {limits['requests_limit']} requests used in 24 hours, {limits['left_for_tests']} left for tests. " if limits else ""
    if not seconds:
        return used + "Not enough left for a whole case. Continue later with --resume."
    return used + f"Continue after {datetime.now() + timedelta(seconds=seconds):%a %H:%M} with the same command and --resume."


async def work(jobs: list, concurrency: int) -> str | None:
    """Run the jobs (functions that return a coroutine) in order. Returns the reason when the run was paused."""
    queue, reason = list(reversed(jobs)), []

    async def worker():
        while queue and not reason:
            job = queue.pop()
            try:
                await job()
            except Pause as exc:
                reason.append(str(exc))
    await asyncio.gather(*(worker() for _ in range(concurrency)))
    return reason[0] if reason else None
