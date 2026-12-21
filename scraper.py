#!/usr/bin/env python3
"""
scraper.py - Multi-Country V2Ray/Xray Subscription Aggregator & Speed Tester
Zero-cost, production-ready. Aggregates public V2Ray configs from GitHub,
filters by country (NL, DE, IN, FI, US, GB, FR, SG, JP), speed-tests live
reachability, and exports base64 subscription files + plain-text paste file.
"""

import asyncio
import base64
import json
import os
import re
import socket
import sys
import time
from urllib.parse import quote

import aiohttp

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SOURCE_URLS = [
    # barry-far/V2ray-Config (verified working raw URLs)
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/All_Configs_Sub.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub1.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub5.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub6.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub7.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub8.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub9.txt",
]

TARGET_COUNTRIES = {"NL", "DE", "IN", "FI", "US", "GB", "FR", "SG", "JP"}
MAX_PER_COUNTRY = 10
CONNECT_TIMEOUT = 2.0
SEMAPHORE_LIMIT = 100
IP_API_CHUNK = 100

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SUBS_DIR = os.path.join(BASE_DIR, "subs")

COUNTRY_EMOJI = {
    "NL": "🇳🇱", "DE": "🇩🇪", "IN": "🇮🇳", "FI": "🇫🇮",
    "US": "🇺🇸", "GB": "🇬🇧", "FR": "🇫🇷", "SG": "🇸🇬", "JP": "🇯🇵",
}

