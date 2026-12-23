"""Dispatcher, immutable assets and exact cleanup controls, without product-state doubles."""

import asyncio
import hashlib
import json
import os
import stat
import subprocess
import sys
from types import SimpleNamespace

import httpx
import pytest
from tests.fixtures import browser_foundation as fixture


def build(tmp_path):
    root = tmp_path / "dist"
    root.mkdir()
    (root / "index.html").write_bytes(b"<html>fixture</html>")
    (root / "app.js").write_bytes(b"fixture()")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                p.name: {
                    "bytes": len(p.read_bytes()),
                    "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                    "mode": p.stat().st_mode & 0o777,
                }
                for p in root.iterdir()
            }
        )
    )
    return root, manifest


@pytest.mark.parametrize("change", ["bytes", "extra", "symlink", "escape", "root_symlink"])
def test_frozen_assets_reject_changed_or_escaped_files(tmp_path, change):
    root, manifest = build(tmp_path)
    if change == "bytes":
        (root / "app.js").write_bytes(b"changed()")
    if change == "extra":
        (root / "private").write_bytes(b"extra")
    if change == "symlink":
        (root / "app.js").unlink()
        (root / "app.js").symlink_to(root / "index.html")
    if change == "escape":
        record = json.loads(manifest.read_text())
        record["../private"] = record.pop("app.js")
        manifest.write_text(json.dumps(record))
    if change == "root_symlink":
        alias = tmp_path / "alias"
        alias.symlink_to(root)
        root = alias
    with pytest.raises((ValueError, OSError)):
        fixture.FrozenFrontend(root, manifest)


def test_frozen_assets_are_retained_bytes(tmp_path):
    root, manifest = build(tmp_path)
    frozen = fixture.FrozenFrontend(root, manifest)
    (root / "index.html").write_bytes(b"changed later")
    assert frozen.files["/index.html"] == b"<html>fixture</html>"


def test_manifested_fifo_is_rejected_without_blocking(tmp_path):
    root, manifest = build(tmp_path)
    (root / "app.js").unlink()
    os.mkfifo(root / "app.js", mode=0o600)
    command = [
        sys.executable,
        "-B",
        "-c",
        "from tests.fixtures.browser_foundation import FrozenFrontend\n"
        "import sys\n"
        "try: FrozenFrontend(sys.argv[1], sys.argv[2])\n"
        "except ValueError: print('rejected')\n"
        "else: raise AssertionError('nonregular asset accepted')\n",
        str(root),
        str(manifest),
    ]
    child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    timed_out = False
    try:
        try:
            output, error = child.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            timed_out = True
            child.terminate()
            output, error = child.communicate(timeout=2)
    finally:
        if child.poll() is None:
            child.kill()
            child.communicate(timeout=2)
    assert not timed_out, "manifested FIFO blocked before regular-file validation"
    assert child.returncode == 0, error
    assert output.strip() == "rejected"
    with pytest.raises(ProcessLookupError):
        os.kill(child.pid, 0)


def test_nonregular_descriptor_is_rejected_before_read(tmp_path, monkeypatch):
    root, manifest = build(tmp_path)
    original_fdopen = fixture.os.fdopen
    original_fstat = fixture.os.fstat
    owned_descriptors = set()

    class ReadGuard:
        def __init__(self, descriptor, *args):
            self.stream = original_fdopen(descriptor, *args)
            owned_descriptors.add(descriptor)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            owned_descriptors.remove(self.stream.fileno())
            return self.stream.__exit__(*args)

        def fileno(self):
            return self.stream.fileno()

        def read(self, *_args):
            raise AssertionError("nonregular descriptor read before rejection")

    def nonregular(descriptor):
        observed = original_fstat(descriptor)
        if descriptor in owned_descriptors:
            return os.stat_result((stat.S_IFIFO, *observed[1:]))
        return observed

    with monkeypatch.context() as scoped:
        scoped.setattr(fixture.os, "fdopen", ReadGuard)
        scoped.setattr(fixture.os, "fstat", nonregular)
        with pytest.raises(ValueError, match="frontend_file_kind"):
            fixture.FrozenFrontend(root, manifest)


def dispatcher(tmp_path):
    root, manifest = build(tmp_path)
    calls = []

    async def app(scope, receive, send):
        calls.append(scope)
        if scope["type"] == "lifespan":
            assert (await receive())["type"] == "lifespan.startup"
            await send({"type": "lifespan.startup.complete"})
            assert (await receive())["type"] == "lifespan.shutdown"
            await send({"type": "lifespan.shutdown.complete"})
        else:
            from starlette.responses import Response

            await Response(b"product", status_code=401)(scope, receive, send)

    class Issuer:
        callback = "https://127.0.0.1:4443/auth/callback/provider"
        issuer = "https://localhost:4443/__fixture_oidc"
        closed = False

        async def __call__(self, scope, receive, send):
            from starlette.responses import Response

            await Response(b"issuer")(scope, receive, send)

        def close(self):
            self.closed = True

    transport = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200)))
    issuer = Issuer()
    return fixture.BrowserDispatcher(
        app, issuer, fixture.FrozenFrontend(root, manifest), transport
    ), calls


