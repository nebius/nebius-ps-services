"""PC-01 contract parity against independent frozen shape expectations.

This executes the actual Python validator and a private Vite build of the actual
TypeScript validator. It proves JSON contract shape only: no authority, provider,
policy publication, serializer, paid dispatch or accounting qualification.
The outer validation driver owns the process group and TMPDIR. These children
never detach, install dependencies, open a server or change source/config files.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
FRONTEND = PROJECT / "frontend"
CORPUS_PATH = PROJECT / "tests/fixtures/prompt_cache_contracts.json"
CORPUS_SHA256 = "80650873639d44d187c31746c89fe64a052443337c45b70a738f8b35545bfa8e"
MAX_REPORT_BYTES = 2 * 1024 * 1024
CACHE_NAMES = (
    "CacheWriteUsage",
    "ModelUsage",
    "PromptCacheCapabilities",
    "PromptCacheChoice",
    "PromptCacheOption",
    "PromptCacheOptionsView",
    "PromptCachePolicy",
    "ResolvedPromptCache",
    "ServiceModelBinding",
    "ServiceModelCacheAdmission",
)
FOUNDATION_ROOTS = (
    "RunEvent",
    "SessionView",
    "AccessProject",
    "AccessProjectPage",
    "AccessProjectLifecycleCommand",
    "ProjectProvisioningReceipt",
    "ModelConnection",
    "ModelConnectionPage",
    "ModelConnectionCreate",
    "ModelConnectionRevision",
    "FederationConnection",
    "FederationConnectionPage",
    "FederationDraftCommand",
    "FederationCredentialSubmission",
    "FederationCredentialMetadata",
    "AccessRevisionCommand",
    "AccessGroup",
    "AccessGroupCreate",
    "AccessGroupUpdate",
    "AccessGroupPage",
    "AccessRole",
    "AccessRolePage",
    "AccessRoleCreate",
    "AccessRoleUpdate",
    "AccessRoleAssignment",
    "AccessRoleAssignmentCreate",
    "AccessRoleAssignmentPage",
    "AccessMutationReceipt",
    "AccessMembershipPage",
    "AccessMembershipCommand",
    "ProjectMemberCandidatePage",
    "CloudWorkspace",
    "CloudWorkspaceCreate",
    "CloudWorkspacePage",
    "WorkspaceMembership",
    "WorkspaceCapabilitySelection",
    "WorkspaceLifecycleCommand",
    "WorkOperation",
    "UploadAdmissionCreate",
    "ExtensionUploadReceipt",
    "ExtensionPackage",
    "ExtensionInstallRequest",
    "FoundationInstallRequest",
    "ExtensionInstallation",
    "ExtensionInstallationPage",
    "ExtensionScopeView",
    "ExtensionLifecycleCommand",
    "ExtensionRevisionCommand",
    "ExtensionQualificationEvidence",
    "UploadAdmission",
    "UploadComplete",
    "WorkspaceRevisionCreate",
    "WorkspaceRevision",
    "WorkspaceFilePage",
    "SpecificationRevisionCreate",
    "SpecificationRevision",
    "SpecificationRevisionPage",
    "SpecificationReadinessPreview",
    "SpecificationReadinessAssessmentCreate",
    "SpecificationReadinessAssessment",
    "SpecificationAccept",
    "FederationTestStart",
    "FederationActivate",
    "PlatformFederationActivate",
    "ModelConnectionOperation",
    "ModelConnectionCommand",
    "ProjectModelCredentialSubmission",
    "ProjectModelCatalogCheck",
    "AgentAuthoringOptions",
    "ProjectModelConfiguration",
    "ProjectModelConfigurationPage",
    "ProjectModelConfigurationCreate",
    "ProjectModelConfigurationRevision",
    "ProjectModelConfigurationCommand",
    "ProjectModelOperation",
    "NativeIntegrationProfile",
    "NativeIntegrationProfileCreate",
    "NativeIntegrationProfileRevision",
    "NativeIntegrationProfilePage",
    "NativeResourceCommand",
    "AdminOperation",
    "IntegrationIdentityRequest",
    "IntegrationIdentity",
    "IntegrationIdentityPage",
    "ConnectionCreate",
    "CredentialConnection",
    "CredentialConnectionPage",
    "ConnectionCommand",
    "RepositoryResolveRequest",
    "RepositoryResolveResponse",
    "RunRepositorySelection",
    "RepositoryManifest",
    "RepositoryCheckout",
    "TaskAssignment",
    "RepositoryTaskResult",
    "RepositoryIntegration",
    "CaseControl",
    "CancellationReceipt",
    "AgentToolSetupWrite",
    "AgentToolSetupRecord",
)
# Accepted specialist foundation roots share the generated browser artifact.
# Keep an independent explicit inventory, rather than reading the generator's list.
SPECIALIST_ROOTS = (
    "AgentSettings",
    "AgentDefinitionCreate",
    "AgentDefinitionRevision",
    "AgentDefinitionCommand",
    "AgentDefinition",
    "AgentDefinitionPage",
    "AgentProfileReference",
    "AgentProfile",
    "AgentProfilePage",
    "RequestedModelBinding",
    "ResolvedModelBinding",
    "ModelBindingReference",
    "SpecialistAssessment",
    "DecisionTaskInput",
    "DecisionTaskResult",
    "TroubleshootingTaskInput",
    "TroubleshootingTaskResult",
    "JudgeTaskInput",
    "JudgeTaskResult",
    "WorkspaceAgentAttachmentCreate",
    "WorkspaceAgentAttachmentUpdate",
    "WorkspaceAgentAttachment",
    "WorkspaceAgentAttachmentPage",
    "RunCreate",
    "RunExecutionSnapshot",
    "TaskLaunch",
    "TaskResult",
    "CaseCreate",
    "CaseMessage",
    "Case",
    "CommandReceipt",
)
ENCLOSING_FIELDS = (
    ("ModelProfile", "cache_capabilities", "PromptCacheCapabilities", False),
    ("ModelProfile", "service_cache_policy", "PromptCachePolicy", True),
    ("ModelReceipt", "usage", "ModelUsage", False),
    ("ServiceModelRequest", "binding", "ServiceModelBinding", False),
    ("PreparedModelInput", "caching", "ResolvedPromptCache", True),
    ("ProjectModelSettings", "cache_policy", "PromptCachePolicy", True),
    ("ProjectModelConfiguration", "cache_options", "PromptCacheOptionsView", False),
    ("ModelSelection", "caching", "PromptCacheChoice", True),
    ("ModelCatalogEntry", "cache_capabilities", "PromptCacheCapabilities", False),
    ("ResolvedModelSelection", "caching", "ResolvedPromptCache", True),
)


def _corpus():
    content = CORPUS_PATH.read_bytes()
    assert hashlib.sha256(content).hexdigest() == CORPUS_SHA256
    value = json.loads(content)
    assert value["definitions"] == list(CACHE_NAMES)
    cases = value["shape_cases"]
    assert len(cases) == 174 and sum(row["accepted"] is True for row in cases) == 29
    assert len({row["id"] for row in cases}) == 174
    return value


SHAPE_CASES = _corpus()["shape_cases"]


def _json(value):
    """Compare the complete JSON tree, including null and boolean/number types."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _schema(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _references(value):
    if isinstance(value, dict):
        if "$ref" in value:
            reference = value["$ref"]
            assert isinstance(reference, str) and reference.startswith("#/$defs/")
            yield reference.removeprefix("#/$defs/")
        for child in value.values():
            yield from _references(child)
    elif isinstance(value, list):
        for child in value:
            yield from _references(child)


