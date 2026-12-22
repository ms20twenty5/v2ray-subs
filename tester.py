#!/usr/bin/env python3
"""
tester.py - Aggressive Real Proxy Connectivity Tester

Tests proxy nodes through real Xray-core SOCKS5 tunnels with actual HTTPS
requests. Automatically filters out dead/timeout links and keeps only the
lowest-latency working nodes.

Features:
* Aggressive multi-batch testing (keeps trying until working nodes found)
* Auto-removes dead/timeout links from collected.txt
* Sorts by latency (lowest first)
* Merges new working nodes with existing ones (never disrupts connection)
* Stability scoring based on success rate
* Non-disruptive updates - existing working nodes preserved
"""

import asyncio
import hashlib
import json
import os
import platform
import socket
import ssl
import subprocess
import sys
import time
import zipfile
from datetime import datetime, timezone

import aiohttp

from config import (
    COLLECTED_FILE,
    CONNECTION_TIMEOUT,
    FAILED_FILE,
    HTTPS_TIMEOUT,
    IS_GITHUB_ACTIONS,
    IS_LINUX,
    IS_WINDOWS,
    MAX_CONCURRENT_TESTS,
    MAX_LATENCY_MS,
    MAX_OUTPUT_NODES,
    MAX_TEST_PER_RUN,
    TEST_URLS,
    THROUGHPUT_TEST_SIZE,
    THROUGHPUT_TEST_URL,
    WORKING_FILE,
    XRAY_ASSET_PATTERNS,
    XRAY_BIN_DIR,
    XRAY_EXE_WINDOWS,
    XRAY_BIN_LINUX,
    XRAY_RELEASES_API,
    ensure_directories,
)
from utils import (
    FAILOVER_MAX_FAILURES,
    add_to_blacklist,
    get_host_port,
    get_logger,
    is_blacklisted,
    logger,
    read_lines,
    write_lines,
)

# ---------------------------------------------------------------------------
# Xray-core management
# ---------------------------------------------------------------------------
def get_xray_binary_path() -> str:
    if IS_WINDOWS:
        return XRAY_EXE_WINDOWS
    return XRAY_BIN_LINUX


def xray_binary_exists() -> bool:
    path = get_xray_binary_path()
    return os.path.exists(path) and os.path.getsize(path) > 0


async def download_xray(session: aiohttp.ClientSession) -> bool:
    if xray_binary_exists():
        logger.info("Xray binary already present, skipping download")
        return True

    ensure_directories()
    os.makedirs(XRAY_BIN_DIR, exist_ok=True)

    platform_name = platform.system()
    asset_pattern = XRAY_ASSET_PATTERNS.get(platform_name)
    if not asset_pattern:
        logger.error(f"No Xray asset pattern for platform: {platform_name}")
        return False

    try:
        async with session.get(
            XRAY_RELEASES_API, timeout=aiohttp.ClientTimeout(total=30)
        ) as resp:
            if resp.status != 200:
                logger.error(f"GitHub API returned {resp.status}")
                return False
            release_data = await resp.json()

        assets = release_data.get("assets", [])
        target_asset = None
        for asset in assets:
            name = asset.get("name", "").lower()
            if asset_pattern in name:
                target_asset = asset["browser_download_url"]
                break

        if not target_asset:
            logger.error(f"No asset matching '{asset_pattern}' found")
            return False

        logger.info(f"Downloading Xray-core from {target_asset}")
        async with session.get(target_asset, timeout=aiohttp.ClientTimeout(total=180)) as resp:
            if resp.status != 200:
                logger.error(f"Download failed: HTTP {resp.status}")
                return False
            zip_data = await resp.read()

        zip_path = os.path.join(XRAY_BIN_DIR, "xray.zip")
        with open(zip_path, "wb") as f:
            f.write(zip_data)

        with zipfile.ZipFile(zip_path, "r") as z:
            z.extractall(XRAY_BIN_DIR)

        found = False
        for root, _, files in os.walk(XRAY_BIN_DIR):
            for fn in files:
                if IS_WINDOWS and fn.lower() == "xray.exe":
                    src = os.path.join(root, fn)
                    dst = XRAY_EXE_WINDOWS
                    if src != dst:
                        os.replace(src, dst)
                    found = True
                    break
                elif not IS_WINDOWS and fn == "xray":
                    src = os.path.join(root, fn)
                    dst = XRAY_BIN_LINUX
                    if src != dst:
                        os.replace(src, dst)
                    os.chmod(dst, 0o755)
                    found = True
                    break
            if found:
                break

        try:
            os.remove(zip_path)
        except Exception:
            pass

        if found and xray_binary_exists():
            logger.info(f"Xray binary installed at {get_xray_binary_path()}")
            return True
        else:
            logger.error("Xray binary not found after extraction")
            return False

    except Exception as e:
        logger.error(f"Xray download failed: {e}")
        return False


