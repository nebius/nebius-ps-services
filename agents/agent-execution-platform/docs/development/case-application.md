# Case application storage

Migration 30 adds storage for the published initial create matrix. It does not
implement authenticated Case application. There is no worker, Activity, API,
writer role, authorization boolean or changed Case GET behavior in this increment.
Runtime receives SELECT only on the four new tables.

Migration 33 extends those same owners for ordinary messages. It adds no table,
API, Activity, queue, worker operation, runtime write grant or SECURITY DEFINER
function. `commit_case_message` remains a reserved future operation. Current
worker enrollment and the initial-create operation do not authorize it.

The existing immutable Case remains the admitted projection zero. Existing
commands, inputs, public receipts, workflow bindings and Case fences retain their
owners. The new records are:

| Table | Purpose |
| --- | --- |
| `case_application_heads` | Exact intake association and separate processed-command, transition, projection and Event watermarks |
| `case_transitions` | Immutable transition identity, decision digest, recovery epoch and canonical replay evidence for the existing final receipt |
| `case_projections` | Append-only Case projections, linked to the producing transition |
| `case_events` | Case-created and conversation-changed Events, linked to their projections and transitions |

The implemented profile is generation-one create followed by ordinary messages.
It does not implement other command kinds, sealing or reopening. Migration 33
follows 32; the original migrations 27, 30 and 32 remain byte-for-byte unchanged.
No migration backfill creates a head, final receipt, projection or Event.

## Consistency and authority

Scoped foreign keys join the exact existing Case/intake/command/binding records.
Canonical bytes must decode to the stored JSON and match their SHA-256 digest.
Immutable rows cannot be updated or deleted. The head retains its original intake
command and recovery association; only its four cursors advance, one command at
a time. Each transition has its own immutable historical recovery epoch.
The transition's retained receipt must equal the existing public receipt; it is
replay evidence, not another authority to choose an outcome.

Deferred constraint triggers check complete tuples at commit. Applied requires
receipt, processed cursor one, transition one, projection one and Event one.
Rejected or expired requires the final receipt and processed cursor one, with
projection and Event zero. Each negative receipt has a bounded reason code.
Unavailable evidence leaves the received receipt and zero cursors, without a
transition or fabricated Event. An absent head also represents no storage progress.

Checks also run for changes made solely to receipts, bindings, messages, commands,
inputs or the head. They use the actual intake association, so approval-only streams and
legitimate admission sequence updates remain independent. Retained recovery epochs
are historical associations. They are not compared to current registration or
fence state, and cannot prevent current invalidation or recovery.

The initial applied projection preserves the admitted Case fields except its
version and update timestamp. It remains received with no Run or investigation.
The saved cursor remains opaque historical data. The separately implemented
[detail reader](case-projection-reads.md) now selects the latest committed
projection and generates its own authorized cursor. That reader creates no
application tuple or worker authority.

## Ordered conversation storage

The existing immutable five-field `case_messages.record` stays the single message
owner. Migration 33 adds Case-wide `conversation_sequence`, generation and nullable
command/binding/transition association columns. `revision_id` is generated from
the existing canonical `record_digest`; admission supplies no second message or
revision identifier. The original admitted seed defaults to sequence one and has
all three association columns null. Follow-ups require all three, with deferred
foreign keys to the exact scoped transition. Conversation uniqueness excludes
generation so a later reopen implementation cannot restart its sequence.

The original seed must match the initial intake's command and input. Its presence
alone is not conversation publication: future authorized readers must require an
applied initial receipt. Rejected, expired and unresolved initialization do not
publish it. The initial create still emits only `case_created`.

Every resolved message consumes the next contiguous command and transition.
Applied messages append one exact contributor/text/received-time record, one
projection and one `conversation_changed` Event. Rejected or expired messages
append no business tuple and retain the projection version at their decision.
Later successful messages never rewrite those historical receipts. Received and
reconciliation-required commands cannot be skipped. Negative initialization allows
only ordered negative message outcomes.

Command sequence, transition sequence, conversation sequence and projection/Event
versions are checked independently. Conversation numbers come from the indexed
Case-wide message owner under the Case fence; they are not PostgreSQL sequences or
copies of command numbers. The head retains its initial command association while
each follow-up transition references its own command. Exact expected-head CAS
replay adds no row and keeps the stored message/Event identities.

Each applied projection preserves the previous projection except version and
update time. Its Event has null Run, actual Case/generation/binding, command
causation and matching version/commit time. Objective, status, steering,
authorization, investigation and active Run are unchanged. Event summaries and
references need no message text or original session reference.

