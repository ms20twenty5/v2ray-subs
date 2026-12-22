#!/usr/bin/env python3
"""
private_server.py - Private Xray Server Support

Allows users to configure their own authorized Xray server for private
use. Supports VLESS Reality, VLESS TLS, and Trojan TLS protocols.

SECURITY NOTES:
* Never hardcodes passwords, private keys, or UUIDs.
* Reads secrets from environment variables.
* Never publishes private server credentials to a public repository.
* Provides secure deployment instructions for an authorized VPS.

This functionality is optional and separate from the public subscription
generator.
"""

import os
import secrets
import uuid

from config import (
    COUNTRY_FLAGS,
    ensure_directories,
)
from utils import get_logger, logger

# ---------------------------------------------------------------------------
# Environment variable names
# ---------------------------------------------------------------------------
ENV_PRIVATE_SERVER_ENABLED = "V2RAY_PRIVATE_SERVER_ENABLED"
ENV_PRIVATE_SERVER_PROTOCOL = "V2RAY_PRIVATE_SERVER_PROTOCOL"  # vless-reality, vless-tls, trojan-tls
ENV_PRIVATE_SERVER_HOST = "V2RAY_PRIVATE_SERVER_HOST"
ENV_PRIVATE_SERVER_PORT = "V2RAY_PRIVATE_SERVER_PORT"
ENV_PRIVATE_SERVER_UUID = "V2RAY_PRIVATE_SERVER_UUID"
ENV_PRIVATE_SERVER_PASSWORD = "V2RAY_PRIVATE_SERVER_PASSWORD"
ENV_PRIVATE_SERVER_PRIVATE_KEY = "V2RAY_PRIVATE_SERVER_PRIVATE_KEY"  # for Reality
ENV_PRIVATE_SERVER_SHORT_ID = "V2RAY_PRIVATE_SERVER_SHORT_ID"        # for Reality
ENV_PRIVATE_SERVER_SNI = "V2RAY_PRIVATE_SERVER_SNI"
ENV_PRIVATE_SERVER_PUBLIC_KEY = "V2RAY_PRIVATE_SERVER_PUBLIC_KEY"    # for Reality


def load_private_server_config() -> dict:
    """Load private server configuration from environment variables.
    Returns a dict with config values, or empty dict if not configured."""
    config = {
        "enabled": os.environ.get(ENV_PRIVATE_SERVER_ENABLED, "").lower() == "true",
        "protocol": os.environ.get(ENV_PRIVATE_SERVER_PROTOCOL, ""),
        "host": os.environ.get(ENV_PRIVATE_SERVER_HOST, ""),
        "port": int(os.environ.get(ENV_PRIVATE_SERVER_PORT, "443") or "443"),
        "uuid": os.environ.get(ENV_PRIVATE_SERVER_UUID, ""),
        "password": os.environ.get(ENV_PRIVATE_SERVER_PASSWORD, ""),
        "private_key": os.environ.get(ENV_PRIVATE_SERVER_PRIVATE_KEY, ""),
        "short_id": os.environ.get(ENV_PRIVATE_SERVER_SHORT_ID, ""),
        "sni": os.environ.get(ENV_PRIVATE_SERVER_SNI, ""),
        "public_key": os.environ.get(ENV_PRIVATE_SERVER_PUBLIC_KEY, ""),
    }
    return config


def generate_credentials(protocol: str) -> dict:
    """Generate secure random credentials for a new private server.
    Does NOT print secrets to stdout - caller must handle securely."""
    creds = {
        "protocol": protocol,
        "uuid": str(uuid.uuid4()),
        "password": secrets.token_urlsafe(32),
        "private_key": "",
        "short_id": secrets.token_hex(8),
        "public_key": "",
    }
    return creds


def build_private_link(config: dict) -> str:
    """Build a VLESS/Trojan link from private server config.
    Returns the link string or empty string if config incomplete."""
    protocol = config.get("protocol", "")
    host = config.get("host", "")
    port = config.get("port", 443)
    uuid_val = config.get("uuid", "")
    password = config.get("password", "")

    if not host:
        return ""

    if protocol == "vless-reality":
        private_key = config.get("private_key", "")
        short_id = config.get("short_id", "")
        sni = config.get("sni", "www.microsoft.com")
        public_key = config.get("public_key", "")
        if not all([private_key, short_id, public_key]):
            return ""
        return (
            f"vless://{uuid_val}@{host}:{port}?"
            f"encryption=none&flow=xtls-rprx-vision&security=reality&"
            f"sni={sni}&fp=chrome&spx=%2F&pbk={public_key}&sid={short_id}"
            f"#Private+Reality"
        )
    elif protocol == "vless-tls":
        sni = config.get("sni", host)
        return (
            f"vless://{uuid_val}@{host}:{port}?"
            f"encryption=none&security=tls&sni={sni}&fp=chrome&type=tcp"
            f"#Private+TLS"
        )
    elif protocol == "trojan-tls":
        sni = config.get("sni", host)
        return (
            f"trojan://{password}@{host}:{port}?"
            f"security=tls&sni={sni}&type=tcp#Private+Trojan"
        )
    return ""


