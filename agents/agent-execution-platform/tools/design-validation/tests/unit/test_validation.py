"""Negative controls for actual validation boundaries, without runtime claims."""

import copy
import json
from datetime import datetime
from pathlib import Path

import pytest

from aep_design_validation.cli import main
from aep_design_validation.current import automation_due, select_model
from aep_design_validation.snapshot import DEPLOYMENT_MODULES, InvalidInput, Snapshot, pointer
from aep_design_validation.validation import CONTRACTS, Validator, fixture_inventory

ROOT = Path(__file__).resolve().parents[4]


@pytest.fixture(scope="module")
def original():
    return Snapshot(ROOT)


@pytest.fixture
def snapshot(original):
    result = copy.copy(original)
    result.data = original.data.copy()
    result.json = copy.deepcopy(original.json)
    return result


def change(snapshot, relative, mutate):
    name = CONTRACTS + relative
    value = copy.deepcopy(snapshot.json[name])
    mutate(value)
    snapshot.data[name] = (json.dumps(value, indent=2) + "\n").encode()
    snapshot.json[name] = value


def test_registered_fixture_inventory(original):
    actual = fixture_inventory(original)
    assert len(actual) == 27
    assert (
        sum(len(rows["case_ids"]) for groups in actual.values() for rows in groups.values()) == 3615
    )
    assert {
        "UploadAdmission-ready-artifact-valid",
        "UploadAdmission-ready-artifact-required",
        "UploadAdmission-ready-file-required",
        "UploadAdmission-unready-artifact-rejected",
    } <= set(actual["docs/contracts/fixtures/agent-authoring.json"]["/schemas"]["case_ids"])


@pytest.mark.parametrize(
    "reference",
    ["https://example.invalid/schema.json", "../../../../outside.json", "file:///tmp/schema.json"],
)
def test_nonlocal_references_rejected(snapshot, reference):
    change(snapshot, "schemas/domain.schema.json", lambda d: d.update({"$ref": reference}))
    with pytest.raises(InvalidInput):
        Validator(snapshot).structures()


def test_corrupt_local_pointer(snapshot):
    change(snapshot, "schemas/domain.schema.json", lambda d: d.update({"$ref": "#/$defs/Absent"}))
    with pytest.raises(KeyError):
        Validator(snapshot).structures()


@pytest.mark.parametrize(
    "mutation",
    ["missing-file", "missing-case", "missing-disconnected-case", "unknown-family", "new-file"],
)
def test_fixture_registry_fails_closed(snapshot, mutation):
    name = CONTRACTS + "fixtures/alignment.json"
    if mutation == "missing-file":
        del snapshot.json[name]
    elif mutation == "missing-case":
        snapshot.json[name]["fixtures"].pop()
    elif mutation == "missing-disconnected-case":
        rows = snapshot.json[CONTRACTS + "fixtures/domain.json"]["fixtures"]
        selected = "CredentialConnection-disconnected-never-enrolled-nebius-federated-oidc-v1"
        matches = [row for row in rows if row["name"] == selected]
        assert len(matches) == 1
        rows.remove(matches[0])
    elif mutation == "unknown-family":
        snapshot.json[name]["unexpected_cases"] = [{"name": "unknown", "expected_codes": []}]
    else:
        snapshot.json[CONTRACTS + "fixtures/new.json"] = {}
    validator = Validator(snapshot)
    validator.fixtures()
    assert any("Fixture registry differs" in e for e in validator.errors)


