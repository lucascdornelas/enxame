import socket

import pytest

from enxame.adapters.net_guard import BlockedAddressError, resolve_and_validate


class FakeResolver:
    """Replaces DNS resolution so the tests stay deterministic and offline."""

    def __init__(self, mapping: dict[str, list[str]]):
        self.mapping = mapping

    def __call__(self, host: str) -> list[str]:
        return self.mapping[host]


class FailingResolver:
    """Simulates a resolution failure without touching the network."""

    def __call__(self, host: str) -> list[str]:
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")


def test_blocks_cloud_metadata_endpoint():
    resolver = FakeResolver({"metadata.local": ["169.254.169.254"]})
    with pytest.raises(BlockedAddressError, match="link-local"):
        resolve_and_validate("metadata.local", resolver=resolver, allow_private=False)


def test_blocks_loopback():
    resolver = FakeResolver({"localhost": ["127.0.0.1"]})
    with pytest.raises(BlockedAddressError, match="loopback"):
        resolve_and_validate("localhost", resolver=resolver, allow_private=False)


def test_blocks_ipv6_loopback():
    resolver = FakeResolver({"v6.local": ["::1"]})
    with pytest.raises(BlockedAddressError, match="loopback"):
        resolve_and_validate("v6.local", resolver=resolver, allow_private=False)


def test_blocks_private_range():
    resolver = FakeResolver({"internal.local": ["10.0.0.5"]})
    with pytest.raises(BlockedAddressError, match="private"):
        resolve_and_validate("internal.local", resolver=resolver, allow_private=False)


def test_blocks_when_any_resolved_address_is_private():
    """DNS returning one public and one private address must be rejected."""
    resolver = FakeResolver({"mixed.local": ["93.184.216.34", "192.168.1.1"]})
    with pytest.raises(BlockedAddressError, match="private"):
        resolve_and_validate("mixed.local", resolver=resolver, allow_private=False)


def test_allows_public_address_and_returns_it():
    resolver = FakeResolver({"example.com": ["93.184.216.34"]})
    assert resolve_and_validate("example.com", resolver=resolver, allow_private=False) == (
        "93.184.216.34"
    )


def test_allow_private_flag_permits_local_development():
    resolver = FakeResolver({"localhost": ["127.0.0.1"]})
    assert resolve_and_validate("localhost", resolver=resolver, allow_private=True) == "127.0.0.1"


def test_blocks_ipv4_mapped_ipv6_loopback():
    """`::ffff:127.0.0.1` is the classic mapped-address bypass for loopback."""
    resolver = FakeResolver({"mapped.local": ["::ffff:127.0.0.1"]})
    with pytest.raises(BlockedAddressError, match="loopback"):
        resolve_and_validate("mapped.local", resolver=resolver, allow_private=False)


def test_blocks_ipv4_mapped_ipv6_metadata_endpoint():
    """The same bypass aimed at the cloud metadata service."""
    resolver = FakeResolver({"mapped-metadata.local": ["::ffff:169.254.169.254"]})
    with pytest.raises(BlockedAddressError, match="link-local"):
        resolve_and_validate("mapped-metadata.local", resolver=resolver, allow_private=False)


def test_blocks_ipv4_mapped_ipv6_private_range():
    resolver = FakeResolver({"mapped-private.local": ["::ffff:10.0.0.5"]})
    with pytest.raises(BlockedAddressError, match="private"):
        resolve_and_validate("mapped-private.local", resolver=resolver, allow_private=False)


def test_blocks_unspecified_address():
    """`0.0.0.0` routes to localhost on many systems."""
    resolver = FakeResolver({"anyaddr.local": ["0.0.0.0"]})
    with pytest.raises(BlockedAddressError, match="reserved"):
        resolve_and_validate("anyaddr.local", resolver=resolver, allow_private=False)


def test_blocks_multicast_address():
    resolver = FakeResolver({"multicast.local": ["224.0.0.1"]})
    with pytest.raises(BlockedAddressError, match="multicast"):
        resolve_and_validate("multicast.local", resolver=resolver, allow_private=False)


def test_blocks_start_of_172_16_private_range():
    resolver = FakeResolver({"rfc1918-start.local": ["172.16.0.1"]})
    with pytest.raises(BlockedAddressError, match="private"):
        resolve_and_validate("rfc1918-start.local", resolver=resolver, allow_private=False)


