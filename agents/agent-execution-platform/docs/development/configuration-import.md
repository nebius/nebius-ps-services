# Original-owned desired configuration import

The private configuration database owner exposes `import_configuration()` for
inert desired state. It authenticates an original installation and a signed
configuration candidate, then atomically retains the import and desired head.
It exposes no public command, raw connection, SQL callback or caller-supplied
successful report. Active generation stays absent after initial import.

The separate [current native review compiler](current-native-review.md) consumes
the retained original payload and desired revision through this same original
database owner. Compilation checks the expected head and current project grants;
it neither imports a successor nor turns its unsigned result into a publication.

## Original custody and candidate identity

The [database owner](configuration-database.md) retains the actual migration
connection and protected original custody throughout the operation. Both replay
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