@pytest.mark.parametrize(
    "mutation", ["permission", "duplicate-owner", "delivery", "acceptance", "gate-owner"]
)
def test_catalog_negative_controls(snapshot, mutation):
    if mutation == "permission":

        def mutate(d):
            op = next(
                o
                for item in d["paths"].values()
                for o in item.values()
                if isinstance(o, dict) and "x-access-permissions" in o
            )
            op["x-access-permissions"].append("project.unregistered")

        change(snapshot, "openapi.json", mutate)
    elif mutation == "duplicate-owner":
        change(
            snapshot,
            "implementation.json",
            lambda d: d["packages"][1]["conformance_obligations"].append(
                d["packages"][0]["conformance_obligations"][0]
            ),
        )
    elif mutation == "delivery":
        change(
            snapshot, "implementation.json", lambda d: d["packages"][0].update(delivery="complete")
        )
    elif mutation == "acceptance":
        change(snapshot, "acceptance.json", lambda d: d["tests"][0].update(status="passed"))
    else:
        change(snapshot, "compatibility.json", lambda d: d["gates"][0].update(owner="unknown"))
    validator = Validator(snapshot)
    validator.catalogs()
    assert validator.errors


@pytest.mark.parametrize("mutation", ["old-state", "mandatory-nebius", "missing-bounds"])
def test_current_contract_negative_controls(snapshot, mutation):
    from aep_design_validation.current import validate_current

    def mutate(d):
        definitions = d["$defs"]
        if mutation == "old-state":
            definitions["AutomationRevision"]["properties"]["state"]["enum"].remove("expired")
        elif mutation == "mandatory-nebius":
            definitions["DeploymentProfile"]["properties"]["spec"]["required"].append(
                "nebius_workload_identity_bindings"
            )
        else:
            definitions["AutomationSettings"]["required"].remove("max_period_actions")

    change(snapshot, "schemas/domain.schema.json", mutate)
    validator = Validator(snapshot)
    validate_current(snapshot.load, validator.domain, validator.check)
    assert validator.errors


@pytest.mark.parametrize("remove_ingestion_guard", [False, True])
def test_credential_read_lookup_keeps_ingestion_guard(snapshot, remove_ingestion_guard):
    from aep_design_validation.predicates.human_access_validation import validate_human_access

    if remove_ingestion_guard:
        path = "/v1/tenants/{tenant_id}/access/identity-providers/{id}/credentials"
        change(snapshot, "openapi.json", lambda d: d["paths"][path]["post"].pop("x-idempotency"))
    validator = Validator(snapshot)
    validate_human_access(snapshot.load, validator.check, validator.domain)
    assert ("Human secret ingestion persistence" in validator.errors) == remove_ingestion_guard


@pytest.mark.parametrize("mutation", [None, "secret-field", "wrong-idempotency", "wrong-body"])
def test_catalog_metadata_command_keeps_secret_ingestion_checks(snapshot, mutation):
    from aep_design_validation.predicates.human_access_validation import validate_human_access

    path = (
        "/v1/tenants/{tenant_id}/projects/{application_project_id}"
        "/model-connections/{id}/credentials/catalog-checks"
    )
    if mutation == "secret-field":

        def mutate(document):
            document["$defs"]["ProjectModelCatalogCheck"]["properties"]["secret_value"] = {
                "type": "string",
                "writeOnly": True,
            }

        change(snapshot, "schemas/domain.schema.json", mutate)
    elif mutation == "wrong-idempotency":
        change(
            snapshot,
            "openapi.json",
            lambda d: d["paths"][path]["post"].update(
                {"x-idempotency": "CREDENTIAL-INGEST-METADATA-ONLY"}
            ),
        )
    elif mutation == "wrong-body":
        change(
            snapshot,
            "openapi.json",
            lambda d: d["paths"][path]["post"]["requestBody"]["content"]["application/json"].update(
                {"schema": {"type": "object"}}
            ),
        )
    validator = Validator(snapshot)
    validate_human_access(snapshot.load, validator.check, validator.domain)
    assert bool(validator.errors) == (mutation is not None)


