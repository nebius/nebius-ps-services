"""Merged-content observations use actual bytes, complete reviews and fixed GETs."""

import asyncio
import copy
import dataclasses
import hashlib
import json
from collections import Counter

import httpx
import pytest
from tests.unit.test_configuration_review import change, observation, source_inputs
from tests.unit.test_configuration_review_reader import (
    api_data,
    arguments,
    certificate_material,
    install_transport,
)

from ai_support import configuration_review as policy
from ai_support import configuration_review_evidence as owner
from ai_support import configuration_review_reader as reader
from ai_support.contracts import canonical_json

P = "/repos/owner/configuration"
H, M, B, R, D = (digit * 40 for digit in "34125")
ROOT, SUB, FINAL = (digit * 40 for digit in "678")


def git_blob(raw):
    return hashlib.sha1(
        b"blob " + str(len(raw)).encode() + b"\0" + raw, usedforsecurity=False
    ).hexdigest()


@pytest.fixture(scope="module")
def ca():
    return certificate_material()[0]


def fixture_data(ca, endpoint=None):
    args = arguments(ca, "github", endpoint)
    source = source_inputs(args)
    files = source.pop("files")
    args.update(source)
    data = api_data("github")
    pr = data[P + "/pulls/3"]
    pr.update(state="closed", merged=True, merge_commit_sha=M, merged_at="2026-12-04T00:01:00Z")
    pr["base"]["sha"] = M  # PR base SHA is not the first parent B.
    data[P + "/git/ref/heads/main"] = {
        "ref": "refs/heads/main",
        "object": {"type": "commit", "sha": M},
    }
    data[P + "/branches/main/protection"]["required_pull_request_reviews"][
        "require_last_push_approval"
    ] = False
    data[P + "/git/commits/" + M] = {
        "sha": M,
        "parents": [{"sha": B}, {"sha": H}],
        "tree": {"sha": ROOT},
    }
    data[P + "/git/commits/" + H] = {"sha": H, "parents": [{"sha": R}], "tree": {"sha": ROOT}}
    data[P + "/compare/" + D + "..." + M] = {
        "base_commit": {"sha": D},
        "merge_base_commit": {"sha": D},
        "status": "ahead",
    }
    for sha, name, child in [(ROOT, "environment", SUB), (SUB, "production", FINAL)]:
        data[P + "/git/trees/" + sha] = {
            "sha": sha,
            "truncated": False,
            "tree": [{"path": name, "mode": "040000", "type": "tree", "sha": child}],
        }
    rows = []
    for name, raw in files:
        blob = git_blob(raw)
        rows.append({"path": name, "mode": "100644", "type": "blob", "sha": blob})
        data[P + "/git/blobs/" + blob] = raw
    data[P + "/git/trees/" + FINAL] = {"sha": FINAL, "truncated": False, "tree": rows}
    return args, data, files


def serve(monkeypatch, data, transform=None):
    calls = Counter()

    def handler(request):
        calls[request.url.path] += 1
        value = copy.deepcopy(data[request.url.path])
        if transform:
            value = transform(request, value, calls)
        if isinstance(value, httpx.Response):
            return value
        raw = value if type(value) is bytes else canonical_json(value)
        assert request.method == "GET"
        if type(value) is bytes:
            assert request.headers["accept"] == "application/vnd.github.raw+json"
        else:
            assert request.headers["accept"] == "application/vnd.github+json"
        assert request.headers["accept-encoding"] == "identity"
        assert request.headers["x-github-api-version"] == "2026-03-10"
        return httpx.Response(200, stream=httpx.ByteStream(raw))

    install_transport(monkeypatch, handler)
    return calls


def run(args):
    return asyncio.run(owner.read_configuration_review_evidence(**args))


def review(identity=112, user=10, state="APPROVED", commit=H, time="2026-12-04T00:00:30Z"):
    return {
        "id": identity,
        "user": {"id": user},
        "state": state,
        "commit_id": commit,
        "submitted_at": time,
    }


