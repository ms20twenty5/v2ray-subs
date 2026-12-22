#!/usr/bin/env python3
"""
diagnostics.py - Connection Diagnostics

When a proxy fails, identifies the most likely failure category and
provides actionable troubleshooting instructions.

Categories:
* DNS failure
* TCP connection failure
* TLS handshake failure
* Authentication failure
* Invalid configuration
* Server unavailable
* Timeout
* HTTP validation failure
* Captive portal
* Local firewall issue
* Xray process failure
"""

import socket
import ssl
import time

from config import CONNECTION_TIMEOUT, HTTPS_TIMEOUT
from utils import get_host_port, logger


class DiagnosticResult:
    """Result of a diagnostic test."""

    def __init__(self, category: str, description: str,
                 instructions: list, can_retry: bool = True):
        self.category = category
        self.description = description
        self.instructions = instructions
        self.can_retry = can_retry


def diagnose_dns(host: str) -> DiagnosticResult:
    """Test DNS resolution for a host."""
    try:
        socket.gethostbyname(host)
        return DiagnosticResult(
            "none", "DNS resolution successful", [], True
        )
    except socket.gaierror as e:
        return DiagnosticResult(
            "dns_failure",
            f"DNS resolution failed for {host}: {e}",
            [
                "1. Check your internet connection.",
                "2. Try a different DNS server (e.g., 1.1.1.1 or 8.8.8.8).",
                "3. Verify the hostname in the proxy link is correct.",
                "4. The server may be temporarily down.",
            ],
            True,
        )
    except Exception as e:
        return DiagnosticResult(
            "dns_failure",
            f"DNS error: {e}",
            ["1. Check network connectivity.", "2. Retry later."],
            True,
        )


def diagnose_tcp(host: str, port: int) -> DiagnosticResult:
    """Test TCP connection to host:port."""
    try:
        sock = socket.create_connection((host, port), timeout=CONNECTION_TIMEOUT)
        sock.close()
        return DiagnosticResult(
            "none", f"TCP connection to {host}:{port} successful", [], True
        )
    except socket.timeout:
        return DiagnosticResult(
            "timeout",
            f"TCP connection to {host}:{port} timed out",
            [
                "1. The server may be overloaded or blocking connections.",
                "2. Try a different port or protocol.",
                "3. Your ISP may be blocking this destination.",
            ],
            True,
        )
    except ConnectionRefusedError:
        return DiagnosticResult(
            "server_unavailable",
            f"Connection refused by {host}:{port}",
            [
                "1. The proxy service is not running on this port.",
                "2. The server may be blocking your IP.",
                "3. Try a different node.",
            ],
            False,
        )
    except OSError as e:
        return DiagnosticResult(
            "tcp_failure",
            f"TCP connection failed: {e}",
            [
                "1. Check your firewall settings.",
                "2. Verify the port is correct.",
                "3. Try a different network.",
            ],
            True,
        )


def diagnose_tls(host: str, port: int = 443) -> DiagnosticResult:
    """Test TLS handshake to host:port."""
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with socket.create_connection((host, port), timeout=CONNECTION_TIMEOUT) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                ssock.do_handshake()
        return DiagnosticResult(
            "none", f"TLS handshake to {host}:{port} successful", [], True
        )
    except ssl.SSLError as e:
        return DiagnosticResult(
            "tls_failure",
            f"TLS handshake failed: {e}",
            [
                "1. The server may not support TLS.",
                "2. Try a different security setting (security=none or security=tls).",
                "3. The server certificate may be invalid.",
            ],
            True,
        )
    except socket.timeout:
        return DiagnosticResult(
            "timeout",
            f"TLS handshake timed out for {host}:{port}",
            ["1. Server may be blocking TLS connections.", "2. Try again later."],
            True,
        )
    except Exception as e:
        return DiagnosticResult(
            "tls_failure",
            f"TLS error: {e}",
            ["1. Check server configuration.", "2. Try a different node."],
            True,
        )


def diagnose_link(link: str) -> DiagnosticResult:
    """Run full diagnostic on a proxy link and return the most likely issue."""
    scheme = link.split("://", 1)[0].lower()
    host, port = get_host_port(link)

    if host is None:
        return DiagnosticResult(
            "invalid_configuration",
            "Cannot parse host and port from link",
            [
                "1. Verify the link format is correct.",
                "2. Check for missing or extra characters.",
                "3. Ensure the link starts with a valid protocol (vless://, vmess://, etc.).",
            ],
            False,
        )

    # Step 1: DNS
    dns_result = diagnose_dns(host)
    if dns_result.category != "none":
        return dns_result

    # Step 2: TCP
    tcp_result = diagnose_tcp(host, port)
    if tcp_result.category != "none":
        return tcp_result

    # Step 3: TLS (for TLS-based protocols)
    if scheme in ("vless", "vmess", "trojan", "hy2", "hysteria2", "tuic"):
        # Check if TLS is indicated in the link
        lower = link.lower()
        if "security=tls" in lower or "security=reality" in lower or "xtls-rprx-vision" in lower:
            tls_result = diagnose_tls(host, port)
            if tls_result.category != "none":
                return tls_result

    return DiagnosticResult(
        "unknown",
        "All basic connectivity checks passed. Failure may be at application layer.",
        [
            "1. The proxy protocol itself may be misconfigured.",
            "2. Check UUID, password, or other authentication parameters.",
            "3. Try the node with a different client.",
            "4. The server may be selectively blocking clients.",
        ],
        True,
    )