def test_early_slot_and_ineligible_parent():
    time = datetime.fromisoformat
    assert not automation_due(
        time("2026-01-01T12:00:00+00:00"),
        time("2026-01-01T12:00:01+00:00"),
        time("2026-01-01T00:00:00+00:00"),
        time("2026-01-02T00:00:00+00:00"),
        60,
    )
    assert select_model(None, None, "invalid", None, {"invalid": True}, set()) == (
        None,
        None,
        False,
    )
    assert select_model(
        "invalid", None, "parent", "project", {"parent": True, "project": True}, {"parent"}
    ) == ("run", "invalid", False)


def test_snapshot_drift_and_symlink(tmp_path):
    root = tmp_path / "project"
    contracts = root / "docs/contracts"
    contracts.mkdir(parents=True)
    (contracts / "openapi.json").write_text("{}")
    for name, module in DEPLOYMENT_MODULES.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(Path(module.__file__).read_bytes())
    snapshot = Snapshot(root)
    (contracts / "openapi.json").write_text('{"changed":true}')
    with pytest.raises(InvalidInput, match="changed"):
        snapshot.unchanged()
    (contracts / "escape.json").symlink_to(tmp_path / "outside.json")
    with pytest.raises(InvalidInput, match="Symlink"):
        Snapshot(root)


def test_cli_invocation_and_unreadable_inputs(tmp_path):
    assert main(["--project-root", str(tmp_path)]) == 2
    with pytest.raises(SystemExit) as exit_info:
        main([])
    assert exit_info.value.code == 2


def test_whole_package_offline(original):
    # pytest-socket disables socket creation, including the OpenAPI dependency.
    report = Validator(original).run()
    assert report["status"] == "pass", report["errors"]
    assert report["counts"]["acceptance_cases"] == 605
    assert report["counts"]["runtime-plan-not-run_cases"] == 42


def test_registered_but_unimplemented_family(snapshot):
    from aep_design_validation.validation import REGISTRY

    name = CONTRACTS + "fixtures/platform.json"
    snapshot.json[name]["new_tests"] = [{"name": "unexecuted", "expected_codes": []}]
    snapshot.json[REGISTRY]["files"] = fixture_inventory(snapshot)
    validator = Validator(snapshot)
    validator.fixtures()
    assert any("No fixture runner" in e for e in validator.errors)


@pytest.mark.parametrize("mutation", ["file", "row"])
def test_missing_quality_definition(snapshot, mutation):
    name = next(n for n in snapshot.data if n.endswith("/evals/evals.json"))
    if mutation == "file":
        del snapshot.data[name]
    else:
        snapshot.json[name]["evals"].pop()
    validator = Validator(snapshot)
    validator.quality_definitions()
    assert any("Quality definition inventory differs" in e for e in validator.errors)


def test_bad_runtime_plan_reference(snapshot):
    name = CONTRACTS + "fixtures/design-alignment.json"
    snapshot.json[name]["semantic_test_plans"][0]["acceptance_id"] = "ABSENT-01"
    validator = Validator(snapshot)
    validator.fixtures()
    assert any("Unknown runtime-plan acceptance" in e for e in validator.errors)


@pytest.mark.parametrize("keyword", ["$ref", "$dynamicRef"])
def test_predicate_schema_never_retrieves_remote(keyword, monkeypatch):
    import urllib.request

    from aep_design_validation.schemas import validator

    calls = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: calls.append(a))
    with pytest.raises(Exception, match="Unresolvable"):
        validator({keyword: "https://remote.invalid/schema.json"}).validate({})
    assert not calls


def test_generic_workload_inventory():
    from aep_design_validation.predicates.workload_identity_validation import (
        generic_inventory_errors,
    )

    binding = {"binding_id": "binding", "purpose": "read"}
    service = {
        "workload_identity_binding_id": "binding",
        "capability_profile_id": "nebius-iam-v1",
        "kind": "site",
        "secret_refs": [],
    }
    assert generic_inventory_errors([binding], [service]) == []
    assert generic_inventory_errors([], [service]) == ["WI_UNKNOWN_BINDING"]
    assert generic_inventory_errors([binding, binding], [service]) == ["WI_DUPLICATE_BINDING"]
    assert generic_inventory_errors([dict(binding, purpose="effects")], [service]) == ["WI_PURPOSE"]


