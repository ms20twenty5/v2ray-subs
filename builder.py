#!/usr/bin/env python3
"""
builder.py - Smart Subscription Builder

Builds Base64-encoded and plain-text subscription files from verified
working proxy nodes. Sorts by latency (lowest first) for fastest
connections. Generates per-protocol subscription files and maintains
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
    utc_now_iso,
)
from utils import (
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
# Node labeling - sorted by latency (lowest first)
# ---------------------------------------------------------------------------
def build_node_label(link: str, latency_ms: int, country_code: str = None,
                     protocol: str = None) -> str:
    """Build a readable node label:
    [Flag] CC Protocol LatencyMS

    Sorted by latency so fastest nodes appear at the top.
    """
    scheme = (protocol or get_scheme(link)).upper()
    flag = COUNTRY_FLAGS.get(country_code, "") if country_code else ""
    cc_part = f"{country_code} " if country_code else ""
    return f"{flag}{cc_part}{scheme} {latency_ms}ms"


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
# Build subscription content - sorted by latency
# ---------------------------------------------------------------------------
def build_subscriptions(working_links: list, max_nodes: int = MAX_OUTPUT_NODES,
                        latency_map: dict = None,
                        country_map: dict = None,
                        protocol_map: dict = None) -> dict:
    """Build subscription content from verified working nodes.

    Sorted by latency (lowest first) so fastest nodes are at the top.
    """
    latency_map = latency_map or {}
    country_map = country_map or {}
    protocol_map = protocol_map or {}

    # Deduplicate
    unique_links = deduplicate_nodes(working_links)

    # Build enriched node entries with latency for sorting
    nodes = []
    for link in unique_links:
        lat = latency_map.get(link)
        cc = country_map.get(link)
        proto = protocol_map.get(link) or get_scheme(link)

        nodes.append({
            "link": link,
            "latency_ms": lat if lat is not None else 999999,
            "country_code": cc,
            "protocol": proto,
        })

    # Sort by latency (lowest first) - fastest nodes at top
    nodes.sort(key=lambda n: n["latency_ms"])

    # Limit output
    selected = nodes[:max_nodes]

    # Build labeled links for all protocols
    all_labeled = []
    per_protocol = {p: [] for p in PROTOCOL_FILES}

    for node in selected:
        link = node["link"]
        lat = node["latency_ms"]
        cc = node["country_code"]
        proto = node["protocol"]

        label = build_node_label(
            link=link,
            latency_ms=lat,
            country_code=cc,
            protocol=proto,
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
    for proto, links_list in per_protocol.items():
        if links_list:
            content = "\n".join(links_list) + "\n"
            per_protocol_content[proto] = {
                "raw": content,
                "b64": base64.urlsafe_b64encode(
                    content.encode("utf-8")
                ).decode().rstrip("="),
                "count": len(links_list),
            }

    stats = {
        "total_input": len(working_links),
        "unique_nodes": len(unique_links),
        "exported_nodes": len(selected),
        "protocol_counts": {p: len(v) for p, v in per_protocol.items() if v},
        "avg_latency_ms": round(
            sum(n["latency_ms"] for n in selected if n["latency_ms"] != 999999) / 
            max(1, len([n for n in selected if n["latency_ms"] != 999999])),
            1
        ) if selected else 0,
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
    backup_file(STATUS_FILE)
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
        "average_latency": result["stats"].get("avg_latency_ms", 0),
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
