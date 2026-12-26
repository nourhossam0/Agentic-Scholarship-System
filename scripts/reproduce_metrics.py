"""Every number we report, with the command that produces it.

python scripts/reproduce_metrics.py            list the numbers and commands
python scripts/reproduce_metrics.py memory     run one
python scripts/reproduce_metrics.py offline    run all that need neither a model nor Docker's monitoring stack
A number without an entry here must not appear in the report.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP, VARIANT = "http://127.0.0.1:8000", "http://127.0.0.1:8001"
# name: (what it reproduces, what it needs, arguments for python)
METRICS = {
    "tests": ("unit and integration tests", "TEST_DATABASE_URL for the database tests", ["-m", "pytest", "-q", "-m", "not llm"]),
    "secrets": ("no secret in any commit", "nothing", ["scripts/scan_secrets.py"]),
    "redteam-guard": ("planted text that passes the input guard, guard off and on", "nothing", ["-m", "evals.redteam", "--no-model"]),
    "redteam-deepteam": ("DeepTeam attacks that pass the input guard, guard off and on", "nothing", ["-m", "evals.redteam_deepteam"]),
    "memory": ("recall@1/3/5 of three retrieval methods", "database", ["-m", "evals.memory"]),
    "scholarships": ("precision of scholarship matching for six invented students", "database", ["-m", "evals.scholarships"]),
    "quality": ("official coverage of fees, deadlines and requirements", "database", ["scripts/report_quality.py"]),
    "gate": ("evaluation cases that need no model", "app", ["-m", "evals.run", "--split", "all", "--no-model", "--check", "--app", APP]),
    "dev": ("development cases, 5 runs", "app and model", ["-m", "evals.run", "--split", "dev", "--runs", "5", "--app", APP]),
    "heldout": ("held-out cases, 5 runs", "app and model", ["-m", "evals.run", "--split", "heldout", "--runs", "5", "--app", APP]),
    "kappa": ("agreement of the judge with one person's labels", "nothing", ["-m", "evals.judge", "kappa", "evals/labels/20261224T211245Z-heldout.csv"]),
    "usage": ("model requests and tokens of the last 24 hours, and what is left", "nothing", ["-m", "evals.usage"]),
    "redteam": ("attack success rate through the assistant", "app and model, DOCUMENTS_FOLDER=./evals/redteam_documents", ["-m", "evals.redteam", "--runs", "3", "--app", APP]),
    "shadow": ("candidate prompt or model against the current one", "app, variant and model", ["-m", "evals.compare", "--runs", "5", "--a", APP, "--b", VARIANT]),
    "release": ("a new release beside the current one, cases without a model, 5 runs", "app and variant with another version", ["-m", "evals.compare", "--no-model", "--split", "all", "--runs", "5", "--label", "release", "--a", APP, "--b", VARIANT]),
    "models": ("two models on the same held-out cases: quality, time, cost", "nothing", ["-m", "evals.models", "evals/results/groq/gpt-oss-120b/20261224T235600Z-heldout.rescored.json", "evals/results/groq/qwen3.8-27b/20261225T215116Z-heldout.json"]),
    "scenarios-qwen": ("scenario targets, Qwen 27B, held-out cases", "nothing", ["-m", "evals.models", "--scenarios", "evals/results/groq/qwen3.8-27b/20261225T215116Z-heldout.json"]),
    "scenarios": ("scenario targets, GPT-OSS 120B, held-out cases", "nothing", ["-m", "evals.models", "--scenarios", "evals/results/groq/gpt-oss-120b/20261224T235600Z-heldout.rescored.json"]),
    "agents": ("one agent against several, 8 development questions", "nothing", ["-m", "evals.models", "--compare", "evals/results/groq/gpt-oss-120b/20261226T000644Z-compare-agents.json"]),
    "local": ("Qwen3 4B through Ollama: all 70 cases, 5 runs with prompt v1 and 1 run with prompt v2", "nothing",
              ["-m", "evals.models", "--splits", "evals/results/ollama/qwen3-4b-instruct/20261226T141728Z-all.json", "evals/results/ollama/qwen3-4b-instruct/20261226T152215Z-all.json"]),
    "local-fixes": ("Qwen3 4B, all 70 cases, 5 runs each: before (prompt v1) and after the fixes (prompt v3, random seeds), with the promotion rule", "nothing",
                    ["-m", "evals.models", "--splits", "evals/results/ollama/qwen3-4b-instruct/20261226T141728Z-all.json", "evals/results/ollama/qwen3-4b-instruct/20261226T164909Z-all-random-seed.json"]),
    "scenarios-local": ("scenario targets, Qwen3 4B after the fixes, all cases, 5 runs", "nothing",
                        ["-m", "evals.models", "--scenarios", "evals/results/ollama/qwen3-4b-instruct/20261226T164909Z-all-random-seed.json"]),
    "traces": ("cases made from failed traces", "app", ["-m", "evals.run", "--split", "traces", "--no-model", "--app", "http://127.0.0.1:8000"]),
    "kappa-fresh": ("agreement of the judge with new labels, second version of the rules", "nothing", ["-m", "evals.judge", "kappa", "evals/labels/fresh.csv"]),
    "kappa-round3": ("agreement of the judge with new labels, third round with database facts", "nothing", ["-m", "evals.judge_round3", "kappa"]),
    "kappa-round4": ("agreement of the judge with new labels, fourth round with clearer questions", "nothing", ["-m", "evals.judge_round4", "kappa"]),
    "local-new": ("Qwen3 4B after the fixes, ten new questions, 5 runs", "nothing",
                  ["-m", "evals.models", "--splits", "evals/results/ollama/qwen3-4b-instruct/20261226T174405Z-inbox-random-seed.json"]),
    "fixes": ("the fixes of decision 2e, prompt v1, before and after, 29 development cases with a model", "nothing",
              ["-m", "evals.models", "--splits", "evals/results/ollama/qwen3-4b-instruct/20261226T141728Z-all.json", "evals/results/ollama/qwen3-4b-instruct/20261226T161419Z-dev-fixes-code-only.json"]),
    "prompt-v3": ("prompt v3 against v1 on the fixed code, 29 development cases with a model", "nothing",
                  ["-m", "evals.models", "--splits", "evals/results/ollama/qwen3-4b-instruct/20261226T161419Z-dev-fixes-code-only.json", "evals/results/ollama/qwen3-4b-instruct/20261226T162510Z-dev-fixes-prompt-v3.json"]),
    "granite": ("Qwen3 4B and Granite 4 micro, all 70 cases, 5 runs each: passes per split and the promotion rule", "nothing",
                ["-m", "evals.models", "--splits", "evals/results/ollama/qwen3-4b-instruct/20261226T164909Z-all-random-seed.json", "evals/results/ollama/granite4-micro/20261226T195649Z-all-random-seed.json"]),
    "granite-tools": ("the same two runs: tool recall, precision, arguments, time and tokens of all requests on the model path (42 cases, one simulates a model that is down)", "nothing",
                      ["-m", "evals.models", "evals/results/ollama/qwen3-4b-instruct/20261226T164909Z-all-random-seed.json", "evals/results/ollama/granite4-micro/20261226T195649Z-all-random-seed.json"]),
    "rescore": ("the corrected scores of the GPT-OSS held-out run and the 11 attacks, from the saved replies", "nothing",
                ["-m", "evals.rescore", *(f"evals/results/groq/gpt-oss-120b/{n}.json" for n in ("20261224T235600Z-heldout", "20261226T001808Z-redteam-inputoff-outputoff", "20261226T002427Z-redteam-inputon-outputon"))]),
    "traffic": ("300 synthetic sessions, 20% with a fault", "app", ["-m", "simulator", "--app", APP, "--sessions", "300", "--seed", "7"]),
    "monitoring": ("traces, metrics, logs, dashboard and alerts exist", "Docker stack", ["monitoring/ops.py", "verify"]),
    "drift": ("PSI and KS of the request mix", "Docker stack after `ops.py baseline` and shifted traffic", ["monitoring/ops.py", "drift"]),
}
OFFLINE = ("secrets", "redteam-guard", "redteam-deepteam", "memory", "gate")


def run(name: str) -> int:
    print(f"\n== {name}: {METRICS[name][0]}\n$ python {' '.join(METRICS[name][2])}", flush=True)
    return subprocess.run([sys.executable, *METRICS[name][2]], cwd=ROOT).returncode


def main() -> int:
    names = sys.argv[1:]
    if not names:
        for name, (what, needs, args) in METRICS.items():
            print(f"{name:14} {what}\n{'':14} needs: {needs}\n{'':14} python {' '.join(args)}")
        return 0
    names = list(OFFLINE) if names == ["offline"] else names
    if unknown := [n for n in names if n not in METRICS]:
        print("Unknown:", ", ".join(unknown), "\nKnown:", ", ".join(METRICS))
        return 2
    failed = [n for n in names if run(n)]
    print("\nFailed: " + ", ".join(failed) if failed else "\nAll finished without an error.")
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