def test_current_bytes_actual_compiler_and_original_intent_identity(monkeypatch, ca):
    args, data, files = fixture_data(ca)
    calls = serve(monkeypatch, data)
    result = run(args)
    evidence = json.loads(result.evidence_bytes)
    assert len(evidence["response_sha256"]) == sum(calls.values()) == 42
    assert calls[P + "/pulls/3"] == 4
    assert calls[P + "/git/trees/" + ROOT] == 4
    assert calls[P + "/compare/" + B + "..." + H] == 2
    assert result.review_head_commit_sha == H and result.merge_commit_sha == M
    assert result.target_base_commit_sha == B and result.review_base_commit_sha == R
    assert result.counted_approvals == (("10", "111"),)
    assert result.evidence_digest == policy.digest(result.evidence_bytes)
    assert result.candidate_digest == policy.digest(result.intent_bytes)
    assert result.release_manifest_digest == policy.digest(args["raw_manifest"])
    assert not result.qualified_for_runtime and not hasattr(result, "evidence_artifact_id")
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.qualified_for_runtime = True
    pure = {
        key: value
        for key, value in args.items()
        if key.startswith("raw_") or key.startswith("expected_")
    }
    manifest = pure.pop("raw_manifest")
    old_observation = observation(pure)
    # Existing GitHub open-policy input remains valid; actual B/R/H identities are equal.
    for snapshot in old_observation["snapshots"]:
        snapshot["effective_policy"]["protection"]["required_pull_request_reviews"][
            "require_last_push_approval"
        ] = False
    old = policy.compile_direct_git_intent(
        **pure,
        files=files,
        raw_manifest=manifest,
        application_directory=args["application_directory"],
        raw_observation=canonical_json(old_observation),
    )
    assert old.intent_bytes == result.intent_bytes
    assert old.review.review_policy_digest == result.review_policy_digest
    assert args["reader_credential"] not in result.evidence_bytes
    assert files[0][1] not in result.evidence_bytes and "application.yaml" not in repr(result)


@pytest.mark.parametrize(
    "case", ["gitlab", "directory", "depth", "manifest", "prior64", "scope", "credential", "ca"]
)
def test_preflight_sends_nothing(monkeypatch, ca, case):
    args, _, _ = fixture_data(ca)
    if case == "gitlab":
        alternate = arguments(ca, "gitlab")
        args.update(alternate)
        args["reader_credential"] = None
        args["tls_ca_pem"] = None
    elif case == "directory":
        args["application_directory"] += "/"
    elif case == "depth":
        args["application_directory"] = "/".join(["x"] * 17)
        change(
            args,
            "raw_repository_binding",
            lambda x: x.update(allowed_config_paths=[args["application_directory"]]),
        )
    elif case == "manifest":
        args["raw_manifest"] = b""
    elif case == "prior64":
        args["prior_desired_commit_sha"] = "a" * 64
    elif case == "scope":
        args["expected_environment_id"] = "other"
    elif case == "credential":
        args["reader_credential"] = b"secret\n"
    else:
        args["tls_ca_pem"] = b"invalid"
    calls = []
    install_transport(monkeypatch, lambda request: calls.append(True))
    with pytest.raises(policy.ReviewError) as error:
        run(args)
    assert not calls
    if case == "gitlab":
        assert str(error.value) == "unsupported_approval_provenance"