def test_unknown_valid_convention_family(snapshot):
    name = CONTRACTS + "fixtures/platform.json"
    before = fixture_inventory(snapshot)
    snapshot.json[name]["new_tests"] = [
        {"name": "unexecuted", "definition": "GraphPredicate", "value": {}, "valid": False}
    ]
    assert fixture_inventory(snapshot) != before


def test_both_reference_keywords_checked(snapshot):
    change(
        snapshot,
        "schemas/domain.schema.json",
        lambda d: d.update({"$ref": "#", "$dynamicRef": "https://remote.invalid/schema.json"}),
    )
    with pytest.raises(InvalidInput, match="Nonlocal"):
        Validator(snapshot).structures()


def test_failed_invocation_replaces_stale_success_report(tmp_path):
    output = tmp_path / "evidence.json"
    output.write_text('{"status":"pass"}')
    assert main(["--project-root", str(tmp_path / "absent"), "--json-output", str(output)]) == 2
    assert json.loads(output.read_text())["status"] == "fail"


def test_toc_covers_nested_headings(snapshot):
    name = "docs/contracts/system-design.md"
    text = snapshot.data[name].decode()
    start = (
        text.index("## Table of Contents")
        if "## Table of Contents" in text
        else text.index("## Contents")
    )
    end = text.index("\n## ", start + 3)
    toc = text[start:end]
    lines = toc.splitlines()
    nested = next(line for line in lines if line.startswith("  ") and "](" in line)
    snapshot.data[name] = text.replace(nested + "\n", "", 1).encode()
    validator = Validator(snapshot)
    validator.navigation()
    assert any("TOC differs" in error for error in validator.errors)


@pytest.mark.parametrize("token", ["-1", "01", "+1", " 1", "١", "-"])
def test_array_pointer_rejects_noncanonical_indices(token):
    with pytest.raises(InvalidInput):
        pointer(["zero", "one"], "/" + token)


@pytest.mark.parametrize("token", ["~", "~2", "bad~escape"])
def test_pointer_rejects_invalid_escapes(token):
    with pytest.raises(InvalidInput):
        pointer({token: True}, "/" + token)


def test_pointer_preserves_valid_object_keys_and_escapes():
    assert pointer({"01": {"~/": ["zero", "one"]}}, "/01/~0~1/1") == "one"


@pytest.mark.parametrize("registered", [False, True])
def test_nested_fixture_containers_fail_closed(snapshot, registered):
    from aep_design_validation.validation import REGISTRY

    name = CONTRACTS + "fixtures/platform.json"
    snapshot.json[name]["admission"]["new/groups"] = [
        {"cases": [{"name": "unexecuted", "expected_codes": ["NEVER"]}]}
    ]
    inventory = fixture_inventory(snapshot)
    assert "/admission/new~1groups/0/cases" in inventory[name]
    if registered:
        snapshot.json[REGISTRY]["files"] = inventory
    validator = Validator(snapshot)
    validator.fixtures()
    expected = "No fixture runner" if registered else "Fixture registry differs"
    assert any(expected in error for error in validator.errors)


@pytest.mark.parametrize("collision", ["canonical", "alias", "nested"])
def test_schema_identity_collision_rejected(snapshot, collision):
    source = CONTRACTS + "schemas/domain.schema.json"
    alias = "https://local.invalid/" + source
    if collision == "alias":
        alias = snapshot.json[source]["$id"]
    probe = {"$id": alias, "$defs": {"AutomationRevision": True}}
    if collision == "nested":
        probe = {"$defs": {"shadow": probe}}
    snapshot.json["tools/design-validation/probe.json"] = probe
    with pytest.raises(InvalidInput, match="Schema URI collision"):
        Validator(snapshot)