def _closure(definitions, roots):
    found = set()
    pending = list(roots)
    while pending:
        name = pending.pop()
        if name in found:
            continue
        assert name in definitions, f"missing canonical definition: {name}"
        found.add(name)
        pending.extend(_references(definitions[name]))
    return found


def _source_manifest(*, require_writable=False):
    # Observe the complete relevant source trees plus their configuration, not
    # node_modules, bytecode, build output or unrelated repository contents.
    directories = [PROJECT / "src/ai_support", FRONTEND / "src", FRONTEND / "tools"]
    entries = {FRONTEND}
    for directory in directories:
        for root, children, files in os.walk(directory, followlinks=False):
            children[:] = sorted(set(children) - {"node_modules", "__pycache__", ".cache"})
            entries.add(Path(root))
            entries.update(Path(root) / name for name in children + files)
    entries.update(path for path in FRONTEND.iterdir() if path.is_file())
    entries.update(
        {
            CORPUS_PATH,
            PROJECT / "docs/contracts/schemas/domain.schema.json",
            PROJECT / "docs/contracts/openapi.json",
            PROJECT / "pyproject.toml",
            PROJECT / "uv.lock",
        }
    )
    manifest = {}
    for path in sorted(entries):
        mode = path.lstat().st_mode
        relative = str(path.relative_to(PROJECT))
        if stat.S_ISLNK(mode):
            record = ("symlink", stat.S_IMODE(mode), os.readlink(path))
        elif stat.S_ISDIR(mode):
            record = ("directory", stat.S_IMODE(mode))
            if require_writable:
                assert mode & stat.S_IWUSR and os.access(path, os.W_OK | os.X_OK), relative
        else:
            assert stat.S_ISREG(mode), f"unexpected source entry kind: {relative}"
            record = ("file", stat.S_IMODE(mode), hashlib.sha256(path.read_bytes()).hexdigest())
            if require_writable:
                assert mode & stat.S_IWUSR and os.access(path, os.W_OK), relative
        manifest[relative] = record
    return manifest


