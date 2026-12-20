"""Resolve once per request and supply a checked numeric connection target."""
import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

from .exceptions import FetchError


def parse_url(value: str) -> httpx.URL:
    """Reject ambiguous authorities before HTTPX normalization."""
    try:
        parts = urlsplit(value)
        if (parts.scheme not in ("http", "https") or not parts.hostname
                or any(c in parts.netloc for c in "@%")
                or "\\" in value or any(c.isspace() or ord(c) < 32 for c in value)
                or parts.port not in (None, 443 if parts.scheme == "https" else 80) or parts.netloc.endswith(":")):
            raise FetchError("invalid_url")
        url = httpx.URL(value).copy_with(fragment=None)
        host = url.host.rstrip(".").lower()
        if host == "localhost" or host.endswith(".localhost"):
            raise FetchError("unsafe_destination")
        return url
    except (ValueError, httpx.InvalidURL) as exc:
        raise FetchError("invalid_url") from exc


def resolve(url: httpx.URL) -> list[httpx.URL]:
    """Reject mixed DNS answers and IPv6 transition addresses."""
    try:
        answers = socket.getaddrinfo(url.raw_host.decode(), url.port or (
            443 if url.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except OSError as exc:
        raise FetchError("dns_failure") from exc
    if not answers:
        raise FetchError("dns_failure")
    addresses = {}
    for answer in answers:
        ip = ipaddress.ip_address(answer[4][0])
        if (not ip.is_global or ip.is_reserved or ip.is_multicast or ip.is_loopback
                or ip.is_link_local or ip.is_unspecified
                or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo
                                         or ip.is_site_local))
                or ip in ipaddress.ip_network("192.0.0.0/24")
                or ip in ipaddress.ip_network("3fff::/20")):
            raise FetchError("unsafe_destination")
        addresses[str(ip)] = None
    return [url.copy_with(host=host) for host in addresses]