@pytest.mark.parametrize(
    "case",
    [
        "repository",
        "request",
        "base_repo",
        "head_repo",
        "branch",
        "open",
        "unmerged",
        "draft",
        "merged_time",
        "ref",
        "ref_kind",
        "ref_name",
        "head64",
        "merge64",
        "uppercase",
        "commit_sha",
        "one_parent",
        "three_parents",
        "parent_order",
        "same_parents",
        "parent64",
        "self_parent",
        "compare_base",
        "compare_review64",
        "last_push",
        "rules",
        "tree_sha",
        "tree64",
        "truncated",
        "tree_duplicate",
        "tree_name",
        "tree_kind",
        "tree_mode",
        "tree_limit",
        "missing_directory",
        "directory_blob",
        "missing_file",
        "extra_file",
        "executable",
        "symlink",
        "submodule",
        "blob_sha",
        "blob64",
        "invalid_source",
        "invalid_release",
    ],
)
def test_closed_scope_graph_content_and_policy(monkeypatch, ca, case):
    args, data, _ = fixture_data(ca)
    pr = data[P + "/pulls/3"]
    commit = data[P + "/git/commits/" + M]
    tree = data[P + "/git/trees/" + FINAL]
    compare = data[P + "/compare/" + B + "..." + H]
    if case == "repository":
        data["/repositories/42"]["id"] = 43
    elif case == "request":
        pr["number"] = 4
    elif case in {"base_repo", "head_repo"}:
        pr[case.split("_")[0]]["repo"]["id"] = 43
    elif case == "branch":
        pr["base"]["ref"] = "other"
    elif case == "open":
        pr["state"] = "open"
    elif case == "unmerged":
        pr["merged"] = False
    elif case == "draft":
        pr["draft"] = True
    elif case == "merged_time":
        pr["merged_at"] = "not-time"
    elif case == "ref":
        data[P + "/git/ref/heads/main"]["object"]["sha"] = D
    elif case == "ref_kind":
        data[P + "/git/ref/heads/main"]["object"]["type"] = "tag"
    elif case == "ref_name":
        data[P + "/git/ref/heads/main"]["ref"] = "refs/heads/other"
    elif case == "head64":
        pr["head"]["sha"] = "3" * 64
    elif case == "merge64":
        pr["merge_commit_sha"] = "4" * 64
    elif case == "uppercase":
        pr["head"]["sha"] = "A" * 40
    elif case == "commit_sha":
        commit["sha"] = D
    elif case == "one_parent":
        commit["parents"] = [{"sha": H}]
    elif case == "three_parents":
        commit["parents"].append({"sha": D})
    elif case == "parent_order":
        commit["parents"].reverse()
    elif case == "same_parents":
        commit["parents"] = [{"sha": H}, {"sha": H}]
    elif case == "parent64":
        commit["parents"][0]["sha"] = "1" * 64
    elif case == "self_parent":
        commit["parents"][0]["sha"] = M
    elif case == "compare_base":
        compare["base_commit"]["sha"] = D
    elif case == "compare_review64":
        compare["merge_base_commit"]["sha"] = "2" * 64
    elif case == "last_push":
        data[P + "/branches/main/protection"]["required_pull_request_reviews"][
            "require_last_push_approval"
        ] = True
    elif case == "rules":
        data[P + "/rules/branches/main"] = [{"type": "required_signatures"}]
    elif case == "tree_sha":
        tree["sha"] = D
    elif case == "tree64":
        tree["sha"] = "8" * 64
    elif case == "truncated":
        tree["truncated"] = True
    elif case == "tree_duplicate":
        tree["tree"].append(copy.deepcopy(tree["tree"][0]))
    elif case == "tree_name":
        tree["tree"][0]["path"] = "../application.yaml"
    elif case == "tree_kind":
        tree["tree"][0]["type"] = "tree"
    elif case == "tree_mode":
        tree["tree"][0]["mode"] = "0644"
    elif case == "tree_limit":
        tree["tree"] = [{**tree["tree"][0], "path": str(i)} for i in range(1001)]
    elif case == "missing_directory":
        data[P + "/git/trees/" + ROOT]["tree"] = []
    elif case == "directory_blob":
        data[P + "/git/trees/" + ROOT]["tree"][0].update(mode="100644", type="blob")
    elif case == "missing_file":
        tree["tree"].pop()
    elif case == "extra_file":
        tree["tree"].append({**tree["tree"][0], "path": "extra.yaml"})
    elif case in {"executable", "symlink", "submodule"}:
        tree["tree"][0].update(
            mode={"executable": "100755", "symlink": "120000", "submodule": "160000"}[case],
            type="commit" if case == "submodule" else "blob",
        )
    elif case == "blob_sha":
        data[P + "/git/blobs/" + tree["tree"][0]["sha"]] += b" "
    elif case == "blob64":
        tree["tree"][0]["sha"] = "a" * 64
    else:
        row = tree["tree"][0 if case == "invalid_source" else 1]
        raw = b"invalid: source\n"
        row["sha"] = git_blob(raw)
        data[P + "/git/blobs/" + row["sha"]] = raw
    serve(monkeypatch, data)
    with pytest.raises(policy.ReviewError):
        run(args)


