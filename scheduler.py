#!/usr/bin/env python3
"""
scheduler.py - Automatic Update Scheduler

Supports:
* Manual updates
* Scheduled local updates
* Periodic node health checks
* Automatic recovery
* Configurable update intervals
* Windows Task Scheduler integration

GitHub Actions runs every 2 hours separately.
"""

import os
import subprocess
import sys
import time
from datetime import datetime, timezone

from config import (
    DEFAULT_UPDATE_INTERVAL_MINUTES,
    HEALTH_CHECK_INTERVAL_MINUTES,
    ensure_directories,
    utc_now_iso,
)
from utils import logger

# ---------------------------------------------------------------------------
# Scheduler state
# ---------------------------------------------------------------------------
SCHEDULE_STATE_FILE = os.path.join(os.path.dirname(__file__), "data", "scheduler_state.json")


def load_schedule_state() -> dict:
    """Load scheduler state."""
    import json
    if os.path.exists(SCHEDULE_STATE_FILE):
        try:
            with open(SCHEDULE_STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"last_run": None, "run_count": 0, "next_run": None}


def save_schedule_state(state: dict):
    """Save scheduler state."""
    import json
    ensure_directories()
    with open(SCHEDULE_STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


# ---------------------------------------------------------------------------
# Update interval calculation
# ---------------------------------------------------------------------------
def get_next_run_time(interval_minutes: int = None) -> str:
    """Calculate the next run time based on interval."""
    if interval_minutes is None:
        interval_minutes = DEFAULT_UPDATE_INTERVAL_MINUTES
    from datetime import timedelta
    next_time = datetime.now(timezone.utc) + timedelta(minutes=interval_minutes)
    return next_time.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Manual update trigger
# ---------------------------------------------------------------------------
def run_manual_update() -> bool:
    """Run a manual update cycle: harvester -> tester -> builder."""
    ensure_directories()
    logger.info("=== Manual update started ===")

    try:
        # Step 1: Harvester
        logger.info("[1/3] Running harvester...")
        from harvester import main as harvest_main
        harvest_main()
        logger.info("[1/3] Harvester complete")

        # Step 2: Tester
        logger.info("[2/3] Running tester...")
        from tester import main as test_main
        test_main()
        logger.info("[2/3] Tester complete")

        # Step 3: Builder
        logger.info("[3/3] Running builder...")
        from builder import main as build_main
        build_main()
        logger.info("[3/3] Builder complete")

        # Update state
        state = load_schedule_state()
        state["last_run"] = utc_now_iso()
        state["run_count"] = state.get("run_count", 0) + 1
        state["next_run"] = get_next_run_time()
        save_schedule_state(state)

        logger.info("=== Manual update completed successfully ===")
        return True

    except Exception as e:
        logger.error(f"Manual update failed: {e}")
        return False


# ---------------------------------------------------------------------------
# Scheduled loop (for local daemon mode)
# ---------------------------------------------------------------------------
def run_scheduled_loop(interval_minutes: int = None,
                       max_iterations: int = None):
    """Run the scheduler in a loop (for local daemon mode).
    Press Ctrl+C to stop."""
    if interval_minutes is None:
        interval_minutes = DEFAULT_UPDATE_INTERVAL_MINUTES

    ensure_directories()
    iteration = 0

    print(f"Scheduler started. Interval: {interval_minutes} minutes")
    print("Press Ctrl+C to stop.\n")

    try:
        while True:
            iteration += 1
            if max_iterations and iteration > max_iterations:
                print(f"Reached max iterations ({max_iterations}). Stopping.")
                break

            now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            print(f"[{now}] Iteration {iteration}: Running update...")

            success = run_manual_update()
            if success:
                print(f"[{now}] Update successful.")
            else:
                print(f"[{now}] Update failed. Will retry next cycle.")

            next_run = get_next_run_time(interval_minutes)
            print(f"Next run at: {next_run}\n")

            # Sleep for the interval
            time.sleep(interval_minutes * 60)

    except KeyboardInterrupt:
        print("\nScheduler stopped by user.")


# ---------------------------------------------------------------------------
# Windows Task Scheduler integration
# ---------------------------------------------------------------------------
def create_windows_task(task_name: str = "V2RaySubscriptionUpdate",
                        interval_minutes: int = None,
                        script_path: str = None):
    """Create a Windows Task Scheduler task to run updates periodically."""
    import platform
    if platform.system() != "Windows":
        logger.error("Windows Task Scheduler integration is Windows-only.")
        return False

    if interval_minutes is None:
        interval_minutes = DEFAULT_UPDATE_INTERVAL_MINUTES

    if script_path is None:
        script_path = os.path.join(os.path.dirname(__file__), "update.bat")

    # Build the schtasks command
    # Run every N minutes
    cmd = [
        "schtasks", "/create", "/tn", task_name,
        "/tr", f'"{script_path}"',
        "/sc", "minute",
        "/mo", str(interval_minutes),
        "/ru", "SYSTEM",
        "/f",  # Force create if exists
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode == 0:
            logger.info(f"Windows task '{task_name}' created successfully.")
            return True
        else:
            logger.error(f"Failed to create task: {result.stderr}")
            return False
    except Exception as e:
        logger.error(f"Failed to create Windows task: {e}")
        return False


def delete_windows_task(task_name: str = "V2RaySubscriptionUpdate"):
    """Delete a Windows Task Scheduler task."""
    import platform
    if platform.system() != "Windows":
        return False
    try:
        subprocess.run(["schtasks", "/delete", "/tn", task_name, "/f"],
                       capture_output=True, text=True)
        logger.info(f"Windows task '{task_name}' deleted.")
        return True
    except Exception as e:
        logger.error(f"Failed to delete task: {e}")
        return False


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------
def perform_health_check() -> dict:
    """Perform a quick health check of the subscription system.
    Returns a dict with health status."""
    from config import SUB_RAW_FILE, WORKING_FILE, FAILED_FILE
    from utils import read_lines

    health = {
        "timestamp": utc_now_iso(),
        "subscription_exists": os.path.exists(SUB_RAW_FILE),
        "subscription_lines": 0,
        "working_nodes": 0,
        "failed_nodes": 0,
        "status": "unknown",
    }

    if os.path.exists(SUB_RAW_FILE):
        health["subscription_lines"] = len(read_lines(SUB_RAW_FILE))

    if os.path.exists(WORKING_FILE):
        health["working_nodes"] = len(read_lines(WORKING_FILE))

    if os.path.exists(FAILED_FILE):
        health["failed_nodes"] = len(read_lines(FAILED_FILE))

    total = health["working_nodes"] + health["failed_nodes"]
    if total > 0:
        health["success_rate"] = round(
            health["working_nodes"] / total * 100, 1
        )
    else:
        health["success_rate"] = 0

    if health["subscription_exists"] and health["working_nodes"] > 0:
        health["status"] = "healthy"
    elif health["subscription_exists"]:
        health["status"] = "degraded"
    else:
        health["status"] = "critical"

    return health


def print_health_check():
    """Print health check results."""
    h = perform_health_check()
    print("\n" + "=" * 50)
    print("  System Health Check")
    print("=" * 50)
    print(f"  Timestamp:    {h['timestamp']}")
    print(f"  Status:       {h['status'].upper()}")
    print(f"  Subscription: {'EXISTS' if h['subscription_exists'] else 'MISSING'}")
    print(f"  Sub lines:    {h['subscription_lines']}")
    print(f"  Working:      {h['working_nodes']}")
    print(f"  Failed:       {h['failed_nodes']}")
    if "success_rate" in h:
        print(f"  Success rate: {h['success_rate']}%")
    print("=" * 50 + "\n")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="V2Ray Subscription Scheduler")
    parser.add_argument("--run-once", action="store_true", help="Run one update cycle")
    parser.add_argument("--loop", action="store_true", help="Run in scheduled loop")
    parser.add_argument("--interval", type=int, default=None, help="Update interval in minutes")
    parser.add_argument("--health", action="store_true", help="Run health check")
    parser.add_argument("--create-task", action="store_true", help="Create Windows scheduled task")
    args = parser.parse_args()

    if args.health:
        print_health_check()
    elif args.run_once:
        run_manual_update()
    elif args.loop:
        run_scheduled_loop(interval_minutes=args.interval)
    elif args.create_task:
        create_windows_task(interval_minutes=args.interval)
    else:
        parser.print_help()