def _protected(path, content):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(content)


def _owned_node(arguments, directory):
    node = shutil.which("node")
    assert node is not None, "locked Node runtime was not materialized by the validation owner"
    environment = {
        key: os.environ[key]
        for key in ("PATH", "LANG", "LC_ALL", "TZ", "TMPDIR")
        if key in os.environ
    }
    environment.update({"TMPDIR": str(directory), "NODE_ENV": "test"})
    # No new process group: outer cancellation must reach Node and every native
    # tool descendant even if the pytest process has already stopped. Healthy
    # work has no generic deadline; only cancellation cleanup has finite grace.
    process = subprocess.Popen(
        [node, *map(str, arguments)],
        cwd=FRONTEND,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        result = process.wait()
        assert result == 0, "TypeScript parity bridge or typecheck failed; no acceptance inferred"
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=1)


BRIDGE = r"""
import { readFile, writeFile, stat } from "node:fs/promises";
import { createHash } from "node:crypto";
import { createRequire } from "node:module";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { isDeepStrictEqual } from "node:util";

const [project, corpusPath, outputPath, expectedHash] = process.argv.slice(2);
const directory = path.dirname(outputPath);
const frontend = path.join(project, "frontend");
const require = createRequire(path.join(frontend, "package.json"));
const bytes = await readFile(corpusPath);
if (createHash("sha256").update(bytes).digest("hex") !== expectedHash) {
  throw new Error("Frozen corpus identity mismatch");
}
const corpus = JSON.parse(bytes.toString("utf8"));
const { build, version } = await import(pathToFileURL(require.resolve("vite")).href);
if (version !== "8.3.8") throw new Error("Unexpected locked Vite version");
await build({
  configFile: false,
  envDir: false,
  root: frontend,
  publicDir: false,
  cacheDir: path.join(directory, "vite-cache"),
  logLevel: "silent",
  build: {
    outDir: path.join(directory, "bundle"),
    emptyOutDir: false,
    copyPublicDir: false,
    minify: false,
    sourcemap: false,
    reportCompressedSize: false,
    lib: {
      entry: path.join(frontend, "src/lib/prompt-cache-contracts.ts"),
      formats: ["cjs"],
      fileName: () => "cache-validator.cjs",
    },
  },
});
const bundlePath = path.join(directory, "bundle/cache-validator.cjs");
if ((await stat(bundlePath)).size > 16 * 1024 * 1024) {
  throw new Error("Unexpected bridge bundle size");
}
const { validateCacheContract } = require(bundlePath);
if (typeof validateCacheContract !== "function") {
  throw new Error("Missing actual client validator export");
}
const rows = [];
for (const fixture of corpus.shape_cases) {
  const input = structuredClone(fixture.value);
  const before = structuredClone(input);
  let result;
  let accepted;
  try {
    result = validateCacheContract(fixture.definition, input);
    accepted = true;
  } catch (error) {
    // Import/build/export failures occur outside this catch. Client validation
    // uses ordinary Error, independently tested against positive and negative
    // corpus decisions; messages never enter this bridge's report.
    if (!(error instanceof Error)) throw error;
    accepted = false;
  }
  const row = {
    id: fixture.id,
    accepted,
    input_unchanged: isDeepStrictEqual(input, before),
  };
  if (accepted) {
    row.detached = result !== input;
    row.value_matches_input = isDeepStrictEqual(result, before);
    row.value = result;
    row.roundtrip = JSON.parse(JSON.stringify(result));
  }
  rows.push(row);
}
const report = JSON.stringify({ corpus_sha256: expectedHash, rows });
if (Buffer.byteLength(report) > 2 * 1024 * 1024) {
  throw new Error("Bridge result exceeds bound");
}
await writeFile(outputPath, report, { encoding: "utf8", mode: 0o600, flag: "wx" });
"""