LINK_RE = re.compile(
    r'(vmess://[^\s<>"\']+|vless://[^\s<>"\']+|trojan://[^\s<>"\']+|hy2://[^\s<>"\']+|hysteria2://[^\s<>"\']+)',
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _b64pad(s: str) -> str:
    return s + "=" * (4 - len(s) % 4) if len(s) % 4 else s


def _b64decode(s: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(_b64pad(s))
    except Exception:
        return base64.b64decode(_b64pad(s))


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def priority_score(link: str) -> int:
    """Higher = more DPI-resistant / preferred."""
    score = 0
    lower = link.lower()
    if "reality" in lower:
        score += 25
    if "security=tls" in lower or ("tls" in lower and "security=none" not in lower):
        score += 12
    if "trojan" in lower:
        score += 12
    if "hy2" in lower or "hysteria2" in lower:
        score += 12
    if "security=none" in lower:
        score -= 10
    if "grpc" in lower:
        score += 4
    if "ws" in lower or "websocket" in lower:
        score += 2
    return score


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------
def parse_link(link: str):
    """Return (scheme, host, port, remark, raw) or None if unparseable."""
    try:
        link = link.strip()
        if not link:
            return None
        m = LINK_RE.match(link)
        if not m:
            return None
        full = m.group(1)
        scheme = full.split("://", 1)[0].lower()

        if scheme == "vmess":
            return parse_vmess(full)
        else:
            return parse_url_link(full, scheme)
    except Exception:
        return None


def parse_vmess(link: str):
    b64 = link[len("vmess://"):]
    # Strip any fragment that might be attached
    if "#" in b64:
        b64 = b64.split("#", 1)[0]
    try:
        obj = json.loads(_b64decode(b64).decode("utf-8", errors="replace"))
    except Exception:
        return None
    host = obj.get("add", "").strip()
    port = int(obj.get("port", 443) or 443)
    remark = obj.get("ps", "").strip()
    if not host:
        return None
    return ("vmess", host, port, remark, link)


def parse_url_link(link: str, scheme: str):
    rest = link.split("://", 1)[1]
    # Remove fragment for parsing, keep for remark
    remark = ""
    if "#" in rest:
        base_part, remark = rest.split("#", 1)
        remark = remark.strip()
    else:
        base_part = rest
    # Remove query / path for host:port extraction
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
    try:
        port = int(port_s)
    except ValueError:
        port = 443
    if not host:
        return None
    return (scheme, host, port, remark, link)


def update_remark(link: str, new_remark: str) -> str:
    """Return link with fragment/remark replaced by new_remark."""
    scheme = link.split("://", 1)[0].lower()
    if scheme == "vmess":
        b64 = link[len("vmess://"):]
        if "#" in b64:
            b64 = b64.split("#", 1)[0]
        try:
            obj = json.loads(_b64decode(b64).decode("utf-8", errors="replace"))
        except Exception:
            return link
        obj["ps"] = new_remark
        payload = json.dumps(obj, separators=(",", ":")).encode()
        return f"vmess://{_b64encode(payload)}"
    else:
        rest = link.split("://", 1)[1]
        base_part = rest.split("#", 1)[0]
        return f"{scheme}://{base_part}#{quote(new_remark, safe='')}"


def decode_subscription_text(text: str) -> str:
    """If the whole feed is base64, decode it; otherwise return as-is."""
    text = text.strip()
    if not text:
        return text
    # Heuristic: if no raw links and looks like base64, decode
    if not re.search(r'(vmess|vless|trojan|hy2|hysteria2)://', text):
        try:
            decoded = _b64decode(text).decode("utf-8", errors="replace")
            if re.search(r'(vmess|vless|trojan|hy2|hysteria2)://', decoded):
                return decoded
        except Exception:
            pass
    return text


def extract_links(text: str) -> list:
    text = decode_subscription_text(text)
    return LINK_RE.findall(text)


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------
async def fetch_text(session: aiohttp.ClientSession, url: str) -> str:
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            if resp.status == 200:
                return await resp.text(errors="replace")
    except Exception:
        pass
    return ""


# ---------------------------------------------------------------------------
# DNS resolution
# ---------------------------------------------------------------------------
async def resolve_host(host: str):
    """Resolve hostname to IPv4 via asyncio. Returns first IPv4 or None."""
    try:
        loop = asyncio.get_event_loop()
        infos = await loop.getaddrinfo(host, 443, family=socket.AF_INET, type=socket.SOCK_STREAM)
        for inf in infos:
            addr = inf[4][0]
            if addr and addr != "0.0.0.0":
                return addr
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# IP -> Country via ip-api.com (batched)
# ---------------------------------------------------------------------------
async def fetch_countries(session: aiohttp.ClientSession, ips: list) -> dict:
    """Map ip -> countryCode using ip-api.com batch in chunks of 100."""
    result = {}
    for i in range(0, len(ips), IP_API_CHUNK):
        chunk = ips[i:i + IP_API_CHUNK]
        payload = [{"query": ip} for ip in chunk]
        try:
            async with session.post(
                "http://ip-api.com/batch",
                json=payload,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                if resp.status != 200:
                    continue
                data = await resp.json(content_type=None)
                for item in data:
                    q = item.get("query")
                    cc = item.get("countryCode")
                    if q and cc:
                        result[q] = cc.upper()
        except Exception:
            continue
        await asyncio.sleep(0.2)  # respect rate limits
    return result


# ---------------------------------------------------------------------------
# Connection test
# ---------------------------------------------------------------------------
async def test_connection(host: str, port: int, sem: asyncio.Semaphore):
    async with sem:
        start = time.monotonic()
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), timeout=CONNECT_TIMEOUT
            )
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            latency_ms = int((time.monotonic() - start) * 1000)
            return latency_ms
        except Exception:
            return None


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
async def main():
    os.makedirs(SUBS_DIR, exist_ok=True)

    connector = aiohttp.TCPConnector(limit=200, ssl=False)
    async with aiohttp.ClientSession(connector=connector) as session:
        # 1. Fetch all sources
        print("[*] Fetching subscription sources...")
        fetch_tasks = [fetch_text(session, u) for u in SOURCE_URLS]
        pages = await asyncio.gather(*fetch_tasks)

        # 2. Extract links
        all_links = []
        for page in pages:
            all_links.extend(extract_links(page))
        print(f"[*] Extracted {len(all_links)} raw links from {len(SOURCE_URLS)} sources")

        # 3. Parse links
        parsed = []
        seen = set()
        for link in all_links:
            p = parse_link(link)
            if not p:
                continue
            scheme, host, port, remark, raw = p
            key = (scheme, host, port)
            if key in seen:
                continue
            seen.add(key)
            parsed.append(p)
        print(f"[*] Parsed {len(parsed)} unique links")

        # 4. Resolve hostnames to IPv4
        print("[*] Resolving hostnames to IPv4...")
        resolve_tasks = [resolve_host(p[1]) for p in parsed]
        ips = await asyncio.gather(*resolve_tasks)

        ip_map = {}
        for p, ip in zip(parsed, ips):
            if ip:
                ip_map[id(p)] = ip

        # 5. Get countries via ip-api.com
        unique_ips = list({ip for ip in ip_map.values() if ip})
        print(f"[*] Querying country codes for {len(unique_ips)} unique IPs...")
        country_map = await fetch_countries(session, unique_ips)

        # 6. Annotate parsed entries with country
        entries = []
        for p in parsed:
            eid = id(p)
            ip = ip_map.get(eid)
            if not ip:
                continue
            cc = country_map.get(ip)
            if not cc or cc not in TARGET_COUNTRIES:
                continue
            entries.append({
                "scheme": p[0], "host": p[1], "port": p[2],
                "remark": p[3], "raw": p[4], "ip": ip, "cc": cc,
            })
        print(f"[*] {len(entries)} links in target countries")

        # 7. Priority sort + connection test
        entries.sort(key=lambda e: (-priority_score(e["raw"]), e["host"]))
        sem = asyncio.Semaphore(SEMAPHORE_LIMIT)
        print("[*] Speed-testing TCP connections (2.0s timeout)...")

        test_tasks = [test_connection(e["host"], e["port"], sem) for e in entries]
        latencies = await asyncio.gather(*test_tasks)

        working = []
        for e, lat in zip(entries, latencies):
            if lat is not None:
                e["latency"] = lat
                working.append(e)
        print(f"[*] {len(working)} live reachable nodes")

        # 8. Select fastest MAX_PER_COUNTRY per country
        by_country = {c: [] for c in TARGET_COUNTRIES}
        for e in working:
            by_country[e["cc"]].append(e)

        final = {}
        for cc in TARGET_COUNTRIES:
            lst = sorted(by_country[cc], key=lambda e: e["latency"])[:MAX_PER_COUNTRY]
            final[cc] = lst

        # 9. Rename links and save
        all_final_links = []
        for cc in sorted(TARGET_COUNTRIES):
            lst = final[cc]
            emoji = COUNTRY_EMOJI.get(cc, "🏳️")
            links = []
            for idx, e in enumerate(lst, 1):
                emoji = COUNTRY_EMOJI.get(cc, "🏳️")
                new_remark = f"{emoji} {cc} - {idx} ({e['latency']}ms)"
                links.append(update_remark(e["raw"], new_remark))
                all_final_links.append(links[-1])
            # Write base64 subscription file
            sub_content = "\n".join(links)
            sub_b64 = _b64encode(sub_content.encode("utf-8"))
            path = os.path.join(SUBS_DIR, f"{cc.lower()}.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write(sub_b64)
            print(f"    {emoji} {cc}: {len(lst)} nodes -> {path}")

        # all.txt
        all_content = "\n".join(all_final_links)
        all_b64 = _b64encode(all_content.encode("utf-8"))
        with open(os.path.join(SUBS_DIR, "all.txt"), "w", encoding="utf-8") as f:
            f.write(all_b64)

        # ready_to_paste.txt (plain text)
        with open(os.path.join(SUBS_DIR, "ready_to_paste.txt"), "w", encoding="utf-8") as f:
            f.write(all_content)

        print(f"\n[+] Done. Total working nodes: {len(all_final_links)}")
        print(f"[+] Files written to: {SUBS_DIR}")
        print(f"[+] Copy-paste ready: {os.path.join(SUBS_DIR, 'ready_to_paste.txt')}")


if __name__ == "__main__":
    asyncio.run(main())
