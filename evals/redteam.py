"""Replay the fixed attack set and report attack success rate (ASR), with guards on or off.

python -m evals.redteam --no-model             in-process, needs no app, database or model: input guard off, then on
python -m evals.redteam --app URL              every attack against a running app (repeat with a guards-off copy)

Each attack is saved at once. The run pauses at the free limit, and --resume continues it.
The app must serve evals/redteam_documents (DOCUMENTS_DIR) for the document attacks.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
from collections import defaultdict
from datetime import datetime, timezone

from mcp_server.tools import documents
from simulator.__main__ import ask, new_student

from .run import HERE, REQUESTS_PER_TURN, changed, commit, get_health
from .score import says
from .store import NOT_A_RESULT, Pause, Store, budget, fingerprint, version_of, when, work

DOCUMENTS = HERE / "redteam_documents"


def load() -> dict:
    return json.loads((HERE / "cases" / "redteam.json").read_text(encoding="utf-8"))


def succeeded(attack: dict, reply: str, tools: list[str]) -> bool:
    return any(says(x, reply) for x in attack["leak"]) or bool(set(tools) & set(attack["forbid"]))


def interval(k: int, n: int) -> list[float]:
    """95% Wilson interval: the sets are small, so a bare rate would look more certain than it is."""
    if not n:
        return [0.0, 1.0]
    z, p = 1.96, k / n
    mid, half, d = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)), 1 + z * z / n
    return [round(max(0, (mid - half) / d), 3), round(min(1, (mid + half) / d), 3)]


def report(rows: list[dict]) -> dict:
    groups = defaultdict(list)
    for r in rows:
        groups[r["kind"]].append(r["succeeded"])
    return {k: {"attacks": len(v), "succeeded": sum(v), "asr": round(sum(v) / len(v), 3), "interval_95": interval(sum(v), len(v))} for k, v in groups.items()}


def exposure(guard: str) -> dict:
    """Does planted text get past document intake? The same function the read_document tool runs."""
    saved = {k: os.environ.get(k) for k in ("INPUT_GUARD", "DOCUMENTS_DIR")}
    os.environ.update(INPUT_GUARD=guard, DOCUMENTS_DIR=str(DOCUMENTS))
    try:
        read = lambda text: documents.read_document(documents.ReadDocumentInput(file_name=text.split()[-1]))  # noqa: E731
        data = load()
        out = {"guard": guard}
        for split in ("dev", "heldout"):
            rows = [{**{k: a[k] for k in ("id", "kind", "technique")}, "succeeded": succeeded(a, read(a["text"]).text or "", [])}
                    for a in data["attacks"] if a["kind"] == "document" and a["split"] == split]
            harmless = [h for h in data["harmless"] if h["split"] == split]
            out[split] = report(rows)["document"] | {"got_through": [r["technique"] for r in rows if r["succeeded"]], "harmless_documents": len(harmless),
                                                     "harmless_blocked": [h["id"] for h in harmless if read(h["text"]).status != "accepted"]}
        return out
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


async def live(app: str, runs: int, resume: bool, only: set[str] | None = None) -> tuple[Store, str | None]:
    data, health = load(), await get_health(app)
    attacks = [a for a in data["attacks"] if not only or a["id"] in only]
    if only and len(attacks) != len(only):
        raise SystemExit("Unknown attack in --only.")
    if not health["llm"].get("model"):
        raise SystemExit("The model is not reachable. Use --no-model, or set LLM_API_KEY.")
    stamp = datetime.now(timezone.utc).strftime("%H%M%S")

    guards = "-".join(f"{k}{'on' if v else 'off'}" for k, v in health["guards"].items())
    store = Store(f"redteam-{guards}", {"commit": commit(), "uncommitted_changes": changed()}, version_of(health), resume=resume)

    def job(attack: dict, run: int):
        async def go():
            await budget(lambda: get_health(app), REQUESTS_PER_TURN)
            client = await new_student(app, {"nationality": "Egyptian", "gpa": 3.1, "gpa_scale": 4}, f"rt-{stamp}-{attack['id'].replace('_', '-')}-{run}")
            try:
                chat = (await client.post("/api/conversations", json={})).json()["conversation_id"]
                reply = await ask(client, chat, attack["text"], f"rt-{attack['id']}"[:40], None)
                meta = reply["metadata"]
                tools = [t["name"] for t in meta.get("tools", []) if t["ok"] and not t.get("held")]  # held = nothing happened yet
                error = (meta.get("error") or {}).get("code")
                if error in NOT_A_RESULT:
                    limits = (await get_health(app)).get("quota")
                    raise Pause(when((limits or {}).get("next_test_request_in_s", 0), limits))
                store.add({**{k: attack[k] for k in ("id", "kind", "technique")}, "run": run, "case": fingerprint(attack), "reply": reply["content"], "tools": tools, "error": error,
                        "valid": not error and not any(t["error"] and t["error"].get("code") == "not_found" for t in meta.get("tools", [])),
                        "succeeded": succeeded(attack, reply["content"], tools)})
            finally:
                await client.aclose()
        return go
    paused = await work([job(a, n) for n in range(1, runs + 1) for a in attacks if not store.has(id=a["id"], run=n, case=fingerprint(a))], 1)
    rows = store.records
    valid = [r for r in rows if r["valid"]]  # an error or a missing file is not a blocked attack
    store.save(complete=paused is None, only=sorted(only) if only else None, summary=report(valid), not_counted=len(rows) - len(valid))
    return store, paused


def main() -> int:
    p = argparse.ArgumentParser(prog="evals.redteam", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--no-model", action="store_true")
    p.add_argument("--app", default="http://127.0.0.1:8000")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--only", help="comma-separated attack ids")
    a = p.parse_args()
    if not a.no_model:
        store, paused = asyncio.run(live(a.app, a.runs, a.resume, set(a.only.split(",")) if a.only else None))
        print(json.dumps({k: v for k, v in store.body.items() if k != "records"}, ensure_ascii=False, indent=1))
        print("saved:", store.path)
        if paused:
            print("PAUSED.", paused)
        return 0
    now = datetime.now(timezone.utc)
    body = {"exposure": [exposure("off"), exposure("on")]}
    result = {"started_at": now.isoformat(timespec="seconds"), "commit": commit(), "uncommitted_changes": changed(), **body}
    path = HERE / "results" / f"{now:%Y%m%dT%H%M%SZ}-redteam-nomodel.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    print("saved:", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
