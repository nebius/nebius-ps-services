# Agent Execution Platform

> **Work in progress (WIP).** This project is under active development. Some
> implementation is incomplete or not fully validated; it is not production-ready.

One system combines **Agent Execution Platform (AEP)** and **AI Support Agent
(ASA)**. AEP hosts profile-based cloud agents for independent tasks and bounded
teams. ASA manages support tickets/cases and investigates infrastructure and code
through linked Runs, authorized repairs and verified resolution. Both sections
share one login, project context and persistent WebUI navigation. The application design is in
[docs/design.md](docs/design.md), with requirements in
[docs/requirements.md](docs/requirements.md) and executable contracts in
[docs/contracts](docs/contracts).

## Development status

The shared AEP/ASA WebUI foundation includes persistent area navigation and
explicit project-scoped routes. Authorized project users can browse the nine
release profiles and preview their starting content, or choose Custom in AEP.
The API supports durable agent draft creation, listing, revision and disable with current
authority and retry checks. The WebUI creates drafts from profiles or Custom
through Purpose → Capabilities → Review, requiring explicit resource/budget
references and usage limits. Saved drafts can revise purpose, those references
and the model-call, cost and duration limits while preserving other capability
settings and profile provenance. Profile selection remains read-only until Save draft.
Authors can disable an unchanged saved definition from the WebUI; this clears
its active head and retains every saved revision. Saving later edits leaves it inactive.
Capability selection, configuration checks, activation, execution, case intake
and ticket resolution are pending. See the
[profile catalog guide](docs/development/agent-profile-catalog.md) and
[agent draft guide](docs/development/agent-drafts.md).

The [agent configuration compiler](docs/development/agent-configuration.md)
resolves exact resource and budget references from one supplied deployment
profile. It is a pure validation dependency; signed current configuration,
grants, model readiness and activation still require their authoritative owners.
Existing package boundaries remain: `src/ai_support`, `deployment`, `frontend`, and independent
design-validation tooling.

The [deployment selection compiler](docs/development/deployment-selection.md)
resolves enabled workloads and a closed ordered recipe graph with exact input
digests and operator/site consistency checks. Its candidate instance binder checks
explicit targets, artifact versions and exact values bytes. Candidate graph
composition checks recipe/site coverage, expanded dependencies and release
collisions. These structural components do not authenticate releases, establish
complete target/build expansion, render
charts or authorize apply.

The first [foundation chart](deploy/charts/aep-foundation/README.md) renders only
the five explicit application namespaces and their quotas. Closed values and
semantic checks exclude installer/operator/project namespaces and reject invalid
quota or release bindings. Native offline rendering and ownership composition are
separate from cluster installation and runtime qualification.

The draft editor also accepts explicit Safeguards requests for web, files,
isolated code, external changes, project memory and background eligibility.
Saving retains unchecked intent and grants no effective access or schedule.

The [release manifest verifier](docs/development/release-manifest-verification.md)
authenticates exact supplied bytes using independently trusted keys and a pinned
local Cosign executable. Artifact evidence, desired-state import and deployment
activation remain separate obligations.
The composed [inventory verifier](docs/development/release-inventory.md) binds
catalog/schema bytes and declared dependencies. The
[local payload verifier](docs/development/release-artifacts.md) additionally
hashes blobs and retained OCI descriptor contents, including chart archive
identity. It also checks bounded gzip/tar structure and signed chart metadata
without extracting files, rendering charts or qualifying evidence or execution.
The [evidence byte binder](docs/development/release-evidence.md) checks declared
subjects, required report kinds and exact files, keeping issuer authenticity and
qualification conclusions separate.

The [model draft workflow](docs/development/model-connection-drafts.md) supports
tenant and project metadata in the WebUI and API with immutable revisions,
current permissions and atomic CAS/retries. Revision requires both model and
credential management authority.
Saving creates no credentials, grants, provider requests or active configuration.

[Federation drafts](docs/development/federation-drafts.md) reserve an inert callback
and revise metadata using an explicitly supplied platform-approved profile catalog.
They preserve active login configuration and never create credentials or grants.

The deployment ownership planning component now rejects cross-scope resources,
conflicting ownership and duplicate identities while producing immutable plans.
It performs no cluster actions; complete release planning and deployment remain
later work.

