"""Students write "Informatics at TUM", not a program number. This turns a full program name with its university into the number."""
from __future__ import annotations

import re
import time

from mcp_server.db import get_connection
from mcp_server.normalization import plain_characters

KEEP_SECONDS = 600
# Short names in general use. Everything else comes from the catalogue.
_SHORT = {"technical university of munich": ["tum", "tu munich"], "karlsruhe institute of technology": ["kit"], "rwth aachen university": ["rwth", "rwth aachen"],
          "london school of economics and political science": ["lse", "london school of economics"], "university college london": ["ucl"],
          "imperial college london": ["imperial", "imperial college"], "royal holloway and bedford new college": ["royal holloway"],
          "carnegie mellon university": ["cmu", "carnegie mellon"], "georgia institute of technology": ["georgia tech"], "chemnitz university of technology": ["tu chemnitz"],
          "ilmenau university of technology": ["tu ilmenau"], "university of massachusetts at amherst": ["umass amherst"], "northumbria university at newcastle": ["northumbria"],
          "university of north carolina at chapel hill": ["unc", "unc chapel hill"], "iowa state university of science and technology": ["iowa state"],
          "university of kaiserslautern": ["rptu"], "indiana university bloomington": ["indiana university"]}
_cache: tuple[float, list[tuple[int, str, str]]] = (0.0, [])


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s&+/-]", " ", plain_characters(text).replace("–", "-").replace("'", "")).lower().split())


def _program_names(name: str) -> set[str]:
    outside, inside = re.sub(r"\([^)]*\)", " ", name), re.findall(r"\(([^)]*)\)", name)
    return {n for n in map(_norm, (name, outside, *inside)) if len(n) >= 4}


def _university_names(name: str) -> set[str]:
    full = _norm(re.sub(r"\([^)]*\)", " ", name)).removeprefix("the ")
    names = {full, *_SHORT.get(full, []), *map(_norm, re.findall(r"\(([^)]*)\)", name))}
    if found := re.fullmatch(r"university of ([\w-]+)", full) or re.fullmatch(r"([\w-]+) university", full):
        names |= {found[1], f"{found[1]} university", f"university of {found[1]}"}
    return names


def replace_names(text: str, catalogue: list[tuple[int, str, str]]) -> str | None:
    """The request with "program N" in place of each full name, or None when no name is found or one fits two programs."""
    line = _norm(re.sub(r"\bprogramme\b", "program", text, flags=re.I))
    pairs: dict[tuple[str, str], set[int]] = {}
    for number, program, university in catalogue:
        for p in _program_names(program):
            for u in _university_names(university):
                pairs.setdefault((p, u), set()).add(number)
    found = False
    for (p, u), numbers in sorted(pairs.items(), key=lambda x: -len(x[0][0]) - len(x[0][1])):
        if p not in line or u not in line:
            continue
        pattern = (rf"\b(?:the )?(?:(?:masters?|msc|program)(?: program)?(?: (?:in|of))? )?{re.escape(p)}(?: (?:masters?|msc|program))*"
                   rf" (?:(?:at|in|from|of) )?(?:the )?{re.escape(u)}(?: (?:germany|united kingdom|united states|uk|usa))?(?: program)?(?!\w)")
        if re.search(pattern, line):
            if len(numbers) > 1:
                return None
            line, found = re.sub(pattern, f"program {min(numbers)}", line), True
    return line if found else None


def catalogue() -> list[tuple[int, str, str]]:
    """Only programs that the search also shows."""
    global _cache
    if time.monotonic() - _cache[0] > KEEP_SECONDS or not _cache[1]:
        with get_connection() as conn:
            rows = conn.execute("""SELECT p.program_id, n.name, u.name AS university FROM programs p JOIN universities u USING (university_id)
                LEFT JOIN program_reviews r USING (program_id) CROSS JOIN LATERAL (VALUES (p.name), (r.current_name)) AS n(name)
                WHERE (r.program_id IS NULL OR r.status = 'active') AND n.name IS NOT NULL""").fetchall()
        _cache = time.monotonic(), [(r["program_id"], r["name"], r["university"]) for r in rows]
    return _cache[1]


def only_program(line: str | None) -> dict | None:
    """{id, name} when a line from `with_numbers` holds exactly one program."""
    ids = {int(n) for n in re.findall(r"\bprogram (\d{1,9})\b", line or "")}
    if len(ids) != 1:
        return None
    number = ids.pop()
    return next(({"id": number, "name": name} for i, name, _ in _cache[1] if i == number), None)


_THIS = re.compile(r"\b(?:this|that|the same|the) (?:program|course|master'?s?|degree|one)\b(?! (?:at|in|from|of)\b)|(?<=for )(?:it|this)\b(?=$|[?!.,])", re.I)


def from_conversation(text: str, seen: list[dict], focus: dict | None) -> str | None:
    """"Program N" for a name from the last results, or for "this program". `seen` and `focus` hold {id, name}."""
    line = _norm(re.sub(r"\bprogramme\b", "program", text, flags=re.I))
    fits: dict[str, set[int]] = {}
    for item in [*seen, *([focus] if focus else [])]:
        for name in _program_names(item["name"]):
            if re.search(rf"\b{re.escape(name)}\b", line):
                fits.setdefault(name, set()).add(item["id"])
    if fits:
        name = max(fits, key=len)
        # A subject such as "software engineering" is also a program name. Only the whole message or "the X program" means the program.
        exact = line == name or re.search(rf"\bthe {re.escape(name)} (?:program|masters?|course)\b", line) or len(name.split()) >= 3
        return re.sub(rf"\b(?:the )?{re.escape(name)}(?: (?:program|masters?|course))?\b", f"program {min(fits[name])}", line) if len(fits[name]) == 1 and exact else None
    if focus and _THIS.search(text):
        return _THIS.sub(f"program {focus['id']}", " ".join(text.split()))
    return None


def with_numbers(text: str, seen: list[dict] | None = None, focus: dict | None = None) -> str | None:
    if re.search(r"\d", text) or len(text) > 300:
        return None
    try:
        if found := replace_names(text, catalogue()):
            return found
    except Exception:  # noqa: BLE001 - without the catalogue the request goes to the model as before
        pass
    return from_conversation(text, seen or [], focus)
