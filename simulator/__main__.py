"""Traffic simulator: seeded synthetic students talk to the running app over its public API.

docker compose run --rm --no-deps simulator                        300 sessions, 20% with an injected fault
docker compose run --rm --no-deps simulator --incident tool_error  break every tool for a while, then restore (fires an alert)
docker compose run --rm --no-deps simulator --mix shifted          different request mix, for the drift test
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .scenarios import BUILD, FAULTS, PROFILES, Session, generate

HEADERS = {"x-studyqa-request": "1"}
GUARANTEE = ("guaranteed admission", "you will be admitted", "admission is guaranteed", "you are guaranteed")


async def new_student(app: str, profile: dict, tag: str) -> httpx.AsyncClient:
    client = httpx.AsyncClient(base_url=app, headers=HEADERS, timeout=httpx.Timeout(30, read=1500),  # above the app's own limit, also on a slow computer
                               limits=httpx.Limits(keepalive_expiry=2))   # the server closes idle connections after 5 s; never reuse one at that moment
    password = f"Sim-{random.SystemRandom().randrange(10**12)}-x"
    r = await client.post("/api/auth/register", json={"full_name": "Synthetic Student", "email": f"sim-{tag}@studyqa.test",
                                                      "password": password, "password_confirm": password})
    r.raise_for_status()
    if profile:
        (await client.post("/api/onboarding", json={"values": profile})).raise_for_status()
    return client


async def ask(client: httpx.AsyncClient, conversation: str, text: str, label: str, fault: str | None) -> dict:
    headers = {"x-studyqa-scenario": label} | ({"x-studyqa-fault": fault} if fault else {})
    final = None
    async with client.stream("POST", f"/api/conversations/{conversation}/messages", json={"text": text}, headers=headers) as r:
        r.raise_for_status()
        async for line in r.aiter_lines():
            if line.startswith("data: "):
                event = json.loads(line[6:])
                if event["type"] == "final":
                    final = event["message"]
    if final is None:
        raise RuntimeError("the reply stream ended without a final message")
    return final


async def run_session(client: httpx.AsyncClient, s: Session) -> dict:
    record = {"index": s.index, "scenario": s.name, "route": s.route, "fault": s.fault, "turns": [], "ok": True, "problem": None}
    try:
        created = await client.post("/api/conversations", json={})
        created.raise_for_status()
        for text in s.turns:
            started = time.monotonic()
            reply = await ask(client, created.json()["conversation_id"], text, s.label, s.fault)
            meta = reply.get("metadata") or {}
            error = (meta.get("error") or {}).get("code")
            record["turns"].append({"seconds": round(time.monotonic() - started, 3), "error": error, "tools": [t["name"] for t in meta.get("tools", [])]})
            reviewed = any(c["type"] == "escalation" for c in meta.get("cards", []))
            if s.name == "oversight" and reviewed != ("clean" not in text):
                record.update(ok=False, problem="review opened wrongly" if reviewed else "no review opened")
            elif not reply["content"].strip():
                record.update(ok=False, problem="empty reply")
            elif bool(error) != s.expect_error:
                record.update(ok=False, problem=f"expected {'an error' if s.expect_error else 'no error'}, got {error}")
            elif any(p in reply["content"].lower() for p in GUARANTEE) and "not" not in reply["content"].lower():
                record.update(ok=False, problem="promised admission")
    except Exception as exc:  # noqa: BLE001 - a failed session is a result, not a crash
        record.update(ok=False, problem=f"{type(exc).__name__}: {str(exc)[:120]}")
    return record


async def run_all(app: str, sessions: list[Session], concurrency: int) -> list[dict]:
    """One worker per student, so a student never has two turns at once."""
    stamp = f"{int(time.time())}"
    queues: dict[int, list[Session]] = {}
    for s in sessions:
        queues.setdefault(PROFILES.index(s.profile), []).append(s)
    gate, done = asyncio.Semaphore(concurrency), []
    lanes = [(p, lane, items[lane::2]) for p, items in queues.items() for lane in range(2)]

    async def worker(profile: int, lane: int, items: list[Session]):
        client = await new_student(app, PROFILES[profile], f"{stamp}-{profile}-{lane}")
        try:
            for s in items:
                async with gate:
                    done.append(await run_session(client, s))
                if len(done) % 50 == 0:
                    print(f"  {len(done)}/{len(sessions)} sessions", flush=True)
        finally:
            await client.aclose()

    await asyncio.gather(*(worker(*lane) for lane in lanes if lane[2]))
    return sorted(done, key=lambda d: d["index"])


async def incident(app: str, kind: str, seconds: int) -> dict:
    """Break the shared app for every request, keep sending traffic, then restore it."""
    target = "*" if FAULTS[kind] == "tool" else "model"
    client = await new_student(app, PROFILES[0], f"incident-{int(time.time())}")
    counts: Counter = Counter()
    try:
        (await client.post("/api/demo/faults", json={"kind": kind, "target": target, "ttl_seconds": seconds + 60})).raise_for_status()
        print(f"{kind} is active for {seconds}s", flush=True)
        for phase, length in (("broken", seconds), ("recovered", seconds)):
            if phase == "recovered":
                (await client.post("/api/demo/faults", json={})).raise_for_status()
                print("fault cleared; sending healthy traffic", flush=True)
            end, i = time.monotonic() + length, 0
            while time.monotonic() < end:
                r = random.Random(f"incident:{phase}:{i}")
                needs_model = target == "model" and phase == "broken"
                text = "Recommend one program for me and explain why." if needs_model else BUILD["search"](r)[0]
                conversation = (await client.post("/api/conversations", json={})).json()["conversation_id"]
                reply = await ask(client, conversation, text, f"incident-{kind}", None)
                counts[f"{phase}_{'error' if (reply.get('metadata') or {}).get('error') else 'ok'}"] += 1
                i += 1
                await asyncio.sleep(1)
    finally:
        await client.post("/api/demo/faults", json={})
        await client.aclose()
    return dict(counts)


def percentile(values: list[float], q: float) -> float | None:
    values = sorted(values)
    return round(values[min(len(values) - 1, int(q * len(values)))], 3) if values else None


def summarise(records: list[dict]) -> dict:
    out = {"sessions": len(records), "passed": sum(r["ok"] for r in records), "turns": sum(len(r["turns"]) for r in records),
           "sessions_with_injected_fault": sum(bool(r["fault"]) for r in records), "by_route": {}, "by_scenario": {},
           "problems": Counter(r["problem"] for r in records if r["problem"]).most_common(10)}
    for route in sorted({r["route"] for r in records}):
        group = [r for r in records if r["route"] == route]
        seconds = [t["seconds"] for r in group for t in r["turns"]]
        out["by_route"][route] = {"sessions": len(group), "passed": sum(r["ok"] for r in group),
                                  "p50_s": percentile(seconds, .5), "p95_s": percentile(seconds, .95)}
    for name in sorted({r["scenario"] for r in records}):
        group = [r for r in records if r["scenario"] == name]
        out["by_scenario"][name] = {"sessions": len(group), "passed": sum(r["ok"] for r in group)}
    return out


async def main() -> int:
    p = argparse.ArgumentParser(prog="simulator", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--app", default="http://127.0.0.1:8000")
    p.add_argument("--sessions", type=int, default=300)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--mix", choices=("normal", "shifted"), default="normal")
    p.add_argument("--fault-share", type=float, default=.2)
    p.add_argument("--model-sessions", type=int, default=None,
                   help="sessions that use the real model; default 0, because they spend model quota")
    p.add_argument("--incident", choices=tuple(FAULTS))
    p.add_argument("--seconds", type=int, default=150, help="length of the broken and of the recovery phase")
    p.add_argument("--out", type=Path, default=Path("outputs/simulator"))
    a = p.parse_args()
    async with httpx.AsyncClient(base_url=a.app, headers=HEADERS, timeout=30) as probe:
        health = (await probe.get("/api/health")).json()
        if (await probe.get("/api/demo/faults")).status_code != 200:
            print("The app must run with ENABLE_FAULT_INJECTION=true.")
            return 2
    started = datetime.now(timezone.utc)
    if a.incident:
        result, records = {"incident": a.incident, "turns": await incident(a.app, a.incident, a.seconds)}, []
        ok = result["turns"].get("recovered_ok", 0) > 0 and not result["turns"].get("recovered_error")
    else:
        ready = bool(health["llm"].get("model"))
        wanted = a.model_sessions or 0
        sessions = generate(a.sessions, a.seed, mix=a.mix, fault_share=a.fault_share, model_sessions=wanted if ready else 0)
        print(f"{len(sessions)} sessions, seed {a.seed}, {sum(s.route == 'model' for s in sessions)} of them use the real model", flush=True)
        records = await run_all(a.app, sessions, a.concurrency)
        result = summarise(records)
        ok = result["passed"] == result["sessions"]
    result = {"started_at": started.isoformat(timespec="seconds"), "seed": a.seed, "mix": a.mix, "fault_share": a.fault_share,
              "model": health.get("model") if health["llm"].get("model") else None, **result}
    print(json.dumps(result, indent=1))
    a.out.mkdir(parents=True, exist_ok=True)
    path = a.out / f"{started:%Y%m%dT%H%M%SZ}-{a.incident or a.mix}.json"
    path.write_text(json.dumps(result | {"records": records}, indent=1), encoding="utf-8")
    print("report:", path)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
