"""Make a copy of the committed code for another computer: no Git history, no keys, no private data.

python scripts/make_package.py            writes outputs/package/studyqa-<commit>.zip
python scripts/make_package.py --submit   the same without the Ollama settings, in outputs/submission/
The first copy uses Ollama on that computer. Its .env holds settings only, never a key.
"""
from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = """# Settings for the evaluation with Ollama. This file contains no key and needs none.
LLM_API_KEY=
OLLAMA_MODEL=qwen3:4b-instruct
AGENT_REQUEST_TIMEOUT_SECONDS=900
COMPOSE_OLLAMA_TIMEOUT=880
"""
FORBIDDEN = ("backups/", "outputs/", ".git/")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def main() -> int:
    if git("status", "--porcelain", "--untracked-files=no"):
        print("Commit your changes first: the package contains the last commit only.")
        return 1
    commit = git("rev-parse", "--short", "HEAD")
    submit = "--submit" in sys.argv[1:]
    path = ROOT / "outputs" / ("submission" if submit else "package") / f"studyqa-{commit}.zip"
    path.parent.mkdir(parents=True, exist_ok=True)
    git("archive", "--format=zip", "--prefix=studyqa/", "-o", str(path), "HEAD")
    with zipfile.ZipFile(path, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr("studyqa/evals/VERSION", commit)
        if not submit:
            z.writestr("studyqa/.env", SETTINGS)
        names = [n.removeprefix("studyqa/") for n in z.namelist()]
        bad = [n for n in names if n.startswith(FORBIDDEN) or (n.split("/")[-1].startswith(".env") and n not in (".env", ".env.example"))]
    if bad:
        path.unlink()
        print("Not written. It would contain private files:", bad)
        return 1
    print(f"saved: {path} ({path.stat().st_size / 2**20:.1f} MB, {len(names)} files, commit {commit})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