def test_dispatcher_host_paths_and_api_errors_never_spa(tmp_path):
    owner, calls = dispatcher(tmp_path)

    async def check():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(owner), base_url="https://127.0.0.1:4443"
        ) as client:
            for path in ("/", "/execution", "/t/tenant/p/project/execution"):
                assert (await client.get(path)).text == "<html>fixture</html>"
            assert (await client.get("/app.js")).text == "fixture()"
            for path in ("/v1/unknown", "/auth/unknown"):
                result = await client.get(path)
                assert result.status_code == 401 and result.text == "product"
            for path in ("/unknown", "/__fixture_oidc/authorize", "/%2e%2e/private"):
                assert (await client.get(path)).status_code == 404
            assert (await client.post("/")).status_code == 404
            assert (
                await client.get("https://localhost:4443/__fixture_oidc/authorize")
            ).text == "issuer"
            assert (await client.get("https://localhost:4443/v1/session")).status_code == 404
            assert (await client.get("https://other.invalid:4443/")).status_code == 404
            assert (await client.get("http://127.0.0.1:4443/")).status_code == 400
        await owner.transport.aclose()

    asyncio.run(check())
    assert [s["path"] for s in calls] == ["/v1/unknown", "/auth/unknown"]


def test_lifespan_forwarded_once_and_transport_closed(tmp_path):
    owner, calls = dispatcher(tmp_path)

    async def check():
        events = iter([{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}])
        sent = []

        async def receive():
            return next(events)

        async def send(event):
            sent.append(event)

        await owner({"type": "lifespan"}, receive, send)
        assert sent == [
            {"type": "lifespan.startup.complete"},
            {"type": "lifespan.shutdown.complete"},
        ]
        assert owner.transport.is_closed and owner.issuer.closed
        with pytest.raises(RuntimeError):
            await owner({"type": "lifespan"}, receive, send)

    asyncio.run(check())
    assert len(calls) == 1


def test_failed_child_join_retains_custody_and_directory_then_retry(tmp_path, monkeypatch):
    root, manifest = build(tmp_path)
    owner = fixture.BrowserFoundation(
        SimpleNamespace(directory=tmp_path), frontend_root=root, frontend_manifest=manifest
    )
    observed = []
    child = SimpleNamespace(
        pid=123,
        poll=lambda: None,
        wait=lambda timeout: (_ for _ in ()).throw(subprocess.TimeoutExpired("owned", timeout)),
    )
    owner.server = child
    owner.custody = SimpleNamespace(close=lambda: observed.append("custody"))
    monkeypatch.setattr(fixture.os, "killpg", lambda *args: observed.append(args))
    with pytest.raises(BaseExceptionGroup):
        owner.close()
    assert owner.server is child and owner.custody is not None and owner.directory.exists()
    assert "custody" not in observed
    with pytest.raises(RuntimeError, match="start_state"):
        owner.start()
    child.poll = lambda: 0

    def absent(pid, signal):
        assert pid == 123 and signal == 0
        raise ProcessLookupError

    monkeypatch.setattr(fixture.os, "killpg", absent)
    result = owner.close()
    assert observed[-1] == "custody" and result["directory_absent"]
    assert owner.close() == result


def test_directory_replacement_is_not_removed(tmp_path):
    root, manifest = build(tmp_path)
    owner = fixture.BrowserFoundation(
        SimpleNamespace(directory=tmp_path), frontend_root=root, frontend_manifest=manifest
    )
    original = owner.directory.with_name(owner.directory.name + "-original")
    owner.directory.rename(original)
    owner.directory.mkdir()
    with pytest.raises(RuntimeError, match="directory_identity"):
        owner.close()
    assert owner.directory.exists() and original.exists()
    owner.directory.rmdir()
    original.rename(owner.directory)
    assert owner.close()["directory_absent"]


def test_failed_product_lifespan_still_closes_fixture_transport(tmp_path):
    owner, _ = dispatcher(tmp_path)

    async def failed(_scope, _receive, _send):
        raise RuntimeError("synthetic_product_lifespan_failure")

    owner.app = failed

    async def check():
        with pytest.raises(RuntimeError, match="synthetic_product_lifespan_failure"):
            await owner({"type": "lifespan"}, None, None)
        assert owner.transport.is_closed and owner.issuer.closed

    asyncio.run(check())
