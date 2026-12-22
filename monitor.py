#!/usr/bin/env python3
"""
monitor.py - Node Monitoring and Terminal Dashboard

Tracks node statistics and provides a readable terminal dashboard.

Data stored in:
  data/history.json - Historical records of runs
"""

import json
import os
import time

from config import (
    BACKUP_DIR,
    DATA_DIR,
    FAILED_FILE,
    HISTORY_FILE,
    SUB_B64_FILE,
    SUB_RAW_FILE,
    SUB_STATUS_FILE if False else None,
    SUB_VLESS_FILE,
    SUB_VMESS_FILE,
    SUB_TROJAN_FILE,
    SUB_HYSTERIA2_FILE,
    SUB_TUIC_FILE,
    WORKING_FILE,
    ensure_directories,
    utc_now_iso,
)
from utils import (
    load_blacklist,
    load_health_scores,
    logger,
    read_lines,
)

# Fix: STATUS_FILE is imported from config differently
from config import STATUS_FILE


class Monitor:
    """Tracks node statistics and provides dashboard output."""

    def __init__(self):
        ensure_directories()
        self.history = self._load_history()

    def _load_history(self) -> dict:
        """Load historical records."""
        if os.path.exists(HISTORY_FILE):
            try:
                with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"runs": [], "node_history": {}}

    def _save_history(self):
        """Persist historical records."""
        try:
            with open(HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump(self.history, f, indent=2)
        except Exception:
            pass

    def record_run(self, stats: dict):
        """Record a complete run in history."""
        entry = {
            "timestamp": utc_now_iso(),
            "stats": stats,
        }
        self.history.setdefault("runs", []).append(entry)
        # Keep only last 50 runs
        if len(self.history["runs"]) > 50:
            self.history["runs"] = self.history["runs"][-50:]
        self._save_history()

    def record_node_metrics(self, link: str, latency_ms: int,
                            success: bool, protocol: str = None,
                            country_code: str = None):
        """Record metrics for an individual node."""
        node_hist = self.history.setdefault("node_history", {})
        if link not in node_hist:
            node_hist[link] = {
                "protocol": protocol,
                "country_code": country_code,
                "successes": 0,
                "failures": 0,
                "latencies": [],
                "first_seen": utc_now_iso(),
                "last_seen": utc_now_iso(),
            }
        node = node_hist[link]
        node["last_seen"] = utc_now_iso()
        if success:
            node["successes"] += 1
            if latency_ms is not None:
                node["latencies"].append(latency_ms)
                # Keep only last 20 latencies
                if len(node["latencies"]) > 20:
                    node["latencies"] = node["latencies"][-20:]
        else:
            node["failures"] += 1
        self._save_history()

    def get_dashboard(self) -> dict:
        """Return a dashboard summary of current state."""
        working = read_lines(WORKING_FILE)
        failed = read_lines(FAILED_FILE)
        health_scores = load_health_scores()
        blacklist = load_blacklist()

        # Calculate stats
        total_collected = len(working) + len(failed)
        working_count = len(working)
        failed_count = len(failed)

        # Average latency from health scores
        latencies = []
        for link, score_data in health_scores.items():
            if isinstance(score_data, dict) and "latency_ms" in score_data:
                if score_data["latency_ms"] is not None:
                    latencies.append(score_data["latency_ms"])

        avg_latency = sum(latencies) / len(latencies) if latencies else 0
        best_latency = min(latencies) if latencies else 0

        # Subscription status
        sub_exists = os.path.exists(SUB_RAW_FILE)
        sub_line_count = 0
        if sub_exists:
            sub_line_count = len(read_lines(SUB_RAW_FILE))

        # Protocol breakdown
        protocol_counts = {"vless": 0, "vmess": 0, "trojan": 0, "hysteria2": 0, "tuic": 0}
        for link in working:
            scheme = link.split("://", 1)[0].lower()
            if scheme in protocol_counts:
                protocol_counts[scheme] += 1

        # Recent runs
        recent_runs = self.history.get("runs", [])[-5:]

        return {
            "timestamp": utc_now_iso(),
            "total_collected": total_collected,
            "working_nodes": working_count,
            "failed_nodes": failed_count,
            "success_rate": (working_count / total_collected * 100) if total_collected > 0 else 0,
            "average_latency_ms": round(avg_latency, 1),
            "best_latency_ms": best_latency,
            "subscription_exists": sub_exists,
            "subscription_line_count": sub_line_count,
            "blacklisted_count": len(blacklist),
            "protocol_breakdown": protocol_counts,
            "recent_runs": recent_runs,
        }

    def print_dashboard(self):
        """Print a readable terminal dashboard."""
        d = self.get_dashboard()

        print("\n" + "=" * 60)
        print("  V2Ray/Xray Subscription Engine - Monitor Dashboard")
        print("  " + d["timestamp"])
        print("=" * 60)
        print(f"  Total collected:   {d['total_collected']}")
        print(f"  Working nodes:     {d['working_nodes']}")
        print(f"  Failed nodes:      {d['failed_nodes']}")
        print(f"  Success rate:      {d['success_rate']:.1f}%")
        print(f"  Avg latency:       {d['average_latency_ms']} ms")
        print(f"  Best latency:      {d['best_latency_ms']} ms")
        print(f"  Blacklisted:       {d['blacklisted_count']}")
        print("-" * 60)
        print("  Protocol breakdown:")
        for proto, count in d["protocol_breakdown"].items():
            if count > 0:
                print(f"    {proto:15s}: {count}")
        print("-" * 60)
        print(f"  Subscription:      {'EXISTS' if d['subscription_exists'] else 'MISSING'}")
        if d['subscription_exists']:
            print(f"  Subscription lines: {d['subscription_line_count']}")
        print("-" * 60)
        if d["recent_runs"]:
            print("  Recent runs:")
            for run in d["recent_runs"]:
                ts = run.get("timestamp", "unknown")
                s = run.get("stats", {})
                print(f"    {ts}: {s.get('working_nodes',0)} working / {s.get('failed_nodes',0)} failed")
        print("=" * 60 + "\n")


# Singleton
monitor = Monitor()


def get_monitor() -> Monitor:
    """Return the singleton monitor instance."""
    return monitor


def record_run_stats(stats: dict):
    """Convenience function to record run stats."""
    monitor.record_run(stats)


def print_dashboard():
    """Convenience function to print dashboard."""
    monitor.print_dashboard()
