#!/usr/bin/env python3
"""
config.py - Configuration settings for V2Ray/Xray Ultimate Reliability Engine

Defines paths, default settings, source lists, and constants used across
all modules. All paths are resolved relative to the project root for
portability between Windows and Linux (GitHub Actions).

IMPORTANT: Never promise zero downtime, unlimited bandwidth, or guaranteed
access. Public proxies are operated by unknown parties.
"""

import os
import platform

# ---------------------------------------------------------------------------
# Project root resolution
# ---------------------------------------------------------------------------
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# Directory structure
# ---------------------------------------------------------------------------
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
SUB_DIR = os.path.join(PROJECT_ROOT, "sub")
CONFIG_DIR = os.path.join(PROJECT_ROOT, "config")
LOGS_DIR = os.path.join(PROJECT_ROOT, "logs")
XRAY_BIN_DIR = os.path.join(PROJECT_ROOT, "xray_bin")
BACKUP_DIR = os.path.join(PROJECT_ROOT, "backups")
TEMP_DIR = os.path.join(PROJECT_ROOT, "temp")

# ---------------------------------------------------------------------------
# Data files
# ---------------------------------------------------------------------------
COLLECTED_FILE = os.path.join(DATA_DIR, "collected.txt")
WORKING_FILE = os.path.join(DATA_DIR, "working.txt")
FAILED_FILE = os.path.join(DATA_DIR, "failed.txt")
SOURCE_HEALTH_FILE = os.path.join(DATA_DIR, "source_health.json")
HISTORY_FILE = os.path.join(DATA_DIR, "history.json")
BLACKLIST_FILE = os.path.join(DATA_DIR, "blacklist.json")
HEALTH_SCORE_FILE = os.path.join(DATA_DIR, "health_scores.json")

# Subscription output files
SUB_B64_FILE = os.path.join(SUB_DIR, "sub.txt")      # Base64-encoded subscription
SUB_RAW_FILE = os.path.join(SUB_DIR, "raw.txt")       # Plain-text subscription
STATUS_FILE = os.path.join(SUB_DIR, "status.json")    # Run statistics
BACKUP_SUB_FILE = os.path.join(BACKUP_DIR, "last_good_sub.txt")

# Per-protocol subscription files
SUB_VLESS_FILE = os.path.join(SUB_DIR, "vless.txt")
SUB_VMESS_FILE = os.path.join(SUB_DIR, "vmess.txt")
SUB_TROJAN_FILE = os.path.join(SUB_DIR, "trojan.txt")
SUB_HYSTERIA2_FILE = os.path.join(SUB_DIR, "hysteria2.txt")
SUB_TUIC_FILE = os.path.join(SUB_DIR, "tuic.txt")

# Source list
SOURCES_FILE = os.path.join(CONFIG_DIR, "sources.txt")

# Log file
LOG_FILE = os.path.join(LOGS_DIR, "engine.log")

# ---------------------------------------------------------------------------
# Xray-core binary paths
# ---------------------------------------------------------------------------
XRAY_EXE_WINDOWS = os.path.join(XRAY_BIN_DIR, "xray.exe")
XRAY_BIN_LINUX = os.path.join(XRAY_BIN_DIR, "xray")

# ---------------------------------------------------------------------------
# Default settings (overridable via environment variables)
# ---------------------------------------------------------------------------
MAX_CONCURRENT_TESTS = int(os.environ.get("V2RAY_MAX_CONCURRENT_TESTS", "10"))
CONNECTION_TIMEOUT = float(os.environ.get("V2RAY_CONNECTION_TIMEOUT", "4.0"))
HTTPS_TIMEOUT = float(os.environ.get("V2RAY_HTTPS_TIMEOUT", "6.0"))
MAX_LATENCY_MS = int(os.environ.get("V2RAY_MAX_LATENCY_MS", "1000"))
MAX_OUTPUT_NODES = int(os.environ.get("V2RAY_MAX_OUTPUT_NODES", "100"))
FETCH_TIMEOUT = float(os.environ.get("V2RAY_FETCH_TIMEOUT", "15.0"))
MAX_RETRIES = int(os.environ.get("V2RAY_MAX_RETRIES", "1"))
RETRY_DELAY = float(os.environ.get("V2RAY_RETRY_DELAY", "1.0"))
BACKOFF_MULTIPLIER = float(os.environ.get("V2RAY_BACKOFF_MULTIPLIER", "1.5"))

# How many nodes to test per run (keeps 10-min cycle fast)
MAX_TEST_PER_RUN = int(os.environ.get("V2RAY_MAX_TEST_PER_RUN", "120"))

# Failover settings
FAILOVER_COOLDOWN_SECONDS = int(os.environ.get("V2RAY_FAILOVER_COOLDOWN", "300"))
FAILOVER_MAX_FAILURES = int(os.environ.get("V2RAY_FAILOVER_MAX_FAILURES", "3"))
FAILOVER_RECOVERY_HOURS = int(os.environ.get("V2RAY_FAILOVER_RECOVERY_HOURS", "24"))

# Throughput test settings
THROUGHPUT_TEST_SIZE = int(os.environ.get("V2RAY_THROUGHPUT_SIZE", "65536"))  # 64KB
THROUGHPUT_TEST_URL = os.environ.get(
    "V2RAY_THROUGHPUT_URL", "https://cp.cloudflare.com/generate_204"
)

# Scheduler settings
DEFAULT_UPDATE_INTERVAL_MINUTES = int(
    os.environ.get("V2RAY_UPDATE_INTERVAL_MINUTES", "120")
)
HEALTH_CHECK_INTERVAL_MINUTES = int(
    os.environ.get("V2RAY_HEALTH_CHECK_INTERVAL_MINUTES", "60")
)

