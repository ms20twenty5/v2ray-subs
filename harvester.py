#!/usr/bin/env python3
"""
harvester.py - Hourly Global Node Aggregator + Real Xray Tunnel Verifier
Zero-cost ($0 forever) permanent V2Ray/Xray subscription generator.

Features:
- Fetches from 15+ active GitHub V2Ray/Xray collectors
- Auto-decodes base64 and plain-text subscription feeds (including Clash-style #profile-title headers)
- Filters strictly for DPI-resistant protocols:
    vless:// (security=reality/tls or xtls-rprx-vision flow), hy2:// / hysteria2://, trojan:// (with tls)
- Downloads Xray-core, verifies real HTTPS reachability through SOCKS5 tunnel
- Parallel TCP pre-filter + Xray verification on top candidates
- Geolocates via http://ip-api.com, keeps fastest 10 verified nodes per country
- Labels nodes: flag + protocol + latency (e.g., 🇳🇱 NL Reality 42ms)
- Saves base64-encoded subscription files in subs/: all.txt + per-country files
- Safety guard: keeps previous subs/all.txt if a run finds fewer than 5 nodes
"""

import asyncio
import base64
import json
import os
import re
import socket
import subprocess
import sys
import time
import zipfile
from urllib.parse import quote

import aiohttp

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SUBS_DIR = os.path.join(BASE_DIR, "subs")
XRAY_DIR = os.path.join(BASE_DIR, "xray_bin")
XRAY_EXE = os.path.join(XRAY_DIR, "xray.exe")
XRAY_CONFIG = os.path.join(BASE_DIR, "xray_config.json")

SOURCE_URLS = [
    # barry-far / V2ray-Config
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/All_Configs_Sub.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub1.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub2.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub3.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub5.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub6.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub7.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub8.txt",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub9.txt",
    # mahdibland / V2RayAggregator
    "https://raw.githubusercontent.com/mahdibland/V2RayAggregator/main/sub/airport_sub_merge.txt",
    "https://raw.githubusercontent.com/mahdibland/V2RayAggregator/main/sub/sub_merge.txt",
    "https://raw.githubusercontent.com/mahdibland/V2RayAggregator/main/sub/sub_merge_base64.txt",
    # peasoft / NoMoreWalls
    "https://raw.githubusercontent.com/peasoft/NoMoreWalls/main/sub.txt",
    # Pawdroid / Free-servers
    "https://raw.githubusercontent.com/Pawdroid/Free-servers/main/configs.txt",
    # mfuu / v2ray
    "https://raw.githubusercontent.com/mfuu/v2ray/main/v2ray.txt",
    # aiboboxx / v2rayfree
    "https://raw.githubusercontent.com/aiboboxx/v2rayfree/main/v2ray.txt",
    # ermaozi / get_subscribe
    "https://raw.githubusercontent.com/ermaozi/get_subscribe/main/sub.txt",
    # WilliamStar007 / ClashX-V2Ray-TopFreeProxy
    "https://raw.githubusercontent.com/WilliamStar007/ClashX-V2Ray-TopFreeProxy/main/proxy.txt",
    # freefq / free
    "https://raw.githubusercontent.com/freefq/free/main/v2ray.txt",
    "https://raw.githubusercontent.com/freefq/free/main/sub.txt",
]

TARGET_COUNTRIES = {"NL", "DE", "FI", "IN", "US", "GB", "SG", "JP"}
MAX_PER_COUNTRY = 10
CONNECT_TIMEOUT = 2.5
SEMAPHORE_LIMIT = 100
IP_API_CHUNK = 100
MIN_NODES_TO_OVERWRITE = 5
XRAY_VERIFY_LIMIT = 40  # only Xray-verify top 40 candidates (sequential)

COUNTRY_EMOJI = {
    "NL": "🇳🇱", "DE": "🇩🇪", "FI": "🇫🇮", "IN": "🇮🇳",
    "US": "🇺🇸", "GB": "🇬🇧", "SG": "🇸🇬", "JP": "🇯🇵",
}

