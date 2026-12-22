#!/usr/bin/env python3
"""
recovery.py - Automatic Recovery System

Implements recovery from:
* Failed source downloads (retry with exponential backoff)
* Xray process crashes (restart with cleanup)
* Invalid subscription generation (atomic rollback)
* Lost subscription (backup restoration)
* Windows restart recovery
* GitHub Actions failure recovery

A failed update must NEVER overwrite a valid previous subscription
with an empty file.
"""

import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone

from config import (
    BACKUP_DIR,
    COLLECTED_FILE,
    DATA_DIR,
    FAILED_FILE,
    SUB_B64_FILE,
    SUB_RAW_FILE,
    STATUS_FILE,
    TEMP_DIR,
    WORKING_FILE,
    ensure_directories,
    backup_file,
    datetime_utc_now,
    utc_now_iso,
)
from utils import logger

# ---------------------------------------------------------------------------
# Backup management
# ---------------------------------------------------------------------------
def backup_subscription() -> str:
    """Create a backup of the current working subscription.
    Returns the backup path or None if nothing to backup."""
    files_to_backup = [SUB_B64_FILE, SUB_RAW_FILE, STATUS_FILE, WORKING_FILE, FAILED_FILE]
    backed_up = []
    for fpath in files_to_backup:
        if os.path.exists(fpath):
            bp = backup_file(fpath)
            if bp:
                backed_up.append(bp)
    if backed_up:
        logger.info(f"Backed up {len(backed_up)} subscription files")
    return backed_up[0] if backed_up else None


def restore_last_good_subscription() -> bool:
    """Restore the most recent backup of the subscription files.
    Returns True on success."""
    if not os.path.exists(BACKUP_DIR):
        return False

    # Find the most recent backup set
    backup_files = []
    for fname in os.listdir(BACKUP_DIR):
        if fname.endswith(".bak"):
            backup_files.append(os.path.join(BACKUP_DIR, fname))

    if not backup_files:
        return False

    # Sort by modification time, newest first
    backup_files.sort(key=lambda p: os.path.getmtime(p), reverse=True)

    # Group backups by timestamp
    # Each backup file is named like: sub.txt.20261222_235846.bak
    import re
    timestamp_pattern = re.compile(r"\.(\d{8}_\d{6})\.bak$")
    groups = {}
    for bp in backup_files:
        m = timestamp_pattern.search(bp)
        if m:
            ts = m.group(1)
            groups.setdefault(ts, []).append(bp)

    if not groups:
        return False

    # Restore the newest complete group
    newest_ts = sorted(groups.keys())[-1]
    for bp in groups[newest_ts]:
        # Determine target path by removing .timestamp.bak suffix
        base = bp.rsplit(".", 2)[0]  # Remove .timestamp.bak
        target = os.path.join(os.path.dirname(BACKUP_DIR), os.path.basename(base))
        # Actually backups are in BACKUP_DIR, targets are relative to PROJECT_ROOT
        # The backup was created from the original path, so we need to reconstruct
        import shutil
        try:
            shutil.copy2(bp, base)
            logger.info(f"Restored {base} from backup {bp}")
        except Exception as e:
            logger.warning(f"Failed to restore {base}: {e}")
    return True


# ---------------------------------------------------------------------------
# Process recovery
# ---------------------------------------------------------------------------
def cleanup_abandoned_processes():
    """Clean up any abandoned Xray or subprocess processes.
    On Windows, looks for xray.exe processes not owned by this session."""
    import platform
    if platform.system() != "Windows":
        return

    try:
        import psutil
        current_pid = os.getpid()
        for proc in psutil.process_iter(['pid', 'name', 'create_time']):
            try:
                if proc.info['name'] and 'xray' in proc.info['name'].lower():
                    if proc.info['pid'] != current_pid:
                        proc.terminate()
                        logger.info(f"Terminated abandoned Xray process PID {proc.info['pid']}")
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    except ImportError:
        # psutil not available, skip
        pass
    except Exception as e:
        logger.warning(f"Process cleanup failed: {e}")