@pytest.mark.parametrize(
    "mutation",
    ["active-hash", "tool-hash", "canonical-hash", "missing-tool", "missing-active", "duplicate"],
)
def test_stale_or_incomplete_provenance_rejected(snapshot, mutation):
    provenance = snapshot.json["docs/reports/design-closure-2026-11-25/provenance.json"]
    if mutation == "active-hash":
        provenance["files"][0]["active_sha256"] = "0" * 64
    elif mutation == "tool-hash":
        provenance["tooling"]["files"][0]["sha256"] = "0" * 64
    elif mutation == "canonical-hash":
        provenance["canonical_pair"]["docs/design.md"] = "0" * 64
    elif mutation == "missing-tool":
        provenance["tooling"]["files"].pop()
    elif mutation == "missing-active":
        provenance["files"].pop()
    else:
        provenance["files"].append(provenance["files"][0].copy())
    validator = Validator(snapshot)
    validator.provenance()
    assert any("provenance" in error.lower() for error in validator.errors)


@pytest.mark.parametrize("family", ["tool_setup_receipt_cases", "workspace_binding_cases"])
def test_authoring_new_family_negative_controls(snapshot, family):
    from aep_design_validation.predicates.authoring_validation import validate_authoring

    def mutate(fixtures):
        positive = fixtures[family][0]
        if family == "tool_setup_receipt_cases":
            positive["base"]["permissions"] = []
        else:
            positive["objects"]["bindings"][0]["execution"]["capability_binding_id"] = "other"

    change(snapshot, "fixtures/agent-authoring.json", mutate)
    validator = Validator(snapshot)
    validate_authoring(snapshot.load, validator.domain, validator.check)
    expected = "Tool setup receipt" if family == "tool_setup_receipt_cases" else "Workspace binding"
    assert any(expected in error for error in validator.errors)


def test_authoring_new_collections_execute(original):
    from aep_design_validation.family_runners import SUPPORTED
    from aep_design_validation.predicates.authoring_validation import validate_authoring

    validator = Validator(original)
    validate_authoring(original.load, validator.domain, validator.check)
    assert not validator.errors
    inventory = fixture_inventory(original)[CONTRACTS + "fixtures/agent-authoring.json"]
    for family, count in [("/tool_setup_receipt_cases", 10), ("/workspace_binding_cases", 32)]:
        assert inventory[family]["classification"] == "synthetic-predicate-or-hybrid"
        assert inventory[family]["runner"] == "agent-authoring"
        assert len(inventory[family]["case_ids"]) == count
        assert SUPPORTED[CONTRACTS + "fixtures/agent-authoring.json"][family] == "agent-authoring"


