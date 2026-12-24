"""Look for credentials in every version of every file in Git history. Prints the place, never the value."""
from __future__ import annotations

import re
import subprocess
import sys

PATTERNS = {
    "private key": r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY",
    "provider key": r"\b(?:sk-[A-Za-z0-9_-]{20,}|gsk_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{35}|hf_[A-Za-z]{30,}|AKIA[0-9A-Z]{16}|csk-[A-Za-z0-9]{20,})\b",
    "github token": r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b",
    "assigned secret": r"(?i)\b(?:api_key|secret_key|password|passwd|token)\b[\"']?\s*[:=]\s*[\"']?(?=[^\s\"']*\d)[A-Za-z0-9+/_-]{24,}",
    "database url": r"(?i)\bpostgres(?:ql)?://[^\s:/@]+:(?!(?:password|YOUR|postgres|changeme|secret|x|ci-only|test)\b)[^\s@{}$<>*]{6,}@(?!127\.0\.0\.1:1/)",
}
# Obvious placeholders and test values.
SAFE = re.compile(r"(?i)test[-_ ]only|example|placeholder|your[-_ ]|changeme|change[-_ ]me|secret-pw|not-for-production|private@|user:pass|name:password")


def main() -> int:
    log = subprocess.run(["git", "log", "--all", "-p", "--no-color", "--unified=0", "--format=commit %h"], capture_output=True, check=True).stdout.decode("utf-8", "replace")
    compiled = {k: re.compile(v) for k, v in PATTERNS.items()}
    commit = path = ""
    lines = found = 0
    for line in log.split("\n"):
        if line.startswith("commit "):
            commit = line[7:]
        elif line.startswith("+++ b/"):
            path = line[6:].strip()
            if re.search(r"(^|/)\.env$", path):
                found += 1
                print(f"{commit} {path}: an .env file was committed")
        elif line.startswith("+"):
            lines += 1
            if SAFE.search(line):
                continue
            for name, pattern in compiled.items():
                if pattern.search(line):
                    found += 1
                    print(f"{commit} {path}: possible {name}")
    print(f"scanned {lines} added lines in all branches: {found} finding(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
