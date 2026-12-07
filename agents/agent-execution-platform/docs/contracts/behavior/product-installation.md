# Combined ASA/AEP installation and recovery

> Selected design amendment, 2026-12-05. Implementation and runtime
> qualification remain pending; this document closes no development slice.

This contract selects the successor to the separate first-party chart families
and mandatory Helmfile orchestration in the earlier packaging design. It governs
the corresponding installation choices in [packaging](packaging-configuration-and-deployment.md),
[installation phases](installation-and-upgrades.md) and
[recovery](operations-ha-and-recovery.md). Unchanged authority and acceptance
requirements still apply. [Research](../research/product-installation-2026-12-05.md)
distinguishes vendor behavior from these product decisions.

## One product chart, separate application responsibilities

Publish one first-party `aep` chart containing ASA and AEP's shared frontend,
backend and existing static workloads. Preserve the
[ASA/AEP API boundary](asa-aep-api-boundary.md): ASA owns tickets and requests
bounded services from AEP; AEP owns agents, teams, Runs and execution authority.
Packaging does not give ASA users agent-management rights or require a separate
backend, database or queue for each product.

Keep five static namespace trust zones, workload-specific identities, narrow
RBAC/network policies and the existing C-20 owner of dynamic Run/task Pods.
One chart does not mean one namespace, service account or agent operator.
Introduce no fleet CRD or new first-party operator for packaging. Third-party
applications/operators retain independent pinned charts and lifecycle owners.
Optional platform resources remain owned by their declared owner; installation
never silently adopts an existing operator or shared resource.

The normal chart profile installs the central product. A closed connector-only
profile may install the same chart in a separately bound remote cluster with no
central resources. Finite lifecycle-operation instances may use a closed profile
of that same chart for immutable per-operation/attempt Job releases; they are
not additional central product installations. Reject mixed profiles and duplicate
object ownership. Optional connectors remain optional.

Nebius Managed Kubernetes is the selected target. Creating the cluster and
bootstrapping Flux remain infrastructure responsibilities outside this product
program. Soperator is excluded. The chart remains consumable by standard Helm
and Flux on a qualified Kubernetes target without cxcli.

## Public distribution and private configuration

Publish chart source and product artifacts publicly. Pin source-based chart
consumption to an exact verified Git revision and chart path; release-based
consumption pins the immutable artifact identity. Retain the full signed release
closure, including images, lifecycle tools and retained worker builds. A mutable
branch or tag alone is not deployment authority. No apply-time plugin, executable
private-Git hook or unpinned dependency resolution is allowed.

Customer Git contains reviewed deployment values, selected release/source
identities, nonsecret Secret references and environment configuration. Keep
installation inventory separate from Flux-applied configuration paths. Secret
values, live tickets, data exports, backup contents and recovery keys belong in
their protected stores, never values files or Helm history. Use only synthetic
values in public examples; private repository identities and local paths are not
public documentation.

Establish protected repository access and external recovery prerequisites through
the authorized installation environment before AEP becomes available. Runtime
RepositoryBinding registration is unrelated to installation bootstrap and cannot
be a prerequisite for installing the product itself.

## Exactly one release owner

Choose native Helm or Flux as the owner for each exact cluster, release namespace
and release name. Bind that selection to the protected installation plan/inventory
and verify it against independently observed cluster/release state before effects.
Do not run native Helm apply/upgrade against a Flux-owned release. cxcli and the
product lifecycle runner cannot become competing reconcilers.

An explicit owner handoff requires the old owner to stop, reconciliation of
submitted/unknown attempts, independently verified quiescence and ownership,
and a recorded transfer before the new owner acts. Flux suspension or a released
Lease alone does not prove old writers stopped. Missing or contradictory state
fails closed; no take-ownership flag, forced adoption or silent fallback repairs it.

## Finite product-owned lifecycle

