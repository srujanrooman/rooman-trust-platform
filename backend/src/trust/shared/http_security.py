"""Shared SSRF protection, DNS validation, IP pinning, and HTTP delivery policy helpers."""

from __future__ import annotations

import ipaddress
import socket
import ssl
from typing import Any
from urllib.parse import urlparse

import httpx

from trust.shared.errors import ValidationFailed


def check_ip_allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, *, env: str) -> None:
    """Reject restricted, link-local, multicast, metadata, and (in production) private/loopback IPs."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        check_ip_allowed(ip.ipv4_mapped, env=env)
        return
    if ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        raise ValidationFailed("webhook URL cannot target restricted IP ranges")
    if env == "production" and (ip.is_private or ip.is_loopback):
        raise ValidationFailed("webhook URL cannot target private/loopback IPs in production")


def validate_webhook_url(raw_url: str, *, env: str = "production") -> str:
    """Validate an outbound webhook URL against scheme, metadata, and SSRF rules."""
    clean_url = raw_url.strip()
    parsed = urlparse(clean_url)
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise ValidationFailed("webhook URL must be a valid URL")
    if env == "production" and parsed.scheme != "https":
        raise ValidationFailed("webhook URL must use https:// in production")
    host = parsed.hostname.lower().rstrip(".")
    if host in {"169.254.169.254", "metadata.google.internal", "metadata"}:
        raise ValidationFailed("webhook URL cannot target metadata endpoints")
    try:
        ip = ipaddress.ip_address(host)
        check_ip_allowed(ip, env=env)
    except ValueError:
        if env == "production" and host in {"localhost", "localhost.localdomain"}:
            raise ValidationFailed("webhook URL cannot target localhost in production") from None
        try:
            infos = socket.getaddrinfo(
                host, parsed.port or (443 if parsed.scheme == "https" else 80)
            )
            for info in infos:
                addr = str(info[4][0]).split("%", 1)[0]
                check_ip_allowed(ipaddress.ip_address(addr), env=env)
        except OSError:
            if env == "production":
                raise ValidationFailed("webhook hostname could not be resolved safely") from None
    return clean_url


def resolve_and_pin_webhook_target(
    raw_url: str, *, env: str = "production"
) -> tuple[str, str, str]:
    """Validate webhook URL against SSRF, resolve DNS once, and return (pinned_url, host_header, sni_hostname)."""
    clean_url = validate_webhook_url(raw_url, env=env)
    parsed = urlparse(clean_url)
    hostname = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    host_header = parsed.netloc
    try:
        ipaddress.ip_address(hostname)
        pinned_ip = hostname
    except ValueError:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        validated_ips: list[str] = []
        for info in infos:
            addr = str(info[4][0]).split("%", 1)[0]
            check_ip_allowed(ipaddress.ip_address(addr), env=env)
            validated_ips.append(addr)
        if not validated_ips:
            raise ValidationFailed("webhook hostname resolved to no valid IP addresses") from None
        pinned_ip = validated_ips[0]
    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    pinned_netloc = f"{ip_host}:{port}" if parsed.port else ip_host
    pinned_url = parsed._replace(netloc=pinned_netloc).geturl()
    return pinned_url, host_header, hostname


def enforce_delivery_policy(
    *,
    env: str,
    transport: httpx.BaseTransport | None,
    verify: bool | Any,
) -> None:
    """Enforce production TLS verification and prohibit custom transport overrides."""
    if env == "production":
        if transport is not None:
            raise ValidationFailed("custom HTTP transport is not permitted in production")
        if verify is False:
            raise ValidationFailed("TLS verification cannot be disabled in production")
        if isinstance(verify, ssl.SSLContext) and (
            verify.verify_mode != ssl.CERT_REQUIRED or not verify.check_hostname
        ):
            raise ValidationFailed(
                "TLS verification and hostname checking are required in production"
            )
