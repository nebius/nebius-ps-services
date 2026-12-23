# Nebius infrastructure skill

## Using this skill

From the selected Nebius project context, ask `$nebius` about the specific service,
region and operation. Use the documented limits and observed project state when choosing
the next action.

One reusable skill for designing, building and inspecting Nebius infrastructure. Start with
[SKILL.md](SKILL.md), then load the relevant category; the
[service catalog](references/service-catalog.md) distinguishes practical assets,
guidance and integration-only coverage, with official sources and review dates.

## Categories

| Category | Coverage |
| --- | --- |
| [Compute](references/compute.md) | CPU/GPU VMs, images, lifecycle, managed Kubernetes, node groups, versions, quotas and GPU/RDMA readiness |
| [Storage](references/storage.md) | Persistent disks, snapshots, filesystems/CSI, S3 buckets and objects, registry, PostgreSQL and backups |
| [Networking](references/networking.md) | VPC pools/subnets, allocations, routes, security groups, DNS, NAT, VPN and Tunnels |
| [Observability](references/observability.md) | Metrics/logs/traces, agents, dashboards/alerts, delivery checks and Audit Logs concepts |
| [IAM](references/iam.md) | Projects, service accounts, dedicated groups/permits, credentials, federation, KMS and SecretStash metadata |
| [Workload identity](references/kubernetes-workload-identity.md) | SDK-first Kubernetes OIDC trust, projected JWT renewal, direct SecretStash and optional ESO |
| [API/SDK](references/api-sdk.md) | Python-first SDK, CLI, REST/gRPC/S3, auth, complete pagination, deadlines and operation reconciliation |

Soperator, Serverless AI and MLflow have
[integration guidance](references/ai-service-integration.md). Terraform, Helm,
cxcli and vpngw retain their lifecycle ownership. The assets have no dependency
on those projects. The [adoption ledger](references/adoption-patterns.md)
records the generic patterns and preserved safety contracts.

## Design-only guidance

Documentation lookup prefers `nebiusDocs` tools available in the current session,
then Tavily retrieval of official pages, then disclosed official-web fallback.
Cite the relevant source pages. The
[documentation workflow](references/documentation.md) keeps setup with its
native configuration owner, feedback behind an explicit request, and public
documentation separate from live project evidence.

Use `$nebius` directly for provider-specific design advice or as a scoped adviser
inside `$design`. The design-only path reads matching references and returns
provider constraints, service options, integration prerequisites, lifecycle
owners, sources, assumptions and later validation needs. It applies even when
Nebius is fixed. Documentation-based planning does not require credentials,
resource IDs, inventory or provisioning preflight, and authorizes no cloud
changes. Unknown capacity, quota, region availability and compatibility remain
explicit validation needs. AI and application stack selection stay with their
specialists; the active design owner integrates the result.

## Use the inspectors

Python 3.10+ is required; the offline validation baseline is Python 3.12 and
`nebius==0.6.7`. Use an environment with the pinned SDK installed and configured
credentials. Helpers do not install dependencies, log in, repair auth or change
profiles. Explicit `--profile` or `--config-file` prevents ambient auth selectors
from overriding that selection. All resource scope is explicit.

From this skill directory:

```bash
python scripts/inspect_compute.py --project-id <project-id> --profile <profile> --json
python scripts/inspect_kubernetes.py --project-id <project-id> --cluster-id <cluster-id> --json
python scripts/inspect_storage.py --project-id <project-id> --kind disk --kind bucket --json
python scripts/inspect_vpc_topology.py --project-id <project-id> --network-id <network-id> --json
python scripts/inspect_vpc_routes.py --project-id <project-id> --network-id <network-id> --json
python scripts/inspect_quotas.py --tenant-id <tenant-id> --project-id <project-id> --region <region> --json
python scripts/inspect_capacity.py --tenant-id <tenant-id> --profile <profile> --json
```

Each command supports `--help`, `--profile`, `--config-file`, `--endpoint` and
`--json`. Kubernetes without `--cluster-id` lists clusters; with it, checks the
cluster's project and includes the cluster and its node groups. Storage's
repeatable `--kind` accepts `disk`, `filesystem`, `bucket`, `registry`,
`postgresql`; defaults are disk/filesystem/bucket. Quota also supports repeatable
`--region`, `--name`, `--name-prefix`, and `--raw`; at least one tenant/project
selector is required. VPC `--network-id` filters to an exact project network.

Capacity advice requires only a tenant and uses the official Nebius Python SDK.
Omit `--region` for all regions or repeat it for exact filters; literal `all` is
rejected. It emits one row per region/fabric/platform/preset/allocation type,
retaining provider data state and measurement time. Fresh zero is measured zero;
stale/unknown or untimestamped counts remain null. Different presets may share
capacity, so rows are never summed. GPU advice does not cover CPU-only physical
capacity or project eligibility and is not a provisioning guarantee. Any returned
metadata parent must match the tenant. Partial collections fail explicitly.
See [quota and capacity guidance](references/quota-management.md).