The message decision digest uses the selected closed `commit_case_message`
preimage: scope, Case/generation/binding/command, immutable input digest, expected
objective and transition sequence, plus schema version and operation. It excludes
outcome, reasons, timestamps and generated business IDs. This deterministic
association is not application authority. The stored transition remains exact
replay evidence for the existing final receipt.

The future commit owner must authenticate the worker and exact binding/build,
validate the current positive fence and original human/source authority, preserve
tenant-before-session and Case-before-binding lock order, and recheck database
time and all original deadlines before writing. None of those grants follows
from successfully storing a tuple. Network calls remain outside SQL transactions.

## Selected protected terminal census

The [selected census contract](../design.md#selected-protected-case-terminal-census)
is integrated as an unnumbered private component over the protected Case SQL
owner. Retained evidence covers 54 distinct controls and a separate 52-control
destination run; these overlapping cohorts are not additive. The terminal writer,
producer admission, genuine enrollment, ordinary installation and full workflow
qualification remain unfinished.

The helper accepts only Case/binding and authenticated peer selectors, derives
scope from current originals, and returns void within the sealing transaction.
Two application-owner-only PERMISSIVE SELECT policies supply project-complete
graph visibility for the exact command-control session/application-owner role
pair. Ordinary graph policies, FORCE RLS and runtime grants remain unchanged.

The helper must enforce READ COMMITTED itself and have catalog-verified
VOLATILE semantics. Acquire Case fence before workflow binding, followed by
SHARE locks on task_permission_heads, task_permission_records,
task_permission_authorities, approvals, task_graph_revisions and
task_graph_contexts in that order. Recheck authority and expiry after waits;
fresh project-wide queries refuse if any row exists. Keep locks through the
same terminal commit. Cancellation, timeout, deadlock or savepoint rollback
cannot produce successful sealing.

Required controls include another principal's hidden graph rows, both writer
arrival orders, and rejection of an older REPEATABLE READ snapshot after a
second connection commits a row. The matching READ COMMITTED post-wait query
must observe that row. Private-wrapper tests establish component mechanics only.
Unknown producers or catalog drift refuse. Genuine enrollment, ordinary
installation, the terminal writer and complete workflow qualification remain
separate.

## Verification boundary

Before this extension, four M30 native tests passed using actual API intake for populated predecessors, then
explicit fixture-owner SQL for candidate application tuples. They exercised upgrade
and repeat migration, complete and incomplete tuples, immutable replay/conflicts,
scoped joins, independent watermarks, old-table-only mutations, read-only runtime
grants and existing approval admission. Owned fixture cleanup completed and the
container, volume, fixture directories and candidate processes were absent afterward.

Those fixture writes prove storage constraints only. They do not prove worker
authentication, C10 publication, current deployment authority, Temporal application
or release qualification. Existing owned service cleanup remains with the native
fixture; no new service or runtime controller is introduced.

Six M33 PostgreSQL criteria passed in a complete native trial using actual HTTP
admission and explicit fixture-owner SQL for application tuples. They cover populated
32-to-33 upgrade/repeat, applied-negative-applied ordering and immutable replay,
unresolved/negative initialization, incomplete and mismatched tuples, old-owner-only
mutations and runtime INSERT denial, RLS, rollback/concurrent head CAS and existing
approval admission. An attempted older-receipt rewrite after later application also
rolled back. Verification used captured application source and immutable Python
dependencies. Entry and final import checks passed; independent postflight verified
unchanged source/runtime and absence of the exact owned processes, listener ports,
container, volume and private directories. The memory monitor joined.

An earlier trial had six passing test bodies but failed its final private import
profile check. Its failed aggregate remains separate evidence; the later successful
trial does not relabel it. These results retain the storage-only boundary above.

Unit checks exercise migration ordering and idempotent dispatch; they are not
PostgreSQL constraint proof. Existing predecessor fixtures omit only the forward
migration during setup, then restore current upgrade behavior. The separate
historical and combined-migration fixture adaptations were collected, but were not
executed by this six-criterion trial.

The governing contracts are the
[first-create matrix](../contracts/behavior/asa-aep-api-boundary.md#ticket-initialization-authority-and-case-events)
and [message storage extension](../contracts/behavior/asa-aep-api-boundary.md#received-message-application-storage),
plus the [ordered command protocol](../contracts/behavior/workflows-and-effects.md#ordered-commands-admission-and-temporal-handoff).
PostgreSQL 18 supports transaction-deferred
[constraint triggers](https://www.postgresql.org/docs/18/sql-createtrigger.html)
and [stored generated columns](https://www.postgresql.org/docs/18/ddl-generated-columns.html).
The existing forced row-security policies and runtime privileges remain in place.
