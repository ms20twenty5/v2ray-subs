#!/usr/bin/env python3
"""
warp_gen.py - Cloudflare WARP Integration

Provides information about Cloudflare WARP and optional configuration
guidance. WARP is independent from the Xray proxy subscription generator.

IMPORTANT DISTINCTIONS:
* Cloudflare WARP is NOT a proxy and does not make public proxies private.
* WARP routes traffic through Cloudflare's network; Xray proxies route
  through the configured upstream server.
* Using WARP alongside Xray is a user's routing choice; this module
  only provides documentation and optional WARP client integration info.
* No fake WireGuard credentials are generated.
* No claims are made that custom parameters guarantee DPI bypass.
"""

import os

from config import ensure_directories
from utils import get_logger, logger

# ---------------------------------------------------------------------------
# WARP information
# ---------------------------------------------------------------------------
WARP_INFO = """
================================================================================
CLOUDFLARE WARP INFORMATION
================================================================================

WHAT IS WARP:
  Cloudflare WARP is a VPN-like service that routes traffic through
  Cloudflare's edge network. It uses a modified WireGuard protocol.

WARP vs XRAY PROXY:
  - WARP: Encrypts traffic to Cloudflare edge. Cloudflare can see your
    traffic destination (SNI/IP). Not anonymous.
  - Xray Proxy: Encrypts traffic between you and the proxy server. The
    proxy operator can see your traffic.

  Using WARP does NOT make a public Xray proxy private or secure.
  The proxy operator remains a trust boundary.

OFFICIAL WARP CLIENT:
  Download from: https://cloudflare-warp.com/
  Platforms: Windows, macOS, Linux, Android, iOS

  The official client is the only supported way to use WARP.
  This project does not generate WireGuard configs for WARP.

WARP AS ROUTING LAYER (OPTIONAL):
  Advanced users may route Xray traffic through WARP (or vice versa)
  using split tunneling or policy routing. This is a manual network
  configuration task outside the scope of this tool.

SECURITY LIMITATIONS:
  - WARP does not provide anonymity.
  - WARP logs metadata per Cloudflare's privacy policy.
  - Do not rely on WARP for sensitive traffic without understanding
    the trust model.

================================================================================
"""

def print_warp_info():
    """Print WARP information to stdout."""
    print(WARP_INFO)


def configure_warp_guidance():
    """Provide interactive guidance for WARP setup."""
    print("\n--- Cloudflare WARP Configuration Guidance ---")
    print("")
    print("1. Download the official WARP client:")
    print("   https://cloudflare-warp.com/")
    print("")
    print("2. Install and connect using the official app only.")
    print("")
    print("3. WARP and Xray are separate systems:")
    print("   - Use WARP for general Cloudflare-routed traffic")
    print("   - Use Xray subscription for proxy traffic")
    print("   - Do not mix them unless you understand split tunneling")
    print("")
    print("4. This tool does not generate WARP credentials or configs.")
    print("")
    print("5. Remember: WARP does not make public proxies private.")
    print("")
