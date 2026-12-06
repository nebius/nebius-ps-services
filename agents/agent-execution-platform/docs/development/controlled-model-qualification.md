# Controlled model qualification fixture

`model_configurations.qualification_fixture` owns one fixed synthetic Responses
target and its actual executor lifecycle. C10 prepares it without a listener,
freezes its manifest in the original signed configuration and retains the live
object. After resolving the genuine grant, reservation and durable one-send
claim, C10 binds the exact attempt and invokes `execute_and_observe` with its
required `threading.Event` cancellation input. Manifest
bytes and factory construction never grant permission to send.

The closed manifest explicitly pins the full loopback HTTPS endpoint, protected
CA, fixture and executor source digests, selected wire contract, request and
finite SSE response. It preserves the separate model, provider, authentication
profile and authentication target identities. `expectation_sha256` identifies
the original expectation document; `response_sha256` identifies emitted SSE
bytes. The selected port must already be part of the approved endpoint. An
occupied port fails the original attempt; no alternate URL is allocated.

Only the fixed TLS target child inherits the observation pipe writer. The fixed
executor child imports `qualification_probe.execute_fixed_probe` and receives
only its own input/result descriptors, endpoint and CA. Neither child receives
ambient environment/proxy settings. Both use the ordinary installed application
with isolated Python startup; a source checkout or old installed wheel does not
establish native qualification of changed source.

The target emits exactly the selected `response.created` and
`response.completed` SSE frames. Its actual handler records all requests,
including rejected or extra requests. Bounded raw target bodies remain on the
live owner; the separate observation contains their hashes, sizes, method, path,
status and emitted usage. After the finite Content-Length response, the executor
initiates bounded TLS shutdown with `unwrap()`. The target requires a strict
`close_notify`, rejects and retains trailing application bytes, and answers with
its own `unwrap()`. Both immediately close the returned raw socket without
plaintext communication. Ragged EOF, unknown shutdown and timeout fail closed.
Neither side waits for the other's TCP close before initiating TLS shutdown.
Extra requests, malformed or excess observations,
truncated framing and missing EOF cannot be silently discarded. These counts
cover this controlled target, not global operating-system effects.

The parent retains both process handles before any input-file context closes,
session groups and the listening socket. It creates and retains the exact private
TLS directory and files, then removes them only after positive child absence;
target termination cannot strand a child-owned key directory. Cancellation is
checked before allocation, before each child dispatch and in existing bounded
I/O loops. It stops owned work and grants no dispatch authority; in-flight I/O
remains subject to exact cleanup and the original deadline.
The required original `claimed_at` and captured `execution_seconds` accompany
that deadline. The duration is bounded by the shared initial-profile ceiling;
the supplied cutoff cannot exceed the original claim time plus that duration,
and remaining time cannot exceed the captured duration. The fixed executor
rechecks the same values without creating a fresh budget at child startup.
It drains bounded pipes while the executor runs, proves executor quiescence,
then stops target acceptance, joins the target, consumes EOF and closes the
listener. Unknown cleanup retains custody and leaves evidence unavailable.
Reusing an attempt or reconstructing an owner from stored JSON is rejected.
Only C10's already committed completion may replay after a process restart.

`read_controlled_responses_evidence` resolves the exact live owner and attempt.
The independent verifier in `qualification_probe` grades the original request,
response, target observations and parent lifecycle facts. C10 supplies actual
reservation/accounting reads. Synthetic emitted token usage is protocol
evidence, not real inference, provider billing or qualification of another
endpoint. The focused unit tests exercise framing, source pins and custody with
substituted boundaries; native process/TLS and genuine C10 transaction validation
must be declared and run separately. A component trial must pin the installed
fixture and executor bytes and original input hashes, declare its fixed loopback
endpoint, retain exact child/directory/socket ownership, and record actual output.
The native controls cover orderly completion, extra request and response data,
additional connections, ragged shutdown, a slow response against the original
cutoff, failed child handoff and cancellation.
They do not establish genuine C10 grants, reservation settlement or qualification
publication. Reusing the declared endpoint uses `SO_REUSEADDR` for TCP TIME_WAIT,
never `SO_REUSEPORT`, another port or a replacement signed binding.
