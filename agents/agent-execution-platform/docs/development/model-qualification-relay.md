# Model qualification relay

The public API may hand an already committed probe operation to the private
protected application. It never receives the control database credentials or
performs qualification inside the public admission transaction. The governing
contract is [API-triggered protected qualification](../contracts/behavior/model-provider-administration.md#api-triggered-protected-qualification).

`QualificationRelay` accepts an installed HTTPS origin, protected client
certificate/key files and an explicit protected server CA file. It makes one
POST to `/internal/v1/model-qualification/execute` with only `tenant_id`,
`application_project_id` and `operation_id`. The selector is at most 8 KiB.
The client uses explicit TLS trust, hostname verification, no ambient proxy,
no redirects, no transport retries and a 30-second total request deadline.
OpenSSL loads the exact protected identity bytes through temporary private files;
those files are removed before the constructed client is returned.

The response must be a canonical, correlated `ProjectModelOperation` record for
`kind=probe`, bounded to 64 KiB. These are operation metadata, not a qualification
certificate, current authorization or proof of provider effects. An unavailable
or ambiguous transport raises the fixed `QualificationRelayError`; the public
owner preserves its original admission receipt and obtains actual state through
the operation owner. An exact retry can redeliver the same selector. Only the
protected durable one-send owner decides whether a send remains permissible.

`QualificationApplication` requires the exact concrete
`configuration_model_control.ModelQualificationControl`. It is intended for the
same private application as the gateway routes, behind `transport.private_config`.
Actual peer evidence comes from `LifecycleH11Protocol`; headers and public fields
cannot supply it. The control owner checks the current `model-probe-relay`
registration and restores the original admitted operation and authority.

The private handler admits only the fixed POST with a bounded JSON body. Body
receipt has a five-second deadline. Its asynchronous control call receives the
original ASGI scope, raw selector bytes and a concrete `threading.Event`.
Disconnect, the 30-second execution deadline or request cancellation sets that
event and joins the actual control task. Cleanup may finish after the deadline;
this does not permit more effects or another send. The handler never detaches
an owner, cancels its task in place of cleanup or accepts a caller success flag.

The focused unit checks cover selector/metadata bounds, fixed transport settings,
protected identity input, one-call/error behavior, peer provenance refusal and
retained cleanup at the ASGI seam. The control used by ASGI unit tests is an
explicit fixture replacement; those tests do not establish database authority,
role registration, a real TLS handshake or protected qualification effects.
Startup settings, private composite mounting and protected control composition
are separately owned. Genuine TLS, duplicate-handoff durability and integrated
qualification require their native proof before a whole-vertical claim.