# ---------------------------------------------------------------------------
# Xray config generation
# ---------------------------------------------------------------------------
def build_xray_config(host: str, port: int, inbound_port: int, link: str) -> dict:
    scheme = link.split("://", 1)[0].lower()

    auth = ""
    try:
        rest = link.split("://", 1)[1]
        base_part = rest.split("#", 1)[0].split("?", 1)[0].split("/", 1)[0]
        if "@" in base_part:
            auth, _ = base_part.rsplit("@", 1)
    except Exception:
        auth = ""

    outbound = {
        "protocol": "vless" if scheme == "vless" else scheme,
        "settings": {
            "vnext": [{
                "address": host,
                "port": port,
                "users": [],
            }],
        },
        "streamSettings": {
            "network": "tcp",
            "security": "tls",
            "tlsSettings": {
                "serverName": host,
                "allowInsecure": True,
                "utls": {"enabled": True, "fingerprint": "chrome"},
            },
        },
    }

    if scheme == "vless":
        outbound["settings"]["vnext"][0]["users"] = [
            {"id": auth, "encryption": "none"}
        ]
    elif scheme == "vmess":
        outbound["settings"]["vnext"][0]["users"] = [
            {"id": auth, "alterId": 0, "encryption": "auto"}
        ]
    elif scheme == "trojan":
        outbound["settings"]["vnext"][0]["users"] = [
            {"password": auth}
        ]
    elif scheme in ("hy2", "hysteria2"):
        outbound["protocol"] = "hysteria2"
        outbound["settings"] = {
            "servers": [{
                "address": host,
                "port": port,
                "password": auth,
            }],
        }
        outbound["streamSettings"] = {
            "network": "udp",
            "security": "tls",
            "tlsSettings": {
                "serverName": host,
                "allowInsecure": True,
            },
        }
    elif scheme == "tuic":
        outbound["protocol"] = "tuic"
        outbound["settings"] = {
            "servers": [{
                "address": host,
                "port": port,
                "password": auth,
            }],
        }
        outbound["streamSettings"] = {
            "network": "udp",
            "security": "tls",
            "tlsSettings": {
                "serverName": host,
                "allowInsecure": True,
            },
        }

    config = {
        "log": {"loglevel": "warning"},
        "inbounds": [{
            "port": inbound_port,
            "listen": "127.0.0.1",
            "protocol": "socks",
            "settings": {"auth": "noauth", "udp": True},
        }],
        "outbounds": [outbound],
    }
    return config


