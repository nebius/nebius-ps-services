# Pending Case message authority

`resolve_pending_message_authority` is an unmounted private reader for received
messages. It validates the stored thirteen-field input, canonical request and
command digests, exact Case/generation/objective, and the contributor's original
six-field session reference. It returns immutable current project, registration
and source observations. It creates no worker grant or final command outcome.

The caller owns the tenant/RLS transaction and Case-before-binding locks. It must
independently authenticate its worker and exact stored command/input, binding and
build, then recheck the observations and deadlines immediately before any later
commit. This component supplies none of that worker authentication or application
authority. It is not a public route or a replacement session API.

The existing `Domain.current_project_authority` owner resolves only the original
session, requiring active content access, `chat.use` and `case.contribute`.
Later login or an extended session expiry cannot replace the admitted reference
or deadline. Current Case ownership or shared-audience membership is checked
separately. `CaseAuthority.historical_source` checks current source grants while
preserving the original source, audience, registration and policy. Target,
provider, recovery, authorization and source-freshness fences remain enforced.

Fresh database time is checked after waits, including failure paths. Known
revocation or missing shared membership is a private denial observation;
unavailable, malformed, stale or retargeted evidence is unavailable. Original
command/session/generation expiry is expired. These observations do not settle a
receipt. Closing intake or expiry of the initial START deadline does not discard
an already received message.

The create-only resolver retains its behavior; only its original-session lookup
is shared. There are no service, migration, public API, application, Event or
Temporal changes. The separate SIGNAL storage owner and later authenticated
message application remain independent work.

Focused unit checks execute the real producer and authority owners at the SQL
boundary. PostgreSQL criteria cover actual stored original sessions, source
presence and absence, current revocation, source narrowing, unavailable authority,
shared-audience removal, wrong scope and expiry after a real lock wait. The native
fixture supplies declared prior registration/source evidence. Those criteria need
the owning coordinator's isolated database/API slot and resource cleanup owner;
collection or unit passes are not native qualification.
