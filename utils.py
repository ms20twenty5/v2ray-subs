#!/usr/bin/env python3
"""
utils.py - Utility functions for V2Ray/Xray Ultimate Reliability Engine

Provides logging, URI parsing, base64 encoding/decoding, deduplication,
health scoring, diagnostics, and other shared helpers used across all modules.

All existing functions are preserved; new functions are added for the
failover, recovery, monitor, and diagnostics modules.
"""

import base64
import hashlib
import json
import logging
import math
import os
import re
import sys
import time
from datetime import datetime, timezone, timedelta
from urllib.parse import quote, unquote, urlparse

from config import (
    BACKUP_DIR,
    COUNTRY_FLAGS,
    FAILOVER_COOLDOWN_SECONDS,
    FAILOVER_MAX_FAILURES,
    FAILOVER_RECOVERY_HOURS,
    LOGS_DIR,
    LOG_FILE,
    SUPPORTED_PROTOCOLS,
    ensure_directories,
    datetime_utc_now,
)

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------
_logger_initialized = False


def get_logger(name: str = "v2ray_gen") -> logging.Logger:
    """Return a configured logger instance. Initializes logging once."""
    global _logger_initialized
    ensure_directories()

    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)

    # File handler
    fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    fh.setLevel(logging.INFO)
    fh_formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    fh.setFormatter(fh_formatter)
    logger.addHandler(fh)

    # Console handler
    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.INFO)
    ch_formatter = logging.Formatter("%(levelname)s: %(message)s")
    ch.setFormatter(ch_formatter)
    logger.addHandler(ch)

    _logger_initialized = True
    return logger


logger = get_logger()


# ---------------------------------------------------------------------------
# URI scheme detection
# ---------------------------------------------------------------------------
LINK_RE = re.compile(
    r'(vless://[^\s<>"\']+|vmess://[^\s<>"\']+|trojan://[^\s<>"\']+|'
    r'hy2://[^\s<>"\']+|hysteria2://[^\s<>"\']+|tuic://[^\s<>"\']+)',
    re.IGNORECASE,
)


def extract_links(text: str) -> list:
    """Extract all supported proxy links from text content."""
    if not text:
        return []
    return LINK_RE.findall(text)


def decode_subscription_feed(text: str) -> str:
    """If the entire feed is base64-encoded (possibly with Clash-style comment
    headers), decode it and return plain text containing proxy links.
    Otherwise return the text unchanged."""
    if not text:
        return text

    # Already contains raw links
    if re.search(r'(vless|vmess|trojan|hy2|hysteria2|tuic)://', text):
        return text

    # Strip comment lines and try base64 decode
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        lines.append(line)
    candidate = "".join(lines).strip()

    if candidate:
        try:
            decoded = _safe_b64decode(candidate).decode("utf-8", errors="replace")
            if re.search(r'(vless|vmess|trojan|hy2|hysteria2|tuic)://', decoded):
                return decoded
        except Exception:
            pass

    # Fallback: try decoding whole text
    try:
        decoded = _safe_b64decode(text.strip()).decode("utf-8", errors="replace")
        if re.search(r'(vless|vmess|trojan|hy2|hysteria2|tuic)://', decoded):
            return decoded
    except Exception:
        pass

    return text


def _safe_b64decode(s: str) -> bytes:
    """Decode base64 with automatic padding correction."""
    s = s.strip()
    s = re.sub(r'\s+', '', s)
    padding = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + padding)


def b64encode_str(text: str) -> str:
    """Encode a string to URL-safe base64 without padding."""
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode().rstrip("=")


def b64decode_str(s: str) -> str:
    """Decode a URL-safe base64 string to UTF-8 text."""
    try:
        return _safe_b64decode(s).decode("utf-8", errors="replace")
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# URI parsing helpers
# ---------------------------------------------------------------------------
def get_scheme(link: str) -> str:
    """Return the lowercase scheme of a proxy link."""
    return link.split("://", 1)[0].lower()


def get_remark(link: str) -> str:
    """Extract the fragment/remark from a proxy link."""
    if "#" in link:
        _, remark = link.split("#", 1)
        try:
            return unquote(remark)
        except Exception:
            return remark
    return ""


def set_remark(link: str, new_remark: str) -> str:
    """Replace the fragment/remark of a proxy link with new_remark."""
    scheme = get_scheme(link)
    rest = link.split("://", 1)[1]
    base_part = rest.split("#", 1)[0]
    encoded = quote(new_remark, safe="")
    return f"{scheme}://{base_part}#{encoded}"


def get_host_port(link: str) -> tuple:
    """Extract (host, port) from a proxy link. Returns (None, None) on failure."""
    try:
        rest = link.split("://", 1)[1]
        base_part = rest.split("#", 1)[0]
        base_part = base_part.split("?", 1)[0].split("/", 1)[0]

        if "@" in base_part:
            _, hostport = base_part.rsplit("@", 1)
        else:
            hostport = base_part

        if ":" in hostport:
            host, port_s = hostport.rsplit(":", 1)
        else:
            host, port_s = hostport, "443"

        host = host.strip()
        port = int(port_s)
        return host, port
    except Exception:
        return None, None


def is_dpi_resistant(link: str) -> bool:
    """Heuristic check for DPI-resistant protocols (Reality, TLS, Hysteria2, TUIC)."""
    lower = link.lower()
    for kw in ("security=reality", "xtls-rprx-vision", "security=tls",
               "hy2://", "hysteria2://", "tuic://"):
        if kw in lower:
            return True
    return False


def normalize_link(link: str) -> str:
    """Normalize a link by stripping whitespace."""
    return link.strip()