Reuse the deterministic lifecycle runner as finite product Jobs/commands bundled
with the release. Both delivery modes use the same implementation. Ordinary
Helm/Flux can deliver it without a separate host installer or another wizard.
The runner validates the approved plan, performs bounded lifecycle operations,
reconciles outcomes and records authoritative receipts; it is not a continuous
chart controller. Under Flux it observes release delivery rather than applying
competing Helm changes. Dependencies remain explicitly declared platform releases;
the runner does not silently provision clusters or unrelated services.

Preserve I-00–I-10 ordering and postconditions: database/schema prerequisites,
Temporal bootstrap, core readiness, configuration import, worker admission,
runtime registration, independent verification, then activation. Deliver each
Job's narrow identity/network prerequisites before execution. Separate object
delivery from application startup/admission; the compiled dependency graph must
be acyclic, and a Job cannot wait for the service it must unblock. Waiting for
the entire product release to become Ready before an upstream schema prerequisite
is allowed to run is invalid. A final post-install hook is not this protocol.

Keep immutable logical operation identity, bounded distinct attempts, migration
locks/checksum ledgers, receipts and independently observed SQL/API postconditions.
Reconcile a prior attempt before retrying after interruption or lost response.
Neither a chart upgrade nor a Flux retry may blindly repeat initialization,
migration or activation. Hook cleanup and Helm/Flux Ready are not the operation
ledger or proof of business activation. Fresh intake stays closed until verified;
upgrades retain the prior active configuration until guarded cutover succeeds.

## Original installation inventory and cluster-loss recovery

First installation needs an explicitly authorized minimal delivery bootstrap:
the platform/delivery owner supplies the exact control namespace and only the
identity, network, credential references and Job resources needed to run the
finite producer. This may precede the reservation. It performs no database
initialization, journal-genesis creation, local-operator enrollment or admission
opening, and its existence is never installation-birth proof. The compiled plan
names and independently checks that footprint and its owner; no implicit
namespace adoption is permitted. Once hosted, the producer reserves the protected
intent before product initialization effects. The bootstrap namespace remains
platform/lifecycle-owned, outside ordinary product release cleanup. The original
UID and any pre-existing protected state must be reconciled rather than treated
as fresh merely because a bootstrap Job was newly delivered. This avoids requiring
a Job to create its own hosting prerequisites or cxcli to establish authority.

The private [target observer](../../development/installation-target.md) checks
the independently selected API origin, CA and original Namespace UIDs through
authenticated reads. Use the original `kube-system` UID as the installation-domain
identity and retain the control Namespace UID separately. Restored or cloned state
can preserve these values; matching them is neither physical uniqueness nor
old-writer exclusion. Missing or changed originals are unresolved continuity, not
a fresh installation. Observation creates no bootstrap resources or authority.

The existing product deployment lifecycle owns the once-only installation
producer through private reservation, journal and database entries. Before
protected initialization/migration/activation effects, reserve the unique
installation and operation intent in protected customer
Git through an exact-head update. Bind approved target, source/release identity,
configuration digest, owner and independent recovery references. Concurrent or
ambiguous reservations cannot both proceed. Retain the existing platform anchor,
deployment coordination and journal owners rather than adding a parallel runtime
authority registry.

Original approval belongs to the existing out-of-cluster installation/recovery
custodian acting as an explicitly entrusted platform role. Before product
issuance, that role provisions and independently retains the original protected
installation-environment authority artifact. It fixes the complete cluster-domain,
release namespace and release name tuple, API/CA and original Namespace UIDs,
exact candidate and trust/review selections, stable installation/operation IDs,
repository/ref/inventory location and dispatch-witness destination. The product
cannot create, replace or rotate that trust root. A second host must retrieve
the same retained original; absence or conflict is unresolved continuity.

