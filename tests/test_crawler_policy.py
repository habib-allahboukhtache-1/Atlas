"""SSRF policy tests (Phase 8, ADR 023): every dangerous case refused."""

from __future__ import annotations

import ipaddress

import pytest

from atlas.crawler.policy import (
    CrawlPolicy,
    SsrfError,
    check_host,
    host_allowed,
    is_public_address,
)


def _resolver(mapping: dict[str, list[str]]):  # type: ignore[no-untyped-def]
    def resolve(host: str, port: object) -> list[tuple[object, ...]]:
        if host not in mapping:
            raise OSError(f"unknown host {host}")
        return [("AF_INET", 1, 6, "", (address, 0)) for address in mapping[host]]

    return resolve


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",  # cloud metadata
        "0.0.0.0",
        "224.0.0.1",
        "192.0.2.1",  # TEST-NET reserved
        "::1",
        "fe80::1",
        "fc00::1",
        "::ffff:127.0.0.1",  # IPv4-mapped loopback must not sneak past
    ],
)
def test_non_public_addresses_rejected(address: str) -> None:
    assert not is_public_address(ipaddress.ip_address(address))


@pytest.mark.parametrize("address", ["93.184.216.34", "8.8.8.8", "2606:2800:220:1::1"])
def test_public_addresses_accepted(address: str) -> None:
    assert is_public_address(ipaddress.ip_address(address))


def test_loopback_refused_by_default_and_allowed_for_the_fake_site() -> None:
    with pytest.raises(SsrfError, match="non-public"):
        check_host("127.0.0.1")
    with pytest.raises(SsrfError, match="non-public"):
        check_host("::1", resolver=_resolver({"::1": ["::1"]}))
    assert check_host("127.0.0.1", allow_loopback=True) == ("127.0.0.1",)


def test_private_dns_resolution_refused() -> None:
    # The hostname looks public but resolves privately (rebinding shape).
    resolver = _resolver({"evil.test": ["10.1.2.3"]})
    with pytest.raises(SsrfError, match=r"10\.1\.2\.3"):
        check_host("evil.test", resolver=resolver)


def test_mixed_resolution_refused() -> None:
    resolver = _resolver({"mixed.test": ["93.184.216.34", "192.168.0.10"]})
    with pytest.raises(SsrfError, match=r"192\.168\.0\.10"):
        check_host("mixed.test", resolver=resolver)


def test_unresolvable_host_is_an_ssrf_error() -> None:
    with pytest.raises(SsrfError, match="cannot resolve"):
        check_host("does-not-exist.invalid", resolver=_resolver({}))


def test_allowlist_exact_match() -> None:
    allowed = frozenset({"example.com"})
    assert host_allowed("example.com", allowed)
    assert host_allowed("EXAMPLE.COM", allowed)
    assert not host_allowed("sub.example.com", allowed)
    assert not host_allowed("evil.com", allowed)
    assert not host_allowed("example.com.evil.com", allowed)


def test_policy_defaults_are_safe() -> None:
    policy = CrawlPolicy()
    assert policy.allowed_domains == frozenset()  # nothing is crawlable
    assert policy.allow_loopback is False
    assert "contact" in policy.user_agent
    assert policy.respect_robots is True


def test_policy_validates_user_agent_contact_and_limits() -> None:
    with pytest.raises(ValueError, match="contact"):
        CrawlPolicy(user_agent="AnonymousBot/1.0")
    with pytest.raises(ValueError, match="requests_per_second"):
        CrawlPolicy(requests_per_second=0)
    with pytest.raises(ValueError, match="max_depth"):
        CrawlPolicy(max_depth=-1)