@pytest.fixture(scope="module")
def client_results():
    # Resolve the missing product interface during setup, never at collection.
    assert (FRONTEND / "src/lib/prompt-cache-contracts.ts").is_file(), (
        "Missing product interface: frontend/src/lib/prompt-cache-contracts.ts"
    )
    # The driver materializes a writable disposable project. File permissions
    # must not manufacture successful evidence of product source stability.
    before = _source_manifest(require_writable=True)
    with tempfile.TemporaryDirectory(prefix="aep-cache-parity-") as temporary:
        directory = Path(temporary)
        directory.chmod(0o700)
        bridge = directory / "bridge.mjs"
        output = directory / "result.json"
        _protected(bridge, BRIDGE)
        try:
            _owned_node([bridge, PROJECT, CORPUS_PATH, output, CORPUS_SHA256], directory)
            assert output.is_file() and output.stat().st_size <= MAX_REPORT_BYTES
            report = _schema(output)
            assert report["corpus_sha256"] == CORPUS_SHA256
            rows = report["rows"]
            assert len(rows) == len(SHAPE_CASES)
            assert [row["id"] for row in rows] == [row["id"] for row in SHAPE_CASES]
            yield {row["id"]: row for row in rows}
        finally:
            assert _source_manifest() == before, "parity bridge changed source/config files"
    assert not directory.exists(), "owned parity bridge directory was not removed"


@pytest.mark.parametrize("fixture", SHAPE_CASES, ids=[row["id"] for row in SHAPE_CASES])
def test_python_and_typescript_match_each_independent_shape_expectation(fixture, client_results):
    from ai_support.prompt_cache_contracts import validate_cache_contract

    expected = fixture["accepted"]
    value = copy.deepcopy(fixture["value"])
    before = _json(value)
    try:
        server_value = validate_cache_contract(fixture["definition"], value)
    except ValueError:
        server_accepted = False
    else:
        server_accepted = True
    assert server_accepted is expected, (
        "Python decision differs from independent corpus expectation"
    )
    assert _json(value) == before, "Python validator mutated its input"
    client = client_results[fixture["id"]]
    assert client["accepted"] is expected, (
        "TypeScript decision differs from independent corpus expectation"
    )
    assert client["input_unchanged"] is True
    if expected:
        assert isinstance(server_value, dict) and server_value is not value
        assert _json(server_value) == before
        assert _json(json.loads(json.dumps(server_value, allow_nan=False))) == before
        assert client["detached"] is True and client["value_matches_input"] is True
        assert _json(client["value"]) == before
        assert _json(client["roundtrip"]) == before
        assert _json(server_value) == _json(client["value"])


def test_runtime_schema_closure_matches_canonical_ten_roots_and_foundation():
    canonical = _schema(PROJECT / "docs/contracts/schemas/domain.schema.json")
    packaged = _schema(PROJECT / "src/ai_support/data/schemas/domain.schema.json")
    runtime = _schema(FRONTEND / "src/lib/generated/runtime.schema.json")
    roots = set(CACHE_NAMES) - {"ServiceModelBinding"}
    assert _closure(canonical["$defs"], roots) == set(CACHE_NAMES)
    expected = _closure(
        canonical["$defs"], set(CACHE_NAMES) | set(FOUNDATION_ROOTS) | set(SPECIALIST_ROOTS)
    )
    assert _closure(canonical["$defs"], {"CaseMessage"}) == {"CaseMessage"}
    assert len(expected) == 208
    # Add independently reviewed browser controls, never the DeploymentProfile
    # graph. Keep the full deployment inventory under server parity checks.
    controls = _closure(
        canonical["$defs"],
        {
            "AgentInvocationView",
            "CaseJiraCandidate",
            "CaseJiraOperation",
            "CaseJiraQualification",
            "CaseJiraQualificationHead",
            "ActionTemplate",
            "MandatoryDutyAssignmentCommand",
            "MandatoryDutyAssignmentReceipt",
            "MandatoryDutyPolicyCommand",
            "MandatoryDutyPolicyDefinition",
            "MandatoryDutyPolicyView",
        },
    )
    assert len(controls - expected) == 29
    expected |= controls
    run_work = _closure(canonical["$defs"], {"RunPage", "TaskGroupPage", "TaskViewPage"})
    assert run_work - expected == {
        "Run",
        "RunPage",
        "TaskGroup",
        "TaskGroupPage",
        "TaskView",
        "TaskViewPage",
    }
    expected |= run_work
    assert len(expected) == 243
    private = _closure(canonical["$defs"], {"DeploymentProfile"}) - expected
    assert len(private) == 60
    assert {"ProjectModelDraftSourcePins", "ProjectModelPublication"} <= private
    assert not private.intersection(runtime["$defs"])
    for name in private:
        assert _json(packaged["$defs"][name]) == _json(canonical["$defs"][name]), name
    assert set(runtime) == {"$schema", "$defs"}
    assert runtime["$schema"] == canonical["$schema"] == packaged["$schema"]
    assert set(runtime["$defs"]) == expected
    for name in expected:
        assert _json(runtime["$defs"][name]) == _json(canonical["$defs"][name]), name
        assert _json(packaged["$defs"][name]) == _json(canonical["$defs"][name]), name


