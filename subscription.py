#!/usr/bin/env python3
"""
subscription.py - Subscription Management

Provides functions to read, validate, and manage subscription files
(Base64 and plain-text). Includes status tracking and helper functions
for integrating with the rest of the engine.
"""

import base64
import os

from config import (
    SUB_B64_FILE,
    SUB_RAW_FILE,
    STATUS_FILE,
    WORKING_FILE,
    FAILED_FILE,
    COLLECTED_FILE,
    ensure_directories,
)
from utils import (
    get_logger,
    load_json,
    read_lines,
    save_json,
    utc_now_iso,
)

logger = get_logger(__name__)


def read_subscription(format_: str = "raw") -> list:
    """Read subscription links from file.
    format_: 'raw' or 'b64'. Returns list of proxy URIs."""
    ensure_directories()
    if format_ == "b64":
        path = SUB_B64_FILE
    else:
        path = SUB_RAW_FILE

    if not os.path.exists(path):
        logger.warning(f"Subscription file not found: {path}")
        return []

    lines = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
        if format_ == "b64":
            try:
                decoded = base64.urlsafe_b64decode(
                    content + "=" * (-len(content) % 4)
                ).decode("utf-8", errors="replace")
                lines = [l.strip() for l in decoded.splitlines() if l.strip()]
            except Exception as e:
                logger.error(f"Failed to decode Base64 subscription: {e}")
                return []
        else:
            lines = [l.strip() for l in content.splitlines() if l.strip()]
    except Exception as e:
        logger.error(f"Failed to read subscription: {e}")
    return lines


def get_status() -> dict:
    """Load the current run status from sub/status.json."""
    if not os.path.exists(STATUS_FILE):
        return {}
    return load_json(STATUS_FILE, {})


def print_status():
    """Print the current subscription status to stdout."""
    status = get_status()
    if not status:
        print("No status file found. Run the full update pipeline first.")
        return

    print("\n--- Subscription Status ---")
    print(f"  Last update:   {status.get('last_update', 'N/A')}")
    print(f"  Collected:     {status.get('total_collected', 'N/A')}")
    print(f"  Valid nodes:   {status.get('valid_nodes', 'N/A')}")
    print(f"  Tested:        {status.get('tested_nodes', 'N/A')}")
    print(f"  Working:       {status.get('working_nodes', 'N/A')}")
    print(f"  Failed:        {status.get('failed_nodes', 'N/A')}")
    print(f"  Avg latency:   {status.get('average_latency', 'N/A')} ms")
    print(f"  Exported:      {status.get('exported_nodes', 'N/A')}")
    print()


def open_subscription_folder():
    """Open the subscription folder in the system file explorer."""
    import subprocess
    import platform

    sub_dir = os.path.abspath(os.path.dirname(SUB_B64_FILE))
    system = platform.system()
    try:
        if system == "Windows":
            os.startfile(sub_dir)
        elif system == "Darwin":
            subprocess.run(["open", sub_dir], check=False)
        else:
            subprocess.run(["xdg-open", sub_dir], check=False)
    except Exception as e:
        logger.error(f"Could not open folder: {e}")
        print(f"Subscription folder: {sub_dir}")


def count_links_in_file(path: str) -> int:
    """Count non-empty lines in a file."""
    if not os.path.exists(path):
        return 0
    try:
        with open(path, "r", encoding="utf-8") as f:
            return sum(1 for line in f if line.strip())
    except Exception:
        return 0


def print_file_summary():
    """Print a summary of all data/subscription files."""
    files = {
        "collected.txt": COLLECTED_FILE,
        "working.txt": WORKING_FILE,
        "failed.txt": FAILED_FILE,
        "sub.txt (b64)": SUB_B64_FILE,
        "raw.txt": SUB_RAW_FILE,
        "status.json": STATUS_FILE,
    }
    print("\n--- File Summary ---")
    for name, path in files.items():
        count = count_links_in_file(path) if path.endswith((".txt", ".json")) else 0
        exists = "YES" if os.path.exists(path) else "NO"
        print(f"  {name:20s} exists={exists} lines={count}")
    print()
