#!/usr/bin/env python3
"""
test_suite.py - Automated Self-Testing for V2Ray/Xray Subscription Engine

Tests:
* URI parsing (all supported protocols)
* Deduplication
* Base64 encoding and decoding
* Subscription validation
* Xray configuration generation
* Failover engine
* Recovery and backup restoration
* Atomic file replacement
* Windows path compatibility
* GitHub Actions workflow validation

Uses simulated failures for reliability tests.
Does not fabricate real-world network test results.
"""

import base64
import json
import os
import shutil
import sys
import tempfile
import time

# Add project root to path
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from config import (
    ensure_directories,
    WORKING_FILE,
    FAILED_FILE,
    SUB_B64_FILE,
    SUB_RAW_FILE,
    STATUS_FILE,
    BACKUP_DIR,
    atomic_write,
    backup_file,
    restore_file,
)
from utils import (
    extract_links,
    deduplicate_links,
    link_fingerprint,
    b64encode_str,
    b64decode_str,
    get_scheme,
    get_host_port,
    is_dpi_resistant,
    compute_health_score,
    load_blacklist,
    add_to_blacklist,
    remove_from_blacklist,
    is_blacklisted,
)
from builder import build_subscriptions, build_node_label
from failover import FailoverEngine, NodeEntry
from recovery import perform_startup_recovery, backup_subscription, restore_last_good_subscription

# ---------------------------------------------------------------------------
# Test counters
# ---------------------------------------------------------------------------
tests_passed = 0
tests_failed = 0
test_results = []


def test(name: str, condition: bool, detail: str = ""):
    """Record a test result."""
    global tests_passed, tests_failed
    if condition:
        tests_passed += 1
        test_results.append(f"  PASS: {name}")
    else:
        tests_failed += 1
        test_results.append(f"  FAIL: {name} - {detail}")


# ---------------------------------------------------------------------------
# Test 1: URI parsing
# ---------------------------------------------------------------------------
def test_uri_parsing():
    print("\n[TEST 1] URI Parsing")
    links = [
        "vless://uuid@1.2.3.4:443?security=tls#Test1",
        "vmess://eyJhZGQiOiIxLjIuMy40IiwicG9ydCI6NDQzfQ==#Test2",
        "trojan://pass@5.6.7.8:443?security=tls#Test3",
        "hy2://key@9.10.11.12:443#Test4",
        "hysteria2://key@13.14.15.16:443#Test5",
        "tuic://pass@17.18.19.20:443#Test6",
    ]
    for link in links:
        scheme = get_scheme(link)
        test(f"Scheme detection: {link[:20]}", scheme == link.split("://")[0].lower())
        host, port = None, None
        from utils import get_host_port
        host, port = get_host_port(link)
        test(f"Host:port parsing: {link[:20]}", host is not None and port is not None)

    # Test extraction from mixed text
    text = "Some text vless://uuid@1.2.3.4:443#A and trojan://pass@5.6.7.8:443#B here"
    extracted = extract_links(text)
    test("Extract 2 links from text", len(extracted) == 2)

    # Test DPI resistance
    test("Reality detected", is_dpi_resistant("vless://u@h:443?security=reality#x"))
    test("TLS detected", is_dpi_resistant("vless://u@h:443?security=tls#x"))
    test("Hysteria2 detected", is_dpi_resistant("hy2://k@h:443#x"))
    test("Non-DPI not detected", not is_dpi_resistant("vless://u@h:443?security=none#x"))


# ---------------------------------------------------------------------------
# Test 2: Deduplication
# ---------------------------------------------------------------------------
def test_deduplication():
    print("\n[TEST 2] Deduplication")
    links = [
        "vless://uuid@1.2.3.4:443#A",
        "vless://uuid@1.2.3.4:443#B",  # Same host:port, different remark
        "vmess://eyJhZGQiOiIxLjIuMy40IiwicG9ydCI6NDQzfQ==#C",
        "vless://uuid@1.2.3.4:443#D",  # Duplicate of first
    ]
    unique = deduplicate_links(links)
    test("Dedupe 4 to 2 unique (same host:port)", len(unique) == 2, f"Got {len(unique)}")

    # Fingerprint consistency
    fp1 = link_fingerprint(links[0])
    fp2 = link_fingerprint(links[3])  # Same as links[0]
    test("Fingerprint consistency", fp1 == fp2)


