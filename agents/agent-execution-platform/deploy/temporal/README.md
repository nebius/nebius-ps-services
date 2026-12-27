# Temporal frontend assembly

This is the initial C-08 frontend-only assembly. It links Temporal Server
`v1.32.3` and API `v1.63.5`, built with Go `1.26.11`. It uses upstream server
construction, TLS, persistence and shutdown. It does not start history, matching,
system workers or `internal-frontend`.

The [server patch](https://github.com/temporalio/temporal/blob/v1.32.3/go.mod)
supports OpenTelemetry Go `v1.47.0` across the core, logs, SDK and trace modules.
Keep them aligned to retain the
[attribute length fix](https://github.com/advisories/GHSA-q7gw-24fr-5p69).
The earlier live frontend trial used `v1.32.2` and covers that version only.

From the application root, install Go `1.26.11`, then prepare and check:

```sh
make sync-temporal
make check-temporal
```

`GO` may name an explicit executable path. `TEMPORAL_JOBS` defaults to `2`;
ordinary `GOCACHE`, `GOMODCACHE` and `GOPATH` configure external caches.
Preparation may download modules and verifies them against committed checksums.
It includes the dependency-test packages needed by `go mod tidy -diff`, which
also rejects required manifest changes without rewriting `go.mod` or `go.sum`.
Checks require the exact local compiler and disable workspace overrides and
module/toolchain downloads; a missing dependency cache fails. The targets are
included in the application's existing `sync`, `check` and `check-offline` paths.
The latter selects portable tests for the whole project; its Python wheel build
steps may still fetch isolated build dependencies. It is not a network sandbox.
See [Go toolchain selection](https://go.dev/doc/toolchain) and
[module controls](https://go.dev/ref/mod#environment-variables).

To retain an executable, from this directory with the same toolchain and caches:

```sh
GOTOOLCHAIN=local GOWORK=off go build -mod=readonly -p=2 \
  -o /path/to/output/aep-temporal-server ./cmd/aep-temporal-server
go version -m /path/to/output/aep-temporal-server
```

The build command is local compilation. Linux amd64 packaging, live service
execution, the P-38 authentication matrix, retained worker routing and release
qualification require their own evidence.

## Startup inputs

```sh
aep-temporal-server \
  --config /protected/temporal/server.yaml \
  --policy /protected/temporal/policy.json \
  --policy-sha256-file /protected/installation/policy.sha256 \
  --service frontend
```

The upstream configuration must configure frontend certificate-required mTLS,
including every SNI host override, with a server certificate, private key and
client CA. Frontend `rpc.httpPort` must be zero. A separate dynamic configuration
file is rejected. The immutable static client sets exactly
`frontend.enableTokenNamespaceEnforcement=true` and
`system.disableStreamingAuthorizer=false`; other values retain upstream defaults.
Use ordinary production logging; debug/development logging and nonzero pprof
ports are rejected because debug surfaces can expose configuration or request
details. This restriction is not a claim of complete upstream log redaction.
Prometheus configuration remains available under its existing owner. Diagnostic
listeners remain deployment, network and observability responsibilities and are
not qualified here. The frontend checks do not make every network listener mTLS.

The policy and pin are separate regular, single-link files owned by the process
user, with no group or other permissions. Paths must be absolute and canonical;
no component may be a symlink. The pin file contains exactly 64 lowercase hex
characters, optionally followed by one newline. Verification hashes the opened
policy bytes before parsing. This pin detects substitution; it is not a signature
or proof of approval. The installation/release owner authenticates provenance.

The closed policy shape is:

```json
{
  "schema_version": 1,
  "policy_id": "approved-policy-id",
  "deployment_id": "approved-deployment-id",
  "environment_id": "approved-environment-id",
  "bindings": [
    {
      "workload_id": "approved-relay-id",
      "role": "relay",
      "namespace": "approved-namespace",
      "san": {"kind": "dns", "value": "relay.example.invalid"},
      "certificate_sha256": "0000000000000000000000000000000000000000000000000000000000000000"
    }
  ]
}
```

The zero digest is an illustrative placeholder, not an accepted certificate.
Worker bindings additionally require `worker_deployment_name`, `worker_build_id`
and `release_digest`. Other roles must omit those fields. These values bind
protected identity metadata; they do not prove the running worker's code or
release. The authenticated worker adapter and C-10 registration own that join.

The parser accepts at most 1 MiB, 1–1024 bindings and eight levels of JSON nesting.
Identifiers are 1–256 ASCII characters beginning with an alphanumeric character,
followed by alphanumerics or `_ . : / -`. SANs are exact ASCII DNS names (at most
253 characters) or absolute URI strings (at most 2048 characters); no wildcard,
userinfo, fragment, whitespace or backslash. Digests are exactly 64 lowercase
hex characters. Duplicate decoded keys, unknown fields, null required values,
repeated workload/SAN/leaf identities and the `temporal-system` namespace are
rejected. The policy is loaded once, never watched or mutated.

## Authorization boundary

Each RPC independently resolves the actual verified TLS peer. All accepted chains
must identify the presented leaf, its validity must include the current time,
and exactly one approved raw SAN and DER-leaf digest must match. CN, normalized
URI/DNS names, bearer headers and caller Claims cannot supply authority. Only
fixed denial codes are emitted by the policy code.

The role matrix is compiled in `internal/access/authorizer.go` and matches the
[selected packaging contract](../../docs/contracts/behavior/packaging-configuration-and-deployment.md#temporal-server-implementation-selection--2026-12-04).
Every namespaced request must name the binding's exact namespace. Namespace-ID
lookup is rejected. The three embedded cross-namespace workflow commands may
target only that namespace; an empty embedded namespace has the upstream API's
inherit-current-namespace meaning. Nexus commands are rejected as well as Nexus
RPCs. Unknown protobuf request types, unknown fields at the authorization
boundary, unknown command kinds and mismatched command oneofs fail closed.

Both worker poll RPCs also require `identity` to equal the verified peer's
`workload_id`. Their canonical `deployment_options` must name that binding's
exact deployment and build, with `worker_versioning_mode=VERSIONED`. Missing
options, another approved worker's values, unknown versioning modes and unknown
fields in checked nested poll messages are denied before the native handler.
Requests are never rewritten. This check grants no task-queue authority.

The pinned [Go SDK 1.44.0 pollers](https://github.com/temporalio/sdk-go/blob/v1.44.0/internal/internal_task_pollers.go)
send canonical options together with deprecated worker capabilities and, before
capability negotiation, a workflow checksum. Nonempty deprecated build,
deployment and checksum strings must agree with the peer binding. Their presence
is allowed, and the legacy proto3 boolean does not substitute for canonical
versioning. Faithful normal and sticky poll shapes remain accepted.

All mapped roles may call `GetSystemInfo` without a namespace and unary
`Health/Check` for exactly upstream `frontend.WorkflowServiceName`. Empty health
service names, other services, Watch and all streaming handshakes are denied.
This grants no application tenant, Case, project, task-queue or effect authority.

Rotation requires a newly approved policy and restart/drain of every serving
process. Removing a pin does not revoke existing processes until they adopt it
and drain. No policy hot reload, CRL/OCSP, instantaneous revocation or complete
internal-service compatibility is claimed.

## Checks and remaining qualification

Component tests use generated pinned protobuf requests, real synthetic CA
certificate verification and the actual upstream authorization interceptor.
They cover policy/file bounds, peer reauthentication, expired existing contexts,
spoofed Claims/headers, role/method/namespace decisions, embedded commands,
health scope and startup listener controls without starting a service.

Poll-binding regressions exercise the actual pinned native authorization
interceptor and an owned loopback gRPC listener with real TLS 1.2/1.3 peer
extraction. Matching approved peers reach fixture handlers once; identity,
deployment, build and alias spoofing, missing or unversioned options, nested
unknown fields and foreign namespaces reach them zero times. Generated
certificates, request fixtures and observer handlers are test setup. These checks
do not start a Temporal server, matching service, Case worker or observer, and
do not prove installed worker code, positive Case polling or release custody.

Complete role/namespace/internal and bootstrap behavior, supported streaming
behavior, worker build routing, Linux images and full P-38 remain separate
qualification work. Do not expand the allowlist automatically in response to a
denied call. The local running-server subset below does not qualify these wider
obligations.

The initial 245 component cases and actual Darwin ARM64 build pass. Twenty later
cases additionally exercise real upstream TLS provider handshakes over bounded
in-memory pipes for TLS 1.2/1.3 and default/SNI CA selection, then feed the actual
verified connection state through the authorization interceptor. The shared
check-temporal target passes on that candidate. No listener or Temporal server is
started by these tests; hosted CI, Linux and P-38 qualification remain separate.

A later frozen local frontend trial passes actual approved mTLS health and server
information, anonymous/wrong-CA TLS refusal, unapproved-leaf and incorrect-health-
scope denial, and exact HealthWatch denial. The pinned stream path is checked as
Unknown plus the fixed authorization message with absent details and no data;
an arbitrary Unknown is insufficient. The selected server remains healthy after
refusals. SQL schemas 1.19/1.14 and the empty-to-startup records are observed
independently, with exact membership and no workflow executions. Seventeen
independent cleanup checks and source/runtime postflight pass; previous failed
trials are retained. This proof starts only frontend, not history, matching or
workers, and establishes neither deployment nor complete P-38/upgrade/telemetry
qualification.

## Memory governance workflow

The [Memory worker package](internal/memoryworker/governance.go) exposes
`Register` for the `support-ingestion` worker. It registers
`MemoryGovernanceWorkflow` and `advance_memory_request` together. The
frontend executable does not poll this queue. The owning composition
must provide an authenticated Memory owner and an independent
[journal reader](internal/memoryworker/journal.go). Register both SDK
names on each active build.

The start carries only the admitted request coordinates, digest and
absolute deadline. The workflow rejects Case children. The Activity
checks its actual namespace, workflow, queue and execution and gives the
owner the SDK Run ID. The owner must verify the original start, bind the
worker identity and enforce the deadline and current fences in storage.
Both Memory and Case inputs use the [bounded reader](internal/wirejson/object.go).

Registration reads the stored state. An applying request resumes at
settlement. A completed, rejected, expired or unresolved receipt returns
without another write. Only a temporary registration read failure with
no result can request another attempt through the owner interface.
Temporal limits registration to five attempts. Each write gets one
attempt. The owner must serialize transitions against the preceding
receipt and resolve lost replies before any further mutation.

The Activity looks up a recovery acknowledgment by tenant, project
and request. Verify the original target and revision, request digest,
denial epoch and journal position and digest before reporting recovery
safety. Later transitions cannot discard the acknowledgment. A deletion
under reconciliation must remain denied with purge held. A legal hold
can outlive processing and never restores access. The SDK tests use
in-memory owner observations. Run `make check-temporal` at the application
root with the prepared cache. This does not verify a running worker,
the durable inbox, journal, publication, purge or release routing.

During restore preparation, [CheckReplay](internal/memoryworker/replay.go)
compares a complete, independently sealed project manifest with observed
denials on the fenced target. Supply the original cut and count from
independent custody, a fresh recovery generation and the reader for that
cut. Keep serving and old writers fenced. Hold or finish each purge and
preserve the denial. A missing entry, stale generation, changed record
or journal failure requires quarantine. Passing this comparison cannot
enable service or establish current rights to foreign evidence.

## Initial-create Activity component

The initial-create Activity validates actual SDK Activity context and sends only the fixed
semantic request through the bounded private mTLS client. Credential custody checks the
protected endpoint, trust, registration, key and installed chain originals. Empty or
whitespace-only PEM refuses before any network connection; refusal releases descriptors and the
shared lock. Exact composed Go inputs passed 534 leaf cases and 138 race cases. Original
loopback mTLS/Python SQL fixture evidence remains a component proof; no endpoint/trust mount
producer, full workflow startup, installed poller or whole-worker qualification is established.
