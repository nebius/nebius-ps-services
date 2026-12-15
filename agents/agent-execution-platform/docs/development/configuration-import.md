# Original-owned desired configuration import

The selected current-source path exposes `import_configuration()` only on the
genuine Domain enrollment owner. Implementation remains pending. It authenticates
an original installation and signed configuration, then atomically retains
import, desired head and current-source accounting.
It exposes no public command, raw connection, SQL callback or caller-supplied
successful report. Active generation stays absent after initial import.

The separate [current native review compiler](current-native-review.md) consumes
the retained original payload and desired revision through its separate original
configuration database owner. Compilation checks the expected head and current project grants;
it neither imports a successor nor turns its unsigned result into a publication.

## Selected current-source participant

Move the fixed import entry to the exact live Domain enrollment owner and remove
the configuration-owner write facade without an alias. Keep separate original
configuration-owner sessions for observations, review compilation, launch reads
and allocation inventory. Enter the current-source prologue before platform or
publication access. The retained connection commits import, desired head, one
source tail and enrollment-head accounting atomically.

Select the closed `configuration_import` family. Its identity binds deployment,
environment, operation ID, existing request digest, generation, import-record
digest and retained-input digest. It creates no tenant, principal, model-operation
or idempotency-scope authority. Dispatch it before model-family idempotency reads.
Extend closed identity/request and witness dispatch for exactly
configuration_publication_imports and configuration_publication_heads. Require
import insertion and head insertion/update with exact keys and retained original
bytes; refuse unrelated changes.

One terminal admit has no predecessor source operation, source-operation revision
1, succeeded state, no plan and zero future reserve. This revision is distinct
from the advancing enrollment head. Exact replay adds no tail, charge or lease
acquisition. Changed request, cross-family operation-ID collision, stale head,
closed enrollment and expired positive-use authority refuse. Preserve genuine
original-custody and replay checks.

Preserve signed configuration/release/policy verification, review ancestry,
repository/installation joins, actual acquired coordination and lease, recovery
generation, generation/fence CAS, cancellation and joined cleanup. External
verification stays outside SQL locks. Charge inserted rows and each row's
positive growth; shrink cannot offset growth. Preserve the 4,096-row/64-MiB bound
and separate two-row/96-KiB close reserve. Keep current-policy admission closed.

The fourteen-path contribution modifies domain_enrollment.py,
configuration_database.py, configuration_publication.py, c10_source_delta.py and
source_tail_records.py; adds configuration_import_source_originals.py,
configuration_import_source_records.py and a unit source-participant module;
and updates the import integration test/fixture, current-native-review,
control-launch-authority, budget-allocation-inventory and import unit callers.
The shared fixture supplies genuine enrollment/import custody; unrelated
observations keep their configuration owner. Preserve old-owner refusal tests.

M71's source-record guard checks chain continuity without enumerating source
identity kinds. Its model-operation constraint is outside this two-relation path.
Do not invent a model operation, change that constraint or allocate a migration.
Ordinary-installed M71 qualification must observe product enrollment, first
import, exact replay and successor import. Cover request conflict, custody,
hidden state, capacity, locks and cancellation with independent postconditions
and cleanup. Preserve the prior failing current-import trial and 449 partition
checks. Implementation, genuine current success, installed and full-unit delivery
remain separate and unqualified.

## Original custody and candidate identity

The Domain enrollment owner retains the actual migration connection and protected
original custody, preserving the [database contract](configuration-database.md). Both replay
lookup and final import use that same connection. Each transaction checks schema
provenance, the exact original platform/pin pair and an unset mutation seal before
taking the deployment lifecycle guard. A shared platform row lock prevents seal
or recovery changes while allowing historical C10 readers to finish.

Candidate deployment, environment and configuration repository identity must
match the authenticated installation. Generation 1 also matches its retained
reviewed commit, configuration payload and release. Successors require the exact
expected generation and independently reviewed parent commit at both lookup and
final locked CAS. An intervening import cannot supply missing reviewed ancestry.

Every new import authenticates signatures, merged review, the complete release
and reference closure, and the fixed model/service association. Original loader
bytes are retained without the review-reader credential. Exact operation replay
returns its immutable receipt after current original and unsealed checks;
different request bytes cannot reuse that operation identity.

## Actual coordination and atomic storage

The coordinator must actually acquire the Namespace, Lease and attempt receipt.
Import joins its scope, operation and configuration digests to the candidate,
and its target origin, CA and namespace UID to original custody. A constructed
lease or coordinator type alone is insufficient. External review, signature and
coordination checks run outside SQL locks; original custody is refreshed before
each SQL phase. Cross-system observations are sampled, not atomic with SQL.

The final transaction rechecks ancestry, desired generation, original recovery,
monotonic fence, lease lifetime and cancellation before committing both rows.
Cancellation joins the actual worker before closing its connection and releasing
original credential/witness custody. A cancelled write cannot leave only the
import row or only the head update. Normal pending-cleanup ownership is retained
when closure cannot yet be confirmed.

## Desired content and allocation authority

The imported tenant policy is authenticated content. Its digest is not a current
allocation revision and grants no spending permission. Until the protected
allocation publisher and its authoritative current-state interface are composed,
new verification issuance, reservation/send dispatch and activation refuse with
`configuration_current_policy_unavailable`. Historical reconciliation and exact
non-dispatch receipt replay remain available.

Model qualification consumes an already imported desired state; it no longer
imports implicitly through an unrelated connection. The original signed policy
and C10's own ledger do not prove conservation across application consumers or
domains. Current allocation, provider execution, gateway cutover and complete
runtime qualification remain separate obligations.

## Qualification boundary

Unit tests model transaction and cancellation mechanics. Local integration trials
use actual signed fixture inputs, product-created installation state, PostgreSQL,
and acquired coordination against the original TLS target. Independent reads
check exact import/head state, absent activation and spending rows, and cleanup.
Faults and lock interleavings are declared separately from positive trials; they
do not seed a successful import or grant. See the current handoff for completed
verification. Local results do not qualify a remote repository, cloud installation
or any complete delivery slice.
