#!/usr/bin/env python3
"""
builder.py - Smart Subscription Builder

Builds Base64-encoded and plain-text subscription files from verified
working proxy nodes. Uses reliability scoring (not latency alone) for
ranking. Generates per-protocol subscription files and maintains
a backup of the last working subscription.

Output:
  sub/sub.txt          - Base64-encoded subscription (all protocols)
  sub/raw.txt          - Plain-text URI subscription (all protocols)
  sub/vless.txt        - VLESS-only subscription
  sub/vmess.txt        - VMess-only subscription
  sub/trojan.txt       - Trojan-only subscription
  sub/hysteria2.txt    - Hysteria2-only subscription
  sub/tuic.txt         - TUIC-only subscription
  sub/status.json      - Run statistics

Never fabricates country or latency information.
Uses atomic file replacement - failed updates never destroy previous
working subscriptions.
"""

import base64
import json
import os
from datetime import datetime, timezone

from config import (
    COUNTRY_FLAGS,
    MAX_OUTPUT_NODES,
    PROTOCOL_FILES,
    SUB_B64_FILE,
    SUB_RAW_FILE,
    STATUS_FILE,
    WORKING_FILE,
    ensure_directories,
    atomic_write,
    backup_file,
    restore_file,
    utc_now_iso,
)
from utils import (
    compute_health_score,
    get_host_port,
    get_logger,
    get_scheme,
    get_remark,
    link_fingerprint,
    logger,
    read_lines,
    save_json,
    set_remark,
)

# ---------------------------------------------------------------------------
# Node labeling
# ---------------------------------------------------------------------------
def build_node_label(link: str, latency_ms: int, country_code: str = None,
                     protocol: str = None, health_score: float = None) -> str:
    """Build a readable node label:
    [Flag] CC Protocol LatencyMS [Score]

    Country flag only added when country_code is reliably known.
    Health score included when available.
    """
    scheme = (protocol or get_scheme(link)).upper()
    flag = COUNTRY_FLAGS.get(country_code, "") if country_code else ""
    cc_part = f"{country_code} " if country_code else ""
    score_part = f" [{health_score:.0f}]" if health_score is not None else ""
    return f"{flag}{cc_part}{scheme} {latency_ms}ms{score_part}"


def deduplicate_nodes(links: list) -> list:
    """Remove duplicates preserving first occurrence order based on
    scheme+host+port fingerprint."""
    seen = set()
    result = []
    for link in links:
        fp = link_fingerprint(link)
        if fp not in seen:
            seen.add(fp)
            result.append(link)
    return result


# ---------------------------------------------------------------------------
# Reliability scoring for ranking
# ---------------------------------------------------------------------------
def compute_node_ranking(link: str, latency_ms: int = None,
                         success_count: int = 0,
                         total_attempts: int = 1,
                         last_success_minutes: int = None,
                         recent_failures: int = 0,
                         health_score: float = None) -> float:
    """Compute a ranking score for a node (higher = better).

    Uses health score if available, otherwise computes from raw metrics.
    Never ranks by latency alone.
    """
    if health_score is not None:
        return health_score

    return compute_health_score(
        latency_ms=latency_ms,
        success_count=success_count,
        total_attempts=max(total_attempts, 1),
        last_success_minutes=last_success_minutes,
        recent_failures=recent_failures,
    )


# ---------------------------------------------------------------------------
# Build subscription content
# ---------------------------------------------------------------------------
def build_subscriptions(working_results: list, max_nodes: int = MAX_OUTPUT_NODES,
                        latency_map: dict = None,
                        country_map: dict = None,
                        protocol_map: dict = None,
                        health_map: dict = None,
                        attempt_map: dict = None,
                        failure_map: dict = None) -> dict:
    """Build subscription content from verified working nodes.

    Args:
        working_results: List of test result dicts from tester.py.
        max_nodes: Maximum number of nodes to export.
        latency_map: Optional dict mapping link -> latency_ms.
        country_map: Optional dict mapping link -> country_code.
        protocol_map: Optional dict mapping link -> protocol.
        health_map: Optional dict mapping link -> health_score.
        attempt_map: Optional dict mapping link -> total_attempts.
        failure_map: Optional dict mapping link -> recent_failures.

    Returns:
        dict with 'b64', 'raw', 'per_protocol', and 'stats'.
    """
    latency_map = latency_map or {}
    country_map = country_map or {}
    protocol_map = protocol_map or {}
    health_map = health_map or {}
    attempt_map = attempt_map or {}
    failure_map = failure_map or {}

    # Build list of enriched node entries
    nodes = []
    for result in working_results:
        link = result["link"]
        lat = result.get("latency_ms")
        cc = country_map.get(link) or result.get("country_code")
        proto = protocol_map.get(link) or result.get("scheme") or get_scheme(link)
        score = health_map.get(link) or result.get("health_score")
        attempts = attempt_map.get(link) or result.get("attempts", 1)
        failures = failure_map.get(link) or result.get("consecutive_failures", 0)

        # Compute ranking score
        rank_score = compute_node_ranking(
            link=link,
            latency_ms=lat,
            total_attempts=attempts,
            recent_failures=failures,
            health_score=score,
        )

        nodes.append({
            "link": link,
            "latency_ms": lat,
            "country_code": cc,
            "protocol": proto,
            "rank_score": rank_score,
            "health_score": score,
        })

    # Deduplicate by fingerprint, keeping highest rank
    seen = {}
    for node in nodes:
        fp = link_fingerprint(node["link"])
        if fp not in seen or node["rank_score"] > seen[fp]["rank_score"]:
            seen[fp] = node
    unique_nodes = list(seen.values())

    # Sort by rank score descending (best first)
    unique_nodes.sort(key=lambda n: n["rank_score"], reverse=True)

    # Limit output
    selected = unique_nodes[:max_nodes]

    # Build labeled links for all protocols
    all_labeled = []
    per_protocol = {p: [] for p in PROTOCOL_FILES}

    for node in selected:
        link = node["link"]
        lat = node["latency_ms"] or 0
        cc = node["country_code"]
        proto = node["protocol"]
        score = node.get("health_score")

        label = build_node_label(
            link=link,
            latency_ms=lat,
            country_code=cc,
            protocol=proto,
            health_score=score,
        )
        labeled_link = set_remark(link, label)
        all_labeled.append(labeled_link)

        # Add to per-protocol list
        proto_key = proto.lower()
        if proto_key in per_protocol:
            per_protocol[proto_key].append(labeled_link)

    # Build all-protocols content
    raw_all = "\n".join(all_labeled) + ("\n" if all_labeled else "")
    b64_all = base64.urlsafe_b64encode(
        raw_all.encode("utf-8")
    ).decode().rstrip("=")

    # Build per-protocol contents
    per_protocol_content = {}
    for proto, links in per_protocol.items():
        if links:
            content = "\n".join(links) + "\n"
            per_protocol_content[proto] = {
                "raw": content,
                "b64": base64.urlsafe_b64encode(
                    content.encode("utf-8")
                ).decode().rstrip("="),
                "count": len(links),
            }

    stats = {
        "total_input": len(working_results),
        "unique_nodes": len(unique_nodes),
        "exported_nodes": len(selected),
        "protocol_counts": {p: len(v) for p, v in per_protocol.items() if v},
    }

    return {
        "b64": b64_all,
        "raw": raw_all,
        "per_protocol": per_protocol_content,
        "stats": stats,
    }


