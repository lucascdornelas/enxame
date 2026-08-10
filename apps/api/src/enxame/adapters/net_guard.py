from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable


class BlockedAddressError(Exception):
    """Address refused by the network policy applied to tools."""


def _default_resolver(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None)
    return [info[4][0] for info in infos]


def _classify(address: str) -> str | None:
    """Return the reason the address is blocked, or None when it is acceptable.

    The policy is an allow-list of globally routable addresses, not a deny-list of
    special ranges: a deny-list is incomplete by construction — it missed
    ``100.64.0.0/10`` (RFC 6598 carrier-grade NAT), and it would miss whatever range
    IANA reserves next, since nobody will remember to edit this file. The specific
    checks come first only to produce a useful reason in the error message; the
    ``is_global`` catch-all at the end is what makes the decision complete. Removing
    the catch-all reopens the hole, so it stays even when it looks redundant.

    Raises:
        ValueError: when the address is not a valid IPv4 or IPv6 literal.
    """
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(address)

    # `::ffff:127.0.0.1` and friends must be judged by the IPv4 address they carry.
    # CPython only started delegating these properties to the mapped address in
    # 3.12.4, so unwrapping here keeps the verdict the same on every interpreter.
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped

    if ip.is_loopback:
        return "loopback"
    if ip.is_link_local:
        return "link-local"
    if ip.is_multicast:
        return "multicast"
    if ip.is_reserved or ip.is_unspecified:
        return "reserved"
    if ip.is_private:
        return "private"
    if not ip.is_global:
        return "non-global"
    return None


def resolve_and_validate(
    host: str,
    *,
    resolver: Callable[[str], list[str]] | None = None,
    allow_private: bool = False,
) -> str:
    """Resolve the host and return one of its addresses, refusing internal targets.

    Returning the IP — instead of merely approving the hostname — is what closes the
    DNS rebinding window: the caller connects to this address, with no second
    resolution in between.

    Every resolved address is classified, not just the returned one: a DNS answer that
    mixes a public address with a private one is refused as a whole.

    With ``allow_private`` the classification is skipped entirely; this is the local
    development escape hatch (``TOOL_ALLOW_PRIVATE_IPS``) and the returned address is
    resolved but not validated.

    Raises:
        BlockedAddressError: when resolution fails, yields nothing, returns something
            that is not an IP address, or reaches an address the policy refuses.
    """
    resolve = resolver or _default_resolver
    try:
        addresses = resolve(host)
    except socket.gaierror as exc:
        raise BlockedAddressError(f"failed to resolve {host}: {exc}") from exc

    if not addresses:
        raise BlockedAddressError(f"no address resolved for {host}")

    if allow_private:
        return addresses[0]

    for address in addresses:
        try:
            reason = _classify(address)
        except ValueError as exc:
            raise BlockedAddressError(
                f"{host} resolved to {address!r}, which is not an IP address; access blocked"
            ) from exc
        if reason is not None:
            raise BlockedAddressError(
                f"{host} resolves to a {reason} address ({address}); access blocked"
            )

    return addresses[0]
