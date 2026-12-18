# Project model qualification

The initial profile binds an approved, project-owned self-hosted Responses model
to an immutable project candidate and its original authenticated base
configuration. It uses anonymous authentication, a null credential generation,
no connection grant and approved public synthetic input. It does not activate a
model, publish configuration, create an agent Run or confer ordinary intake.

## Public admission and protected execution

The existing Validate and Probe commands retain their closed revision/digest
request bodies and current originating-operation authorization. Validate checks
the current local settings, approval, connection and source identities and stores
a local-validation operation. Its success leaves the model head, active pointer
and qualification history unchanged.

Probe admission stores the original candidate, connection, authority and full
canonical startup approval document. Missing private relay configuration produces
a durable failed operation with `qualification_unavailable`. A configured
concrete relay supplies transport availability only. After the public transaction
commits, the route sends the exact tenant, project and operation selector through
the fixed mTLS relay. It never sends a caller-selected destination or credential,
and the public API never receives the control database credential.

An exact HTTP retry reauthorizes the original actor and original operation before
returning the immutable admission receipt. It can redeliver the same accepted
selector after an uncertain private handoff. The protected C10 owner alone
distinguishes never-claimed, running, terminal and unknown operations. A durable
one-send claim precedes executor dispatch. Status GET reads the actual operation;
an admission receipt is not completion. No queue, autonomous scanner or detached
background job is introduced.

A protected refusal before any send claim stores the original operation as
failed with `qualification_unavailable`. It rechecks current actor rights after
the operation lock and cannot replace a running, unknown or completed operation.

## Fixed probe and independent evidence

The fixed executor makes at most one POST to the original approved loopback TLS
destination. It accepts no proxy, redirect, retry, caller executable, remote
reference, tool or background/provider persistence. The selected profile has a
60-second execution ceiling. Its actual deadline is the earliest of the original
grant expiry, original budget deadline and the database claim time plus the
selected settings deadline. Cleanup may continue after that deadline but admits
no further effects.

The parent checks the selected request, policy, model, depth and exact byte hash
before dispatch. The fixed executor independently checks the captured claim time
and selected duration before opening a socket. A future claim time, a duration
above 60 seconds or a cutoff beyond the captured duration is rejected. It never
substitutes the longer qualification-consumption window for execution time.

The response is bounded finite SSE with the original request and event schemas.
After consuming the declared response length, the executor performs bounded
orderly TLS shutdown. Extra application data, ragged EOF, incomplete framing and
timeout cannot become successful completion. Real TLS behavior must be tested
with the independently owned controlled target; inert sockets do not qualify
OpenSSL shutdown semantics.

Only the protected target child writes the observation pipe. The executor cannot
author target observations. The parent retains the original live owner and joins
actual target bytes and request counts with independently observed process,
listener and pipe quiescence. The verifier compares those bytes with the
executor's retained bytes, original signed artifacts and exact protected fixture
manifest. C10 supplies reservation and accounting state separately. Missing,
extra, inconsistent or unavailable evidence fails closed; uploaded JSON cannot
replace a lost live owner.

The reported effect count concerns unexpected requests to this controlled target.
It is not proof of operating-system-wide isolation, real provider billing,
inference quality or general model compatibility. A complete synthetic usage
record has explicit protocol receipt/pricing identities and zero emitted cost;
the verifier does not invent unknown usage or pre-settle the reservation.

## Immutable qualification and publication consumption

Migration 35 stores scoped model operations and immutable qualification records.
Runtime may create/read operations but cannot complete them or read/write private
qualification history. It also removes runtime table-level insertion/update
authority over protected model activation columns, retaining explicit grants for
ordinary draft fields. The existing model head remains the sole active revision.
The separately owned gateway migration enforces the active-head/association
invariant.

The protected qualification writer reauthenticates its actual migration identity
and current project authority. It reads the genuine completed C10 grant,
reservation, report and receipt, then stores Q and terminal operation status in
one transaction. It does not accept a supplied successful result. Original
approval rows and their order are reconstructed losslessly from the retained
startup snapshot; the complete canonical hash must match the original source
pin. Original presentation whitespace is not retained.

Q contains original base configuration B, grant and completion provenance, exact
project/connection/settings/source pins, target and artifact identities, original
authority fences and retained evidence hashes. It contains no future publication
P or P-verification identity. The completed report is hashed before Q, avoiding a
self-reference.

Fresh use of Q for a new or changed mapping requires:

- Current publisher authorization, original principal/provider/recovery and
  project fences, and no explicit grant revocation.
- Exact original immutable candidate and connection identities under connection
  locks acquired before model locks.
- `now < min(original grant expiry, original budget deadline)`, rechecked after
  waits and before commit.

Base supersession alone does not invalidate completed evidence inside that
window. Replay returns immutable historical Q without extending its expiry or
authorizing another send. Both qualification-writer transactions recheck current
actor rights after the deployment lock and look for original Q before fresh
candidate checks, including when another writer completed during observation.
Exact unchanged active carryover uses the actual signed
predecessor and current active association; an input flag cannot bypass fresh-use
expiry. Carrying active revision A preserves the state and blockers of a newer
draft B. Only activating the selected newest head clears that head's blockers.
A later whole publication still requires its own review, verification and
fresh gateway load.

## Validation boundaries

The focused unit controls cover canonical record decoding, lossless approval
reconstruction, current operation authorization, connection-before-model lock
order, fixed transport behavior and independent observation comparisons. The
native backend tests are authored to exercise local validation, unavailable
probes, current-rights replay and runtime privilege denial using existing owned
HTTPS/PostgreSQL fixtures; those native tests have not yet run for this candidate.
Positive C10 execution, actual TLS behavior, concurrent duplicate handoff,
cancellation and final publication require their separately declared
combined native trials. Unit fixtures and collected tests are not successful
qualification evidence.

## Original-owner capability records

The capability-record reader now retains the actual completed verification owner,
original connection and binding, live context and transaction identity. It checks
the retained report, one-send claim, accounting, scope and current authority, and
rechecks expiry and custody before returning detached diagnostic material.
Missing required originals refuse extraction. Caller objects or diagnostic
digests do not substitute for original ownership.

The current synthetic transport class records execution-only evidence as
unavailable, with null fields, fixed blockers and an empty options list. It
cannot publish reasoning, token-limit or cache capabilities. Independent review
found zero findings; 346 retained component tests and the combined 1,304-case
unit run pass. No genuine native extraction, executing gateway, provider probe,
schema change, runtime wiring or successful activation is claimed.
