#!/usr/bin/env python3
"""
geoip.py - IP Geolocation

Provides country code lookup for IP addresses using http://ip-api.com.
Country information is only used when reliably returned by the API;
country is never fabricated or guessed.

Output is used by builder.py to add country flags to node labels.
"""

import asyncio
import os

import aiohttp

from config import (
    COUNTRY_FLAGS,
    ensure_directories,
)
from utils import get_logger, logger

# ---------------------------------------------------------------------------
# Batch geolocation
# ---------------------------------------------------------------------------
async def fetch_countries(session: aiohttp.ClientSession, ips: list) -> dict:
    """Query ip-api.com batch endpoint for country codes.
    Returns {ip: country_code} for successfully resolved IPs.
    Unknown or failed lookups are simply omitted (no fabrication).
    """
    result = {}
    if not ips:
        return result

    # ip-api.com batch endpoint accepts up to 100 IPs per request
    BATCH_SIZE = 100
    for i in range(0, len(ips), BATCH_SIZE):
        chunk = ips[i:i + BATCH_SIZE]
        payload = [{"query": ip} for ip in chunk]
        try:
            async with session.post(
                "http://ip-api.com/batch",
                json=payload,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                if resp.status != 200:
                    logger.warning(f"ip-api.com returned HTTP {resp.status}")
                    continue
                data = await resp.json(content_type=None)
                for item in data:
                    q = item.get("query")
                    cc = item.get("countryCode")
                    status = item.get("status")
                    if q and cc and status == "success":
                        result[q] = cc.upper()
        except Exception as e:
            logger.warning(f"ip-api.com batch lookup failed: {e}")
        await asyncio.sleep(0.2)  # respect rate limits

    return result


def geolocate_links(links: list) -> dict:
    """Given a list of proxy links, return {link: country_code} for links
    whose host IP can be resolved and geolocated. Links without reliable
    geolocation are omitted (no fabrication).

    Returns a dict mapping link -> country_code (e.g., "US", "DE").
    """
    import socket

    # Resolve hostnames to IPs
    ip_map = {}  # link -> ip
    unique_ips = set()

    for link in links:
        host, port = __import__("utils", fromlist=["get_host_port"]).get_host_port(link)
        if not host:
            continue
        try:
            ip = socket.gethostbyname(host)
            if ip and ip != "0.0.0.0":
                ip_map[link] = ip
                unique_ips.add(ip)
        except Exception:
            continue

    if not unique_ips:
        return {}

    # Query country codes
    async def _fetch():
        connector = aiohttp.TCPConnector(ssl=False)
        async with aiohttp.ClientSession(connector=connector) as session:
            return await fetch_countries(session, list(unique_ips))

    country_by_ip = asyncio.run(_fetch())

    # Map back to links
    link_to_country = {}
    for link, ip in ip_map.items():
        cc = country_by_ip.get(ip)
        if cc:
            link_to_country[link] = cc

    return link_to_country


def get_country_flag(country_code: str) -> str:
    """Return the emoji flag for a country code, or empty string if unknown."""
    return COUNTRY_FLAGS.get(country_code.upper(), "")
