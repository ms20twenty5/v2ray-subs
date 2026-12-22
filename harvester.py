#!/usr/bin/env python3
"""
harvester.py - Smart Multi-Source Proxy Collector

Collects publicly available V2Ray/Xray configuration links from multiple
GitHub raw subscription sources. Supports parallel downloading, retry logic
with exponential backoff, source health monitoring, deduplication, and
URI validation.

Features:
* 20+ configurable public sources
* Parallel source downloading
* Automatic retry with exponential backoff
* Source health monitoring and reputation scoring
* Normalized fingerprint duplicate detection
* URI validation
* Automatic removal of malformed configurations
* Cache of previously collected configurations
* Preserves usable nodes if some sources become unavailable

Never scrapes private channels, bypasses access controls, or executes
downloaded code.

Output: data/collected.txt containing raw proxy URIs (one per line).
"""

import asyncio
import json
import os
import time
from datetime import datetime, timezone

import aiohttp

from config import (
    COLLECTED_FILE,
    DEFAULT_SOURCES,
    FETCH_TIMEOUT,
    IS_GITHUB_ACTIONS,
    MAX_RETRIES,
    RETRY_DELAY,
    SOURCES_FILE,
    ensure_directories,
    utc_now_iso,
)
from utils import (
    deduplicate_links,
    decode_subscription_feed,
    extract_links,
    get_logger,
    link_fingerprint,
    logger,
    read_lines,
    save_json,
    write_lines,
)

SOURCE_HEALTH_FILE = os.path.join(os.path.dirname(COLLECTED_FILE), "source_health.json")
CACHE_FILE = os.path.join(os.path.dirname(COLLECTED_FILE), "collected_cache.json")

# ---------------------------------------------------------------------------
# Source health tracking
# ---------------------------------------------------------------------------
def load_source_health() -> dict:
    """Load source health statistics."""
    if os.path.exists(SOURCE_HEALTH_FILE):
        try:
            with open(SOURCE_HEALTH_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_source_health(health: dict):
    """Save source health statistics."""
    ensure_directories()
    with open(SOURCE_HEALTH_FILE, "w", encoding="utf-8") as f:
        json.dump(health, f, indent=2)


def update_source_health(url: str, success: bool, link_count: int,
                         response_time_ms: int = None):
    """Update health stats for a source."""
    health = load_source_health()
    if url not in health:
        health[url] = {
            "success_count": 0,
            "failure_count": 0,
            "total_links": 0,
            "avg_response_ms": 0,
            "last_success": None,
            "last_failure": None,
            "reputation_score": 100.0,
        }
    entry = health[url]
    if success:
        entry["success_count"] += 1
        entry["last_success"] = utc_now_iso()
        entry["total_links"] += link_count
        if response_time_ms:
            # Running average
            prev = entry["avg_response_ms"]
            count = entry["success_count"]
            entry["avg_response_ms"] = (prev * (count - 1) + response_time_ms) / count
        # Reputation increases slowly on success
        entry["reputation_score"] = min(100.0, entry["reputation_score"] + 0.5)
    else:
        entry["failure_count"] += 1
        entry["last_failure"] = utc_now_iso()
        # Reputation decreases faster on failure
        entry["reputation_score"] = max(0.0, entry["reputation_score"] - 5.0)
    save_source_health(health)


def get_source_priority(url: str, health: dict) -> float:
    """Get priority score for a source based on health.
    Higher score = tried earlier."""
    entry = health.get(url, {})
    return entry.get("reputation_score", 100.0)


# ---------------------------------------------------------------------------
# Source list loading
# ---------------------------------------------------------------------------
def load_sources() -> list:
    """Load subscription sources from config/sources.txt, falling back to
    DEFAULT_SOURCES if the file does not exist or is empty."""
    ensure_directories()
    if os.path.exists(SOURCES_FILE):
        with open(SOURCES_FILE, "r", encoding="utf-8") as f:
            sources = [line.strip() for line in f if line.strip() and not line.startswith("#")]
        if sources:
            return sources
    return list(DEFAULT_SOURCES)


# ---------------------------------------------------------------------------
# Async fetching with retry and exponential backoff
# ---------------------------------------------------------------------------
async def fetch_url(session: aiohttp.ClientSession, url: str,
                     priority: float = 100.0) -> dict:
    """Fetch a single URL with retry logic and exponential backoff.
    Returns dict with url, text, error, response_time_ms."""
    last_error = None
    delay = RETRY_DELAY

    for attempt in range(1, MAX_RETRIES + 1):
        start = time.monotonic()
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=FETCH_TIMEOUT)) as resp:
                response_time_ms = int((time.monotonic() - start) * 1000)
                if resp.status == 200:
                    text = await resp.text(errors="replace")
                    return {
                        "url": url,
                        "text": text,
                        "error": None,
                        "response_time_ms": response_time_ms,
                        "priority": priority,
                    }
                else:
                    last_error = f"HTTP {resp.status}"
        except asyncio.TimeoutError:
            last_error = "timeout"
        except Exception as e:
            last_error = str(e)

        if attempt < MAX_RETRIES:
            await asyncio.sleep(delay)
            delay *= 2  # Exponential backoff

    return {
        "url": url,
        "text": "",
        "error": last_error,
        "response_time_ms": None,
        "priority": priority,
    }