def diagnose_failure_category(error_type: str, error_message: str,
                              link: str = None) -> DiagnosticResult:
    """Categorize a failure based on error type and message."""
    msg_lower = (error_message or "").lower()

    if "timeout" in msg_lower:
        return DiagnosticResult(
            "timeout",
            "Connection timed out",
            [
                "1. The server may be slow or overloaded.",
                "2. Your network may be throttling this connection.",
                "3. Try increasing timeout settings.",
            ],
            True,
        )
    if "connection refused" in msg_lower:
        return DiagnosticResult(
            "server_unavailable",
            "Connection refused by server",
            [
                "1. The proxy service is not running.",
                "2. The server may be blocking your IP address.",
                "3. Try a different node.",
            ],
            False,
        )
    if "tls" in msg_lower or "ssl" in msg_lower:
        return DiagnosticResult(
            "tls_failure",
            "TLS/SSL handshake failure",
            [
                "1. Check security settings (tls, reality, none).",
                "2. Verify SNI matches the server certificate.",
                "3. Try security=none if the server supports it.",
            ],
            True,
        )
    if "dns" in msg_lower:
        return DiagnosticResult(
            "dns_failure",
            "DNS resolution failure",
            [
                "1. Check your DNS settings.",
                "2. Try a public DNS like 1.1.1.1.",
            ],
            True,
        )
    if link:
        return diagnose_link(link)
    return DiagnosticResult(
        "unknown",
        f"Unknown error: {error_message}",
        ["1. Check logs for details.", "2. Try the node again."],
        True,
    )


def run_full_diagnostic(link: str) -> dict:
    """Run all diagnostic checks on a link and return a comprehensive report."""
    scheme = link.split("://", 1)[0].lower()
    host, port = get_host_port(link)

    results = {
        "link": link[:80] + "..." if len(link) > 80 else link,
        "scheme": scheme,
        "host": host,
        "port": port,
        "checks": [],
        "overall": "unknown",
        "recommendations": [],
    }

    if host is None:
        results["overall"] = "invalid_configuration"
        results["recommendations"] = ["Verify the link format is correct."]
        return results

    # DNS check
    dns = diagnose_dns(host)
    results["checks"].append({"name": "DNS", "status": dns.category, "message": dns.description})
    if dns.category != "none":
        results["overall"] = dns.category
        results["recommendations"].extend(dns.instructions)
        return results

    # TCP check
    tcp = diagnose_tcp(host, port)
    results["checks"].append({"name": "TCP", "status": tcp.category, "message": tcp.description})
    if tcp.category != "none":
        results["overall"] = tcp.category
        results["recommendations"].extend(tcp.instructions)
        return results

    # TLS check for relevant protocols
    if scheme in ("vless", "vmess", "trojan", "hy2", "hysteria2", "tuic"):
        lower = link.lower()
        if "security=tls" in lower or "security=reality" in lower or "xtls-rprx-vision" in lower:
            tls = diagnose_tls(host, port)
            results["checks"].append(
                {"name": "TLS", "status": tls.category, "message": tls.description}
            )
            if tls.category != "none":
                results["overall"] = tls.category
                results["recommendations"].extend(tls.instructions)
                return results

    results["overall"] = "connectivity_ok"
    results["recommendations"] = [
        "Basic connectivity checks passed.",
        "Failure may be at the proxy protocol level.",
        "Verify UUID/password and other authentication parameters.",
    ]
    return results


def print_diagnostic(link: str):
    """Print diagnostic results for a link in a readable format."""
    result = run_full_diagnostic(link)
    print(f"\n{'=' * 60}")
    print(f"  Diagnostic: {result['link']}")
    print(f"{'=' * 60}")
    print(f"  Scheme:     {result['scheme']}")
    print(f"  Host:       {result['host']}")
    print(f"  Port:       {result['port']}")
    print(f"  Overall:    {result['overall']}")
    print("-" * 60)
    for check in result["checks"]:
        print(f"  {check['name']:10s}: {check['status']} - {check['message']}")
    print("-" * 60)
    if result["recommendations"]:
        print("  Recommendations:")
        for rec in result["recommendations"]:
            print(f"    - {rec}")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        print_diagnostic(sys.argv[1])
    else:
        print("Usage: python diagnostics.py <proxy_link>")