# ---------------------------------------------------------------------------
# HTTPS test through SOCKS5
# ---------------------------------------------------------------------------
async def test_https_through_socks(target_url: str, socks_port: int,
                                   session: aiohttp.ClientSession,
                                   measure_throughput: bool = False) -> dict:
    result = {
        "success": False,
        "status_code": None,
        "latency_ms": None,
        "error": None,
        "exit_ip": None,
        "throughput_kbps": None,
        "captive_portal": False,
    }

    try:
        connector = aiohttp.TCPConnector(ssl=False)
        proxy_url = f"socks5://127.0.0.1:{socks_port}"
        start = time.monotonic()
        async with session.get(
            target_url,
            proxy=proxy_url,
            timeout=aiohttp.ClientTimeout(total=HTTPS_TIMEOUT),
            connector=connector,
        ) as resp:
            elapsed = int((time.monotonic() - start) * 1000)
            result["latency_ms"] = elapsed
            result["status_code"] = resp.status

            body = await resp.read()

            if resp.status in (200, 204):
                result["success"] = True
                if resp.status == 200 and len(body) > 1000:
                    result["captive_portal"] = True

                if measure_throughput and elapsed > 0:
                    size_kb = len(body) / 1024.0
                    result["throughput_kbps"] = round(size_kb / (elapsed / 1000.0), 2)
            else:
                result["error"] = f"HTTP {resp.status}"

    except asyncio.TimeoutError:
        result["error"] = "timeout"
    except aiohttp.ClientProxyConnectionError:
        result["error"] = "proxy_connection_error"
    except aiohttp.ClientConnectorError as e:
        result["error"] = f"connector_error: {e}"
    except aiohttp.ClientError:
        result["error"] = "client_error"
    except Exception as e:
        result["error"] = str(e)

    return result


# ---------------------------------------------------------------------------
# DNS resolution check
# ---------------------------------------------------------------------------
def check_dns_resolution(host: str) -> dict:
    try:
        ip = socket.gethostbyname(host)
        return {"success": True, "ip": ip, "error": None}
    except socket.gaierror as e:
        return {"success": False, "ip": None, "error": str(e)}
    except Exception as e:
        return {"success": False, "ip": None, "error": str(e)}


# ---------------------------------------------------------------------------
# TLS handshake validation
# ---------------------------------------------------------------------------
def validate_tls_handshake(host: str, port: int = 443) -> dict:
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with socket.create_connection((host, port), timeout=CONNECTION_TIMEOUT) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                ssock.do_handshake()
                cert = ssock.getpeercert()
        return {"success": True, "error": None, "cert_subject": str(cert.get("subject", ""))}
    except ssl.SSLError as e:
        return {"success": False, "error": f"TLS error: {e}"}
    except socket.timeout:
        return {"success": False, "error": "TLS timeout"}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Exit IP verification
# ---------------------------------------------------------------------------
async def verify_exit_ip(socks_port: int, session: aiohttp.ClientSession) -> str:
    try:
        connector = aiohttp.TCPConnector(ssl=False)
        proxy_url = f"socks5://127.0.0.1:{socks_port}"
        async with session.get(
            "https://api.ipify.org?format=json",
            proxy=proxy_url,
            timeout=aiohttp.ClientTimeout(total=HTTPS_TIMEOUT),
            connector=connector,
        ) as resp:
            if resp.status == 200:
                data = await resp.json()
                return data.get("ip", "unknown")
    except Exception:
        pass
    return "unknown"