# ---------------------------------------------------------------------------
# Test 3: Base64 encoding/decoding
# ---------------------------------------------------------------------------
def test_base64():
    print("\n[TEST 3] Base64 Encoding/Decoding")
    from utils import b64encode_str, b64decode_str

    original = "vless://uuid@1.2.3.4:443?security=tls#Test"
    encoded = b64encode_str(original)
    decoded = b64decode_str(encoded)
    test("Base64 round-trip", decoded == original, f"Got: {decoded}")

    # Test with special characters
    original2 = "vless://uuid@1.2.3.4:443?security=tls#🇺🇸 US Node"
    encoded2 = b64encode_str(original2)
    decoded2 = b64decode_str(encoded2)
    test("Base64 with emoji remark", decoded2 == original2, f"Got: {decoded2}")


# ---------------------------------------------------------------------------
# Test 4: Subscription validation
# ---------------------------------------------------------------------------
def test_subscription_validation():
    print("\n[TEST 4] Subscription Validation")
    links = [
        "vless://uuid@1.2.3.4:443?security=tls#Node 1",
        "trojan://pass@5.6.7.8:443?security=tls#Node 2",
    ]
    # Convert to result dicts as builder expects
    working_results = []
    for l in links:
        working_results.append({
            "link": l,
            "latency_ms": None,
            "scheme": l.split("://", 1)[0].lower(),
            "attempts": 1,
            "consecutive_failures": 0,
        })
    result = build_subscriptions(working_results, max_nodes=10)
    raw = result["raw"]
    b64 = result["b64"]

    # Verify Base64 decodes to raw
    import base64
    decoded = base64.urlsafe_b64decode(b64 + "=" * (-len(b64) % 4)).decode()
    test("Base64 decodes to raw", decoded.strip() == raw.strip())

    # Verify both links present (check for protocol and remark)
    test("Both links in raw", "vless://" in raw and "trojan://" in raw)
    test("Node labels present", "VLESS" in raw and "TROJAN" in raw)

    # Verify stats
    test("Stats has exported_nodes", "exported_nodes" in result["stats"])
    test("Exported count correct", result["stats"]["exported_nodes"] == 2)


# ---------------------------------------------------------------------------
# Test 5: Xray configuration generation
# ---------------------------------------------------------------------------
def test_xray_config():
    print("\n[TEST 5] Xray Configuration Generation")
    from tester import build_xray_config

    # VLESS config
    cfg = build_xray_config("1.2.3.4", 443, 10808, "vless://uuid@1.2.3.4:443?security=tls#test")
    test("VLESS config has outbound", "outbounds" in cfg)
    test("VLESS protocol is vless", cfg["outbounds"][0]["protocol"] == "vless")
    test("VLESS has inbound", "inbounds" in cfg)
    test("VLESS inbound is socks", cfg["inbounds"][0]["protocol"] == "socks")

    # Trojan config
    cfg2 = build_xray_config("5.6.7.8", 443, 10809, "trojan://pass@5.6.7.8:443?security=tls#test")
    test("Trojan config protocol", cfg2["outbounds"][0]["protocol"] == "trojan")

    # Hysteria2 config
    cfg3 = build_xray_config("9.10.11.12", 443, 10810, "hy2://key@9.10.11.12:443#test")
    test("Hysteria2 protocol", cfg3["outbounds"][0]["protocol"] == "hysteria2")
    test("Hysteria2 network is udp", cfg3["outbounds"][0]["streamSettings"]["network"] == "udp")


