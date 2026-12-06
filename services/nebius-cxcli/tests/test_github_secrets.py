from __future__ import annotations

import io
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote

import pytest

import nebius_cxcli.github_secrets as github_secrets
from nebius_cxcli.github_secrets import (
    _repo_slug_from_remote_url,
    build_github_environment_name,
    delete_environment_secret,
    delete_environment_variable,
    detect_github_repo_slug,
    ensure_github_environment,
    read_github_token,
    upsert_environment_secrets,
    upsert_environment_variables,
)


def test_repo_slug_from_remote_url_supports_common_forms() -> None:
    assert _repo_slug_from_remote_url("git@github.com:nebius/nebius-ps-services.git") == (
        "nebius/nebius-ps-services"
    )
    assert _repo_slug_from_remote_url("https://github.com/nebius/nebius-ps-services.git") == (
        "nebius/nebius-ps-services"
    )
    assert _repo_slug_from_remote_url("ssh://git@github.com/nebius/nebius-ps-services.git") == (
        "nebius/nebius-ps-services"
    )


def test_detect_github_repo_slug_from_git_origin(tmp_path: Path) -> None:
    import subprocess

    repo_root = tmp_path / "repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=repo_root, check=True)
    subprocess.run(
        ["git", "remote", "add", "origin", "git@github.com:nebius/nebius-ps-services.git"],
        cwd=repo_root,
        check=True,
    )

    assert detect_github_repo_slug(repo_root) == "nebius/nebius-ps-services"


def test_read_github_token_prefers_requested_env(monkeypatch) -> None:
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("MY_GH_TOKEN", "token-123")

    assert read_github_token(preferred_env="MY_GH_TOKEN") == "token-123"