def test_setup_receipt_digest_scope_and_detached_replay(original):
    import hashlib

    from aep_design_validation.predicates.authoring_validation import save_tool_setup_command

    context = copy.deepcopy(
        original.load("fixtures/agent-authoring.json")["tool_setup_receipt_cases"][0]["base"]
    )
    empty = {"setup": None, "receipts": {}}
    status, result, store = save_tool_setup_command(store=empty, **context)
    assert status == "saved" and empty == {"setup": None, "receipts": {}}
    identity = (
        "tenant-a",
        "principal-a",
        "save_agent_tool_setup",
        "project-a",
        "agent-a",
        "synthetic-retry-key-a",
    )
    content = {
        "operation": "save_agent_tool_setup",
        "target": {
            "tenant_id": "tenant-a",
            "application_project_id": "project-a",
            "agent_definition_id": "agent-a",
        },
        "body": context["request"],
    }
    expected = hashlib.sha256(
        json.dumps(
            content, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode()
    ).hexdigest()
    assert set(store["receipts"]) == {identity}
    assert store["receipts"][identity] == {"digest": expected, "result": result}
    context["request"] = dict(reversed(list(context["request"].items())))
    status, replay, unchanged = save_tool_setup_command(store=store, **context)
    assert status == "replay" and replay == result and unchanged == store
    replay["context"]["candidate_digest"] = "b" * 64
    assert store["receipts"][identity]["result"] == result
    assert store["setup"] == result


@pytest.mark.parametrize(
    "field",
    ["tenant_id", "principal_id", "application_project_id", "agent_definition_id", "operation"],
)
def test_setup_receipts_do_not_cross_authorized_scope(original, field):
    from aep_design_validation.predicates.authoring_validation import save_tool_setup_command

    context = copy.deepcopy(
        original.load("fixtures/agent-authoring.json")["tool_setup_receipt_cases"][0]["base"]
    )
    _, first, store = save_tool_setup_command(store={"setup": None, "receipts": {}}, **context)
    store["setup"] = None  # A separately authorized singleton, not the first owner's record.
    if field == "operation":
        identity, receipt = store["receipts"].popitem()
        store["receipts"][(*identity[:2], "other_operation", *identity[3:])] = receipt
    else:
        context["scope"][field] += "-other"
        if field in context["agent"]:
            context["agent"][field] = context["scope"][field]
        if field == "agent_definition_id":
            context["request"]["context"][field] = context["scope"][field]
    before = copy.deepcopy(store)
    status, result, updated = save_tool_setup_command(store=store, **context)
    assert status == "saved" and len(updated["receipts"]) == 2
    assert store == before and first is not result


@pytest.mark.parametrize("denial", ["permission", "principal", "tenant", "project", "agent-owner"])
def test_setup_authority_precedes_receipt_lookup(original, denial):
    from aep_design_validation.predicates.authoring_validation import save_tool_setup_command

    class NoLookup(dict):
        def get(self, *args, **kwargs):
            pytest.fail("receipt accessed before current authority")

    context = copy.deepcopy(
        original.load("fixtures/agent-authoring.json")["tool_setup_receipt_cases"][0]["base"]
    )
    _, _, store = save_tool_setup_command(store={"setup": None, "receipts": {}}, **context)
    store["receipts"] = NoLookup(store["receipts"])
    if denial == "permission":
        context["permissions"] = []
    elif denial == "agent-owner":
        context["agent"]["application_project_id"] = "foreign"
    else:
        context["scope"][
            {
                "principal": "principal_id",
                "tenant": "tenant_id",
                "project": "application_project_id",
            }[denial]
        ] = "foreign"
    before = copy.deepcopy(store)
    status, result, unchanged = save_tool_setup_command(store=store, **context)
    assert status == "forbidden" and result is None and unchanged == before and store == before


def test_workspace_join_negatives_are_schema_valid(original):
    from aep_design_validation.predicates.authoring_validation import workspace_binding_errors
    from aep_design_validation.schemas import validator

    rows = original.load("fixtures/agent-authoring.json")["workspace_binding_cases"]
    domain = original.load("schemas/domain.schema.json")
    for case in rows:
        objects = copy.deepcopy(rows[0]["objects"])
        for mutation in case["mutations"]:
            parent = objects
            for part in mutation["path"][:-1]:
                parent = parent[part]
            parent[mutation["path"][-1]] = copy.deepcopy(mutation["value"])
        for bundle in objects["bindings"]:
            for key, definition in [
                ("attachment", "WorkspaceAgentAttachment"),
                ("capability", "WorkspaceCapabilityBinding"),
                ("execution", "WorkspaceExecutionBinding"),
            ]:
                validator({"$defs": domain["$defs"], "$ref": "#/$defs/" + definition}).validate(
                    bundle[key]
                )
        before = copy.deepcopy(objects)
        assert workspace_binding_errors(objects, domain) == case["errors"], case["name"]
        assert objects == before
    first, second = rows[0]["objects"]["bindings"]
    assert first["attachment"]["agent_definition_id"] == second["attachment"]["agent_definition_id"]
    assert first["capability"]["effective_capabilities"][0]["installation_id"] == "tool-a"
    assert second["capability"]["effective_capabilities"][0]["installation_id"] == "tool-b"