def print_deployment_instructions():
    """Print secure deployment instructions for a private Xray VPS."""
    print("\n" + "="*60)
    print("PRIVATE XRAY SERVER - DEPLOYMENT INSTRUCTIONS")
    print("="*60)
    print("""
1. RENT A VPS (your responsibility):
   - Providers: AWS Lightsail, DigitalOcean, Hetzner, Vultr, Linode
   - Choose Ubuntu 22.04 LTS
   - Minimum: 1 vCPU, 1 GB RAM

2. INSTALL XRAY-CORE on the VPS:
   bash -c "$(curl -L https://github.com/XTLS/Xray-install/raw/main/install-release.sh)" @ install

3. CONFIGURE XRAY:
   - Edit /usr/local/etc/xray/config.json
   - Set up VLESS Reality or Trojan TLS inbound
   - Configure firewall (ufw) to allow SSH (22) and your proxy port (443)
   - Only expose necessary ports

4. DO NOT PUBLISH CREDENTIALS:
   - Never commit UUIDs, private keys, or passwords to GitHub
   - Use environment variables (V2RAY_PRIVATE_SERVER_*) for secrets
   - Add .env to .gitignore

5. SECURITY WARNING:
   - Public proxies are NOT private and NOT secure
   - Only your own VPS with your own credentials provides privacy
   - This tool does not provide anonymity or encryption guarantees
""")


def interactive_configure():
    """Interactive setup for private server configuration."""
    print("\n--- Private Xray Server Configuration ---")
    print("This stores secrets in environment variables only.")
    print("Nothing is written to disk in plain text.\n")

    protocol = input("Protocol (vless-reality / vless-tls / trojan-tls): ").strip().lower()
    host = input("Server host (IP or domain): ").strip()
    port = input("Port [443]: ").strip() or "443"

    if protocol == "vless-reality":
        print("\nFor VLESS Reality you need:")
        print("  - UUID (generated automatically)")
        print("  - Private key & Public key (from Xray reality keypair)")
        print("  - Short ID (generated automatically)")
        print("  - SNI (e.g., www.microsoft.com)")
    elif protocol == "vless-tls":
        print("\nFor VLESS TLS you need:")
        print("  - UUID (generated automatically)")
        print("  - SNI (e.g., your-domain.com)")
    elif protocol == "trojan-tls":
        print("\nFor Trojan TLS you need:")
        print("  - Password (generated automatically)")
        print("  - SNI (e.g., your-domain.com)")

    creds = generate_credentials(protocol)

    print(f"\nGenerated UUID: {creds['uuid']}")
    print(f"Generated password: {creds['password']}")
    print(f"Generated short ID: {creds['short_id']}")
    print("\nSet these environment variables on your system:")
    print(f'  set V2RAY_PRIVATE_SERVER_ENABLED=true')
    print(f'  set V2RAY_PRIVATE_SERVER_PROTOCOL={protocol}')
    print(f'  set V2RAY_PRIVATE_SERVER_HOST={host}')
    print(f'  set V2RAY_PRIVATE_SERVER_PORT={port}')
    print(f'  set V2RAY_PRIVATE_SERVER_UUID={creds["uuid"]}')
    print(f'  set V2RAY_PRIVATE_SERVER_PASSWORD={creds["password"]}')
    if protocol == "vless-reality":
        print(f'  set V2RAY_PRIVATE_SERVER_SHORT_ID={creds["short_id"]}')

    link = build_private_link({
        "protocol": protocol,
        "host": host,
        "port": int(port),
        "uuid": creds["uuid"],
        "password": creds["password"],
        "private_key": "",
        "short_id": creds["short_id"],
        "sni": "",
        "public_key": "",
    })
    if link:
        print(f"\nGenerated private link (partial - add keys manually):")
        print(link)

    print_deployment_instructions()