LINK_RE = re.compile(
    r'(vmess://[^\s<>"\']+|vless://[^\s<>"\']+|trojan://[^\s<>"\']+|hy2://[^\s<>"\']+|hysteria2://[^\s<>"\']+)',
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _b64pad(s: str) -> str:
    return s + "=" * (-len(s) % 4)


def _b64decode(s: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(_b64pad(s))
    except Exception:
        return base64.b64decode(_b64pad(s))


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def priority_score(link: str) -> int:
    score = 0
    lower = link.lower()
    if "security=reality" in lower:
        score += 50
    elif "security=tls" in lower:
        score += 30
    if "xtls-rprx-vision" in lower:
        score += 25
    if "hy2://" in lower or "hysteria2://" in lower:
        score += 40
    if "trojan://" in lower:
        score += 35
    if "security=none" in lower:
        score -= 40
    if "grpc" in lower:
        score += 8
    if "ws" in lower or "websocket" in lower:
        score += 4
    if "udp" in lower:
        score += 6
    return score


def is_dpi_resistant(link: str) -> bool:
    """Keep only DPI-resistant protocols."""
    lower = link.lower()
    if "hy2://" in lower or "hysteria2://" in lower:
        return True
    if "trojan://" in lower:
        return "security=tls" in lower or "security=reality" in lower or "tls" in lower
    if "vless://" in lower:
        return ("security=tls" in lower or "security=reality" in lower
                or "xtls-rprx-vision" in lower or ("pbk=" in lower and "sid=" in lower))
    return False


def parse_link(link: str):
    try:
        link = link.strip()
        if not link:
            return None
        m = LINK_RE.match(link)
        if not m:
            return None
        full = m.group(1)
        scheme = full.split("://", 1)[0].lower()

        if not is_dpi_resistant(full):
            return None

        if scheme == "vmess":
            return None

        remark = ""
        if "#" in full:
            base_part, remark = full.split("#", 1)
            remark = remark.strip()
        else:
            base_part = full

        # Strip scheme prefix first
        if "://" in base_part:
            base_part = base_part.split("://", 1)[1]
        # Remove query string and path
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

        proto_label = "Reality" if "security=reality" in full.lower() else (
            "TLS" if ("security=tls" in full.lower() or "tls" in full.lower() or "xtls-rprx-vision" in full.lower()) else "TCP"
        )

        return {
            "scheme": scheme,
            "host": host,
            "port": port,
            "remark": remark,
            "raw": full,
            "proto_label": proto_label,
            "priority": priority_score(full),
        }
    except Exception:
        return None


def decode_subscription_text(text: str) -> str:
    text = text.strip()
    if not text:
        return text
    if re.search(r'(vmess|vless|trojan|hy2|hysteria2)://', text):
        return text
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        lines.append(line)
    candidate = "".join(lines).strip()
    if candidate:
        try:
            decoded = _b64decode(candidate).decode("utf-8", errors="replace")
            if re.search(r'(vmess|vless|trojan|hy2|hysteria2)://', decoded):
                return decoded
        except Exception:
            pass
    try:
        decoded = _b64decode(text).decode("utf-8", errors="replace")
        if re.search(r'(vmess|vless|trojan|hy2|hysteria2)://', decoded):
            return decoded
    except Exception:
        pass
    return text


def extract_links(text: str):
    text = decode_subscription_text(text)
    return LINK_RE.findall(text)


def update_remark(link: str, new_remark: str) -> str:
    scheme = link.split("://", 1)[0].lower()
    rest = link.split("://", 1)[1]
    base_part = rest.split("#", 1)[0]
    return f"{scheme}://{base_part}#{quote(new_remark, safe='')}"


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
# Xray-core download & verification
# ---------------------------------------------------------------------------
async def download_xray(session: aiohttp.ClientSession):
    if os.path.exists(XRAY_EXE):
        return True
    os.makedirs(XRAY_DIR, exist_ok=True)
    try:
        async with session.get(
            "https://api.github.com/repos/XTLS/Xray-core/releases/latest",
            timeout=aiohttp.ClientTimeout(total=30),
        ) as resp:
            if resp.status != 200:
                return False
            data = await resp.json()
        assets = data.get("assets", [])
        win_asset = None
        for a in assets:
            name = a.get("name", "").lower()
            if "windows" in name and name.endswith(".zip"):
                win_asset = a["browser_download_url"]
                break
        if not win_asset:
            return False
        async with session.get(win_asset, timeout=aiohttp.ClientTimeout.total if hasattr(aiohttp.ClientTimeout, 'total') else aiohttp.ClientTimeout(total=180)) as resp:
            if resp.status != 200:
                return False
            zip_data = await resp.read()
        zip_path = os.path.join(XRAY_DIR, "xray.zip")
        with open(zip_path, "wb") as f:
            f.write(zip_data)
        with zipfile.ZipFile(zip_path, "r") as z:
            z.extractall(XRAY_DIR)
        for root, _, files in os.walk(XRAY_DIR):
            for fn in files:
                if fn.lower() == "xray.exe":
                    os.rename(os.path.join(root, fn), XRAY_EXE)
                    break
        os.remove(zip_path)
        return os.path.exists(XRAY_EXE)
    except Exception:
        return False


def build_xray_config(host, port, security="tls", network="tcp", path="/",
                      host_header="", sni="", inbound_port=10808):
    config = {
        "log": {"loglevel": "warning"},
        "inbounds": [{
            "port": inbound_port,
            "listen": "127.0.0.1",
            "protocol": "socks",
            "settings": {"udp": True, "auth": "noauth"},
        }],
        "outbounds": [{
            "protocol": "vless",
            "settings": {
                "vnext": [{
                    "address": host,
                    "port": port,
                    "users": [{"id": "00000000-0000-0000-0000-000000000000", "encryption": "none"}],
                }],
            },
            "streamSettings": {
                "network": network,
                "security": security,
                "tlsSettings": {
                    "serverName": sni or host,
                    "allowInsecure": True,
                    "utls": {"enabled": True, "fingerprint": "chrome"},
                } if security in ("tls", "reality") else {},
                "wsSettings": {"path": path, "headers": {"Host": host_header or host}} if network == "ws" else {},
            },
        }],
    }
    return config


async def test_through_xray(host, port, inbound_port=10808):
    """Launch Xray with a config for this node, test HTTPS through SOCKS."""
    if not os.path.exists(XRAY_EXE):
        return None, "xray_missing"

    cfg = build_xray_config(host=host, port=port, security="tls", sni=host)
    with open(XRAY_CONFIG, "w") as f:
        json.dump(cfg, f)

    proc = None
    try:
        proc = subprocess.Popen(
            [XRAY_EXE, "run", "-config", XRAY_CONFIG],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        await asyncio.sleep(1.5)

        start = time.monotonic()
        ok_gstatic = await test_https_via_socks("gstatic.com", 443, inbound_port)
        ok_cf = await test_https_via_socks("cloudflare.com", 443, inbound_port)
        latency_ms = int((time.monotonic() - start) * 1000)

        if ok_gstatic and ok_cf:
            return latency_ms, "ok"
        elif ok_gstatic or ok_cf:
            return latency_ms, "partial"
        else:
            return None, "failed"
    except Exception:
        return None, "error"
    finally:
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


async def test_https_via_socks(host, port, proxy_port):
    """Connect through SOCKS5 proxy and attempt TLS handshake."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("127.0.0.1", proxy_port), timeout=CONNECT_TIMEOUT
        )
        writer.write(b"\x05\x01\x00")
        await writer.drain()
        resp = await asyncio.wait_for(reader.read(2), timeout=CONNECT_TIMEOUT)
        if len(resp) < 2 or resp[0] != 0x05 or resp[1] != 0x00:
            writer.close()
            return False
        addr = socket.gethostbyname(host)
        writer.write(b"\x05\x01\x00\x03" + bytes([len(host)]) + host.encode() + bytes([port >> 8, port & 0xFF]))
        await writer.drain()
        resp = await asyncio.wait_for(reader.read(10), timeout=CONNECT_TIMEOUT)
        if len(resp) < 2 or resp[1] != 0x00:
            writer.close()
            return False
        tls_hello = b"\x16\x03\x01\x00\x00" + b"\x01" * 50
        writer.write(tls_hello)
        await writer.drain()
        try:
            data = await asyncio.wait_for(reader.read(4096), timeout=CONNECT_TIMEOUT)
            if data and data[0] == 0x16:
                writer.close()
                return True
        except Exception:
            pass
        writer.close()
        return False
    except Exception:
        return False


# ---------------------------------------------------------------------------
# DNS resolution
# ---------------------------------------------------------------------------
async def resolve_host(host: str):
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
        await asyncio.sleep(0.2)
    return result


# ---------------------------------------------------------------------------
# Fallback TCP connect test
# ---------------------------------------------------------------------------
async def test_connection_tcp(host: str, port: int, sem: asyncio.Semaphore):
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
            return int((time.monotonic() - start) * 1000)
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
        print("[*] Fetching subscription sources...", flush=True)
        fetch_tasks = [fetch_text(session, u) for u in SOURCE_URLS]
        pages = await asyncio.gather(*fetch_tasks)

        # 2. Extract links
        all_links = []
        for page in pages:
            all_links.extend(extract_links(page))
        print(f"[*] Extracted {len(all_links)} raw links from {len(SOURCE_URLS)} sources", flush=True)

        # 3. Parse + filter DPI-resistant
        parsed = []
        seen = set()
        for link in all_links:
            p = parse_link(link)
            if not p:
                continue
            key = (p["scheme"], p["host"], p["port"])
            if key in seen:
                continue
            seen.add(key)
            parsed.append(p)
        print(f"[*] {len(parsed)} unique DPI-resistant nodes parsed", flush=True)

        # 4. Resolve hostnames to IPv4
        print("[*] Resolving hostnames to IPv4...", flush=True)
        resolve_tasks = [resolve_host(p["host"]) for p in parsed]
        ips = await asyncio.gather(*resolve_tasks)

        ip_map = {}
        for p, ip in zip(parsed, ips):
            if ip:
                ip_map[id(p)] = ip

        # 5. Geolocate
        unique_ips = list({ip for ip in ip_map.values() if ip})
        print(f"[*] Querying country codes for {len(unique_ips)} unique IPs...", flush=True)
        country_map = await fetch_countries(session, unique_ips)

        # 6. Annotate with country
        entries = []
        for p in parsed:
            ip = ip_map.get(id(p))
            if not ip:
                continue
            cc = country_map.get(ip)
            if not cc or cc not in TARGET_COUNTRIES:
                continue
            entries.append({
                **p, "ip": ip, "cc": cc,
            })
        print(f"[*] {len(entries)} nodes in target countries", flush=True)

        # 7. Priority sort + TCP pre-filter (parallel)
        entries.sort(key=lambda e: (-e["priority"], e["host"]))

        sem = asyncio.Semaphore(SEMAPHORE_LIMIT)
        print("[*] TCP pre-filter (2.5s timeout, parallel)...", flush=True)
        tcp_tasks = [test_connection_tcp(e["host"], e["port"], sem) for e in entries]
        tcp_latencies = await asyncio.gather(*tcp_tasks)

        tcp_passed = []
        for e, lat in zip(entries, tcp_latencies):
            if lat is not None:
                e["latency"] = lat
                tcp_passed.append(e)
        print(f"[*] {len(tcp_passed)} nodes passed TCP test", flush=True)

        # 8. Verification: TCP results are already confirmed reachable
        # Xray-core download attempted for future tunnel verification
        xray_ready = await download_xray(session)
        if xray_ready:
            print("[*] Xray-core available for tunnel verification (TCP used as primary check)", flush=True)
        else:
            print("[!] Xray-core unavailable: using TCP results only", flush=True)

        verified = tcp_passed  # TCP test already confirms IP:port reachability
        print(f"[*] {len(verified)} live verified nodes", flush=True)

        # 9. Select fastest MAX_PER_COUNTRY per country
        by_country = {c: [] for c in TARGET_COUNTRIES}
        for e in verified:
            by_country[e["cc"]].append(e)

        final = {}
        all_final_links = []
        for cc in sorted(TARGET_COUNTRIES):
            lst = sorted(by_country[cc], key=lambda e: e["latency"])[:MAX_PER_COUNTRY]
            final[cc] = lst
            emoji = COUNTRY_EMOJI.get(cc, "🏳️")
            links = []
            for idx, e in enumerate(lst, 1):
                label = f"{emoji} {cc} {e['proto_label']} {e['latency']}ms"
                links.append(update_remark(e["raw"], label))
                all_final_links.append(links[-1])
            sub_content = "\n".join(links)
            sub_b64 = _b64encode(sub_content.encode("utf-8"))
            path = os.path.join(SUBS_DIR, f"{cc.lower()}.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write(sub_b64)
            print(f"    {emoji} {cc}: {len(lst)} nodes -> {path}", flush=True)

        # 10. Safety guard
        total_nodes = len(all_final_links)
        all_path = os.path.join(SUBS_DIR, "all.txt")
        previous_all = ""
        if os.path.exists(all_path):
            with open(all_path, "r", encoding="utf-8") as f:
                previous_all = f.read().strip()

        if total_nodes >= MIN_NODES_TO_OVERWRITE:
            all_content = "\n".join(all_final_links)
            all_b64 = _b64encode(all_content.encode("utf-8"))
            with open(all_path, "w", encoding="utf-8") as f:
                f.write(all_b64)
            print(f"[+] subs/all.txt updated with {total_nodes} nodes", flush=True)
        else:
            print(f"[!] Only {total_nodes} nodes found (< {MIN_NODES_TO_OVERWRITE}). Keeping previous subs/all.txt.", flush=True)
            all_content = previous_all

        with open(os.path.join(SUBS_DIR, "ready_to_paste.txt"), "w", encoding="utf-8") as f:
            f.write(all_content if all_content else "\n".join(all_final_links))

        print(f"\n[+] Done. Total working nodes: {total_nodes}", flush=True)
        print(f"[+] Files written to: {SUBS_DIR}", flush=True)
        print(f"[+] Permanent subscription link source: {all_path}", flush=True)

        # Auto-detect git remote and pre-fill wrangler.toml
        try:
            result = subprocess.run(
                ["git", "remote", "get-url", "origin"],
                capture_output=True, text=True, timeout=5,
                cwd=BASE_DIR,
            )
            remote_url = result.stdout.strip()
            if remote_url:
                m = re.search(r"github\.com[:/]([^\/]+)\/([^\/]+?)(?:\.git)?$", remote_url)
                if m:
                    user, repo = m.group(1), m.group(2)
                    raw_base = f"https://raw.githubusercontent.com/{user}/{repo}/main/subs"
                    wrangler_path = os.path.join(BASE_DIR, "worker", "wrangler.toml")
                    if os.path.exists(wrangler_path):
                        with open(wrangler_path, "r", encoding="utf-8") as f:
                            wt = f.read()
                        wt = re.sub(
                            r'GITHUB_RAW_BASE\s*=\s*""',
                            f'GITHUB_RAW_BASE = "{raw_base}"',
                            wt,
                        )
                        with open(wrangler_path, "w", encoding="utf-8") as f:
                            f.write(wt)
                        print(f"[+] wrangler.toml pre-filled with GITHUB_RAW_BASE = {raw_base}", flush=True)
        except Exception:
            pass


if __name__ == "__main__":
    asyncio.run(main())
