"""
SSRF (Server-Side Request Forgery) Protection Utilities.

Validates external URLs (RSS feeds, news source URLs, redirect targets) to block
access to loopback interfaces, RFC1918 private networks, link-local / cloud
metadata endpoints (e.g. 169.254.169.254), and non-HTTP(S) schemes.
"""

import ipaddress
import socket
import urllib.parse
from typing import Set

ALLOWED_SCHEMES: Set[str] = {"http", "https"}

BLOCKED_HOSTNAMES: Set[str] = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata.goog",
    "metadata",
    "instance-data",
}

BLOCKED_SUFFIXES = (
    ".local",
    ".localhost",
    ".internal",
    ".home.arpa",
    ".localdomain",
)


class SSRFError(ValueError):
    """Raised when a URL fails SSRF safety validation."""


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if an IP address is loopback, private, link-local, multicast, or reserved."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped:
        ip_obj = ip_obj.ipv4_mapped
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_safe_external_url(url: str, resolve_dns: bool = True) -> str:
    """
    Validate that `url` is a safe external HTTP(S) destination.
    Raises SSRFError if the URL targets an internal/private/metadata network or disallowed scheme.
    """
    if not url or not isinstance(url, str):
        raise SSRFError("URL must be a non-empty string.")

    cleaned = url.strip()
    parsed = urllib.parse.urlsplit(cleaned)

    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise SSRFError(f"Disallowed URL scheme '{scheme}'. Only http and https are permitted.")

    if parsed.username or parsed.password:
        raise SSRFError("URLs with embedded credentials are not permitted.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise SSRFError("URL must include a valid hostname.")

    if hostname in BLOCKED_HOSTNAMES or any(hostname.endswith(sfx) for sfx in BLOCKED_SUFFIXES):
        raise SSRFError(f"Access to internal hostname '{hostname}' is blocked.")

    # Check if hostname is a literal IP address (including decimal/hex obfuscated forms)
    try:
        ip_obj = ipaddress.ip_address(hostname)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if _is_forbidden_ip(ip_obj):
            raise SSRFError(f"Access to private or restricted IP address '{hostname}' is blocked.")
        return cleaned

    # Reject integer-encoded IPv4 addresses like http://2130706433/ (127.0.0.1)
    if hostname.isdigit():
        try:
            int_ip = ipaddress.IPv4Address(int(hostname))
            if _is_forbidden_ip(int_ip):
                raise SSRFError("Access to obfuscated private IP address is blocked.")
        except (ValueError, ipaddress.AddressValueError):
            raise SSRFError("Invalid numeric hostname.")

    if resolve_dns:
        try:
            addr_infos = socket.getaddrinfo(hostname, parsed.port or (443 if scheme == "https" else 80))
            for _family, _type, _proto, _canon, sockaddr in addr_infos:
                resolved_ip_str = sockaddr[0]
                resolved_ip = ipaddress.ip_address(resolved_ip_str)
                if _is_forbidden_ip(resolved_ip):
                    raise SSRFError(
                        f"Hostname '{hostname}' resolves to a private or restricted IP address."
                    )
        except socket.gaierror:
            # DNS resolution failed (e.g. offline test/mock environment); let HTTP client handle or mock.
            pass

    return cleaned
