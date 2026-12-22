"""The only module that talks to the internet.

Only public market-data hosts are reachable, requests carry ticker symbols or ISINs
and nothing else, and every request is written to a log the user can inspect.
"""
import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

from . import config, db

ALLOWED = {
    "query1.finance.yahoo.com",
    "query2.finance.yahoo.com",
    "scanner.tradingview.com",
    "www.six-group.com",
}


class NetworkBlocked(RuntimeError):
    pass


# Docker host aliases and compose service names that stay on this machine.
_LOCAL_NAMES = {"localhost", "host.docker.internal", "host.containers.internal", "ollama", "searxng"}


def is_local_url(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    if host in _LOCAL_NAMES:
        return True
    try:
        address = ipaddress.ip_address(socket.gethostbyname(host))
    except (OSError, ValueError):
        return False
    return address.is_private or address.is_loopback


def log_request(host: str, url: str, status: str) -> None:
    with db.session() as conn:
        conn.execute("INSERT INTO net_log (at, host, url, status) VALUES (?,?,?,?)", (db.now(), host, url, status))
        conn.execute("DELETE FROM net_log WHERE id <= (SELECT max(id) FROM net_log) - 2000")


def request(method: str, url: str, **kwargs) -> httpx.Response:
    host = urlsplit(url).hostname or ""
    if config.OFFLINE_MODE:
        raise NetworkBlocked("Offline mode is on; no internet requests are made.")
    if urlsplit(url).scheme != "https" or host not in ALLOWED:
        raise NetworkBlocked(f"Host not permitted: {host}")
    headers = {"User-Agent": "Mozilla/5.0 (compatible; local-client)", **kwargs.pop("headers", {})}
    full_url = str(httpx.URL(url, params=kwargs.get("params")))
    try:
        # No redirects: a redirect could leave the allow-list.
        response = httpx.request(method, url, headers=headers, timeout=20, follow_redirects=False, **kwargs)
    except httpx.HTTPError as exc:
        log_request(host, full_url, f"error: {type(exc).__name__}")
        raise
    log_request(host, full_url, str(response.status_code))
    response.raise_for_status()
    return response