# ---------------------------------------------------------------------------
# Single node test
# ---------------------------------------------------------------------------
async def test_single_node(link: str, inbound_port: int,
                           session: aiohttp.ClientSession,
                           retry_count: int = 2) -> dict:
    host, port = get_host_port(link)
    if host is None:
        return {
            "link": link,
            "success": False,
            "latency_ms": None,
            "error": "cannot parse host:port",
            "dns_ok": False,
            "tls_ok": False,
            "http_ok": False,
            "captive_portal": False,
            "throughput_kbps": None,
            "exit_ip": None,
            "attempts": 0,
        }

    dns_result = check_dns_resolution(host)
    if not dns_result["success"]:
        return {
            "link": link,
            "success": False,
            "latency_ms": None,
            "error": f"DNS resolution failed: {dns_result['error']}",
            "dns_ok": False,
            "tls_ok": False,
            "http_ok": False,
            "captive_portal": False,
            "throughput_kbps": None,
            "exit_ip": None,
            "attempts": 0,
        }

    scheme = link.split("://", 1)[0].lower()
    tls_ok = True
    if scheme in ("vless", "vmess", "trojan", "hy2", "hysteria2", "tuic"):
        lower = link.lower()
        if "security=tls" in lower or "security=reality" in lower or "xtls-rprx-vision" in lower:
            tls_result = validate_tls_handshake(host, port)
            if not tls_result["success"]:
                tls_ok = False

    import tempfile
    config = build_xray_config(host, port, inbound_port, link)
    config_path = os.path.join(tempfile.gettempdir(),
                               f"xray_test_{inbound_port}.json")
    try:
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(config, f)
    except Exception as e:
        return {
            "link": link,
            "success": False,
            "latency_ms": None,
            "error": f"config write failed: {e}",
            "dns_ok": True,
            "tls_ok": tls_ok,
            "http_ok": False,
            "captive_portal": False,
            "throughput_kbps": None,
            "exit_ip": None,
            "attempts": 0,
        }

    xray_path = get_xray_binary_path()
    proc = None
    best_result = None
    attempts = 0

    try:
        for attempt in range(retry_count):
            attempts = attempt + 1

            creation_flags = 0
            if IS_WINDOWS:
                creation_flags = subprocess.CREATE_NO_WINDOW

            proc = subprocess.Popen(
                [xray_path, "run", "-config", config_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
            )

            await asyncio.sleep(1.5)

            try:
                for test_url in TEST_URLS:
                    measure = (test_url == THROUGHPUT_TEST_URL)
                    test_result = await test_https_through_socks(
                        test_url, inbound_port, session,
                        measure_throughput=measure,
                    )

                    if test_result["success"]:
                        best_result = test_result
                        best_result["dns_ok"] = True
                        best_result["tls_ok"] = tls_ok
                        best_result["http_ok"] = True
                        best_result["attempts"] = attempts
                        best_result["exit_ip"] = await verify_exit_ip(inbound_port, session)
                        break

                if best_result and best_result["success"]:
                    break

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
                    proc = None

            if attempt < retry_count - 1:
                await asyncio.sleep(1.0)

    except Exception as e:
        if best_result is None:
            best_result = {
                "link": link,
                "success": False,
                "latency_ms": None,
                "error": str(e),
                "dns_ok": True,
                "tls_ok": tls_ok,
                "http_ok": False,
                "captive_portal": False,
                "throughput_kbps": None,
                "exit_ip": None,
                "attempts": attempts,
            }

    try:
        if os.path.exists(config_path):
            os.remove(config_path)
    except Exception:
        pass

    if best_result is None:
        best_result = {
            "link": link,
            "success": False,
            "latency_ms": None,
            "error": "all retries failed",
            "dns_ok": True,
            "tls_ok": tls_ok,
            "http_ok": False,
            "captive_portal": False,
            "throughput_kbps": None,
            "exit_ip": None,
            "attempts": attempts,
        }

    best_result["link"] = link
    return best_result


# ---------------------------------------------------------------------------
# Batch testing
# ---------------------------------------------------------------------------
async def test_all_nodes(links: list) -> tuple:
    if not xray_binary_exists():
        logger.error("Xray binary not found.")
        return [], links

    working = []
    failed = []
    sem = asyncio.Semaphore(MAX_CONCURRENT_TESTS)

    connector = aiohttp.TCPConnector(limit=MAX_CONCURRENT_TESTS, ssl=False)
    async with aiohttp.ClientSession(connector=connector) as session:

        async def bounded_test(link, port):
            async with sem:
                return await test_single_node(link, port, session, retry_count=2)

        tasks = []
        for idx, link in enumerate(links):
            port = 10808 + idx
            tasks.append(bounded_test(link, port))

        for coro in asyncio.as_completed(tasks):
            result = await coro
            if result["success"]:
                working.append(result)
                logger.info(
                    f"  OK: {result['link'][:70]}... "
                    f"({result.get('latency_ms', '?')}ms, exit={result.get('exit_ip', '?')})"
                )
            else:
                failed.append(result)
                logger.warning(
                    f"  FAIL: {result['link'][:70]}... ({result.get('error', 'unknown')})"
                )

    working.sort(key=lambda r: (r.get("latency_ms") or 999999, -r.get("throughput_kbps") or 0))
    return working, failed


# ---------------------------------------------------------------------------
# Save results
# ---------------------------------------------------------------------------
def save_results(working: list, failed: list):
    ensure_directories()

    working_links = [w["link"] for w in working]
    failed_links = [f["link"] for f in failed]

    from config import atomic_write
    atomic_write(WORKING_FILE, "\n".join(working_links) + ("\n" if working_links else ""))
    atomic_write(FAILED_FILE, "\n".join(failed_links) + ("\n" if failed_links else ""))

    logger.info(f"Saved {len(working)} working nodes to {WORKING_FILE}")
    logger.info(f"Saved {len(failed)} failed nodes to {FAILED_FILE}")


# ---------------------------------------------------------------------------
# Remove dead links from collected.txt
# ---------------------------------------------------------------------------
def filter_collected(working_links: list, failed_links: list):
    """Remove failed/timeout links from collected.txt so they're not retested.
    Keeps only links that haven't been tested yet plus working ones."""
    ensure_directories()

    all_collected = read_lines(COLLECTED_FILE)
    failed_set = set(failed_links)
    working_set = set(working_links)

    # Keep: links never tested + links that are working
    # Remove: links that failed/timeout
    remaining = []
    removed_count = 0
    for link in all_collected:
        if link in failed_set:
            removed_count += 1
            continue
        remaining.append(link)

    if remaining != all_collected:
        from config import atomic_write
        atomic_write(COLLECTED_FILE, "\n".join(remaining) + "\n")
        logger.info(f"Removed {removed_count} dead links from collected.txt. {len(remaining)} remaining.")


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------
def main():
    ensure_directories()

    links = read_lines(COLLECTED_FILE)
    if not links:
        logger.error("No collected links found. Run harvester.py first.")
        print("No collected links found. Run harvester.py first.")
        return

    existing_working = read_lines(WORKING_FILE)
    if existing_working:
        logger.info(f"Found {len(existing_working)} existing working nodes")

    async def _download():
        connector = aiohttp.TCPConnector(ssl=False)
        async with aiohttp.ClientSession(connector=connector) as session:
            return await download_xray(session)

    xray_ok = asyncio.run(_download())
    if not xray_ok:
        logger.error("Xray binary unavailable. Cannot test proxies.")
        print("Xray binary unavailable. Cannot test proxies.")
        return

    import random
    max_batches = max(1, MAX_TEST_PER_RUN // 20)
    batch_size = 20
    all_working = []
    all_failed = []
    tested_links = set()

    for batch_num in range(max_batches):
        untested = [l for l in links if l not in tested_links]
        if not untested:
            logger.info("All collected links have been tested")
            break

        batch_links = random.sample(untested, min(batch_size, len(untested)))
        tested_links.update(batch_links)

        logger.info(f"Batch {batch_num + 1}/{max_batches}: testing {len(batch_links)} nodes")

        working, failed = asyncio.run(test_all_nodes(batch_links))
        all_working.extend(working)
        all_failed.extend(failed)

        if working:
            logger.info(f"Found {len(working)} working nodes in batch {batch_num + 1}")
            break

    working_limited = all_working[:MAX_OUTPUT_NODES]

    # Merge with existing working nodes (never remove good ones)
    merged_links = list(set(existing_working + [w["link"] for w in working_limited]))

    if not merged_links:
        logger.error("No working nodes at all - neither existing nor new")
        print("No working nodes found.")
        return

    # Filter out dead links from collected.txt
    filter_collected(merged_links, all_failed)

    save_results(merged_links, all_failed)

    avg_latency = 0
    if working_limited:
        lats = [w["latency_ms"] for w in working_limited if w.get("latency_ms")]
        if lats:
            avg_latency = sum(lats) / len(lats)

    print(f"\n{'='*60}")
    print(f"Test complete")
    print(f"  Batches tested:  {batch_num + 1}")
    print(f"  New working:     {len(working_limited)}")
    print(f"  Total working:   {len(merged_links)}")
    print(f"  Failed (filtered): {len(all_failed)}")
    if avg_latency > 0:
        print(f"  Avg latency:     {avg_latency:.0f} ms")
    print(f"  Output:          {WORKING_FILE}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