def test_blocks_end_of_172_16_private_range():
    resolver = FakeResolver({"rfc1918-end.local": ["172.31.255.254"]})
    with pytest.raises(BlockedAddressError, match="private"):
        resolve_and_validate("rfc1918-end.local", resolver=resolver, allow_private=False)


def test_allows_address_just_outside_172_16_private_range():
    """`172.32.0.1` is public: the private block is /12, not /8."""
    resolver = FakeResolver({"public-172.example.com": ["172.32.0.1"]})
    assert resolve_and_validate(
        "public-172.example.com", resolver=resolver, allow_private=False
    ) == ("172.32.0.1")


def test_blocks_ipv6_unique_local_address():
    """`fd00::1` lives in `fc00::/7`, the IPv6 counterpart of RFC 1918."""
    resolver = FakeResolver({"ula.local": ["fd00::1"]})
    with pytest.raises(BlockedAddressError, match="private"):
        resolve_and_validate("ula.local", resolver=resolver, allow_private=False)


def test_blocks_ipv6_link_local_address():
    resolver = FakeResolver({"linklocal.local": ["fe80::1"]})
    with pytest.raises(BlockedAddressError, match="link-local"):
        resolve_and_validate("linklocal.local", resolver=resolver, allow_private=False)


def test_blocks_cgnat_shared_address_space():
    """`100.64.0.0/10` (RFC 6598) is neither private nor global for CPython."""
    resolver = FakeResolver({"cgnat.local": ["100.64.0.1"]})
    with pytest.raises(BlockedAddressError, match="non-global"):
        resolve_and_validate("cgnat.local", resolver=resolver, allow_private=False)


def test_blocks_top_of_cgnat_shared_address_space():
    resolver = FakeResolver({"cgnat-top.local": ["100.127.255.254"]})
    with pytest.raises(BlockedAddressError, match="non-global"):
        resolve_and_validate("cgnat-top.local", resolver=resolver, allow_private=False)


def test_blocks_benchmarking_range():
    """`198.18.0.0/15` (RFC 2544) is a special-purpose range, not a routable target."""
    resolver = FakeResolver({"benchmark.local": ["198.18.0.1"]})
    with pytest.raises(BlockedAddressError):
        resolve_and_validate("benchmark.local", resolver=resolver, allow_private=False)


def test_policy_still_allows_ordinary_public_addresses():
    """Guards the allow-list from over-hardening: real public traffic must pass.

    A deny-list of special ranges is incomplete by construction, so the classifier
    ends with a `is_global` catch-all. This test is the counterweight: it fails loudly
    if someone tightens the policy until legitimate destinations stop working.
    """
    public_addresses = ["93.184.216.34", "8.8.8.8", "2606:4700::1111"]
    for address in public_addresses:
        resolver = FakeResolver({"public.example.com": [address]})
        assert (
            resolve_and_validate("public.example.com", resolver=resolver, allow_private=False)
            == address
        )


def test_blocks_empty_resolution():
    resolver = FakeResolver({"empty.local": []})
    with pytest.raises(BlockedAddressError, match="no address resolved"):
        resolve_and_validate("empty.local", resolver=resolver, allow_private=False)


def test_blocks_empty_resolution_even_when_private_is_allowed():
    """The escape hatch must not turn an empty answer into an index error."""
    resolver = FakeResolver({"empty.local": []})
    with pytest.raises(BlockedAddressError, match="no address resolved"):
        resolve_and_validate("empty.local", resolver=resolver, allow_private=True)


def test_blocks_answer_that_is_not_an_ip_address():
    """An unparseable answer must fail closed, not leak a ValueError."""
    resolver = FakeResolver({"garbage.local": ["not-an-ip"]})
    with pytest.raises(BlockedAddressError, match="not an IP address"):
        resolve_and_validate("garbage.local", resolver=resolver, allow_private=False)


def test_resolution_failure_becomes_blocked_address_error():
    """`socket.gaierror` must never escape to the caller."""
    with pytest.raises(BlockedAddressError, match="failed to resolve") as excinfo:
        resolve_and_validate("nxdomain.local", resolver=FailingResolver(), allow_private=False)

    assert isinstance(excinfo.value.__cause__, socket.gaierror)


def test_blocked_message_names_the_host_and_the_address():
    resolver = FakeResolver({"metadata.local": ["169.254.169.254"]})
    with pytest.raises(BlockedAddressError) as excinfo:
        resolve_and_validate("metadata.local", resolver=resolver, allow_private=False)

    message = str(excinfo.value)
    assert "metadata.local" in message
    assert "169.254.169.254" in message