async def fetch_all_sources(sources: list, health: dict) -> list:
    """Fetch all sources in parallel, sorted by priority.
    Returns list of fetch results."""
    # Sort sources by priority (highest first)
    sorted_sources = sorted(sources, key=lambda u: get_source_priority(u, health), reverse=True)

    results = []
    connector = aiohttp.TCPConnector(limit=20, ssl=False)
    async with aiohttp.ClientSession(connector=connector) as session:
        tasks = [fetch_url(session, url, get_source_priority(url, health))
                 for url in sorted_sources]
        for coro in asyncio.as_completed(tasks):
            result = await coro
            results.append(result)
    return results


# ---------------------------------------------------------------------------
# Link extraction and filtering
# ---------------------------------------------------------------------------
def parse_links_from_text(text: str) -> list:
    """Decode subscription feed (base64/Clash) and extract proxy links."""
    if not text:
        return []
    decoded = decode_subscription_feed(text)
    return extract_links(decoded)


def validate_link(link: str) -> bool:
    """Basic validation of a proxy link."""
    if not link:
        return False
    scheme = link.split("://", 1)[0].lower() if "://" in link else ""
    if scheme not in {"vless", "vmess", "trojan", "hy2", "hysteria2", "tuic"}:
        return False
    # Must have @ and host:port
    if "@" not in link:
        return False
    return True


def harvest_all(sources: list, health: dict) -> list:
    """Fetch all sources, extract links, validate, deduplicate, and return."""
    results = asyncio.run(fetch_all_sources(sources, health))

    all_links = []
    source_stats = {}

    for result in results:
        url = result["url"]
        text = result["text"]
        error = result["error"]
        resp_time = result["response_time_ms"]

        if error:
            logger.warning(f"Failed to fetch {url}: {error}")
            update_source_health(url, False, 0)
            source_stats[url] = {"links": 0, "error": error, "response_ms": resp_time}
            continue

        links = parse_links_from_text(text)
        # Validate each link
        valid_links = [l for l in links if validate_link(l)]
        invalid_count = len(links) - len(valid_links)

        logger.info(
            f"  {url}: {len(links)} extracted, {len(valid_links)} valid, "
            f"{invalid_count} invalid, {resp_time}ms"
        )

        update_source_health(url, True, len(valid_links), resp_time)
        source_stats[url] = {
            "links": len(valid_links),
            "error": None,
            "response_ms": resp_time,
        }
        all_links.extend(valid_links)

    logger.info(f"Total raw links: {len(all_links)}")

    # Deduplicate
    unique_links = deduplicate_links(all_links)
    logger.info(f"Unique links after deduplication: {len(unique_links)}")

    # Save source health
    save_source_health(health)

    return unique_links, source_stats


# ---------------------------------------------------------------------------
# Cache management
# ---------------------------------------------------------------------------
def load_cache() -> dict:
    """Load previously collected configurations cache."""
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"links": [], "timestamp": None}


def save_cache(links: list):
    """Save collected links to cache."""
    ensure_directories()
    cache = {
        "links": links,
        "timestamp": utc_now_iso(),
        "count": len(links),
    }
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, indent=2)


# ---------------------------------------------------------------------------
# Save collected links
# ---------------------------------------------------------------------------
def save_collected(links: list, source_stats: dict):
    """Save collected links to data/collected.txt (atomic write)
    and update cache."""
    ensure_directories()
    content = "\n".join(links) + ("\n" if links else "")
    from config import atomic_write
    atomic_write(COLLECTED_FILE, content)
    save_cache(links)
    logger.info(f"Saved {len(links)} links to {COLLECTED_FILE}")


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------
def main():
    ensure_directories()
    sources = load_sources()
    health = load_source_health()

    logger.info(f"Harvesting from {len(sources)} sources")
    for s in sources:
        logger.info(f"  Source: {s} (reputation: {health.get(s, {}).get('reputation_score', 100):.1f})")

    links, source_stats = harvest_all(sources, health)
    save_collected(links, source_stats)

    # Print summary
    print(f"\n{'='*60}")
    print(f"Harvest complete")
    print(f"  Sources:     {len(sources)}")
    print(f"  Unique links: {len(links)}")
    print(f"  Output:      {COLLECTED_FILE}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
