"""Fixed GET readers reject ambiguous provider state and keep credentials private."""

import asyncio
import copy
import datetime
import ipaddress
import json
import secrets

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from tests.unit.test_configuration_review import change, inputs, snapshot

from ai_support import configuration_review as policy
from ai_support import configuration_review_reader as reader
from ai_support.contracts import canonical_json


def certificate_material():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "owned-local-review-fixture")])
    now = datetime.datetime.now(datetime.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    return certificate.public_bytes(serialization.Encoding.PEM), key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


@pytest.fixture(scope="module")
def ca():
    return certificate_material()[0]


def api_data(provider="gitlab"):
    value = snapshot(provider)
    if provider == "gitlab":
        mr = {
            "project_id": 42,
            "iid": 3,
            "source_project_id": 42,
            "target_project_id": 42,
            "target_branch": "main",
            "state": "opened",
            "draft": False,
            "author": {"id": 99},
            "diff_refs": {"start_sha": "1" * 40, "base_sha": "2" * 40, "head_sha": "3" * 40},
            "merge_commit_sha": None,
            "merge_status": "can_be_merged",
            "detailed_merge_status": "mergeable",
        }
        protection = copy.deepcopy(value["effective_policy"]["protections"])
        for row in protection:
            row["id"] = int(row["id"])
            for field in ("push_access_levels", "merge_access_levels", "unprotect_access_levels"):
                for item in row[field]:
                    item["id"] = int(item["id"])
        rules = [
            {
                "id": 71,
                "name": "explicit users",
                "rule_type": "regular",
                "report_type": None,
                "users": [{"id": 10}, {"id": 20}],
                "eligible_approvers": [{"id": 10}, {"id": 20}],
                "approvals_required": 1,
                "groups": [],
                "contains_hidden_groups": False,
                "applies_to_all_protected_branches": False,
                "protected_branches": [{"id": 8}],
            }
        ]
        state = {
            "approval_rules_overwritten": False,
            "rules": [
                {
                    "id": 71,
                    "rule_type": "regular",
                    "users": [{"id": 10}, {"id": 20}],
                    "eligible_approvers": [{"id": 10}, {"id": 20}],
                    "approvals_required": 1,
                    "groups": [],
                    "contains_hidden_groups": False,
                    "approved": True,
                    "approved_by": [{"id": 10}],
                    "overridden": False,
                    "source_rule": None,
                }
            ],
        }
        return {
            "/api/v4/projects/42": {"id": 42},
            "/api/v4/projects/42/merge_requests/3": mr,
            "/api/v4/projects/42/protected_branches": protection,
            "/api/v4/projects/42/approval_rules": rules,
            "/api/v4/projects/42/merge_request_approval_setting": value["effective_policy"][
                "settings"
            ],
            "/api/v4/projects/42/merge_requests/3/approval_state": state,
        }
    protection = copy.deepcopy(value["effective_policy"]["protection"])
    for name in ("enforce_admins", "allow_force_pushes", "allow_deletions"):
        protection[name] = {"enabled": protection[name]}
    for name, item in protection.pop("other_rules").items():
        protection[name] = item if name == "required_status_checks" else {"enabled": item}
    pr = {
        "number": 3,
        "base": {"sha": "1" * 40, "ref": "main", "repo": {"id": 42}},
        "head": {"sha": "3" * 40, "repo": {"id": 42}},
        "state": "open",
        "draft": False,
        "user": {"id": 99},
        "merge_commit_sha": None,
        "merged": False,
        "mergeable_state": "clean",
    }
    return {
        "/repositories/42": {"id": 42, "owner": {"login": "owner"}, "name": "configuration"},
        "/repos/owner/configuration/pulls/3": pr,
        "/repos/owner/configuration/compare/" + "1" * 40 + "..." + "3" * 40: {
            "base_commit": {"sha": "1" * 40},
            "merge_base_commit": {"sha": "2" * 40},
        },
        "/repos/owner/configuration/branches/main/protection": protection,
        "/repos/owner/configuration/rules/branches/main": [],
        "/repos/owner/configuration/pulls/3/reviews": [
            {
                "id": 111,
                "user": {"id": 10},
                "state": "APPROVED",
                "submitted_at": "2026-12-04T00:00:00Z",
                "commit_id": "3" * 40,
                "body": "private omitted review prose",
            }
        ],
    }


def page_headers(request, provider):
    if provider == "gitlab" and "page" in request.url.params:
        return {"x-page": request.url.params["page"], "x-per-page": "100", "x-next-page": ""}
    return {}


def arguments(ca, provider="gitlab", endpoint=None):
    return {
        **inputs(provider, endpoint=endpoint, tls_digest=policy.digest(ca)),
        "review_request_id": "3",
        "reader_credential": secrets.token_urlsafe(32).encode(),
        "tls_ca_pem": ca,
    }


def install_transport(monkeypatch, handler):
    original = httpx.AsyncClient

    def client(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        assert kwargs["verify"].check_hostname
        assert kwargs["verify"].verify_mode == reader.ssl.CERT_REQUIRED
        assert kwargs["verify"].keylog_filename is None
        return original(**kwargs, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(reader.httpx, "AsyncClient", client)


def wire(data, provider):
    return lambda request: httpx.Response(
        200,
        headers=page_headers(request, provider),
        stream=httpx.ByteStream(canonical_json(data[request.url.path])),
    )


@pytest.mark.parametrize("provider", ["gitlab", "github"])
def test_fixed_routes_two_passes_and_private_projection(monkeypatch, ca, provider):
    data, calls = api_data(provider), []

    def handler(request):
        calls.append(request.url.path)
        assert request.method == "GET"
        return wire(data, provider)(request)

    install_transport(monkeypatch, handler)
    args = arguments(ca, provider)
    result = asyncio.run(reader.read_configuration_review(**args))
    assert result.qualified_for_runtime is False
    assert b"private omitted review prose" not in result.observation_bytes
    assert (
        args["reader_credential"] not in result.observation_bytes
        and ca not in result.observation_bytes
    )
    assert len(calls) == (16 if provider == "gitlab" else 18)
    assert not any(path.endswith("/merge_requests/3/approval_rules") for path in calls)
    observed = json.loads(result.observation_bytes)
    assert observed["snapshots"][0] == observed["snapshots"][1]


@pytest.mark.parametrize("case", ["settings", "protection", "review"])
def test_same_head_cannot_hide_complete_snapshot_drift(monkeypatch, ca, case):
    data, counts = api_data(), {}

    def handler(request):
        path = request.url.path
        counts[path] = counts.get(path, 0) + 1
        value = copy.deepcopy(data[path])
        if counts[path] == 2:
            if case == "settings" and path.endswith("merge_request_approval_setting"):
                value["require_password_to_approve"]["value"] = True
            if case == "protection" and path.endswith("protected_branches"):
                value[0]["unprotect_access_levels"][0]["access_level"] = 30
            if case == "review" and path.endswith("approval_state"):
                value["rules"][0]["approved_by"] = [{"id": 20}]
        return httpx.Response(
            200,
            headers=page_headers(request, "gitlab"),
            stream=httpx.ByteStream(canonical_json(value)),
        )

    install_transport(monkeypatch, handler)
    with pytest.raises(policy.ReviewError, match="^observation_changed$"):
        asyncio.run(reader.read_configuration_review(**arguments(ca)))


@pytest.mark.parametrize(
    "case",
    [
        "wildcard",
        "inherited",
        "hidden",
        "group",
        "extra",
        "unmatched_id",
        "wrong_users",
        "override",
        "missing_settings",
        "checking",
        "foreign_source",
        "exception",
    ],
)
def test_gitlab_unsupported_or_unresolved_policy(monkeypatch, ca, case):
    data = api_data()
    protections = data["/api/v4/projects/42/protected_branches"]
    rules = data["/api/v4/projects/42/approval_rules"]
    state = data["/api/v4/projects/42/merge_requests/3/approval_state"]
    if case == "wildcard":
        protections[0]["name"] = "*"
    elif case == "inherited":
        protections[0]["inherited"] = True
    elif case == "hidden":
        rules[0]["contains_hidden_groups"] = True
    elif case == "group":
        rules[0]["groups"] = [{"id": 50}]
    elif case == "extra":
        rules.append({**copy.deepcopy(rules[0]), "id": 72})
    elif case == "unmatched_id":
        state["rules"][0]["id"] = 72
    elif case == "wrong_users":
        state["rules"][0]["users"] = [{"id": 10}]
    elif case == "override":
        state["approval_rules_overwritten"] = True
    elif case == "missing_settings":
        del data["/api/v4/projects/42/merge_request_approval_setting"]["allow_committer_approval"]
    elif case == "checking":
        data["/api/v4/projects/42/merge_requests/3"]["detailed_merge_status"] = "checking"
    elif case == "foreign_source":
        data["/api/v4/projects/42/merge_requests/3"]["source_project_id"] = 43
    else:
        protections[0]["merge_access_levels"][0]["user_id"] = 10
    install_transport(monkeypatch, wire(data, "gitlab"))
    with pytest.raises(policy.ReviewError):
        asyncio.run(reader.read_configuration_review(**arguments(ca)))


@pytest.mark.parametrize(
    "case", ["active", "bypass", "invisible", "force", "code_owner", "native_count", "unknown"]
)
def test_github_classic_closed_policy(monkeypatch, ca, case):
    data = api_data("github")
    protection = data["/repos/owner/configuration/branches/main/protection"]
    reviews = protection["required_pull_request_reviews"]
    if case == "active":
        data["/repos/owner/configuration/rules/branches/main"] = [{"type": "pull_request"}]
    elif case == "bypass":
        reviews["bypass_pull_request_allowances"]["users"] = [{"id": 9}]
    elif case == "invisible":
        del reviews["bypass_pull_request_allowances"]
    elif case == "force":
        protection["allow_force_pushes"]["enabled"] = True
    elif case == "code_owner":
        reviews["require_code_owner_reviews"] = True
    elif case == "native_count":
        reviews["required_approving_review_count"] = 2
    else:
        protection["new_security_rule"] = {"enabled": True}
    install_transport(monkeypatch, wire(data, "github"))
    with pytest.raises(policy.ReviewError):
        asyncio.run(reader.read_configuration_review(**arguments(ca, "github")))


@pytest.mark.parametrize(
    "case",
    ["duplicate", "missing_end", "foreign", "nonsequential", "truncated", "contradictory_last"],
)
def test_pagination_fails_closed(monkeypatch, ca, case):
    data = api_data()

    def handler(request):
        headers = page_headers(request, "gitlab")
        if request.url.path.endswith("protected_branches"):
            if case == "missing_end":
                del headers["x-next-page"]
            elif case == "foreign":
                headers["link"] = (
                    '<https://foreign.invalid/api/v4/projects/42/protected_branches?per_page=100&page=2>; rel="next"'
                )
            elif case == "nonsequential":
                headers["x-next-page"] = "9"
            elif case == "duplicate":
                headers["x-next-page"] = str(int(request.url.params["page"]) + 1)
            elif case == "truncated":
                headers["x-next-page"] = "2"
            elif case == "contradictory_last":
                headers["link"] = (
                    "<" + str(request.url.copy_set_param("page", "2")) + '>; rel="last"'
                )
        value = data[request.url.path]
        if case == "truncated" and request.url.params.get("page") == "2":
            value = []
        return httpx.Response(200, headers=headers, stream=httpx.ByteStream(canonical_json(value)))

    install_transport(monkeypatch, handler)
    with pytest.raises(policy.ReviewError):
        asyncio.run(reader.read_configuration_review(**arguments(ca)))


@pytest.mark.parametrize(
    "case",
    [
        "policy",
        "policy_zero",
        "physical_secret",
        "ca_digest",
        "key_material",
        "credential",
        "endpoint",
    ],
)
def test_preflight_errors_send_nothing(monkeypatch, ca, case):
    args = arguments(ca, "github")
    if case == "policy":
        change(
            args,
            "raw_policy",
            lambda value: value["rules"][0].update(
                required_approvals=7, user_ids=[str(n) for n in range(1, 8)]
            ),
        )
    elif case == "policy_zero":
        change(args, "raw_policy", lambda value: value["rules"][0].update(required_approvals=0))
    elif case == "physical_secret":
        change(
            args,
            "raw_repository_binding",
            lambda value: value.update(
                publisher_secret_ref={
                    **json.loads(args["raw_reader_secret_ref"]),
                    "consumer_id": "other",
                }
            ),
        )
    elif case == "ca_digest":
        args["expected_tls_ca_sha256"] = "0" * 64
    elif case == "key_material":
        args["tls_ca_pem"] = certificate_material()[1]
        args["expected_tls_ca_sha256"] = policy.digest(args["tls_ca_pem"])
    elif case == "credential":
        args["reader_credential"] += bytes([10])
    else:
        change(
            args,
            "raw_service_binding",
            lambda value: value.update(endpoint="https://git.example.invalid?unexpected=1"),
        )
    monkeypatch.setattr(
        reader.httpx, "AsyncClient", lambda **kwargs: pytest.fail("client created before preflight")
    )
    with pytest.raises(policy.ReviewError):
        asyncio.run(reader.read_configuration_review(**args))


@pytest.mark.parametrize(
    "status,encoding,length",
    [(302, None, None), (500, None, None), (200, "gzip", None), (200, None, "1048577")],
)
def test_response_refusal_before_buffering(monkeypatch, ca, status, encoding, length):
    headers = {}
    if encoding:
        headers["content-encoding"] = encoding
    if length:
        headers["content-length"] = length

    class Unread(httpx.AsyncByteStream):
        async def __aiter__(self):
            pytest.fail("refused response body consumed")
            yield b"unreachable"

    install_transport(
        monkeypatch, lambda request: httpx.Response(status, headers=headers, stream=Unread())
    )
    with pytest.raises(policy.ReviewError):
        asyncio.run(reader.read_configuration_review(**arguments(ca)))


def test_chunked_limit_stops_reading_early(monkeypatch, ca):
    chunks = []

    class Large(httpx.AsyncByteStream):
        async def __aiter__(self):
            for number in range(100):
                chunks.append(number)
                yield b"x" * 65536

    install_transport(monkeypatch, lambda request: httpx.Response(200, stream=Large()))
    with pytest.raises(policy.ReviewError, match="^input_limit_exceeded$"):
        asyncio.run(reader.read_configuration_review(**arguments(ca)))
    assert len(chunks) == 17


def test_tls_context_is_only_explicit_ca_without_keylog(monkeypatch, ca, tmp_path):
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "unavailable-ca"))
    monkeypatch.setenv("SSL_CERT_DIR", str(tmp_path / "unavailable-directory"))
    monkeypatch.setenv("SSLKEYLOGFILE", str(tmp_path / "forbidden-keylog"))
    context = reader._tls(ca, policy.digest(ca))
    assert context.cert_store_stats()["x509"] == 1
    assert context.check_hostname and context.verify_mode == reader.ssl.CERT_REQUIRED
    assert context.keylog_filename is None
    assert not (tmp_path / "forbidden-keylog").exists()


def test_gitlab_project_and_mr_eligibility_are_independent_observations(monkeypatch, ca):
    data = api_data()
    data["/api/v4/projects/42/merge_requests/3/approval_state"]["rules"][0][
        "eligible_approvers"
    ] = [{"id": 10}]
    install_transport(monkeypatch, wire(data, "gitlab"))
    result = asyncio.run(reader.read_configuration_review(**arguments(ca)))
    state = json.loads(result.observation_bytes)["snapshots"][0]["review_state"]
    assert state["project_eligible_approvers"] == [{"id": "71", "eligible_approvers": ["10", "20"]}]
    assert state["rules"][0]["eligible_approvers"] == ["10"]


@pytest.mark.parametrize("count", [1, 6])
def test_github_supported_count_edges_use_only_explicit_users(monkeypatch, ca, count):
    data, args = api_data("github"), arguments(ca, "github")
    data["/repos/owner/configuration/branches/main/protection"]["required_pull_request_reviews"][
        "required_approving_review_count"
    ] = count
    change(
        args,
        "raw_policy",
        lambda value: value["rules"][0].update(
            required_approvals=count, user_ids=[str(n) for n in range(1, 7)]
        ),
    )
    install_transport(monkeypatch, wire(data, "github"))
    result = asyncio.run(reader.read_configuration_review(**args))
    assert json.loads(result.policy_bytes)["policy"]["rules"][0]["user_ids"] == [
        str(n) for n in range(1, 7)
    ]