@pytest.mark.parametrize(
    "case",
    [
        "withdrawn",
        "changes",
        "stale",
        "foreign",
        "author",
        "pending",
        "postmerge",
        "duplicate",
        "ambiguous",
        "invalid_time",
        "unknown_state",
        "missing_time",
        "commit64",
        "old_behind_new",
        "foreign_changes",
    ],
)
def test_reviews_cannot_invent_or_resurrect_approval(monkeypatch, ca, case):
    args, data, _ = fixture_data(ca)
    rows = data[P + "/pulls/3/reviews"]
    if case == "withdrawn":
        rows.append(review(state="DISMISSED"))
    elif case == "changes":
        rows.append(review(state="CHANGES_REQUESTED"))
    elif case == "stale":
        rows[0]["commit_id"] = R
    elif case == "foreign":
        rows[0]["user"]["id"] = 30
    elif case == "author":
        data[P + "/pulls/3"]["user"]["id"] = 10
    elif case == "pending":
        rows.append(review(state="PENDING", time=None))
    elif case == "postmerge":
        rows.append(review(time="2026-12-04T00:02:00Z"))
    elif case == "duplicate":
        rows.append(copy.deepcopy(rows[0]))
    elif case == "ambiguous":
        rows.append(review(time=rows[0]["submitted_at"]))
    elif case == "invalid_time":
        rows[0]["submitted_at"] = "invalid"
    elif case == "unknown_state":
        rows[0]["state"] = "ACCEPTED"
    elif case == "missing_time":
        rows[0].pop("submitted_at")
    elif case == "commit64":
        rows[0]["commit_id"] = "3" * 64
    elif case == "old_behind_new":
        rows.append(review(commit=R))
    elif case == "foreign_changes":
        rows.append(review(user=30, state="CHANGES_REQUESTED"))
    serve(monkeypatch, data)
    with pytest.raises(policy.ReviewError):
        run(args)


@pytest.mark.parametrize(
    "case", ["comment", "new_approval", "reverse_rows", "foreign_pending", "two_users"]
)
def test_multiple_reviews_are_folded_by_time_not_user_deduplication(monkeypatch, ca, case):
    args, data, _ = fixture_data(ca)
    rows = data[P + "/pulls/3/reviews"]
    if case == "comment":
        rows.append(review(state="COMMENTED", time="2026-12-04T00:02:00Z"))
    elif case in {"new_approval", "reverse_rows"}:
        rows[0]["state"] = "CHANGES_REQUESTED"
        rows.append(review())
        if case == "reverse_rows":
            rows.reverse()
    elif case == "foreign_pending":
        rows.append(review(user=30, state="PENDING", time=None))
    else:
        rows.append(review(user=20))
        change(args, "raw_policy", lambda x: x["rules"][0].update(required_approvals=2))
        data[P + "/branches/main/protection"]["required_pull_request_reviews"][
            "required_approving_review_count"
        ] = 2
    serve(monkeypatch, data)
    result = run(args)
    assert len(result.counted_approvals) == (2 if case == "two_users" else 1)
    assert len(json.loads(result.evidence_bytes)["snapshots"][0]["review_state"]) == 2


@pytest.mark.parametrize(
    "case", ["ahead", "identical", "diverged", "behind", "wrong_base", "wrong_merge_base"]
)
def test_prior_desired_is_only_exact_ancestry_comparison(monkeypatch, ca, case):
    args, data, _ = fixture_data(ca)
    args["prior_desired_commit_sha"] = D
    value = data[P + "/compare/" + D + "..." + M]
    if case.startswith("wrong_"):
        value["base_commit" if case == "wrong_base" else "merge_base_commit"]["sha"] = B
    else:
        value["status"] = case
    calls = serve(monkeypatch, data)
    if case in {"ahead", "identical"}:
        result = run(args)
        assert calls[P + "/compare/" + D + "..." + M] == 2
        assert "desired_generation" not in result.evidence_bytes.decode()
    else:
        with pytest.raises(policy.ReviewError):
            run(args)