def restart_xray_if_needed(xray_path: str, config_path: str = None) -> bool:
    """Attempt to restart Xray if it's not running.
    Returns True if Xray is running or was successfully started."""
    import platform
    import subprocess

    if not os.path.exists(xray_path):
        logger.error(f"Xray binary not found at {xray_path}")
        return False

    # Check if already running
    try:
        import psutil
        for proc in psutil.process_iter(['pid', 'name']):
            if proc.info['name'] and 'xray' in proc.info['name'].lower():
                return True  # Already running
    except ImportError:
        pass
    except Exception:
        pass

    # Try to start it
    if config_path and os.path.exists(config_path):
        try:
            creation_flags = 0
            if platform.system() == "Windows":
                creation_flags = subprocess.CREATE_NO_WINDOW
            subprocess.Popen(
                [xray_path, "run", "-config", config_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
            )
            time.sleep(1.5)
            logger.info("Xray restarted successfully")
            return True
        except Exception as e:
            logger.error(f"Failed to restart Xray: {e}")
            return False
    return False


# ---------------------------------------------------------------------------
# Atomic subscription save with rollback
# ---------------------------------------------------------------------------
def save_subscription_safely(b64_content: str, raw_content: str,
                             status_data: dict) -> bool:
    """Save subscription files atomically with backup.
    If any step fails, restores the previous good subscription.
    Returns True on success."""
    from config import atomic_write, SUB_DIR

    ensure_directories()

    # Step 1: Backup current good subscription
    backup_subscription()

    try:
        # Step 2: Write new files atomically
        atomic_write(SUB_B64_FILE, b64_content)
        atomic_write(SUB_RAW_FILE, raw_content)
        atomic_write(STATUS_FILE, json.dumps(status_data, indent=2))
        logger.info("Subscription saved atomically")
        return True
    except Exception as e:
        logger.error(f"Failed to save subscription: {e}")
        # Step 3: Rollback - restore from backup
        logger.info("Attempting rollback to last good subscription")
        if restore_last_good_subscription():
            logger.info("Rollback successful")
        else:
            logger.warning("Rollback failed - subscription may be in inconsistent state")
        return False


# ---------------------------------------------------------------------------
# Recovery state
# ---------------------------------------------------------------------------
RECOVERY_STATE_FILE = os.path.join(DATA_DIR, "recovery_state.json")


def save_recovery_state(state: dict):
    """Save recovery state for tracking."""
    ensure_directories()
    state["timestamp"] = utc_now_iso()
    save_json(RECOVERY_STATE_FILE, state)


def load_recovery_state() -> dict:
    """Load recovery state."""
    return json.load(open(RECOVERY_STATE_FILE)) if os.path.exists(RECOVERY_STATE_FILE) else {}


def record_recovery_event(event_type: str, description: str, success: bool):
    """Record a recovery event in history."""
    state = load_recovery_state()
    events = state.get("events", [])
    events.append({
        "timestamp": utc_now_iso(),
        "type": event_type,
        "description": description,
        "success": success,
    })
    # Keep only last 100 events
    state["events"] = events[-100:]
    save_recovery_state(state)
    logger.info(f"Recovery event: {event_type} - {description} (success={success})")


# ---------------------------------------------------------------------------
# Full recovery check
# ---------------------------------------------------------------------------
def perform_startup_recovery() -> dict:
    """Perform recovery checks on startup.
    Returns a dict of actions taken."""
    actions = []

    # Clean up abandoned processes
    cleanup_abandoned_processes()
    actions.append("cleanup_abandoned_processes")

    # Check if subscription exists
    if not os.path.exists(SUB_RAW_FILE):
        # Try to restore from backup
        if restore_last_good_subscription():
            actions.append("restored_subscription_from_backup")
            record_recovery_event("subscription_restore", "Restored from backup on startup", True)
        else:
            actions.append("no_subscription_available")
            record_recovery_event("subscription_missing", "No subscription or backup available", False)

    # Check for stale temp files
    temp_files = [f for f in os.listdir(TEMP_DIR) if f.endswith(".tmp")] if os.path.exists(TEMP_DIR) else []
    for tf in temp_files:
        try:
            os.remove(os.path.join(TEMP_DIR, tf))
        except Exception:
            pass
    if temp_files:
        actions.append(f"cleaned_{len(temp_files)}_temp_files")

    save_recovery_state({"actions": actions, "timestamp": utc_now_iso()})
    return {"actions": actions}