def link_fingerprint(link: str) -> str:
    """Create a stable fingerprint for deduplication: scheme + host + port."""
    scheme = get_scheme(link)
    host, port = get_host_port(link)
    if host is None:
        return hashlib.sha256(link.encode()).hexdigest()[:16]
    return hashlib.sha256(f"{scheme}://{host}:{port}".encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------
def deduplicate_links(links: list) -> list:
    """Remove duplicate links based on scheme+host+port fingerprint,
    preserving first occurrence order."""
    seen = set()
    result = []
    for link in links:
        fp = link_fingerprint(link)
        if fp not in seen:
            seen.add(fp)
            result.append(link)
    return result


# ---------------------------------------------------------------------------
# Health scoring
# ---------------------------------------------------------------------------
def compute_health_score(latency_ms: int, success_count: int,
                         total_attempts: int, last_success_minutes: int,
                         recent_failures: int) -> float:
    """Compute a health score (0-100) for a node.

    Score factors:
    - Latency (lower is better): up to 40 points
    - Success percentage: up to 30 points
    - Recent availability (minutes since last success): up to 20 points
    - Connection stability (inverse of recent failures): up to 10 points

    Never ranks by latency alone.
    """
    score = 0.0

    # Latency score (0-40): lower latency = higher score
    if latency_ms is not None and latency_ms > 0:
        if latency_ms <= 100:
            latency_score = 40.0
        elif latency_ms <= 500:
            latency_score = 40.0 * (1.0 - (latency_ms - 100) / 400.0)
        elif latency_ms <= 1500:
            latency_score = 20.0 * (1.0 - (latency_ms - 500) / 1000.0)
        else:
            latency_score = 0.0
        score += max(0.0, min(40.0, latency_score))

    # Success percentage score (0-30)
    if total_attempts > 0:
        success_pct = (success_count / total_attempts) * 100.0
        score += (success_pct / 100.0) * 30.0

    # Recent availability score (0-20): more recent = higher score
    if last_success_minutes is not None:
        if last_success_minutes <= 10:
            availability_score = 20.0
        elif last_success_minutes <= 60:
            availability_score = 20.0 * (1.0 - (last_success_minutes - 10) / 50.0)
        elif last_success_minutes <= 1440:
            availability_score = 10.0 * (1.0 - (last_success_minutes - 60) / 1380.0)
        else:
            availability_score = 0.0
        score += max(0.0, min(20.0, availability_score))

    # Stability score (0-10): fewer recent failures = higher score
    stability_score = max(0.0, 10.0 - (recent_failures * 2.0))
    score += min(10.0, stability_score)

    return round(score, 2)


# ---------------------------------------------------------------------------
# Status / statistics helpers
# ---------------------------------------------------------------------------
def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO 8601 format."""
    return datetime_utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")


def datetime_utc_now() -> datetime:
    """Return current UTC datetime."""
    return datetime.now(timezone.utc)


def load_json(path: str, default=None):
    """Load a JSON file safely, returning default on failure."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path: str, data: dict):
    """Save a dict as JSON with atomic write."""
    from config import atomic_write
    atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False))


# ---------------------------------------------------------------------------
# File read/write helpers
# ---------------------------------------------------------------------------
def read_lines(path: str) -> list:
    """Read a file and return non-empty stripped lines."""
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip()]
    except Exception:
        return []


def write_lines(path: str, lines: list):
    """Write lines to a file with atomic write."""
    from config import atomic_write
    atomic_write(path, "\n".join(lines) + ("\n" if lines else ""))


def append_line(path: str, line: str):
    """Append a single line to a file."""
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")


# ---------------------------------------------------------------------------
# Health score persistence
# ---------------------------------------------------------------------------
def load_health_scores() -> dict:
    """Load health scores from data/health_scores.json."""
    from config import HEALTH_SCORE_FILE
    return load_json(HEALTH_SCORE_FILE, {})


def save_health_scores(scores: dict):
    """Save health scores to data/health_scores.json."""
    from config import HEALTH_SCORE_FILE
    save_json(HEALTH_SCORE_FILE, scores)


def load_blacklist() -> dict:
    """Load blacklist from data/blacklist.json."""
    from config import BLACKLIST_FILE
    return load_json(BLACKLIST_FILE, {})


def save_blacklist(blacklist: dict):
    """Save blacklist to data/blacklist.json."""
    from config import BLACKLIST_FILE
    save_json(BLACKLIST_FILE, blacklist)


def is_blacklisted(link: str, blacklist: dict = None) -> bool:
    """Check if a link is currently blacklisted."""
    if blacklist is None:
        blacklist = load_blacklist()
    if link not in blacklist:
        return False
    entry = blacklist[link]
    blocked_until = entry.get("blocked_until", 0)
    if time.time() > blocked_until:
        # Blacklist expired
        return False
    return True


def add_to_blacklist(link: str, reason: str = "", cooldown_hours: int = None):
    """Add a link to the blacklist with a cooldown period."""
    from config import BLACKLIST_FILE, FAILOVER_RECOVERY_HOURS
    blacklist = load_blacklist()
    if cooldown_hours is None:
        cooldown_hours = FAILOVER_RECOVERY_HOURS
    blocked_until = time.time() + (cooldown_hours * 3600)
    blacklist[link] = {
        "reason": reason,
        "blocked_until": blocked_until,
        "failure_count": blacklist.get(link, {}).get("failure_count", 0) + 1,
    }
    save_json(BLACKLIST_FILE, blacklist)


def remove_from_blacklist(link: str):
    """Remove a link from the blacklist."""
    from config import BLACKLIST_FILE
    blacklist = load_blacklist()
    if link in blacklist:
        del blacklist[link]
        save_json(BLACKLIST_FILE, blacklist)