@pytest.mark.parametrize("case", ["anchor", "policy", "reviews", "repository_route", "decorative"])
def test_stable_heads_are_not_complete_stable_observation(monkeypatch, ca, case):
    args, data, _ = fixture_data(ca)

    def transform(request, value, calls):
        path = request.url.path
        if case == "anchor" and path == P + "/pulls/3" and calls[path] == 2:
            value["user"]["id"] = 77
        if case == "policy" and path == P + "/branches/main/protection" and calls[path] == 2:
            value["restrictions"] = {"users": [{"id": 31}], "teams": [], "apps": []}
        if case == "reviews" and path == P + "/pulls/3/reviews" and calls[path] == 2:
            value.append(review(state="COMMENTED"))
        if case == "repository_route" and path == "/repositories/42" and calls[path] == 2:
            value["name"] = "moved"
        if case == "decorative" and type(value) is dict:
            value["url"] = str(sum(calls.values()))
        return value

    serve(monkeypatch, data, transform)
    if case == "decorative":
        result = run(args)
        evidence = json.loads(result.evidence_bytes)
        assert evidence["snapshots"][0] == evidence["snapshots"][1]
        assert evidence["response_sha256"][0] != evidence["response_sha256"][21]
    else:
        with pytest.raises(policy.ReviewError):
            run(args)


def test_repository_move_is_rejected_before_using_changed_route(monkeypatch, ca):
    args, data, _ = fixture_data(ca)

    def transform(request, value, calls):
        if request.url.path == "/repositories/42" and calls[request.url.path] == 2:
            value["name"] = "moved"
        return value

    calls = serve(monkeypatch, data, transform)
    with pytest.raises(policy.ReviewError, match="^observation_changed$"):
        run(args)
    assert all("/moved/" not in path for path in calls)
    assert sum(calls.values()) == 22


def test_source_bytes_must_match_even_when_payloads_would_match(monkeypatch, ca):
    args, data, _ = fixture_data(ca)
    new_root, new_sub, new_final = (value * 40 for value in "abc")
    data[P + "/git/commits/" + M]["tree"]["sha"] = new_root
    for previous, replacement, child in [(ROOT, new_root, new_sub), (SUB, new_sub, new_final)]:
        data[P + "/git/trees/" + replacement] = copy.deepcopy(data[P + "/git/trees/" + previous])
        value = data[P + "/git/trees/" + replacement]
        value["sha"] = replacement
        value["tree"][0]["sha"] = child
    final = copy.deepcopy(data[P + "/git/trees/" + FINAL])
    final["sha"] = new_final
    row = final["tree"][0]
    raw = data[P + "/git/blobs/" + row["sha"]] + b"\n"
    row["sha"] = git_blob(raw)
    data[P + "/git/blobs/" + row["sha"]] = raw
    data[P + "/git/trees/" + new_final] = final
    serve(monkeypatch, data)
    with pytest.raises(policy.ReviewError, match="^invalid_source$"):
        run(args)


@pytest.mark.parametrize("case", ["payload", "schema"])
def test_each_tree_is_independently_compiled_with_original_schema(monkeypatch, ca, case):
    args, data, _ = fixture_data(ca)
    original = owner.compile_configuration_source
    invocations = []

    def compile_source(**values):
        result = original(**values)
        invocations.append(values)
        if len(invocations) == 2:
            return dataclasses.replace(
                result,
                **({"payload_bytes": b"{}"} if case == "payload" else {"schema_sha256": "f" * 64}),
            )
        return result

    monkeypatch.setattr(owner, "compile_configuration_source", compile_source)
    serve(monkeypatch, data)
    with pytest.raises(policy.ReviewError):
        run(args)
    assert len(invocations) == 2
    assert invocations[0] == invocations[1]


def test_unrelated_ancestor_entry_is_observed_but_never_followed(monkeypatch, ca):
    args, data, _ = fixture_data(ca)
    data[P + "/git/trees/" + ROOT]["tree"].append(
        {"path": "unrelated", "sha": D, "mode": "120000", "type": "blob"}
    )
    calls = serve(monkeypatch, data)
    result = run(args)
    assert P + "/git/blobs/" + D not in calls
    assert (
        len(json.loads(result.evidence_bytes)["snapshots"][0]["head_source"]["trees"][0]["entries"])
        == 2
    )