# ---------------------------------------------------------------------------
# Test 6: Failover engine
# ---------------------------------------------------------------------------
def test_failover():
    print("\n[TEST 6] Failover Engine")
    import tempfile, shutil, os, glob
    # Clear state files from previous runs to avoid pollution
    data_dir = os.path.join(PROJECT_ROOT, "data")
    for pattern in ["failover_state.json", "blacklist.json", "health_scores.json"]:
        fpath = os.path.join(data_dir, pattern)
        if os.path.exists(fpath):
            os.remove(fpath)

    engine = FailoverEngine()

    # Add nodes
    engine.add_node("vless://a@1.1.1.1:443#A", latency_ms=50, country_code="US", protocol="vless")
    engine.add_node("vless://b@2.2.2.2:443#B", latency_ms=100, country_code="DE", protocol="vless")
    engine.add_node("vless://c@3.3.3.3:443#C", latency_ms=200, country_code="SG", protocol="vless")

    # Record successes/failures to affect scores
    engine.record_success("vless://a@1.1.1.1:443#A", 50)
    engine.record_success("vless://b@2.2.2.2:443#B", 100)
    engine.record_failure("vless://c@3.3.3.3:443#C", "timeout")

    ranked = engine.get_ranked_nodes()
    test("Ranked nodes returned", len(ranked) == 3, f"Got {len(ranked)}")
    if len(ranked) >= 2:
        test("Ranking by score descending", ranked[0].health_score >= ranked[1].health_score)

    # Test failover when active node fails
    engine.select_active_node()
    active_before = engine.active_node.link if engine.active_node else None
    test("Active node selected", active_before is not None)

    # Record 3 failures to blacklist
    engine.record_failure("vless://a@1.1.1.1:443#A", "timeout")
    engine.record_failure("vless://a@1.1.1.1:443#A", "timeout")
    engine.record_failure("vless://a@1.1.1.1:443#A", "timeout")

    from utils import is_blacklisted, load_blacklist
    bl = load_blacklist()
    test("Node blacklisted after max failures", is_blacklisted("vless://a@1.1.1.1:443#A", bl))

    stats = engine.get_stats()
    test("Failover stats has total_nodes", "total_nodes" in stats)