def test_read_github_token_falls_back_to_github_token(monkeypatch) -> None:
    monkeypatch.delenv("MY_GH_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "token-456")

    assert read_github_token(preferred_env="MY_GH_TOKEN") == "token-456"


def test_build_github_environment_name_normalizes_tokens() -> None:
    assert (
        build_github_environment_name(client_name="Client A", project_id="project-123")
        == "client-a-project-123"
    )


def test_ensure_github_environment_puts_encoded_environment(monkeypatch) -> None:
    from urllib.error import HTTPError

    captured: dict[str, object] = {}

    def missing(request, **kwargs):
        raise HTTPError(request.full_url, 404, "missing", {}, None)

    monkeypatch.setattr(github_secrets, "urlopen", missing)

    monkeypatch.setattr(
        github_secrets,
        "_github_request",
        lambda *, method, path, token, payload=None: captured.update(
            {
                "method": method,
                "path": path,
                "token": token,
                "payload": payload,
            }
        ),
    )

    ensure_github_environment(
        repo_slug="owner/repo",
        token="gh-token",
        environment_name="Client A / project-123",
    )

    assert captured == {
        "method": "PUT",
        "path": f"/repos/owner/repo/environments/{quote('Client A / project-123', safe='')}",
        "token": "gh-token",
        "payload": {},
    }


def test_upsert_environment_secrets_ensures_environment_then_upserts_each_secret(
    monkeypatch,
) -> None:
    calls: list[tuple[str, dict[str, object]]] = []

    monkeypatch.setattr(
        github_secrets,
        "ensure_github_environment",
        lambda *, repo_slug, token, environment_name: calls.append(
            (
                "ensure",
                {
                    "repo_slug": repo_slug,
                    "token": token,
                    "environment_name": environment_name,
                },
            )
        ),
    )
    monkeypatch.setattr(
        github_secrets,
        "upsert_environment_secret",
        lambda *, repo_slug, token, environment_name, secret_name, secret_value: calls.append(
            (
                "secret",
                {
                    "repo_slug": repo_slug,
                    "token": token,
                    "environment_name": environment_name,
                    "secret_name": secret_name,
                    "secret_value": secret_value,
                },
            )
        ),
    )

    updated = upsert_environment_secrets(
        repo_slug="owner/repo",
        token="gh-token",
        environment_name="client-a-project-123",
        secrets={
            "NEBIUS_SA_ID": "sa-123",
            "NEBIUS_AUTH_PUBLIC_KEY_ID": "key-123",
        },
    )

    assert updated == ["NEBIUS_SA_ID", "NEBIUS_AUTH_PUBLIC_KEY_ID"]
    assert calls == [
        (
            "ensure",
            {
                "repo_slug": "owner/repo",
                "token": "gh-token",
                "environment_name": "client-a-project-123",
            },
        ),
        (
            "secret",
            {
                "repo_slug": "owner/repo",
                "token": "gh-token",
                "environment_name": "client-a-project-123",
                "secret_name": "NEBIUS_SA_ID",
                "secret_value": "sa-123",
            },
        ),
        (
            "secret",
            {
                "repo_slug": "owner/repo",
                "token": "gh-token",
                "environment_name": "client-a-project-123",
                "secret_name": "NEBIUS_AUTH_PUBLIC_KEY_ID",
                "secret_value": "key-123",
            },
        ),
    ]


def test_upsert_environment_variables_ensures_environment_then_upserts_each_variable(
    monkeypatch,
) -> None:
    calls: list[tuple[str, dict[str, object]]] = []

    monkeypatch.setattr(
        github_secrets,
        "ensure_github_environment",
        lambda *, repo_slug, token, environment_name: calls.append(
            (
                "ensure",
                {
                    "repo_slug": repo_slug,
                    "token": token,
                    "environment_name": environment_name,
                },
            )
        ),
    )
    monkeypatch.setattr(
        github_secrets,
        "upsert_environment_variable",
        lambda *, repo_slug, token, environment_name, variable_name, variable_value: calls.append(
            (
                "variable",
                {
                    "repo_slug": repo_slug,
                    "token": token,
                    "environment_name": environment_name,
                    "variable_name": variable_name,
                    "variable_value": variable_value,
                },
            )
        ),
    )

    updated = upsert_environment_variables(
        repo_slug="owner/repo",
        token="gh-token",
        environment_name="client-a-project-123",
        variables={
            "SMTP_HOST": "smtp.example.com",
            "SMTP_PORT": "587",
        },
    )

    assert updated == ["SMTP_HOST", "SMTP_PORT"]
    assert calls == [
        (
            "ensure",
            {
                "repo_slug": "owner/repo",
                "token": "gh-token",
                "environment_name": "client-a-project-123",
            },
        ),
        (
            "variable",
            {
                "repo_slug": "owner/repo",
                "token": "gh-token",
                "environment_name": "client-a-project-123",
                "variable_name": "SMTP_HOST",
                "variable_value": "smtp.example.com",
            },
        ),
        (
            "variable",
            {
                "repo_slug": "owner/repo",
                "token": "gh-token",
                "environment_name": "client-a-project-123",
                "variable_name": "SMTP_PORT",
                "variable_value": "587",
            },
        ),
    ]


@pytest.mark.parametrize("exists", [True, False])
def test_environment_variable_presence_queries_encoded_resource(monkeypatch, exists) -> None:
    from io import BytesIO
    from urllib.error import HTTPError

    paths = []

    def urlopen(request, timeout):
        paths.append((request.method, request.full_url))
        if not exists:
            raise HTTPError(request.full_url, 404, "Not Found", {}, BytesIO(b"{}"))
        return BytesIO(b"{}")

    monkeypatch.setattr(github_secrets, "urlopen", urlopen)
    assert github_secrets.environment_variables_presence(
        repo_slug="owner/repo",
        token="test-token",
        environment_name="Client A / project",
        names=["SMTP_HOST"],
    ) == {"SMTP_HOST": exists}
    assert paths == [
        (
            "GET",
            "https://api.github.com/repos/owner/repo/environments/Client%20A%20%2F%20project/variables/SMTP_HOST",
        )
    ]


def test_delete_environment_variable_deletes_when_present(monkeypatch) -> None:
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        github_secrets,
        "environment_variable_exists",
        lambda *, repo_slug, token, environment_name, variable_name: True,
    )
    monkeypatch.setattr(
        github_secrets,
        "_github_request",
        lambda *, method, path, token, payload=None: captured.update(
            {
                "method": method,
                "path": path,
                "token": token,
                "payload": payload,
            }
        ),
    )

    deleted = delete_environment_variable(
        repo_slug="owner/repo",
        token="gh-token",
        environment_name="client-a-project-123",
        variable_name="SMTP_HOST",
    )

    assert deleted is True
    assert captured == {
        "method": "DELETE",
        "path": f"/repos/owner/repo/environments/{quote('client-a-project-123', safe='')}/variables/SMTP_HOST",
        "token": "gh-token",
        "payload": None,
    }


def test_delete_environment_secret_deletes_when_present(monkeypatch) -> None:
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        github_secrets,
        "environment_secret_exists",
        lambda *, repo_slug, token, environment_name, secret_name: True,
    )
    monkeypatch.setattr(
        github_secrets,
        "_github_request",
        lambda *, method, path, token, payload=None: captured.update(
            {
                "method": method,
                "path": path,
                "token": token,
                "payload": payload,
            }
        ),
    )

    deleted = delete_environment_secret(
        repo_slug="owner/repo",
        token="gh-token",
        environment_name="client-a-project-123",
        secret_name="SMTP_PASSWORD",
    )

    assert deleted is True
    assert captured == {
        "method": "DELETE",
        "path": f"/repos/owner/repo/environments/{quote('client-a-project-123', safe='')}/secrets/SMTP_PASSWORD",
        "token": "gh-token",
        "payload": None,
    }