The private [original-state issuer](../../development/installation-issuer.md)
joins this approval to actual signed content, remote review, target observations
and the concrete witness binding before creating the existing reservation state.
Inventory paths must be separate from applied configuration paths. Candidate
changes or new credentials cannot relocate the uniqueness domain. Conditional
external custody and the existing dispatch CAS govern competing issuers and
ambiguous outcomes; a matching local file is never a reusable send permit.
File ownership protects custody, not the principal's authority. Deliberate
out-of-band replacement of the original trust root is outside product authority
and guarantees; its administrative protection and independent retention require
separate qualification.
Use a dedicated original inventory ref distinct from the reviewed source ref,
starting at the actual reviewed merge. The custodian pins the concrete Git
destination association. Inventory publication must not move the source branch
whose unchanged reviewed head is required for revalidation.

After effects, independently read actual resource UIDs, release identities,
original journal pin and genesis object version, and operation outcomes. Publish
the nonsecret observed inventory/receipt only from those facts. Distinguish
reserved, submitted, observed and unknown outcomes. A lost reply or failed Git
publication after effects resumes the original operation and reconciles its actual
outcome; it never allocates another supposedly fresh installation. Rewritten,
missing or contradictory inventory cannot authorize initialization.

Keep independently retained copies of original installation/recovery evidence
outside the target cluster and outside sole reliance on a mutable Git branch.
Repository protection is an access/review control, not undeletability. Inventory
records locate and bind protected evidence; they do not replace backups, the
external denial journal, secret/key custody or independent recovery qualification.
Do not assume Object Lock/WORM or native cross-region replication exists on the
selected storage provider.

The private [reservation consumer](../../development/installation-intent.md)
requires a conditional dispatch witness at the independently fixed recovery
location. Only a fresh successful prepared-to-dispatched write may grant its
single reservation push. Restoring local custody or reading a prior successful
record cannot grant another send. This prerequisite does not supply original
installation approval, cluster identity, journal genesis or recovery opening;
the deployment owner must still establish those boundaries and qualify the
actual store's atomic conditions and independent retention.

The [local journal contract](local-operator-journal.md) still requires genuine
original lineage, exact InstallationLocator/pin/genesis and independent recovery
qualification before first public opening. A matching generation, empty database,
Git commit, Flux Ready or recreated Secret name cannot manufacture continuity.
Restored opening additionally requires complete original-source denial recovery,
old-writer exclusion and a qualified successor-generation handoff. Missing records
never mean fresh installation. Validate recovery without the original cluster or
corporate identity provider; do not erase current denials to make a restore pass.

The private [journal initializer](../../development/installation-journal-initialization.md)
owns first provisioning of that pin and genesis under the same original
custodian. Its separate fixed journal authority binds the original installation,
JournalIdentity, stable initialization/operation IDs and exact profile/binding.
Only a fresh successful conditional transition at the independently fixed witness
location permits each single create. Reservation observation alone grants neither
create; local state restoration and historical witness reads cannot re-grant it.

Retain the actual pin UID and exact genesis object version in the independent
operation record. Lost acknowledgements without established original identities
remain unresolved. Matching names or bodies cannot prove continuity. Fresh target
checks bracket pin creation and precede locator publication; these detect namespace
replacement but cannot atomically fence a name-addressed Kubernetes create.
The completed record plus fresh original resource readbacks can reconstruct the
fixed local locator without recreating either resource. This producer does not
change the attachment consumer, grant recovery authority or open admission.

The private [database initializer](../../development/installation-database-initialization.md)
extends that actual reservation and journal chain with separately authorized
[fresh application schema creation](../../development/installation-schema-initialization.md),
then atomic creation of the original platform anchor and its exact journal
attachment. Database authority binds the approved logical database and captured
TLS target; schema authority separately binds the authenticated release, ordinary
wheel and migration sidecar. The product requires an absent application schema,
runs all 53 canonical migrations, and writes exact checksums and provenance in
one transaction. Schema and anchor each have their own retained dispatch witness;
only an acknowledged conditional transition permits that operation's one create.