@pytest.mark.parametrize("case", ["valid", "duplicate", "external_next", "incomplete", "eleventh"])
def test_complete_review_pagination(monkeypatch, ca, case):
    args, data, _ = fixture_data(ca)

    def transform(request, value, calls):
        if request.url.path != P + "/pulls/3/reviews":
            return value
        page = int(request.url.params["page"])
        if case == "valid" and page == 2:
            rows = [review()]
        else:
            rows = [review(identity=200 + page, user=30, state="COMMENTED")]
        if case == "duplicate":
            rows = [review()]
        if case == "incomplete":
            rows = []
        headers = {}
        if page == 1 or case == "eleventh":
            host = (
                "https://foreign.example.invalid"
                if case == "external_next"
                else str(request.url).split(P)[0]
            )
            headers["Link"] = (
                f'<{host}{P}/pulls/3/reviews?per_page=100&page={page + 1}>; rel="next"'
            )
        return httpx.Response(200, headers=headers, stream=httpx.ByteStream(canonical_json(rows)))

    serve(monkeypatch, data, transform)
    if case == "valid":
        assert run(args).counted_approvals == (("10", "112"),)
    else:
        with pytest.raises(policy.ReviewError):
            run(args)


@pytest.mark.parametrize("name", ["application.yaml", "release.yaml"])
@pytest.mark.parametrize("encoding,length", [("gzip", None), (None, "oversized"), (None, None)])
def test_raw_limits_apply_before_accumulation(monkeypatch, ca, name, encoding, length):
    args, data, _ = fixture_data(ca)
    row = next(row for row in data[P + "/git/trees/" + FINAL]["tree"] if row["path"] == name)
    blob_path = P + "/git/blobs/" + row["sha"]
    consumed = []
    limit = owner._FILE_LIMITS[name]

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(limit // 4096 + 3):
                consumed.append(True)
                yield b" " * 4096

    def transform(request, value, calls):
        if request.url.path != blob_path:
            return value
        headers = {}
        if encoding:
            headers["Content-Encoding"] = encoding
        if length:
            headers["Content-Length"] = str(limit + 1)
        return httpx.Response(200, headers=headers, stream=Stream())

    serve(monkeypatch, data, transform)
    with pytest.raises(policy.ReviewError):
        run(args)
    assert len(consumed) == (0 if encoding or length else limit // 4096 + 1)


@pytest.mark.parametrize("case", ["requests", "aggregate", "deadline", "json", "redirect"])
def test_raw_and_json_share_one_transport_budget(monkeypatch, case):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            302 if case == "redirect" else 200,
            stream=httpx.ByteStream(b"{}" if case != "json" else b'{"duplicate":1,"duplicate":2}'),
        )

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            read = reader._Read(
                client, "https://git.example.invalid", asyncio.get_running_loop().time() + 10
            )
            if case == "aggregate":
                read.bytes_read = policy.OBSERVATION_BYTES - 1
            elif case == "deadline":
                read.deadline = asyncio.get_running_loop().time() - 1
            if case == "requests":
                for _ in range(64):
                    await read.get("/json")
                    await read.raw("/blob", 16 * 1024)
            with pytest.raises(policy.ReviewError):
                await read.get("/json") if case == "json" else await read.raw("/blob", 16 * 1024)
            assert read.bytes_read <= policy.OBSERVATION_BYTES

    asyncio.run(exercise())
    assert len(calls) == (128 if case == "requests" else 0 if case == "deadline" else 1)


def test_body_text_and_credentials_never_appear_in_errors(monkeypatch, ca):
    args, data, _ = fixture_data(ca)
    sensitive = b"PRIVATE-SOURCE-CONTENT"

    def transform(request, value, calls):
        return httpx.Response(500, stream=httpx.ByteStream(sensitive + args["reader_credential"]))

    calls = serve(monkeypatch, data, transform)
    with pytest.raises(policy.ReviewError) as failure:
        run(args)
    assert str(failure.value) == "incomplete_read"
    assert failure.value.__cause__ is None
    assert sum(calls.values()) == 1


def test_same_immutable_tree_id_cannot_name_different_contents_within_pass(monkeypatch, ca):
    args, data, _ = fixture_data(ca)

    def transform(request, value, calls):
        if request.url.path == P + "/git/trees/" + ROOT and calls[request.url.path] % 2 == 0:
            value["tree"].append({"path": "other", "mode": "100644", "type": "blob", "sha": D})
        return value

    serve(monkeypatch, data, transform)
    with pytest.raises(policy.ReviewError, match="^observation_changed$"):
        run(args)