All seven commands emit `{scope, data, complete, errors}` with `--json`. Quota
also emits `mode: effective|raw`, controlled only by `--raw`. Exit status is
**0** for complete collection, **1** for incomplete/failed collection and **2**
for invalid arguments. Human output shows at most 20 top-level records;
JSON retains all successful collections. `complete` does not prove workload
readiness, sufficient quota, an atomic snapshot or absence of unresolved state.
Cloud inventory output contains environment identifiers; handle it privately.

## Reuse the assets

Add the copied skill's `assets` directory to the caller's Python import path.
Import `sdk.runtime`, `sdk.provision`, `compute.virtual_machine`,
`storage.buckets`, `iam.create_access_key`, or other category modules directly.
Imports and inspector help perform no cloud or credential I/O.

The [compute guide](references/compute.md) has an explicit VM/disk create,
operation-wait and readiness example. Builders only construct typed requests;
callers must preflight dependencies and authorize writes. They do not create an
orchestrator or provide automatic rollback. Use `owned_sdk` for a client created
by the helper; helpers receiving a client leave its lifecycle with the caller.
Do not use synchronous helpers inside an active async event loop.

For an uncertain mutation, retain `CloudError.operation_id`, `.resource_id`
and `.outcome` and reconcile before resubmitting. IDs learned during polling
survive a timeout, and cleanup errors cannot replace the primary failure.
Multi-step IAM creation retains completed group IDs and the pending membership
operation/resource IDs separately. Invalid readiness budgets or callbacks fail
before a create request is submitted.
Credential material uses representations that exclude secrets; this does not
make arbitrary serialization safe. Never log tokens, full resources or requests.

This expansion intentionally changes interfaces without compatibility shims:

- SDK initialization lives in `assets/sdk/runtime.py`; `iam/iam_api.py` is removed.
- Versioned bucket ownership lives in `assets/storage/buckets.py`;
  `iam/ensure_state_bucket.py` is removed.
- Existing service accounts/buckets require explicit IDs for adoption. IAM
  grants require an explicit dedicated single-member group and plain role IDs.
- Access-key creation accepts an explicit key ID to resume secret retrieval;
  token exchange returns `TokenMaterial`, not a secret-bearing tuple.
- Inspector JSON uses the common envelope, replacing prior bare arrays/objects.
- Privileged host shell automation is replaced by the scoped procedure in
  [active diagnostics](references/active-diagnostics.md). GPU proof pods are
  active diagnostics and do not prove end-to-end RDMA performance.

## Validate without cloud access

Create a disposable virtual environment and install the validation dependencies
there. The requirements file pins the complete environment used for this check;
review dependency constraints and rerun schema tests before updating it. The
aiohttp 3.14.4 security update requires yarl 1.25.1 or later; keep their pins
compatible. This does not install the skill
into an agent runtime.

```bash
python3 -m venv <validation-venv>
<validation-venv>/bin/python -m pip install -r requirements-validation.txt
PYTHONDONTWRITEBYTECODE=1 <validation-venv>/bin/python -m unittest discover -s tests -v
<validation-venv>/bin/python -m ruff check --no-cache assets scripts tests
```

Standalone inspectors initialize their sibling SDK asset path before importing it;
the full Ruff gate checks these entry points alongside the assets and tests.
Use the pinned validation environment to match CI. The two workload identity SDK
error handlers deliberately catch `Exception` to sanitize errors, close channels,
and preserve reconciliation identities without exposing provider details.

The core suite can run with just the standard library:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_runtime.py -v
```

Tests cover full pagination, failure/timeout handling, selector isolation,
identity/adoption, IAM membership, credential partial success, bucket mismatch,
object integrity, exact SDK constructors, quota schemas and side-effect-free
imports/help. Run the full suite from an isolated copy for portability evidence.
The repository structure validator also checks canonical metadata and trigger CSV.

Treat evidence separately: deterministic tests and SDK serialization are offline
checks; an isolated copy is portability evidence; fresh agent routing is
`RUNTIME_PASS` only after observed invocation; baseline output comparisons are
`QUALITY_PASS` only after grading [quality cases](evals/evals.json). Definition
validation is `STATIC_PASS`. Mark unavailable or unexecuted lanes explicitly.
No source test establishes installed-skill discovery, live provisioning,
authorization, service availability or workload performance.

The trigger definitions and quality cases include MCP lookup/fallback, design-only and
fixed-provider consultations without credentials, inventory or mutations.
Fresh multi-skill traces are needed to prove return to the active design owner;
the isolated single-skill runner cannot establish that handoff.

## Capacity inspector validation (2026-10-26)

All 50 offline tests pass with the pinned SDK, including 11 capacity and
tenant-only quota regressions. The added cases cover typed requests, pagination,
scope validation, partial failures, alternative presets and evidence-state
handling. Strict portable/Codex/Claude structure, catalogs, scoped lint and
independent code/security review pass. Disposable skills CLI 1.5.26 discovery,
copy parity, repeat installation and isolation pass on both hosts; real homes
were unchanged.

This is source, SDK-schema and distribution evidence. Native activation is
`UNAVAILABLE` without isolated runner authentication; live API/tenant checks,
provisioning and performance are `NOT_RUN`. The capacity skill's two scoped
report-quality comparisons do not establish live inspector correctness.