# ---------------------------------------------------------------------------
# Test 7: Recovery and backup restoration
# ---------------------------------------------------------------------------
def test_recovery():
    print("\n[TEST 7] Recovery and Backup")
    # Create a temporary subscription file
    test_dir = tempfile.mkdtemp()
    try:
        test_file = os.path.join(test_dir, "test_sub.txt")
        original_content = "vless://uuid@1.2.3.4:443#test"
        with open(test_file, "w") as f:
            f.write(original_content)

        # Backup
        bp = backup_file(test_file)
        test("Backup file created", bp is not None and os.path.exists(bp))

        # Modify original
        with open(test_file, "w") as f:
            f.write("MODIFIED")

        # Restore
        result = restore_file(bp, test_file)
        test("Restore from backup", result is True)

        with open(test_file, "r") as f:
            restored = f.read()
        test("Restored content matches", restored == original_content)

    finally:
        shutil.rmtree(test_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Test 8: Atomic file replacement
# ---------------------------------------------------------------------------
def test_atomic_write():
    print("\n[TEST 8] Atomic File Replacement")
    test_dir = tempfile.mkdtemp()
    try:
        test_file = os.path.join(test_dir, "atomic_test.txt")

        # Write initial content
        atomic_write(test_file, "content v1")
        with open(test_file, "r") as f:
            test("Initial write", f.read() == "content v1")

        # Write new content
        atomic_write(test_file, "content v2")
        with open(test_file, "r") as f:
            test("Atomic overwrite", f.read() == "content v2")

        # Verify no .tmp file left behind
        tmp_files = [f for f in os.listdir(test_dir) if f.endswith(".tmp")]
        test("No temp files left", len(tmp_files) == 0)

    finally:
        shutil.rmtree(test_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Test 9: Windows path compatibility
# ---------------------------------------------------------------------------
def test_windows_paths():
    print("\n[TEST 9] Windows Path Compatibility")
    from config import PROJECT_ROOT, DATA_DIR, SUB_DIR, CONFIG_DIR, LOGS_DIR
    test("Project root is absolute", os.path.isabs(PROJECT_ROOT))
    test("Data dir is absolute", os.path.isabs(DATA_DIR))
    test("Sub dir is absolute", os.path.isabs(SUB_DIR))
    test("Config dir is absolute", os.path.isabs(CONFIG_DIR))
    test("Logs dir is absolute", os.path.isabs(LOGS_DIR))

    # Test that paths use os.path.join (platform-appropriate separators)
    test("Paths use os.sep", "\\" in DATA_DIR or "/" in DATA_DIR)


# ---------------------------------------------------------------------------
# Test 10: Health scoring
# ---------------------------------------------------------------------------
def test_health_scoring():
    print("\n[TEST 10] Health Scoring")
    from utils import compute_health_score

    # Low latency, high success = high score
    score1 = compute_health_score(latency_ms=50, success_count=10, total_attempts=10,
                                   last_success_minutes=5, recent_failures=0)
    # High latency, low success = low score
    score2 = compute_health_score(latency_ms=1400, success_count=2, total_attempts=10,
                                   last_success_minutes=120, recent_failures=5)

    test("Good node has higher score", score1 > score2)
    test("Score is 0-100 range", 0 <= score1 <= 100 and 0 <= score2 <= 100)

    # Latency alone should not determine ranking
    score_fast_unreliable = compute_health_score(latency_ms=10, success_count=1, total_attempts=10,
                                                  last_success_minutes=100, recent_failures=8)
    score_slow_reliable = compute_health_score(latency_ms=500, success_count=9, total_attempts=10,
                                                last_success_minutes=5, recent_failures=0)
    test("Reliable beats fast-but-unreliable", score_slow_reliable > score_fast_unreliable)


# ---------------------------------------------------------------------------
# Test 11: GitHub Actions workflow validation
# ---------------------------------------------------------------------------
def test_github_actions():
    print("\n[TEST 11] GitHub Actions Workflow Validation")
    workflow_path = os.path.join(PROJECT_ROOT, ".github", "workflows", "update_sub.yml")
    test("Workflow file exists", os.path.exists(workflow_path))

    if os.path.exists(workflow_path):
        with open(workflow_path, "r") as f:
            content = f.read()
        test("Has cron schedule", "cron" in content and "*/2" in content)
        test("Has workflow_dispatch", "workflow_dispatch" in content)
        test("Has Python setup", "setup-python" in content)
        test("Has GITHUB_TOKEN", "GITHUB_TOKEN" in content)
        test("Has harvester step", "harvester.py" in content)
        test("Has tester step", "tester.py" in content)
        test("Has builder step", "builder.py" in content)
        test("No hardcoded secrets", "password" not in content.lower() and "secret_key" not in content.lower())


# ---------------------------------------------------------------------------
# Test 12: Node labeling
# ---------------------------------------------------------------------------
def test_node_labeling():
    print("\n[TEST 12] Node Labeling")
    label = build_node_label("vless://u@h:443?security=tls", 42, "NL", "vless", 85.0)
    test("Label has country", "NL" in label)
    test("Label has protocol", "VLESS" in label)
    test("Label has latency", "42ms" in label)
    test("Label has score", "85" in label)


# ---------------------------------------------------------------------------
# Run all tests
# ---------------------------------------------------------------------------
def main():
    global tests_passed, tests_failed

    print("=" * 60)
    print("V2Ray/Xray Subscription Engine - Test Suite")
    print("=" * 60)

    ensure_directories()

    test_uri_parsing()
    test_deduplication()
    test_base64()
    test_subscription_validation()
    test_xray_config()
    test_failover()
    test_recovery()
    test_atomic_write()
    test_windows_paths()
    test_health_scoring()
    test_github_actions()
    test_node_labeling()

    print("\n" + "=" * 60)
    print(f"Results: {tests_passed} passed, {tests_failed} failed")
    print("=" * 60)

    if tests_failed > 0:
        print("\nFailed tests:")
        for r in test_results:
            if r.startswith("  FAIL"):
                print(r)

    return tests_failed == 0


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