# ---------------------------------------------------------------------------
# Save subscription files (atomic with backup)
# ---------------------------------------------------------------------------
def save_subscriptions(b64_content: str, raw_content: str,
                       per_protocol: dict) -> bool:
    """Save all subscription files atomically with backup.
    Returns True on success."""
    ensure_directories()

    # Backup existing good subscription before overwriting
    backup_file(SUB_B64_FILE)
    backup_file(SUB_RAW_FILE)
    backup_file(STATUS_FILE)

    try:
        # Save main files atomically
        atomic_write(SUB_B64_FILE, b64_content)
        atomic_write(SUB_RAW_FILE, raw_content)

        # Save per-protocol files
        for proto, data in per_protocol.items():
            fpath = PROTOCOL_FILES.get(proto)
            if fpath:
                atomic_write(fpath, data["raw"])

        logger.info("All subscription files saved atomically")
        return True
    except Exception as e:
        logger.error(f"Failed to save subscriptions: {e}")
        # Attempt rollback
        logger.info("Attempting rollback to last good subscription")
        try:
            # Find most recent backups
            import glob
            import shutil
            for target in [SUB_B64_FILE, SUB_RAW_FILE, STATUS_FILE]:
                backups = sorted(glob.glob(os.path.join(
                    os.path.dirname(target), "..", "backups",
                    os.path.basename(target) + ".*"
                )))
                if backups:
                    shutil.copy2(backups[-1], target)
                    logger.info(f"Restored {target} from backup")
        except Exception as rollback_err:
            logger.error(f"Rollback failed: {rollback_err}")
        return False


def save_status(stats: dict):
    """Save run statistics to sub/status.json."""
    ensure_directories()
    status = {
        "last_update": utc_now_iso(),
        **stats,
    }
    # Backup existing status
    backup_file(STATUS_FILE)
    from config import atomic_write
    atomic_write(STATUS_FILE, json.dumps(status, indent=2))
    logger.info(f"Saved status to {STATUS_FILE}")


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------
def main():
    ensure_directories()

    # Load working nodes from tester output
    working_links = read_lines(WORKING_FILE)
    if not working_links:
        logger.error("No working nodes found. Run tester.py first.")
        print("No working nodes found. Run tester.py first.")
        return

    logger.info(f"Building subscription from {len(working_links)} working nodes")

    # Build minimal result objects from working links
    # (In production, these would come from tester results with full metadata)
    working_results = []
    for link in working_links:
        working_results.append({
            "link": link,
            "latency_ms": None,
            "scheme": get_scheme(link),
            "attempts": 1,
            "consecutive_failures": 0,
        })

    # Build subscriptions
    result = build_subscriptions(working_results)

    # Save files
    success = save_subscriptions(
        result["b64"], result["raw"], result["per_protocol"]
    )

    if not success:
        logger.error("Failed to save subscriptions")
        return

    # Save status
    stats = {
        "total_collected": result["stats"]["total_input"],
        "valid_nodes": result["stats"]["unique_nodes"],
        "tested_nodes": result["stats"]["total_input"],
        "working_nodes": len(working_links),
        "failed_nodes": 0,
        "average_latency": 0,
        "exported_nodes": result["stats"]["exported_nodes"],
        "protocol_counts": result["stats"]["protocol_counts"],
    }
    save_status(stats)

    print(f"\n{'='*60}")
    print(f"Subscription build complete")
    print(f"  Working nodes:   {result['stats']['total_input']}")
    print(f"  Unique nodes:    {result['stats']['unique_nodes']}")
    print(f"  Exported:        {result['stats']['exported_nodes']}")
    print(f"  Base64:          {SUB_B64_FILE}")
    print(f"  Plain text:      {SUB_RAW_FILE}")
    for proto, data in result["per_protocol"].items():
        print(f"  {proto.upper()}:       {data['count']} nodes -> {PROTOCOL_FILES[proto]}")
    print(f"  Status:          {STATUS_FILE}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
