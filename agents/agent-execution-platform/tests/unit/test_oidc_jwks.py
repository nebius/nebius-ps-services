"""Callback-only JWKS oracle; injected monotonic clocks are UNIT evidence only.

No network, containers, token verification, async plugin, or runtime timing proof.
Callbacks run as actual coroutines and observe ownership independently of cache
internals. Product imports are lazy so missing interfaces fail individual tests.
"""

from __future__ import annotations

import ast
import asyncio
import base64
import copy
import hashlib
import inspect
from functools import lru_cache

import pytest

ENDPOINT = "https://issuer.example.invalid/tenant/jwks"


class UnitClock:
    """Test-local monotonic time. Never passed to runtime fixture/API code."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        assert seconds >= 0
        self.now += seconds


def identity(number=0):
    return hashlib.sha256(f"synthetic-profile-{number}".encode()).hexdigest()


@lru_cache(maxsize=1)
def ephemeral_public_jwk():
    # Existing locked cryptography dependency. Generate at test execution, not
    # collection; discard the private key and retain public material only.
    from cryptography.hazmat.primitives.asymmetric import rsa

    numbers = (
        rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key().public_numbers()
    )

    def encoded(value):
        content = value.to_bytes((value.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(content).rstrip(b"=").decode("ascii")

    return {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "n": encoded(numbers.n),
        "e": encoded(numbers.e),
    }


def document(*kids):
    return {"keys": [{**ephemeral_public_jwk(), "kid": kid} for kid in kids]}


class Fetch:
    def __init__(self, result=None, *, failure=None, gate=None):
        self.result = document("known") if result is None else result
        self.failure = failure
        self.gate = gate
        self.calls = 0
        self.active = 0
        self.maximum_active = 0
        self.completed = 0
        self.entered = asyncio.Event()

    async def __call__(self):
        self.calls += 1
        self.active += 1
        self.maximum_active = max(self.maximum_active, self.active)
        self.entered.set()
        try:
            if self.gate is not None:
                await self.gate.wait()
            else:
                await asyncio.sleep(0)
            if self.failure is not None:
                raise self.failure
            return copy.deepcopy(self.result)
        finally:
            self.active -= 1
            self.completed += 1


async def get(cache, fetch, *, number=0, endpoint=ENDPOINT, kid="known"):
    return await cache.get(profile_digest=identity(number), endpoint=endpoint, kid=kid, fetch=fetch)


async def settle_turns():
    # Yield only to let already-enqueued coroutines enter. No wall-clock policy
    # assertion is inferred from these deterministic scheduling opportunities.
    for _ in range(5):
        await asyncio.sleep(0)


async def drain(cache, tasks=(), gates=()):
    for gate in gates:
        gate.set()
    for task in tasks:
        if not task.done():
            task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await asyncio.wait_for(cache.close(), timeout=2)


def test_cache_is_independent_of_authentication_transport_and_profile_modules():
    from ai_support import oidc_jwks

    tree = ast.parse(inspect.getsource(oidc_jwks))
    forbidden_modules = {"auth", "security", "oidc_profile"}
    forbidden_symbols = {"Authentication", "IssuerHTTP", "OIDCProfile"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not any(set(alias.name.split(".")) & forbidden_modules for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert not set((node.module or "").split(".")) & forbidden_modules
            assert not any(
                alias.name in forbidden_modules | forbidden_symbols for alias in node.names
            )


def test_known_key_is_cached_without_another_callback():
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        cache = JWKSCache(clock=UnitClock())
        fetch = Fetch(document("known", "other"))
        try:
            assert await get(cache, fetch) == document("known", "other")
            assert await get(cache, fetch, kid="other") == document("known", "other")
            assert fetch.calls == fetch.completed == 1
            assert fetch.active == 0
        finally:
            await drain(cache)

    asyncio.run(trial())


@pytest.mark.parametrize("count", [1, 32], ids=["one", "maximum-32"])
def test_valid_key_count_boundaries(count):
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        cache = JWKSCache(clock=UnitClock())
        expected = document("known", *(f"other-{i}" for i in range(count - 1)))
        fetch = Fetch(expected)
        try:
            assert await get(cache, fetch) == expected
            assert fetch.calls == 1
        finally:
            await drain(cache)

    asyncio.run(trial())


@pytest.mark.parametrize(
    "malformed",
    [
        None,
        [],
        "jwks",
        {},
        {"keys": None},
        {"keys": {}},
        {"keys": "known"},
        {"keys": []},
        {"keys": [None]},
        {"keys": ["known"]},
        {"keys": [42]},
        {"keys": [{"kid": "known"}] + [{"kid": f"other-{i}"} for i in range(32)]},
        {"keys": [{"kid": "known"}, {"kid": "known"}]},
        {"keys": [{"kid": "known"}, {"kid": "known", "kty": "EC"}]},
    ],
    ids=[
        "null-document",
        "array-document",
        "string-document",
        "missing-keys",
        "null-keys",
        "object-keys",
        "string-keys",
        "empty-keys",
        "null-key",
        "string-key",
        "number-key",
        "33-keys",
        "duplicate-selected-kid",
        "duplicate-kid-different-key-type",
    ],
)
def test_malformed_or_ambiguous_documents_fail_closed(malformed):
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        cache = JWKSCache(clock=UnitClock())
        fetch = Fetch()
        fetch.result = malformed
        try:
            with pytest.raises(ValueError):
                await get(cache, fetch)
            assert fetch.calls == 1
            with pytest.raises(ValueError):
                await get(cache, fetch)
            assert fetch.calls == 1
        finally:
            await drain(cache)

    asyncio.run(trial())


@pytest.mark.parametrize(
    "kid",
    [None, 7, True, [], "", "x" * 513],
    ids=["null", "number", "boolean", "array", "empty", "513-characters"],
)
def test_invalid_requested_kid_rejects_before_fetch(kid):
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        cache = JWKSCache(clock=UnitClock())
        fetch = Fetch()
        try:
            with pytest.raises(ValueError):
                await get(cache, fetch, kid=kid)
            assert fetch.calls == 0
        finally:
            await drain(cache)

    asyncio.run(trial())


@pytest.mark.parametrize(
    "kid",
    ["x" * 512, "é" * 512, " known ", "KNOWN"],
    ids=["512-ascii", "512-unicode-characters", "spaces-opaque", "case-opaque"],
)
def test_valid_requested_kid_is_exact_opaque_identity(kid):
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        cache = JWKSCache(clock=UnitClock())
        fetch = Fetch(document(kid))
        try:
            assert await get(cache, fetch, kid=kid) == document(kid)
            with pytest.raises(ValueError):
                await get(cache, fetch, kid="known")
            assert fetch.calls == 1
        finally:
            await drain(cache)

    asyncio.run(trial())


def test_profile_and_exact_endpoint_both_participate_in_identity():
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        cache = JWKSCache(clock=UnitClock())
        endpoints = [
            ENDPOINT,
            ENDPOINT + "?version=1",
            ENDPOINT + "/other",
            ENDPOINT.replace(".invalid/", ".invalid:443/"),
        ]
        callbacks = [Fetch(document(f"key-{i}")) for i in range(5)]
        try:
            for i, endpoint in enumerate(endpoints):
                assert await get(
                    cache, callbacks[i], endpoint=endpoint, kid=f"key-{i}"
                ) == document(f"key-{i}")
            assert await get(cache, callbacks[4], number=1, kid="key-4") == document("key-4")
            for i, endpoint in enumerate(endpoints):
                assert await get(
                    cache, callbacks[i], endpoint=endpoint, kid=f"key-{i}"
                ) == document(f"key-{i}")
            assert [fetch.calls for fetch in callbacks] == [1] * 5
        finally:
            await drain(cache)

    asyncio.run(trial())


def test_singleflight_coalesces_concurrent_same_identity():
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        cache = JWKSCache(clock=UnitClock())
        gate = asyncio.Event()
        fetch = Fetch(document("known", "other"), gate=gate)
        tasks = [
            asyncio.create_task(get(cache, fetch, kid="known" if i % 2 else "other"))
            for i in range(40)
        ]
        try:
            await asyncio.wait_for(fetch.entered.wait(), 2)
            await settle_turns()
            assert fetch.calls == fetch.active == fetch.maximum_active == 1
            gate.set()
            outcomes = await asyncio.wait_for(asyncio.gather(*tasks), 2)
            assert outcomes == [document("known", "other")] * 40
            assert fetch.completed == 1
        finally:
            await drain(cache, tasks, [gate])

    asyncio.run(trial())


def test_cancelled_waiter_does_not_cancel_fetch_or_allow_second_owner():
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        clock = UnitClock()
        cache = JWKSCache(clock=clock)
        gate = asyncio.Event()
        fetch = Fetch(gate=gate)
        first = asyncio.create_task(get(cache, fetch))
        tasks = [first]
        try:
            await asyncio.wait_for(fetch.entered.wait(), 2)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            clock.advance(301)
            second = asyncio.create_task(get(cache, fetch))
            tasks.append(second)
            await settle_turns()
            assert fetch.calls == fetch.active == 1
            assert fetch.completed == 0
            gate.set()
            assert await asyncio.wait_for(second, 2) == document("known")
            assert fetch.calls == fetch.completed == 1
        finally:
            await drain(cache, tasks, [gate])

    asyncio.run(trial())


def test_unknown_key_burst_is_bounded_and_rotation_works_after_cooldown():
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        clock = UnitClock()
        cache = JWKSCache(clock=clock)
        fetch = Fetch(document("old"))
        try:
            assert await get(cache, fetch, kid="old") == document("old")
            outcomes = await asyncio.gather(
                *(get(cache, fetch, kid=f"missing-{i}") for i in range(40)), return_exceptions=True
            )
            assert all(isinstance(outcome, ValueError) for outcome in outcomes)
            assert fetch.calls == 1
            fetch.result = document("old", "rotated")
            clock.advance(29.999)
            with pytest.raises(ValueError):
                await get(cache, fetch, kid="rotated")
            assert fetch.calls == 1
            clock.advance(0.001)
            assert await get(cache, fetch, kid="rotated") == document("old", "rotated")
            assert fetch.calls == 2
            outcomes = await asyncio.gather(
                *(get(cache, fetch, kid=f"later-{i}") for i in range(40)), return_exceptions=True
            )
            assert all(isinstance(outcome, ValueError) for outcome in outcomes)
            assert fetch.calls == 2
        finally:
            await drain(cache)

    asyncio.run(trial())


def test_cold_unknown_key_burst_retains_one_negative_cooldown_record():
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        cache = JWKSCache(clock=UnitClock())
        fetch = Fetch(document("known"))
        try:
            outcomes = await asyncio.gather(
                *(get(cache, fetch, kid=f"unknown-{i}") for i in range(32)),
                return_exceptions=True,
            )
            assert all(isinstance(outcome, ValueError) for outcome in outcomes)
            assert fetch.calls == fetch.completed == 1
            for i in range(32):
                with pytest.raises(ValueError):
                    await get(cache, fetch, kid=f"other-unknown-{i}")
            assert fetch.calls == 1
        finally:
            await drain(cache)

    asyncio.run(trial())


def test_unknown_key_after_cooldown_still_refreshes_only_once_for_concurrent_burst():
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        clock = UnitClock()
        cache = JWKSCache(clock=clock)
        fetch = Fetch()
        gate = asyncio.Event()
        tasks = []
        try:
            await get(cache, fetch)
            clock.advance(30)
            fetch.gate = gate
            fetch.entered.clear()
            tasks = [asyncio.create_task(get(cache, fetch, kid=f"missing-{i}")) for i in range(32)]
            await asyncio.wait_for(fetch.entered.wait(), 2)
            await settle_turns()
            assert fetch.calls == 2
            assert fetch.active == 1
            gate.set()
            outcomes = await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 2)
            assert all(isinstance(outcome, ValueError) for outcome in outcomes)
            assert fetch.calls == 2
        finally:
            await drain(cache, tasks, [gate])

    asyncio.run(trial())


def test_expiry_at_300_seconds_refreshes_known_key_without_stale_return():
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        clock = UnitClock()
        cache = JWKSCache(clock=clock)
        fetch = Fetch(document("known"))
        try:
            await get(cache, fetch)
            clock.advance(299.999)
            assert await get(cache, fetch) == document("known")
            assert fetch.calls == 1
            fetch.result = document("replacement")
            clock.advance(0.001)
            with pytest.raises(ValueError):
                await get(cache, fetch)
            assert fetch.calls == 2
            assert await get(cache, fetch, kid="replacement") == document("replacement")
            assert fetch.calls == 2
        finally:
            await drain(cache)

    asyncio.run(trial())


@pytest.mark.parametrize("expired", [False, True], ids=["unknown-refresh", "ttl-refresh"])
def test_failed_refresh_cannot_return_stale_evidence_and_preserves_cooldown(expired):
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        clock = UnitClock()
        cache = JWKSCache(clock=clock)
        fetch = Fetch(document("known"))
        try:
            await get(cache, fetch)
            clock.advance(300 if expired else 30)
            fetch.failure = ValueError("Synthetic callback refusal")
            with pytest.raises(ValueError):
                await get(cache, fetch, kid="known" if expired else "new")
            assert fetch.calls == 2
            fetch.failure = None
            fetch.result = document("known", "new")
            for kid in ("known", "new"):
                with pytest.raises(ValueError):
                    await get(cache, fetch, kid=kid)
            assert fetch.calls == 2
            clock.advance(29.999)
            with pytest.raises(ValueError):
                await get(cache, fetch)
            assert fetch.calls == 2
            clock.advance(0.001)
            assert await get(cache, fetch, kid="new") == document("known", "new")
            assert fetch.calls == 3
        finally:
            await drain(cache)

    asyncio.run(trial())


def test_64_pending_entries_saturate_and_cancelled_waiter_keeps_its_slot():
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        clock = UnitClock()
        cache = JWKSCache(clock=clock)
        gate = asyncio.Event()
        callbacks = [Fetch(gate=gate) for _ in range(64)]
        tasks = [
            asyncio.create_task(get(cache, fetch, number=i)) for i, fetch in enumerate(callbacks)
        ]
        denied = Fetch()
        try:
            await asyncio.wait_for(
                asyncio.gather(*(fetch.entered.wait() for fetch in callbacks)), 2
            )
            assert sum(fetch.active for fetch in callbacks) == 64
            tasks[0].cancel()
            with pytest.raises(asyncio.CancelledError):
                await tasks[0]
            clock.advance(301)
            for number in range(64, 80):
                with pytest.raises(ValueError):
                    await get(cache, denied, number=number)
            assert denied.calls == 0
            assert sum(fetch.active for fetch in callbacks) == 64
            same = asyncio.create_task(get(cache, callbacks[0]))
            tasks.append(same)
            await settle_turns()
            assert callbacks[0].calls == 1
            gate.set()
            outcomes = await asyncio.wait_for(asyncio.gather(*tasks[1:]), 2)
            assert outcomes == [document("known")] * 64
        finally:
            await drain(cache, tasks, [gate])
        assert all(fetch.active == 0 and fetch.completed == 1 for fetch in callbacks)

    asyncio.run(trial())


@pytest.mark.parametrize("failed", [False, True], ids=["retained-success", "negative-cooldown"])
def test_identity_churn_cannot_evict_64_unexpired_cooldowns(failed):
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        clock = UnitClock()
        cache = JWKSCache(clock=clock)
        callbacks = [
            Fetch(failure=ValueError("Synthetic failure") if failed else None) for _ in range(64)
        ]
        denied = Fetch()
        try:
            for number, fetch in enumerate(callbacks):
                if failed:
                    with pytest.raises(ValueError):
                        await get(cache, fetch, number=number)
                else:
                    await get(cache, fetch, number=number)
            for number in range(64, 96):
                with pytest.raises(ValueError):
                    await get(cache, denied, number=number)
            assert denied.calls == 0
            for number, fetch in enumerate(callbacks):
                if failed:
                    with pytest.raises(ValueError):
                        await get(cache, fetch, number=number)
                else:
                    assert await get(cache, fetch, number=number) == document("known")
            assert [fetch.calls for fetch in callbacks] == [1] * 64
            clock.advance(29.999)
            with pytest.raises(ValueError):
                await get(cache, denied, number=100)
            assert denied.calls == 0
            clock.advance(0.001)
            assert await get(cache, denied, number=100) == document("known")
            assert denied.calls == 1
        finally:
            await drain(cache)

    asyncio.run(trial())


def test_mixed_pending_failed_and_retained_entries_share_one_64_entry_bound():
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        cache = JWKSCache(clock=UnitClock())
        gate = asyncio.Event()
        pending = [Fetch(gate=gate) for _ in range(22)]
        tasks = [
            asyncio.create_task(get(cache, fetch, number=i)) for i, fetch in enumerate(pending)
        ]
        failed = Fetch(failure=ValueError("Synthetic failure"))
        retained = Fetch()
        denied = Fetch()
        try:
            await asyncio.wait_for(asyncio.gather(*(fetch.entered.wait() for fetch in pending)), 2)
            for number in range(22, 43):
                with pytest.raises(ValueError):
                    await get(cache, failed, number=number)
            for number in range(43, 64):
                await get(cache, retained, number=number)
            with pytest.raises(ValueError):
                await get(cache, denied, number=64)
            assert denied.calls == 0
            assert sum(fetch.active for fetch in pending) == 22
            assert failed.calls == retained.calls == 21
        finally:
            await drain(cache, tasks, [gate])

    asyncio.run(trial())


def test_safe_eviction_admits_new_identity_without_resetting_live_cooldown():
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        clock = UnitClock()
        cache = JWKSCache(clock=clock)
        old = [Fetch() for _ in range(64)]
        fresh = Fetch(document("fresh"))
        probe = Fetch()
        try:
            for number, fetch in enumerate(old):
                await get(cache, fetch, number=number)
            clock.advance(30)
            assert await get(cache, fresh, number=64, kid="fresh") == document("fresh")
            # There are 65 known identities. A bounded implementation must have
            # evicted at least one prior record. Revisiting all 64 exposes that
            # eviction as a callback or saturation, without prescribing LRU.
            missed = 0
            for number in range(64):
                before = probe.calls
                try:
                    await get(cache, probe, number=number)
                except ValueError:
                    missed += 1
                else:
                    missed += probe.calls - before
            assert missed >= 1
            with pytest.raises(ValueError):
                await get(cache, fresh, number=64, kid="unknown")
            assert fresh.calls == 1
        finally:
            await drain(cache)

    asyncio.run(trial())


def test_close_reconciles_owned_fetch_even_if_callback_defers_cancellation():
    from ai_support.oidc_jwks import JWKSCache

    async def trial():
        cache = JWKSCache(clock=UnitClock())
        entered, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()
        active = 0

        async def stubborn_fetch():
            nonlocal active
            active += 1
            entered.set()
            try:
                while not release.is_set():
                    try:
                        await release.wait()
                    except asyncio.CancelledError:
                        continue
                return document("known")
            finally:
                active -= 1
                finished.set()

        waiter = asyncio.create_task(get(cache, stubborn_fetch))
        closing = None
        try:
            await asyncio.wait_for(entered.wait(), 2)
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            closing = asyncio.create_task(cache.close())
            await settle_turns()
            assert active == 1
            assert not finished.is_set()
            assert not closing.done()
            denied = Fetch()
            with pytest.raises(ValueError):
                await get(cache, denied, number=99)
            assert denied.calls == 0
            release.set()
            await asyncio.wait_for(closing, 2)
            assert finished.is_set()
            assert active == 0
            await cache.close()
            with pytest.raises(ValueError):
                await get(cache, denied)
            assert denied.calls == 0
        finally:
            release.set()
            if closing is not None:
                await asyncio.wait_for(closing, 2)
            await drain(cache, [waiter], [release])

    asyncio.run(trial())
