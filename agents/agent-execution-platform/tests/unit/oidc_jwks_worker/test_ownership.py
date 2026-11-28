"""Additional callback-boundary and ownership tests; no network or live proof."""

import asyncio

import pytest

from ai_support.oidc_jwks import JWKSCache

LOOKUP = {"profile_digest": "a" * 64, "endpoint": "https://issuer.example.invalid/jwks"}


def test_callback_and_consumer_mutations_do_not_change_cached_evidence():
    async def trial():
        cache = JWKSCache()
        source = {"keys": [{"kid": "known", "nested": {"value": "original"}}]}
        calls = 0

        async def fetch():
            nonlocal calls
            calls += 1
            return source

        try:
            first = await cache.get(**LOOKUP, kid="known", fetch=fetch)
            source["keys"][0]["nested"]["value"] = "source mutation"
            first["keys"].clear()
            second = await cache.get(**LOOKUP, kid="known", fetch=fetch)
            assert second == {"keys": [{"kid": "known", "nested": {"value": "original"}}]}
            assert calls == 1
        finally:
            await cache.close()

    asyncio.run(trial())


def test_slow_fetch_starts_ttl_and_failure_cooldown_at_completion():
    async def trial():
        now = 0.0
        cache = JWKSCache(clock=lambda: now)
        entered, release = asyncio.Event(), asyncio.Event()
        calls = 0

        async def fetch():
            nonlocal calls
            calls += 1
            entered.set()
            await release.wait()
            if calls == 2:
                raise OSError("Synthetic callback failure")
            return {"keys": [{"kid": "known"}]}

        pending = asyncio.create_task(cache.get(**LOOKUP, kid="known", fetch=fetch))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            now = 1000.0
            release.set()
            assert await asyncio.wait_for(pending, 2) == {"keys": [{"kid": "known"}]}
            now = 1299.999
            await cache.get(**LOOKUP, kid="known", fetch=fetch)
            assert calls == 1
            now = 1300.0
            with pytest.raises(ValueError):
                await cache.get(**LOOKUP, kid="known", fetch=fetch)
            now = 1329.999
            with pytest.raises(ValueError):
                await cache.get(**LOOKUP, kid="known", fetch=fetch)
            assert calls == 2
            now = 1330.0
            await cache.get(**LOOKUP, kid="known", fetch=fetch)
            assert calls == 3
        finally:
            release.set()
            await asyncio.gather(pending, return_exceptions=True)
            await cache.close()

    asyncio.run(trial())


def test_cancelled_close_waiter_preserves_one_owned_shutdown():
    async def trial():
        cache = JWKSCache()
        entered, cancelled, release, finished = (asyncio.Event() for _ in range(4))
        cancellations = 0

        async def fetch():
            nonlocal cancellations
            entered.set()
            try:
                while not release.is_set():
                    try:
                        await release.wait()
                    except asyncio.CancelledError:
                        cancellations += 1
                        cancelled.set()
                return {"keys": [{"kid": "known"}]}
            finally:
                finished.set()

        waiter = asyncio.create_task(cache.get(**LOOKUP, kid="known", fetch=fetch))
        closing = None
        try:
            await asyncio.wait_for(entered.wait(), 2)
            closing = asyncio.create_task(cache.close())
            await asyncio.wait_for(cancelled.wait(), 2)
            closing.cancel()
            with pytest.raises(asyncio.CancelledError):
                await closing
            assert not finished.is_set()
            with pytest.raises(ValueError):
                await cache.get(**LOOKUP, kid="known", fetch=fetch)
            release.set()
            await asyncio.wait_for(cache.close(), 2)
            assert finished.is_set()
            assert cancellations == 1
            with pytest.raises(ValueError):
                await waiter
        finally:
            release.set()
            await asyncio.gather(
                waiter, *([closing] if closing is not None else []), return_exceptions=True
            )
            await cache.close()

    asyncio.run(trial())