# ---------------------------------------------------------------------------
# Test targets for proxy verification
# ---------------------------------------------------------------------------
TEST_URLS = [
    "https://cp.cloudflare.com/generate_204",
    "https://www.google.com/generate_204",
    "https://www.microsoft.com/generate_204",
]

# ---------------------------------------------------------------------------
# Supported protocols
# ---------------------------------------------------------------------------
SUPPORTED_PROTOCOLS = {"vless", "vmess", "trojan", "hy2", "hysteria2", "tuic"}

# Per-protocol output files mapping
PROTOCOL_FILES = {
    "vless": SUB_VLESS_FILE,
    "vmess": SUB_VMESS_FILE,
    "trojan": SUB_TROJAN_FILE,
    "hy2": SUB_HYSTERIA2_FILE,
    "hysteria2": SUB_HYSTERIA2_FILE,
    "tuic": SUB_TUIC_FILE,
}

# DPI-resistant protocols (priority for selection)
DPI_RESISTANT_KEYWORDS = {
    "security=reality",
    "xtls-rprx-vision",
    "security=tls",
    "hy2://",
    "hysteria2://",
    "tuic://",
}

# ---------------------------------------------------------------------------
# Country flag mapping (used only when country code is reliably known
# from geolocation; never fabricated)
# ---------------------------------------------------------------------------
COUNTRY_FLAGS = {
    "NL": "\U0001F1F3\U0001F1F1",
    "DE": "\U0001F1E9\U0001F1EA",
    "FI": "\U0001F1EB\U0001F1EE",
    "IN": "\U0001F1EE\U0001F1F3",
    "US": "\U0001F1FA\U0001F1F8",
    "GB": "\U0001F1EC\U0001F1E7",
    "SG": "\U0001F1F8\U0001F1EC",
    "JP": "\U0001F1EF\U0001F1F5",
    "FR": "\U0001F1EB\U0001F1F7",
    "CA": "\U0001F1E8\U0001F1E6",
    "AU": "\U0001F1E6\U0001F1FA",
    "BR": "\U0001F1E7\U0001F1F7",
    "KR": "\U0001F1F0\U0001F1F7",
    "IT": "\U0001F1EE\U0001F1F9",
    "ES": "\U0001F1EA\U0001F1F8",
    "RU": "\U0001F1F7\U0001F1FA",
    "UA": "\U0001F1FA\U0001F1E2",
    "PL": "\U0001F1F5\U0001F1F1",
}

# ---------------------------------------------------------------------------
# System detection
# ---------------------------------------------------------------------------
IS_WINDOWS = platform.system() == "Windows"
IS_LINUX = platform.system() == "Linux"
IS_MACOS = platform.system() == "Darwin"

# ---------------------------------------------------------------------------
# GitHub Actions detection
# ---------------------------------------------------------------------------
IS_GITHUB_ACTIONS = os.environ.get("GITHUB_ACTIONS", "").lower() == "true"

# ---------------------------------------------------------------------------
# Ensure directories exist
# ---------------------------------------------------------------------------
def ensure_directories():
    """Create all required directories if they do not exist."""
    for directory in [
        DATA_DIR, SUB_DIR, CONFIG_DIR, LOGS_DIR,
        XRAY_BIN_DIR, BACKUP_DIR, TEMP_DIR,
    ]:
        os.makedirs(directory, exist_ok=True)

# ---------------------------------------------------------------------------
# Atomic file write helper
# ---------------------------------------------------------------------------
def atomic_write(target_path: str, content: str, mode: str = "w"):
    """Write content to a temp file then rename, preventing partial writes
    from corrupting an existing subscription on failure."""
    tmp_path = target_path + ".tmp"
    try:
        with open(tmp_path, mode, encoding="utf-8") as f:
            f.write(content)
        os.replace(tmp_path, target_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        raise

# ---------------------------------------------------------------------------
# Backup and restore helpers
# ---------------------------------------------------------------------------
def backup_file(target_path: str) -> str:
    """Create a timestamped backup of a file. Returns backup path or None."""
    if not os.path.exists(target_path):
        return None
    ensure_directories()
    timestamp = datetime_utc_now().strftime("%Y%m%d_%H%M%S")
    backup_name = f"{os.path.basename(target_path)}.{timestamp}.bak"
    backup_path = os.path.join(BACKUP_DIR, backup_name)
    try:
        import shutil
        shutil.copy2(target_path, backup_path)
        return backup_path
    except Exception:
        return None


def restore_file(backup_path: str, target_path: str) -> bool:
    """Restore a file from backup. Returns True on success."""
    if not os.path.exists(backup_path):
        return False
    try:
        import shutil
        shutil.copy2(backup_path, target_path)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Source list defaults (20+ sources where available)
# ---------------------------------------------------------------------------
DEFAULT_SOURCES = [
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
    # yebekhe / TVC
    "https://raw.githubusercontent.com/yebekhe/TVC/main/v2ray.txt",
    # Epodonios / v2ray-configs
    "https://raw.githubusercontent.com/Epodonios/v2ray-configs/main/v2ray.txt",
    # Additional fallback sources
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/Sub4.txt",
]

# ---------------------------------------------------------------------------
# Xray-core download URLs (official releases)
# ---------------------------------------------------------------------------
XRAY_RELEASES_API = "https://api.github.com/repos/XTLS/Xray-core/releases/latest"

XRAY_ASSET_PATTERNS = {
    "Windows": "windows-64.zip",
    "Linux": "linux-64.zip",
    "Darwin": "darwin-64.zip",
}

# ---------------------------------------------------------------------------
# Timestamp helper
# ---------------------------------------------------------------------------
from datetime import datetime, timezone


def datetime_utc_now() -> datetime:
    """Return current UTC datetime."""
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO 8601 format."""
    return datetime_utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
