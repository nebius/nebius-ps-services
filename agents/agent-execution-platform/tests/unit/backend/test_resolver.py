"""Address resolution is checked without performing real DNS or HTTP."""

import socket

import pytest

from ai_support.security import public_addresses, resolve_public


def test_public_ipv4_ipv6_and_duplicate_resolution(monkeypatch):
    rows = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:4700:4700::1111", 443, 0, 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
    ]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: rows)
    assert resolve_public("public.example.invalid") == ["93.184.216.34", "2606:4700:4700::1111"]


@pytest.mark.parametrize("address", [b"93.184.216.34", 12, None])
def test_resolver_rejects_nontext_sockaddr(monkeypatch, address):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_a, **_k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))],
    )
    with pytest.raises(ValueError):
        resolve_public("public.example.invalid")


@pytest.mark.parametrize(
    "addresses", [[], ["127.0.0.1"], ["::ffff:93.184.216.34"], ["fe80::1%en0"]]
)
def test_empty_private_and_ambiguous_resolution_is_denied(addresses):
    with pytest.raises(ValueError):
        public_addresses(addresses)