Schema completion requires independent readback. Every anchor SQL transaction
rechecks schema rows and catalog predicates under the foundation lock before
taking the platform lock. After dispatch, matching replay reads without
resetting progressed counters or resending creation, including after known
rollback. Missing, partial or unproven state remains unresolved. Fresh producer
trials leave schema and anchor creation to the product; SQL component fixtures
establish synthetic prerequisites explicitly. Synthetic progressed head setup
tests preservation, not authentication or enrollment. Source, ordinary installed
package, live deployment and complete installation are separate proof boundaries.
This step grants no enrollment, recovery authority, configuration activation or
admission opening. Live deployment and combined acceptance remain pending.

The private [original installation observer](../../development/installation-observation.md)
reauthenticates those originals and reads existing completed reservation, journal,
schema and database evidence. It requires the existing protected reservation and
local locator; it cannot initialize, reconstruct, transition or repair them.
The fixed SQL observation checks schema provenance before the original platform
anchor and attachment under their ordered locks. Later counters and audit heads
are preserved. Original pin UID and exact genesis version remain required.
Its result is diagnostic metadata, never enrollment or recovery authority.
Cancellation and cleanup uncertainty withhold success; custody is rechecked after
owned cleanup. Local Git/workspace writes and SQL locks make this unsuitable as a
non-intervening observer of concurrent contention, despite its read-only SQL mode.

The private [local binding-key borrower](../../development/installation-local-key.md)
authenticates original release/configuration and profile identity, observes the
existing reservation, and reads the exact independently retained immutable Secret
UID under the original target identities. The required
`human_access.local_binding_key_ref` is independent of the bootstrap reference.
The custodian supplies exactly 32 random bytes in one selected Secret field.
The bounded redacted handle preserves the existing deployment/environment HMAC
domain; it neither creates state nor grants enrollment or authentication admission.
Refresh disables use until its complete target/Secret checks succeed, and never
extends the original caller deadline. Cleanup owns only this invocation's actual
HTTP/target clients, not a separately acquired witness. Key retention and original
identity must survive bootstrap removal. Mandatory consumer wiring, recovery
succession and live custodian/cluster qualification remain unfinished.

## Upgrades, retention and uninstall

The lifecycle compiler computes the union of candidate and required retained
worker builds with their original image/configuration identities. Removing a
build from customer values does not authorize deletion. Retirement requires the
existing workflow reachability, pending retry/schedule, recovery-reference and
compatibility checks. Preserve exact supported upgrade edges and independent
activation evidence. Rollback is allowed only for an explicitly qualified edge;
it cannot reverse schema changes, denials or external effects.

Foundation control-Namespace, coordination Lease and protected receipt bootstrap
retain their existing lifecycle owner. Namespace custody, installation identity,
data, Secrets/keys, backups and recovery records must survive ordinary product
uninstall at their actual owners. Application removal first disables admission
and drains/fences work, then removes only approved resources. Test both Helm
deletion and Flux pruning; a keep annotation alone is not a preservation proof.

## Implementation handoff and acceptance

The current component chart artifacts, compiler schemas and fixtures are
predecessor implementation. Their existing IDs and historical tests do not prove
the combined chart. W-01 must materialize `chart:aep`, closed values/profiles,
workload/artifact/ownership joins, release-instance semantics and all related
validators, fixtures and generated consumers together. Replace the old selected
path in that implementation; do not add compatibility aliases or dual writers.

Keep W-01 packaging, W-02 runtime assembly, W-07 recovery and W-08 installation,
upgrade and qualification in the existing 190-slice program. Preserve acceptance
IDs, first owners, completed-slice evidence and the denominator. Qualify native
Helm and Flux without cxcli, including dependency cycles, owner exclusion/handoff,
interrupted migration, lost inventory publication, original lineage, retained
builds, permitted rollback, uninstall preservation and actual cluster-loss restore.
Independent observations must not pre-satisfy product-owned transitions.

Only after the 190 slices, add the cxcli catalog/wizard adapter and its integration
qualification. Reuse its infrastructure, configuration and Flux workflows; feed
the same product chart/values and expose status without duplicating lifecycle
logic. Source-chart integration must preserve the selected release ownership and
Helm semantics, not silently flatten the product into unmanaged manifests. The
adapter is neither a runtime dependency nor a prerequisite for W-08 completion.
