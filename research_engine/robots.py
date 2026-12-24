"""Robots group selection and path matching for a single retrieval."""
import math
import re
from urllib.parse import quote

from .exceptions import FetchError


def normalize(path: str) -> str:
    """Compare encoded octets while decoding unreserved ASCII escapes."""
    def escape(match):
        char = chr(int(match[1], 16))
        if char.isascii() and (char.isalnum() or char in "-._~"):
            return char
        return match[0].upper()

    return re.sub(r"%([0-9a-fA-F]{2})", escape,
                  quote(path, safe="/%?&=:+,;@!$'()*[]"))


def matches(pattern: str, path: str) -> bool:
    """Match literal spans in order without backtracking over wildcards."""
    anchored = pattern.endswith("$")
    parts = pattern.removesuffix("$").split("*")
    if not path.startswith(parts[0]):
        return False
    if len(parts) == 1:
        return not anchored or path == parts[0]
    pos = len(parts[0])
    if anchored:
        suffix = parts.pop()
        if not path.endswith(suffix):
            return False
        path = path[:len(path) - len(suffix)]
    for part in parts[1:]:
        pos = path.find(part, pos)
        if pos < 0:
            return False
        pos += len(part)
    return pos <= len(path)


def policy_interval(body: bytes, agent: str, raw_path: bytes) -> tuple[float, bool]:
    """Merge matching product groups, falling back to wildcard groups."""
    text = body.decode("utf-8-sig")
    if text.lstrip().startswith("<") or "\x00" in text:
        raise FetchError("robots_unavailable")
    groups = []
    agents, rules = [], []
    general = []  # a delay written above the first group; some WordPress sites do this, so it applies to everyone
    for line in text.splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        key, sep, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if not sep:
            raise FetchError("robots_unavailable")
        if key == "user-agent":
            if not value:
                raise FetchError("robots_unavailable")
            if rules:
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(value.lower())
        elif key in ("allow", "disallow", "crawl-delay", "request-rate"):
            if not agents and key in ("crawl-delay", "request-rate"):
                general.append((key, value))
                continue
            if not agents:
                raise FetchError("robots_unavailable")
            rules.append((key, value))
    groups.append((agents, rules))
    product = re.match(r"[a-z_-]+", agent.lower())[0]
    selected = [rules for names, rules in groups if product in names]
    if not selected:
        selected = [rules for names, rules in groups if "*" in names]
    selected.append(general)
    path = normalize(raw_path.decode("ascii"))
    best = (-1, True)
    interval = 0.0
    for rules in selected:
        for key, value in rules:
            if key in ("allow", "disallow"):
                if value:
                    if value.lower().startswith(("http://", "https://")):
                        continue  # a full address is not a path rule (RFC 9309)
                    pattern = normalize(value)
                    if not pattern.startswith(("/", "*")):
                        raise FetchError("robots_unavailable")
                    if matches(pattern, path):
                        best = max(best, (len(pattern), key == "allow"))
                continue
            if key == "request-rate":
                count, seconds = map(int, value.split("/"))
                if count <= 0 or seconds <= 0:
                    raise FetchError("robots_unavailable")
                delay = seconds / count
            else:
                delay = float(value)
            if not math.isfinite(delay) or delay < 0:
                raise FetchError("robots_unavailable")
            interval = max(interval, delay)
    return interval, best[1]