def test_enclosing_contract_fields_and_model_receipt_usage_remain_canonical():
    canonical = _schema(PROJECT / "docs/contracts/schemas/domain.schema.json")["$defs"]
    packaged = _schema(PROJECT / "src/ai_support/data/schemas/domain.schema.json")["$defs"]
    for enclosing, field, target, nullable in ENCLOSING_FIELDS:
        reference = {"$ref": "#/$defs/" + target}
        expected = {"anyOf": [reference, {"type": "null"}]} if nullable else reference
        for definitions in (canonical, packaged):
            assert field in definitions[enclosing]["required"], (enclosing, field)
            assert _json(definitions[enclosing]["properties"][field]) == _json(expected)
    for definitions in (canonical, packaged):
        receipt = definitions["ModelReceipt"]
        assert "usage_tokens" not in receipt["properties"]
        assert "usage_tokens" not in receipt["required"]
        assert receipt["additionalProperties"] is False


def test_typescript_enclosing_types_and_receipt_usage_match_canonical_contract():
    # ModelProfile and PreparedModelInput are canonical-only enclosers today;
    # this test adds no frontend root or public OpenAPI route for either.
    generated = [
        row for row in ENCLOSING_FIELDS if row[0] not in {"ModelProfile", "PreparedModelInput"}
    ]
    assert len(generated) == 7
    source = [
        "import type { components } from "
        + json.dumps(str(FRONTEND / "src/lib/generated/api.ts"))
        + ";",
        'type C = components["schemas"];',
        "type Equal<A, B> = (<T>() => T extends A ? 1 : 2) extends (<T>() => T extends B ? 1 : 2) ? true : false;",
        "type Assert<T extends true> = T;",
        "type NotAny<T> = 0 extends (1 & T) ? false : true;",
    ]
    for index, (enclosing, field, target, nullable) in enumerate(generated):
        actual = f'C["{enclosing}"]["{field}"]'
        expected = f'C["{target}"]' + (" | null" if nullable else "")
        source.extend(
            [
                f"type Field{index} = Assert<Equal<{actual}, {expected}>>;",
                f"type Typed{index} = Assert<NotAny<{actual}>>;",
                f'type Required{index} = Assert<Equal<{{}} extends Pick<C["{enclosing}"], "{field}"> ? false : true, true>>;',
            ]
        )
    source.append(
        'type NoLegacyUsage = Assert<Equal<Extract<"usage_tokens", keyof C["ModelReceipt"]>, never>>;'
    )
    before = _source_manifest(require_writable=True)
    with tempfile.TemporaryDirectory(prefix="aep-cache-type-parity-") as temporary:
        directory = Path(temporary)
        directory.chmod(0o700)
        source_path = directory / "enclosing-types.ts"
        config = directory / "tsconfig.json"
        _protected(source_path, "\n".join(source) + "\n")
        _protected(
            config,
            json.dumps(
                {
                    "compilerOptions": {
                        "strict": True,
                        "noEmit": True,
                        "skipLibCheck": True,
                        "target": "ES2022",
                        "module": "ESNext",
                        "moduleResolution": "bundler",
                        "allowImportingTsExtensions": True,
                        "types": [],
                        "incremental": False,
                    },
                    "files": [str(source_path)],
                }
            ),
        )
        try:
            tsc = FRONTEND / "node_modules/typescript/bin/tsc"
            assert tsc.is_file(), "locked TypeScript was not materialized by validation owner"
            _owned_node([tsc, "--project", config, "--pretty", "false"], directory)
        finally:
            assert _source_manifest() == before, "parity typecheck changed source/config files"
    assert not directory.exists(), "owned typecheck directory was not removed"