@pytest.mark.parametrize(
    "policy",
    [
        {"protected_branches": True, "custom_branch_policies": False},
        {"protected_branches": False, "custom_branch_policies": True},
    ],
)
@pytest.mark.parametrize("operation", ["ensure", "secrets", "variables"])
def test_environment_sync_preserves_existing_protection(monkeypatch, policy, operation):
    import json
    from contextlib import nullcontext
    from io import BytesIO

    reads = []
    writes = []

    def read(request, **kwargs):
        reads.append(request.method)
        return nullcontext(BytesIO(json.dumps({"deployment_branch_policy": policy}).encode()))

    monkeypatch.setattr(github_secrets, "urlopen", read)
    monkeypatch.setattr(github_secrets, "_github_request", lambda **kwargs: writes.append(kwargs))
    monkeypatch.setattr(github_secrets, "upsert_environment_secret", lambda **kwargs: None)
    monkeypatch.setattr(github_secrets, "upsert_environment_variable", lambda **kwargs: None)
    kwargs = dict(repo_slug="owner/repo", token="fixture", environment_name="protected")
    if operation == "ensure":
        ensure_github_environment(**kwargs)
    elif operation == "secrets":
        upsert_environment_secrets(**kwargs, secrets={"FIXTURE": "fixture"})
    else:
        upsert_environment_variables(**kwargs, variables={"FIXTURE": "fixture"})
    assert reads == ["GET"]
    assert writes == []


@pytest.mark.parametrize("status", [401, 403, 500])
def test_environment_sync_does_not_create_after_failed_lookup(monkeypatch, status):
    from urllib.error import HTTPError

    def fail(request, **kwargs):
        raise HTTPError(request.full_url, status, "fixture", {}, None)

    writes = []
    monkeypatch.setattr(github_secrets, "urlopen", fail)
    monkeypatch.setattr(github_secrets, "_github_request", lambda **kwargs: writes.append(kwargs))
    with pytest.raises(RuntimeError, match=str(status)):
        ensure_github_environment(repo_slug="owner/repo", token="fixture", environment_name="test")
    assert writes == []


def _http_error(code: int) -> HTTPError:
    return HTTPError("https://api.github.com/x", code, "error", {}, io.BytesIO(b"{}"))


def test_github_request_retries_a_gateway_error_then_succeeds(monkeypatch) -> None:
    attempts: list[int] = []

    class _Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def flaky(request, timeout):
        attempts.append(1)
        if len(attempts) == 1:
            raise _http_error(502)
        return _Response(b'{"ok": true}')

    monkeypatch.setattr(github_secrets, "urlopen", flaky)
    monkeypatch.setattr(github_secrets.time, "sleep", lambda _seconds: None)

    assert github_secrets._github_request(method="GET", path="/x", token="t") == {"ok": True}
    assert len(attempts) == 2


@pytest.mark.parametrize(("code", "expected_attempts"), [(403, 1), (503, 3)])
def test_github_request_retry_is_bounded_and_skips_permanent_errors(
    monkeypatch, code, expected_attempts
) -> None:
    attempts: list[int] = []

    def fail(request, timeout):
        attempts.append(1)
        raise _http_error(code)

    monkeypatch.setattr(github_secrets, "urlopen", fail)
    monkeypatch.setattr(github_secrets.time, "sleep", lambda _seconds: None)

    with pytest.raises(RuntimeError, match=f"failed \\({code}\\)"):
        github_secrets._github_request(method="GET", path="/x", token="t")
    assert len(attempts) == expected_attempts


def test_github_request_does_not_repeat_a_create_after_a_gateway_error(monkeypatch) -> None:
    attempts: list[str] = []

    def fail(request, timeout):
        attempts.append(request.get_method())
        raise _http_error(502)

    monkeypatch.setattr(github_secrets, "urlopen", fail)
    monkeypatch.setattr(github_secrets.time, "sleep", lambda _seconds: None)

    with pytest.raises(RuntimeError, match="failed \\(502\\)"):
        github_secrets._github_request(method="POST", path="/x", token="t", payload={"a": 1})
    assert attempts == ["POST"]


def test_ci_secret_sync_never_stores_the_operator_token_and_removes_a_stale_copy(
    monkeypatch,
) -> None:
    import nebius_cxcli.cli as cli_module

    stored: dict[str, str] = {}
    deleted: list[str] = []
    monkeypatch.setattr(
        cli_module,
        "upsert_environment_secrets",
        lambda *, repo_slug, token, environment_name, secrets: (
            stored.update(secrets) or list(secrets)
        ),
    )
    monkeypatch.setattr(
        cli_module,
        "delete_environment_secret",
        lambda *, repo_slug, token, environment_name, secret_name: (
            deleted.append(secret_name) or True
        ),
    )

    updated = cli_module._sync_github_ci_secrets(
        repo_slug="owner/repo",
        github_environment="client-a-project-123",
        github_token="operator-token",
        ci_secrets={"NEBIUS_SA_ID": "sa-123"},
    )

    assert updated == ["NEBIUS_SA_ID"]
    assert "operator-token" not in stored.values()
    assert deleted == ["FLUX_GITHUB_TOKEN"]
