#!/usr/bin/env python3
"""
failover.py - Ranked Failover Engine

Maintains a ranked list of verified proxy nodes with health scores.
Detects when the currently selected node stops working and automatically
selects the next healthy node.

Features:
* Ranked node list by health score (not latency alone)
* Automatic failover when active node fails
* Cooldown period before rechecking failed nodes
* Blacklist for repeatedly failing nodes
* Historical success rate tracking
* Stability preference over raw speed

Never ranks nodes by latency alone.
"""

import json
import os
import time

from config import (
    DATA_DIR,
    FAILOVER_COOLDOWN_SECONDS,
    FAILOVER_MAX_FAILURES,
    ensure_directories,
)
from utils import (
    add_to_blacklist,
    compute_health_score,
    is_blacklisted,
    load_blacklist,
    load_health_scores,
    logger,
    read_lines,
    remove_from_blacklist,
    save_blacklist,
    save_health_scores,
    write_lines,
)

FAILOVER_STATE_FILE = os.path.join(DATA_DIR, "failover_state.json")
WORKING_FILE = os.path.join(DATA_DIR, "working.txt")
FAILED_FILE = os.path.join(DATA_DIR, "failed.txt")


class NodeEntry:
    """Represents a single proxy node with tracking metadata."""

    def __init__(self, link: str, latency_ms: int = None,
                 country_code: str = None, protocol: str = None):
        self.link = link
        self.latency_ms = latency_ms
        self.country_code = country_code
        self.protocol = protocol
        self.success_count = 0
        self.failure_count = 0
        self.total_attempts = 0
        self.last_success_time = None  # epoch seconds
        self.last_failure_time = None  # epoch seconds
        self.consecutive_failures = 0
        self.consecutive_successes = 0
        self.first_seen = time.time()
        self.health_score = 0.0
        self.is_active = False
        self.is_blacklisted = False

    def record_success(self, latency_ms: int = None):
        """Record a successful connection."""
        self.total_attempts += 1
        self.success_count += 1
        self.consecutive_successes += 1
        self.consecutive_failures = 0
        self.last_success_time = time.time()
        if latency_ms is not None:
            self.latency_ms = latency_ms
        self._recompute_score()

    def record_failure(self, reason: str = ""):
        """Record a failed connection."""
        self.total_attempts += 1
        self.failure_count += 1
        self.consecutive_failures += 1
        self.consecutive_successes = 0
        self.last_failure_time = time.time()
        self._recompute_score()

    def _recompute_score(self):
        """Recompute health score based on current metrics."""
        minutes_since_success = None
        if self.last_success_time is not None:
            minutes_since_success = (
                time.time() - self.last_success_time
            ) / 60.0
        self.health_score = compute_health_score(
            latency_ms=self.latency_ms,
            success_count=self.success_count,
            total_attempts=self.total_attempts,
            last_success_minutes=minutes_since_success,
            recent_failures=self.consecutive_failures,
        )

    def to_dict(self) -> dict:
        """Serialize to dict for persistence."""
        return {
            "link": self.link,
            "latency_ms": self.latency_ms,
            "country_code": self.country_code,
            "protocol": self.protocol,
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "total_attempts": self.total_attempts,
            "last_success_time": self.last_success_time,
            "last_failure_time": self.last_failure_time,
            "consecutive_failures": self.consecutive_failures,
            "consecutive_successes": self.consecutive_successes,
            "first_seen": self.first_seen,
            "health_score": self.health_score,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "NodeEntry":
        """Deserialize from dict."""
        entry = cls(
            link=data["link"],
            latency_ms=data.get("latency_ms"),
            country_code=data.get("country_code"),
            protocol=data.get("protocol"),
        )
        entry.success_count = data.get("success_count", 0)
        entry.failure_count = data.get("failure_count", 0)
        entry.total_attempts = data.get("total_attempts", 0)
        entry.last_success_time = data.get("last_success_time")
        entry.last_failure_time = data.get("last_failure_time")
        entry.consecutive_failures = data.get("consecutive_failures", 0)
        entry.consecutive_successes = data.get("consecutive_successes", 0)
        entry.first_seen = data.get("first_seen", time.time())
        entry.health_score = data.get("health_score", 0.0)
        return entry

    def __lt__(self, other):
        """Sort by health score descending (better score first)."""
        return self.health_score > other.health_score


class FailoverEngine:
    """Manages ranked nodes and automatic failover."""

    def __init__(self):
        ensure_directories()
        self.nodes: dict[str, NodeEntry] = {}
        self.active_node: NodeEntry = None
        self.blacklist = load_blacklist()
        self.health_scores = load_health_scores()
        self._load_state()

    def _load_state(self):
        """Load persisted failover state."""
        if os.path.exists(FAILOVER_STATE_FILE):
            try:
                with open(FAILOVER_STATE_FILE, "r", encoding="utf-8") as f:
                    state = json.load(f)
                for link, data in state.get("nodes", {}).items():
                    entry = NodeEntry.from_dict(data)
                    self.nodes[link] = entry
                active_link = state.get("active_node")
                if active_link and active_link in self.nodes:
                    self.active_node = self.nodes[active_link]
            except Exception:
                self.nodes = {}
                self.active_node = None

    def _save_state(self):
        """Persist failover state."""
        try:
            state = {
                "active_node": self.active_node.link if self.active_node else None,
                "nodes": {link: entry.to_dict() for link, entry in self.nodes.items()},
            }
            with open(FAILOVER_STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
        except Exception:
            pass

    def add_node(self, link: str, latency_ms: int = None,
                 country_code: str = None, protocol: str = None):
        """Add a node to the ranked pool."""
        if link in self.nodes:
            entry = self.nodes[link]
            if latency_ms is not None:
                entry.latency_ms = latency_ms
            if country_code:
                entry.country_code = country_code
            if protocol:
                entry.protocol = protocol
        else:
            entry = NodeEntry(link, latency_ms, country_code, protocol)
            self.nodes[link] = entry
        self._save_state()

    def load_working_nodes(self):
        """Load all verified working nodes into the pool."""
        links = read_lines(WORKING_FILE)
        for link in links:
            if not is_blacklisted(link, self.blacklist):
                self.add_node(link)

    def get_ranked_nodes(self) -> list:
        """Return nodes sorted by health score (best first),
        excluding blacklisted nodes."""
        ranked = []
        for link, entry in self.nodes.items():
            if not is_blacklisted(link, self.blacklist):
                ranked.append(entry)
        ranked.sort()
        return ranked

    def select_active_node(self) -> NodeEntry:
        """Select the best available node as active."""
        ranked = self.get_ranked_nodes()
        if not ranked:
            self.active_node = None
            return None
        self.active_node = ranked[0]
        self._save_state()
        return self.active_node

    def record_success(self, link: str, latency_ms: int = None):
        """Record a success for a node."""
        if link in self.nodes:
            self.nodes[link].record_success(latency_ms)
            self._save_state()
            # Remove from blacklist if it was there
            remove_from_blacklist(link)
            self.blacklist = load_blacklist()

    def record_failure(self, link: str, reason: str = ""):
        """Record a failure for a node and potentially trigger failover."""
        if link not in self.nodes:
            return

        entry = self.nodes[link]
        entry.record_failure(reason)
        self._save_state()

        # Check if node should be blacklisted
        if entry.consecutive_failures >= FAILOVER_MAX_FAILURES:
            add_to_blacklist(link, reason)
            self.blacklist = load_blacklist()

        # If this was the active node, trigger failover
        if self.active_node and self.active_node.link == link:
            self._trigger_failover()

    def _trigger_failover(self):
        """Select a new active node when the current one fails."""
        ranked = self.get_ranked_nodes()
        # Skip the failed node
        candidates = [n for n in ranked if n.link != self.active_node.link]
        if candidates:
            self.active_node = candidates[0]
            logger.info(f"Failover: switched to node {self.active_node.link[:60]}...")
        else:
            self.active_node = None
            logger.warning("Failover: no healthy nodes available")
        self._save_state()

    def get_active_node(self) -> NodeEntry:
        """Return the currently active node, selecting one if needed."""
        if self.active_node is None:
            self.select_active_node()
        return self.active_node

    def get_stats(self) -> dict:
        """Return failover engine statistics."""
        total = len(self.nodes)
        blacklisted = sum(1 for link in self.nodes if is_blacklisted(link, self.blacklist))
        healthy = total - blacklisted
        active_link = self.active_node.link if self.active_node else None
        return {
            "total_nodes": total,
            "healthy_nodes": healthy,
            "blacklisted_nodes": blacklisted,
            "active_node": active_link,
            "active_score": self.active_node.health_score if self.active_node else 0,
        }


# Singleton instance
failover_engine = FailoverEngine()


def get_failover_engine() -> FailoverEngine:
    """Return the singleton failover engine instance."""
    return failover_engine


def get_best_node() -> str:
    """Return the link of the best available node, or None."""
    engine = get_failover_engine()
    node = engine.get_active_node()
    return node.link if node else None


def report_node_success(link: str, latency_ms: int = None):
    """Report a successful connection for a node."""
    get_failover_engine().record_success(link, latency_ms)


def report_node_failure(link: str, reason: str = ""):
    """Report a failed connection for a node."""
    get_failover_engine().record_failure(link, reason)


def get_ranked_node_list() -> list:
    """Return ranked list of healthy nodes."""
    return get_failover_engine().get_ranked_nodes()


def get_failover_stats() -> dict:
    """Return failover statistics."""
    return get_failover_engine().get_stats()