`make sync` installs all three locked Python environments and both frontend npm
lockfiles. Chart checks additionally require [Helm 4.3.2](https://github.com/helm/helm/releases/tag/v4.3.2)
on PATH or through `AEP_HELM_EXECUTABLE`; setup never changes a global installation.
`make check-offline` checks portable components, both installed Python artifacts,
native charts, frontend and design tooling. It excludes local-network/Docker trials;
`make check` retains those integration checks and needs qualified local fixture
images. Dependency setup and artifact build isolation may use package indexes.
Run `make prepare-domain-fixture` explicitly to build the pinned local Linux/arm64
PgBouncer/S3 fixture. Ordinary tests verify its protected source/image binding and
do not build or pull it implicitly. See the
[domain storage guide](docs/development/domain-storage.md).

Continue from the current checkout using the
[development handoff](docs/development/current-status.md). `$implement --continue`
resumes the full remaining accepted objective; after each verified feature,
reassess scope and execute the next ready authorized work in the active session.
Ordinary implementation
has no inherited three-attempt cap on validation runs; preserve failed evidence
and apply the current issue-specific troubleshooting budget. See the
[development retry policy](docs/development/current-status.md#development-retry-policy).
Selected unfinished
designs are retained in [archive](archive/README.md); they are not application
code or evidence of completed functionality.

The first local foundation implements signed OIDC login, current authorization,
tenant/project isolation and an atomic project provisioning request. An authorized
user can submit a request and view its durable pending receipt in the scoped web
interface. Matching retries return the same receipt. Model connections remain
inactive drafts; this slice does not provision projects or run agents.
The project picker follows authorized pages and retains the selected project
while browsing. Unconfirmed project requests block fresh submission; explicit
retries reuse the original request only within the server-advertised window.
Shared access denials clear the displayed identity and project data.

Local checks exercise actual HTTP and PostgreSQL behavior, including independent
database observations, rejected-request effects and row-level security. They also
cover scoped pagination, contract-identity rejection, explicit client reload and
response cancellation. See the [foundation guide](docs/development/foundation.md)
for supported routes, dependency setup, test boundaries and limitations.

Domain storage has distinct non-login owners, migration logins and runtime
credentials; bounded transaction pools; separate ledgers; and generated S3
namespace policies. The API accepts only its application credential. The
[domain storage guide](docs/development/domain-storage.md) defines the local
conformance command and its shared-cluster recovery limits. Implementation still
requires its documented acceptance checks; this text is not a test result.

The local TEN-01 checks cover two tenants with two projects each, non-owner
forced RLS, transaction-pool reuse and retries, scoped API routes and separation
of tenant governance from project content permissions. The
[tenancy isolation guide](docs/development/tenancy-isolation.md) lists the current
routes, conformance command and evidence limits. Wider tenancy and execution
isolation remain pending.

Local OIDC-02 adds immutable approved provider profiles, exact discovery and
endpoint checks, public HTTPS destination pinning and a bounded signing-key
cache. The [OIDC profile guide](docs/development/oidc-profile.md) describes the
supported generic OIDC capability set, refusal behavior, key rotation, resource
limits and complete local conformance command. Entra, outbound certificate
assertions, provider activation and live external-provider qualification remain
outside this implemented scope. Offline fixture path checks cover canonical
host-to-case selection and canonical authorization-code filenames; they do not
qualify the revised runtime fixture.

The OIDC-01 integration now connects sanitized tenant connection selection,
protected Secret resolution and sensitive reauthentication through the existing
API and session owners. The [login guide](docs/development/oidc-login.md) describes
the runtime settings, session migration and local validation boundaries. Its
complete local integration/runtime lane passes, including the inherited profile
checks and session expiry trials. This does not establish external-provider or
production readiness.

The specialist contract foundation now includes a packaged template catalog,
strict backend binding evaluation and generated frontend validators. The complete
local acceptance lane passes 453 results, including backend/frontend checks,
generator controls and installed-package consumers. This closes the specialist
contract foundation gate; agent execution and provider qualification remain open.

Local TEN-02 project access administration adds project-owned groups, membership
and role assignments, atomic creator bootstrap, bounded member-candidate search
and protection against removing the last usable administrator. The
[project access guide](docs/development/project-access.md) documents the supported
routes, current-authority retries, suspension boundaries and complete local
conformance command. This scope preserves task-permission behavior and does not
establish project lifecycle activation, distributed revocation or wider TEN/W-01
qualification.

The broader W-01 milestone and subsequent phases in the
[implementation plan](docs/implementation-plan.md) remain incomplete. Kubernetes
deployment, live external identity-provider activation, durable agent execution,
high availability and production qualification have not been demonstrated.

## Project structure

- `src/ai_support/`: the modular Python application distribution.
- `frontend/`: the React, TypeScript and Vite application with its own npm lock.
- `deployment/`: independently installable Python deployment tooling.
- `tools/foundation-validation/`: local foundation conformance harness.
- `tools/design-validation/`: executable design-contract validation.
- `docs/`: canonical requirements, architecture and behavior contracts.

Python projects use separate uv locks and environments. There is no uv workspace.
The application distribution excludes frontend and deployment sources. The target
site connector and runtime/deployment artifacts are introduced in their planned
implementation phases.

## Local development

Use Python 3.12 or 3.13, uv, Node.js 26 and npm 11.20.0.

```bash
make sync
make check-offline
```

`make check-offline` checks both Python distributions and their installed
artifacts, the frontend and design contracts without Docker/local-network
integration. It does not deploy resources.

`make check` also includes local integration tests and requires separately
prepared Docker fixtures. The domain-storage fixture still needs a reproducible
image build before this lane can run on a clean host. See the
[development handoff](docs/development/current-status.md) for the remaining
acceptance and runtime qualification boundaries.

Dependency locks are generated by their package managers and must be checked in;
never hand-edit them.

Keep deployment-specific configuration in its private configuration repository.
Credentials and private endpoints must not be added to this repository or to
frontend build variables. See the
[information boundaries](docs/contracts/behavior/information-boundaries.md).

## Admission predicates

The [admission guide](docs/development/admission-predicates.md) documents the
callable objective-steering, Responses-policy and configuration CAS predicates,
strict denial and replay behavior, supported local checks and all 25 W-01-C3
requirement/feature mappings. The functions consume trusted observations and
return pure decisions. Signature authenticity, transaction/locking integration,
provider and Temporal execution, and live activation remain separate obligations.

## Public-web admission

The [public-web admission guide](docs/development/public-web-admission.md)
documents the keyword-only `ai_support.public_web_admission.admit` contract,
strict denial versus missing optional coverage, passive direct tools and active
Research, local checks and all 24 W-01-C4 requirement/feature mappings. The pure
predicate compares caller-authenticated observations and always returns
`qualified_for_runtime=False`. Provider execution, authentication, credential
custody, grants, budgets and durable Research job limits remain separate work.

## Task permission reviews

The [task permissions guide](docs/development/task-permissions.md) documents
immutable review validation, full and approval-only disclosure, independent
authorization purposes and authenticated approval command admission. Decisions
return durable received receipts with current-authority retry and polling;
workflow application, upstream grants and target execution remain separate.
The guide includes the complete local conformance command and all 24 W-01-C7
requirement/feature mappings with their remaining obligations.

## Information boundary checks

The [boundary checker guide](docs/development/information-boundary-checker.md)
documents the local `ai_support.boundaries.check(request)` API and JSON CLI,
supported files, archives and Git history, bounded redacted findings, exact
mirror/environment comparisons and retained validation reports. It includes the
full local conformance command and P-01–P-06/W-01-C8 coverage. Passing synthetic
checks does not replace human classification and rights review or qualify runtime
custody, deployment, final artifacts or public release.

## Specialist contract foundation

The [specialist contract guide](docs/development/specialist-contracts.md) describes
backend/client validation, immutable binding choices, generation and the complete
local specialist acceptance lane. These checks grant no runtime authority.

## Prompt-cache contract foundation

The [prompt-cache contract guide](docs/development/prompt-cache-contracts.md)
documents the ten generated server/client contract roots, strict shape validation,
the pure exact-profile option predicate and reproducible generation/check commands.
Local conformance covers synthetic observations and source consistency; it does
not authenticate authority, qualify a provider or dispatch model requests.
Policy, durable execution, browser behavior and measured provider qualification
remain with W-02, W-04, W-06 and W-08, including full PC-01–PC-12,
Q-PROMPT-CACHE and I-21 evidence.

## License

[Apache License 2.0](LICENSE).
