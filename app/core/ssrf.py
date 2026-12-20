"""
SSRF (Server-Side Request Forgery) Protection Utilities.

Validates external URLs (RSS feeds, news source URLs, redirect targets) to block
access to loopback interfaces, RFC1918 private networks, CGNAT, link-local / cloud
metadata endpoints (e.g. 169.254.169.254, fd00:ec2::254, 100.100.100.200),
IPv4-mapped IPv6 addresses, alternative numeric/octal/hex IP encodings, DNS
rebinding targets, and non-HTTP(S) schemes.
"""

import ipaddress
import socket
import urllib.parse
from typing import Set, Tuple

from app.core.config import settings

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
    "instance-data.ec2.internal",
}

BLOCKED_SUFFIXES = (
    ".local",
    ".localhost",
    ".internal",
    ".home.arpa",
    ".localdomain",
)

# Additional non-public networks (CGNAT 100.64.0.0/10, benchmarking, AWS/Alibaba metadata)
_EXTRA_BLOCKED_NETWORKS = (
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("fd00:ec2::/32"),
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("2001:db8::/32"),
)


class SSRFError(ValueError):
    """Raised when a URL fails SSRF safety validation."""


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if an IP address is loopback, private, CGNAT, link-local, multicast, or reserved."""
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped:
            return _is_forbidden_ip(ip_obj.ipv4_mapped)
        if ip_obj.sixtofour:
            return _is_forbidden_ip(ip_obj.sixtofour)
        if ip_obj.teredo:
            return _is_forbidden_ip(ip_obj.teredo[1]) or _is_forbidden_ip(ip_obj.teredo[0])

    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
        or not ip_obj.is_global
    ):
        return True

    for net in _EXTRA_BLOCKED_NETWORKS:
        if ip_obj.version == net.version and ip_obj in net:
            return True
    return False


def _parse_any_ip_literal(hostname: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """
    Parse standard IPv4/IPv6 literals as well as alternative IPv4 encodings
    (decimal integer, hex `0x7f000001`, octal `0177.0.0.1`, short-form `127.1`).
    """
    clean = hostname.strip("[]")
    if "%" in clean:
        # IPv6 zone index (e.g. fe80::1%eth0) is strictly link-local / unsafe
        raise SSRFError("Scoped IPv6 addresses are not permitted.")

    try:
        return ipaddress.ip_address(clean)
    except ValueError:
        pass

    # Detect integer/hex/octal/short-form IPv4 notations via inet_aton when labels look numeric
    parts = clean.split(".")
    if 1 <= len(parts) <= 4 and all(p != "" for p in parts):
        looks_numeric = all(
            p.isdigit()
            or (p.lower().startswith("0x") and len(p) > 2 and all(c in "0123456789abcdef" for c in p[2:].lower()))
            for p in parts
        )
        if looks_numeric:
            try:
                packed = socket.inet_aton(clean)
                return ipaddress.IPv4Address(packed)
            except OSError as exc:
                raise SSRFError("Invalid or obfuscated numeric IP address.") from exc

    return None


def resolve_and_validate_url(
    url: str,
    resolve_dns: bool = True,
    fail_on_dns_error: bool | None = None,
) -> Tuple[str, Set[str]]:
    """
    Validate that `url` is a safe external HTTP(S) destination and return
    `(cleaned_url, resolved_public_ips)`.

    Raises SSRFError if the URL targets an internal/private/metadata network,
    disallowed scheme, obfuscated IP, or resolves to any restricted IP.
    """
    if not url or not isinstance(url, str):
        raise SSRFError("URL must be a non-empty string.")

    cleaned = url.strip()
    if any(ch in cleaned for ch in ("\r", "\n", "\x00")):
        raise SSRFError("URL contains illegal control characters.")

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
        raise SSRFError("Access to internal or local hostname is blocked.")

    ip_obj = _parse_any_ip_literal(hostname)
    if ip_obj is not None:
        if _is_forbidden_ip(ip_obj):
            raise SSRFError("Access to private or restricted IP address is blocked.")
        return cleaned, {str(ip_obj)}

    resolved_ips: Set[str] = set()
    if resolve_dns:
        strict_dns = settings.is_production if fail_on_dns_error is None else fail_on_dns_error
        try:
            port = parsed.port or (443 if scheme == "https" else 80)
        except ValueError as exc:
            raise SSRFError("URL contains an invalid port.") from exc

        try:
            addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            if strict_dns:
                raise SSRFError("External hostname could not be resolved safely.") from exc
            return cleaned, resolved_ips

        if not addr_infos and strict_dns:
            raise SSRFError("External hostname returned no DNS records.")

        for _family, _type, _proto, _canon, sockaddr in addr_infos:
            resolved_ip_str = sockaddr[0].split("%")[0]
            resolved_ip = ipaddress.ip_address(resolved_ip_str)
            if _is_forbidden_ip(resolved_ip):
                raise SSRFError("Hostname resolves to a private or restricted IP address.")
            resolved_ips.add(str(resolved_ip))

    return cleaned, resolved_ips


def validate_safe_external_url(
    url: str,
    resolve_dns: bool = True,
    fail_on_dns_error: bool | None = None,
) -> str:
    """Validate that `url` is a safe external HTTP(S) destination and return cleaned URL."""
    cleaned, _ = resolve_and_validate_url(
        url,
        resolve_dns=resolve_dns,
        fail_on_dns_error=fail_on_dns_error,
    )
    return cleaned
