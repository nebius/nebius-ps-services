# Current repository review correspondence

`observe_current_repository_review` is a private operation on the existing
original-custody configuration database owner. It compares one current repository
binding with signed declarations and protected project review from the current
desired import. It produces an observation, without changing persisted state or
granting later source access.

## Inputs and exact correspondence

The caller supplies the genuine domain and request, tenant/project, repository
identity and canonical `RepositoryBindingCreate`, plus the transport native-profile
identity, complete Create and `ConnectionEnrollment`. The provider profile/Create/
enrollment group must be complete when `provider_api_connection_id` is present and
absent otherwise. Connection identities come from the repository configuration.

The pure comparator requires one signed repository declaration matching current
scope, resource identity, immutable revision, configuration digest and all four
configuration fields. It checks the full inert revision projection through the
existing repository declaration owner. The product repository identity remains
distinct from the installation configuration repository's binding identity.

The transport must name a `git` native target; the optional provider must name a
`provider_api` target. Their definition IDs may differ. Each role reuses native
profile/reservation correspondence, including exact Create and enrollment bytes,
generation, authorization generation, authentication and destination bindings,
and captured identity integrity. Both commands name the same desired generation,
configuration digest and project review. Both comparisons use the same current
import, protected evidence and registry/release inputs.

## Transaction and authority

The observer requires Read Committed and keeps the existing isolation setting.
Within one original-owned transaction it acquires:

1. The desired head's update lock.
2. The selected repository head's share lock.
3. Every selected native-profile head's share lock, in sorted distinct ID order.
4. Every selected reservation's share lock, in sorted distinct connection order.

Immutable repository and native revisions are read with SQL byte bounds while
their heads remain locked. Separate statements after all waits check native
disablement and connection disconnection. This follows the existing writers'
head-before-connection order and observes fences committed before the observer won
its locks. A released observation establishes no continuing current-head claim.

Activity-free admission requires current project content/session authority and
both management grants. Authority and original custody are checked after reads
and waits, after tenant-context exit and before transaction completion. Successful
outer transaction exit and equivalent final admission precede result release.
The existing owner retains cancellation, worker joining and cleanup duties.
Any failed operation invalidates that owner; refusal tests use fresh custody.

## Result and effects

The result is frozen, redacted, bounded private metadata with a fresh document
accessor and refused generic serialization. It contains repository revision/digest,
shared import/review/release pins and each role's profile/connection revisions and
captured identity tuple. `qualified_for_runtime` remains false.

Raw configuration, ref contents, endpoints and credentials are absent. Observation
does not renew session activity, add audits or outbox rows, reserve or enroll
credentials, operate a provider, activate a profile, publish content or grant
source access. No public route, migration or additional review store is added.
Repository resource and ref names remain declarations without resolution proof.

## Verification boundary

Pure and owner-wiring tests cover exact declarations, closed inputs, optional-role
semantics, common pins, sorted locks, bounded SQL reads, authority/custody checks,
failed final admission and joined cancellation. Original PostgreSQL scenarios
declare signing, provider advancement, authority faults and lock barriers as
fixtures; product HTTP draft/revision, compilation, import and observation remain
the operations under test.

The reverse-order scenario declares a fixture-only identifier sequence inside
the HTTP server process. Both native-profile and connection resource IDs and
their audit IDs share one synchronized descending sequence. Product validation,
authenticated routes and persistent writes remain unchanged; the controlled
identities establish the adversarial lock-order input, not product ID-generation
qualification. Ordinary scenarios retain the product allocator. Installed import
and origin checks precede the fixture control.

The frozen local qualification passed six source and ordinary-installed runs,
with 182 matched cases per mode: 122 pure/owner-wiring, 19 retained backend and
41 original-input scenarios. It covers both mutation winner orders, reversed
role identities, expiry and cancellation across actual waits, unchanged rows
and independently observed cleanup. Four cleanup audits passed with no remaining
owned resources or temporary secret files. A separate non-intervening observer
verified the audit bindings and completion evidence; it adds no product scenario
or qualification credit.

Product package bytes, import origins and dependency versions matched. Installed
RECORD payload checks establish declared local file consistency, not upstream
authenticity or complete dependency-file capture. Expiry checks use real elapsed
but shortened fixture lifetimes; they do not establish a naturally elapsed full
session or 24-hour lifetime. Controlled signing, provider advancement and arrival
barriers remain fixture evidence. Earlier failed trials remain retained and are
not relabeled. Final reports and pins were retained and independently checked
after all owned trial processes exited.

This qualifies only local repository-review correspondence. Hosted-provider
access, enrollment, credential custody, ownership verification, lifecycle
authority, future currentness, public API/UI, runtime execution, full GRA-01
and original-slice acceptance remain open.
