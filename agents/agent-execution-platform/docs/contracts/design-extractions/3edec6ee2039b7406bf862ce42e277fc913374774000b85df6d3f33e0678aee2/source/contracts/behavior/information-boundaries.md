# Information boundaries and handling

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Normative ownership contract. The [inventory](../information-boundaries.json)
is the single classification register; existing behavior contracts retain field,
API, retention, authorization and lifecycle ownership. No new application API,
database schema, agent authority or technology selection is introduced.

## Contents

- [Five logical boundaries](#five-logical-boundaries)
- [Repository bindings](#repository-bindings)
- [Public OCI registry](#public-oci-registry)
- [One owner per setting](#one-owner-per-setting)
- [Dev and Prod](#dev-and-prod)
- [Infrastructure artifacts versus application configuration](#infrastructure-artifacts-versus-application-configuration)
- [Publication and enforcement](#publication-and-enforcement)
- [Verification and delivery](#verification-and-delivery)
- [Workload identity custody](#workload-identity-custody)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)

## Five logical boundaries

| Boundary | Contents and owner | Prohibited use |
| --- | --- | --- |
| Public product | Maintainer-owned reusable application, installer, tooling, generic infrastructure/chart source, schemas, migrations, skills, synthetic tests and non-OCI public distributions. | Actual deployment identifiers, confidential endpoints, credentials, customer/personal records or private evidence. |
| Infrastructure and protected runtime stores | Operator-owned platform, Secret custody, objects, workspaces, telemetry, caches, state/plans and independently recoverable backups/keys. | Publishing operational payloads or treating an ordinary Git checkout as protected runtime custody. |
| Private deployment Git | Operator-owned reviewed nonsecret environment definitions, approved infrastructure artifacts, release selections, desired settings, policies and references. | Credential values, kubeconfigs, state/plans, runtime records, database dumps, customer evidence or raw logs. |
| Internal PostgreSQL | Domain-owned application settings and facts, users/roles, active revisions, cases, approvals, receipts, knowledge, memory and separately operated Temporal history. | Reusable credential values, competing setting owners or collapsing separate database authority. |
| Public OCI registry | Release-owner distribution of built project container images and packaged Helm charts through the selected Nebius Container Registry; separately qualified OCI evidence may accompany them. | Private configuration, tenant/project/registry IDs or ID-derived paths, credentials, customer data, runtime records or unreviewed build output. |

PostgreSQL is a logical boundary hosted on supplied infrastructure. The optional Grafana metadata database retains its separate observability owner; it never shares application or Temporal authority. Protected
object storage, telemetry and off-cluster recovery remain necessary stores, not
additional top-level boundaries. Model providers, SaaS and diagnostic sites remain
external processors/targets with their existing governed egress and source rights.

Actual cloud tenant/project/cluster/registry IDs and the installation's region mapping are
confidential deployment information, even when they are not authentication secrets.
Public product documentation may discuss generic regions and provider APIs without
revealing which resources belong to an installation. No actual values belong in
this reusable contract or its fixtures.

## Repository bindings

The public product root is `agents/agent-execution-platform/`. Reusable source
belongs in that root. Each operator selects a separate private configuration
repository and protected runtime stores. Private repository hosts, local checkout
paths, identity bindings and customer data are never public product defaults.
The five custody boundaries and existing module names remain unchanged.

## Public OCI registry

The fifth boundary separates public software distribution from source ownership.
Public Git owns reusable source; the registry distributes reviewed release bytes.
`public_registry` is the inventory location for OCI artifacts. `public_artifacts`
continues to cover nonregistry public downloads, documentation and detached release
evidence; adding the registry does not move every public artifact into OCI.

Nebius Container Registry is selected for this project's releases. The regional
service hostname is `cr.eu-north1.nebius.cloud`; this is a public provider endpoint,
not an installation identifier. Under an operator-supplied approved public prefix:

| Artifact | Public reference | Access |
| --- | --- | --- |
| Packaged Helm chart | `oci://cr.eu-north1.nebius.cloud/<public-prefix>/charts/<chart-name>` | Authenticated push to the parent `charts` prefix; anonymous pull. |
| Built project image | `cr.eu-north1.nebius.cloud/<public-prefix>/images/<image-name>:<version>` | Authenticated push; anonymous pull. Consumers verify the signed digest. |

`charts` and `images` are repository path prefixes, not local directories. Release
manifests pin exact digests. Reuse upstream artifacts under their existing license
and qualification rules; this boundary does not require rebuilding or republishing
every third-party dependency.

The supplied tenant, project and registry IDs are private operator inputs. Store
nonsecret ownership bindings and the private-ID-to-public-prefix mapping only in
private publisher infrastructure configuration, outside the reusable design and
public build context. Tokens and signing keys remain in protected credential
stores. The public prefix is a separately supplied, disclosure-approved locator;
do not infer it from any private ID. Nebius documents an ordinary registry path
formed by removing `registry-` from the ID, which would still disclose that ID.
If the available public locator reveals a protected ID, stop publication and
resolve the naming/privacy conflict before release. Do not invent a prefix.
[Nebius registry paths](https://docs.nebius.com/container-registry/registries/manage)

Release maintainers own content review, scoped publication, digest/signature
verification and retention; the platform operator owns registry provisioning,
access policy and the private account binding. Application agents and runtime
workloads receive no publisher credential. The consumer needs only approved public
locators and independently trusted verification material, with no registry login
or first-party image-pull Secret. Optional private mirrors retain their separately
configured access rules and do not replace anonymous first-party availability.

The required access contract is authenticated push and anonymous pull. The user
supplied that target policy; official Nebius documentation verifies token-based
Helm/Docker login but does not establish anonymous access for this selected target.
Keep P-32/P-35/P-37 and target qualification not-run until clean clients prove
anonymous image/chart/evidence retrieval, anonymous push denial, scoped publishing
and no private-data disclosure. An unmet gate blocks release qualification; it
does not silently select another registry or change consumers to authenticated
pulls. Follow the [publication sequence](packaging-configuration-and-deployment.md#publication-sequence-and-nebius-example).
[Nebius authentication](https://docs.nebius.com/container-registry/authentication)

## One owner per setting

- Private Git owns desired static deployment settings, release selections,
  environment bindings, declared scope ceilings and approved nonsecret policies.
- PostgreSQL owns application-managed settings, human identity/groups/roles,
  tenant federation metadata, active configuration revisions, current narrowing
  overlays and runtime facts. Preserve the existing reviewed Git change path
  whenever an administrator edits a Git-owned setting.
- Credential stores own usable passwords, tokens, private keys and MFA seeds.
  Private Git contains desired credential references only. PostgreSQL owns promoted
  reference generations, expiry, verification/status and connection receipts. Existing
  one-way password/recovery-code verifiers remain in the identity database;
  temporary authentication transactions retain their existing protected lifecycle.
- Knowledge, memory and Temporal retain separate logical owners, credentials,
  migration ledgers and recovery contracts. Large evidence and snapshots use
  protected objects; databases own their metadata and access decisions.

Unactivated configuration drafts and review operations are application-owned
PostgreSQL records (`configuration_drafts`); they do not own desired deployment
state. The existing submit-review workflow may publish only their validated
nonsecret declarative projection to an operation-owned private review branch,
classified as `desired_settings`. Such a proposal gains no desired authority until
reviewed protected merge and no runtime authority until lifecycle activation.
Draft envelopes, receipts and review payloads remain outside Git. Unadmitted capability uploads use protected objects plus submission metadata
in PostgreSQL (`capability_quarantine`), never either Git repository before the
existing explicit publication and rights review. Approved generic source then uses
the product-source path; approval alone does not activate a capability.

The inventory also separates public dashboard templates, private bound dashboard
exports, protected telemetry queues/WAL and optional Grafana control metadata.
Observability database custody excludes reusable credentials, including encrypted
copies. Source delivery from a Secret does not prove downstream custody; the
[observability qualification contract](observability.md#five-boundary-custody)
must resolve this before enabling a selected profile.

Inventory `allowed_locations` describes the payload, not every copy of its
reference. `permitted_git_form: references-only` permits content-free references
and reviewed policy in private Git, never the referenced payload. Backups inherit
all source classifications and independent recovery restrictions. Necessary
operational contacts/public SSH keys may appear in private infrastructure inputs
and minimized intended-consumer runtime configuration; Git retains desired-state
ownership. Prefer team contacts and omit unnecessary identifying comments.

## Dev and Prod

The private deployment repository uses `clusters/dev/` and `clusters/prod/`.
Keep the existing generator-owned Dev subtree intact. Each environment's
application inputs live in its own `application/` directory, including tenant,
site, integration, repository, model, role, evaluation-reference and policy settings.
Shared procedures may remain outside those roots only when environment-neutral.
Prod is explicitly unconfigured until independently supplied; never copy Dev
resource identities, credentials, state or customer records as promotion.

Before apply/activation, the deployment owner binds the selected environment to
the independently observed project/cluster, credential/Secret namespace and
state/object/backup destinations. A mismatch or unresolved Prod binding stops
before effects. Filesystem organization and an offline comparison do not prove
live access isolation or credentials' actual authority.

Dev/Test uses synthetic data by default. Review source rights, access, retention
and deletion before importing real data. This is a handling policy and reminder,
not a heuristic or model classifier that blocks customer-shaped development data.

## Infrastructure artifacts versus application configuration

Reviewed nonsecret generated Terraform, sanitized manifests and deployment
summaries may be versioned privately as external platform artifacts. Review
embedded scripts, user-data and outputs by content; a `.tf` extension does not
make them safe. Preserve generator-owned output instead of hand-editing it;
change its inputs or create a separately identified sanitized derivative.

Application compilation selects only the chosen environment's application
allowlist. It excludes infrastructure bundles, Git metadata, executable payloads,
state, plans and unrelated files. A checksum-pinned exact mirror of public
verification tooling is permitted under `.ci/` as a distribution artifact, never
as a private product implementation or an application configuration input. The
`verified_tool_mirror` inventory class is this narrow distribution exception;
ordinary product-source copies are not privately maintained.

Terraform state and saved plans can contain sensitive values even when CLI
display is redacted; use protected state storage rather than either Git
repository. [Terraform sensitive-data guidance](https://developer.hashicorp.com/terraform/language/manage-sensitive-data)

## Publication and enforcement

Classification and rights review plus local/private checks precede the first
public push, PR, Pages transfer, log upload or package publication. Candidate
history must include reachable side-branch commits and deleted content, not just
the final checkout. Public CI is additional evidence after disclosure could occur.
Exact private identifier comparisons remain local/private. Public AEP product-release
build jobs never receive private repositories, publisher credentials, identifiers or
customer datasets. Protected tenant build jobs are a distinct information class:
they may consume explicitly authorized private repository and staged dependency bytes
inside the qualified execution boundary, but never publisher credentials. Source,
layers, logs, chart defaults, SBOMs and provenance remain protected project artifacts.
An authorized export does not reclassify the source or cache. Public customer-artifact
publication separately checks disclosure authority for the entire output closure;
the public product registry grants no tenant publication authority. See
[native publication](git-repositories-and-artifact-registries.md#publication-reconciliation-and-disclosure).
For public AEP product releases, a separate trusted publication step receives only reviewed artifact bytes, approved
public destinations and scoped protected authentication handles.

The shared read-only checker inspects source/configuration, selected Git history,
supported archives and explicitly supplied environment bindings. It reports
redacted locations and stable errors. Recognized definite violations and
uninspectable publication inputs stop the check; ambiguous personal/customer
prose remains a human classification decision. Passing a scanner is not proof of
complete privacy, and no automated real-customer classifier is introduced.

Inspect every intended output, including website files, image layers, OCI manifests
and annotations, chart archives and defaults, logs, SBOMs, signatures and provenance.
Check confidential identifiers and their derived registry-path forms locally without
printing matching values; registry metadata is public disclosure too. Unsupported formats need an implemented/qualified inspector
before publication. Public build inputs exclude private configuration; demonstrate
public artifact byte invariance when actual artifact builds exist. No claim of
container, compiler, live CI or runtime enforcement follows from a synthetic test.

Kubernetes Secret custody still requires verified encryption and least-privilege
access; namespace names or base64 encoding are not sufficient. The actual cluster
settings remain a live qualification obligation. [Kubernetes Secrets](https://kubernetes.io/docs/concepts/configuration/secret/)

## Verification and delivery

The [inventory schema](../schemas/information-boundaries.schema.json),
[synthetic metadata fixtures](../fixtures/information-boundaries.json) and
read-only validator check five-boundary ownership, component/class coverage,
prohibited payload placement and environment roots. They do not detect real
secrets or prove a live system. Public application boundary checkers and their
executable tests remain future implementation work; those tests must separately exercise
synthetic payloads, archive/history behavior, redacted diagnostics and target
comparisons. Existing P-01–P-06, W-01 and W-08 own the relevant delivery evidence;
P gates cover publication/configuration handling; the inventory also links existing domain, identity, telemetry, cache, task and recovery gates. All runtime acceptance remains not-run until independently qualified.

Keep changes reversible through reviewed configuration/source revisions. Never
roll back current denial records or reintroduce a disclosed credential. A suspected
public disclosure requires an incident-specific response; history rewriting,
credential revocation and external cleanup are separately scoped actions.

## Workload identity custody

[Nebius workload identity](nebius-workload-identity.md) keeps generic SDK/auth
profiles in public source, actual issuer/account/grant bindings and qualification
references in private configuration/protected infrastructure, and connection
generations/denials in application PostgreSQL. Projected assertions and renewed
IAM tokens exist only in the authorized workload's protected runtime file/memory;
they are not Git, Helm history, PostgreSQL or release artifacts. Public signing
keys in an approved JWKS remain integrity-sensitive; private signing keys are
never part of a federation binding.

## Distributed Run and extension alignment

Tenant extension uploads, dependency bundles and repository result artifacts remain protected runtime data, never public source or public OCI distribution. PostgreSQL stores scoped metadata and immutable revision/activation receipts; Secrets retain credentials. Fixed qualified execution images load private digest-bound bundles.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## Persistent workspace custody amendment

[Cloud workspace data](cloud-workspaces-and-automation.md#security-and-information-lifecycle), including user uploads, specifications, file revisions, email drafts, grants and results, stays in protected runtime storage and the existing application database boundary. It does not enter public product Git, public OCI or private deployment Git by default. Export and publication require current source/disclosure authority; the five existing boundaries remain unchanged.
