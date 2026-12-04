"""Actual HTTPS responsiveness while a project-access command waits on storage.

The fixture holds a row lock without changing data. It never completes the
product-owned mutation; authoritative SQL observes the committed result.
"""

import importlib.util
import time
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.local_network
SOURCE = Path(__file__).resolve().parents[2] / "fixtures/project_access.py"
spec = importlib.util.spec_from_file_location("access_concurrency_fixture", SOURCE)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def test_access_lock_wait_keeps_independent_http_requests_responsive():
    with fixture.foundation.DatabaseFixture() as database, fixture.World(database) as world:
        created = world.client.post(
            world.base + "/access/groups", json={"name": "Before"}, headers=world.headers()
        )
        assert created.status_code == 200
        group = created.json()
        headers = world.headers()
        with (
            httpx.Client(
                base_url=world.protocol.origin,
                verify=world.protocol.context,
                follow_redirects=False,
                trust_env=False,
                timeout=10,
            ) as anonymous,
            ThreadPoolExecutor(max_workers=2) as executor,
        ):
            with database.connect(runtime=True) as blocker:
                blocker.execute(
                    "SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,)
                )
                blocker.execute("SELECT set_config('aep.project_id',%s,true)", (world.project,))
                assert blocker.execute(
                    "SELECT revision FROM aep.groups WHERE group_id=%s FOR UPDATE",
                    (group["group_id"],),
                ).fetchone() == (1,)
                pending = executor.submit(
                    world.client.post,
                    world.base + "/access/groups/" + group["group_id"],
                    json={"name": "After", "expected_revision": 1},
                    headers=headers,
                )
                try:
                    deadline = time.monotonic() + 5
                    while not database.observe(
                        "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                        (blocker.info.backend_pid,),
                    )[0][0]:
                        assert time.monotonic() < deadline, "Access command did not reach lock"
                        time.sleep(0.01)
                    # The tenant's authorization writer intentionally serializes
                    # same-tenant readers. An anonymous refusal needs no DB lock.
                    probe = executor.submit(anonymous.get, "/v1/session")
                    completed, _ = wait([probe], timeout=2)
                    assert not pending.done(), "Access command escaped the fixture lock"
                finally:
                    blocker.rollback()
            updated = pending.result(timeout=5)
            assert updated.status_code == 200 and updated.json()["revision"] == 2
            assert probe.result(timeout=5).status_code == 401
        assert completed, "Independent HTTP request stalled behind access mutation lock wait"
        assert database.observe(
            "SELECT name,revision FROM aep.groups WHERE tenant_id=%s AND group_id=%s",
            (world.protocol.tenant, group["group_id"]),
        ) == [("After", 2)]
