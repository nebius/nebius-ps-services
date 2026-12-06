# Kubernetes worker credential transport

`deployment_control.kubernetes_worker_enrollment` implements two fixed async
operator operations: `prepare_worker_csr` and `install_worker_certificate`.
Both take the existing protected `KubernetesRuntime`, a protected WorkerInputs
file and a protected approved public issuer-bundle file. Install additionally
takes the retained CSR digest and public certificate-chain bytes. Neither accepts
an arbitrary command, Pod path, endpoint override, success flag or caller-supplied
ownership observation.

The shared `worker_credential_contract` owns request/response fields, canonical
digests and limits. The transport reads the full enrollment expectation once and
uses its exact canonical digest. It does not treat a chain digest as chain trust.
The fixed local command independently verifies the approved bundle mounted at
`/run/aep/worker-trust/issuer.pem`, key association and certificate policy.

## Current ownership and custody observations

The existing authenticated Kubernetes reader supplies bounded Namespace,
Deployment, ReplicaSet and Pod reads. Two complete four-object read cycles bracket
each operation, for sixteen GETs total. Existing name/UID, controller, generation,
Running container, service-account, image and protected scope checks remain active.
Changed controller generations or runtime image observations across exec refuse
the result. Runtime imageID is not release-digest equivalence.

Each controller template and Pod must expose the selected fixed mount profile:

- Effective selected-container UID/GID 65532; exact downward-API Pod UID.
- `aep-worker-identity` is a Memory `emptyDir`, size `1Mi`, mounted only by the
  selected container at `/run/aep/worker-identity`, without subpaths or propagation.
- Regular, init and ephemeral containers cannot share that identity volume.
- The selected public issuer-file mount is read-only. Overlapping mounts cannot
  replace the credential or trust paths.

The fixed public trust mount may use literal `subPath: issuer.pem` to expose a
regular file from a ConfigMap at `/run/aep/worker-trust/issuer.pem`. Other subpaths,
`subPathExpr` and mount propagation are refused. This interpretation does not
relax the identity volume's no-subpath rule or the local command's regular-file,
root-ownership and trusted-digest checks. ConfigMap source identity and future
chart packaging remain separate qualification boundaries.

Kubernetes' [projected-volume writer](https://github.com/kubernetes/kubernetes/blob/master/pkg/volume/util/atomic_writer.go)
publishes visible entries through symlinks. Its [ConfigMap documentation](https://kubernetes.io/docs/concepts/configuration/configmap/)
also specifies that a `subPath` mount does not receive automatic ConfigMap updates.
That fixed-file behavior fits the digest-bound, immutable trust input for one
enrollment intent; updating an external ConfigMap does not silently rotate this
Pod's approved trust. These documentation facts do not qualify a deployed mount.

These are API observations of a declared profile. Actual private-directory modes,
exclusive key creation, key preservation and atomic local installation belong to
the local command. A compromised cluster, node or approved worker is outside this
custody claim. The separate worker image recipe and chart provide these selected source
constants; this adapter does not qualify their deployed resources.

## Fixed WebSocket exchange

The only command is `/opt/aep/venv/bin/python -I -B -m
ai_support.deployment_control.worker_credentials prepare|install`. The adapter
connects to the protected Kubernetes origin over WSS, using explicit CA and a
fresh protected token. It offers only `v5.channel.k8s.io`, with TTY, ambient
proxies, compression, reconnect and credential/frame logging disabled. The pinned
client's redirect hook rejects every redirect before any second request.

Handshake is bounded to five seconds and exec to ten seconds, further limited by
the protected expiry. The enclosing existing observation ceiling is sixty seconds.
Outbound JSON keeps the shared 96 KiB cap and is sent in bounded channel-zero
chunks, followed by the v5 stdin close message `[255, 0]`. Inbound limits are
32 KiB stdout, 8 KiB each for stderr and status, 64 KiB aggregate and 128 messages.
Every frame/message is bounded. Any stderr, invalid channel, duplicate close,
data after close, malformed status, missing status or unsuccessful command refuses
the result. Normal socket closure alone is insufficient: channel 3 must explicitly
report success and stdout must pass the exact shared response validator.

The returned immutable object contains only the closed public response and before/
after ownership facts. It grants no registration, polling, SQL or Case authority.
The existing protected registrar must compose actual operations and current
authority; supplied typed objects are not a substitute.

## Failure and reconciliation

Static `WorkerEnrollmentError` diagnostics do not include credentials, frames,
request bodies or remote error text. Once exec is attempted, any timeout, transport
loss, failed final identity check or cancellation leaves `outcome_unknown` true.
Cancellation remains an `asyncio.CancelledError` subtype. The adapter closes its
client connection but never claims remote quiescence from that closure. The fixed
local command has its independent five-second deadline.

There is no automatic retry. The operator must reconcile current Pod identity and
the exact retained local intent through the same bounded operations. A different
intent or replacement Pod cannot silently reuse credentials or registration.

## Verification boundary

Unit controls isolate HTTP and WebSocket transport while exercising actual shared
request/response validation, ownership checks, mount checks, bounds and uncertainty.
All 70 unit controls and 15 declared controlled TLS/WSS cases pass. The actual
pinned client now omits an unintended empty extension header; compression remains
disabled. Positive commands and intended channel/refusal/cancellation/timeout
stages are independently distinguished. All 20 exact cleanup checks pass with
unchanged source/runtime inputs and joined monitoring. Earlier fixture and
handshake failures remain retained, including their narrower observation limits.

This explicitly admitted local-network lane does not qualify actual Kubernetes
Pod custody, an external approved issuer, registrar composition, worker readiness,
queue admission or positive Case SQL application.

Protocol references:

- [Kubernetes v5 WebSocket executor](https://github.com/kubernetes/client-go/blob/master/tools/remotecommand/websocket.go)
- [Pinned websockets 16.1.1 client](https://raw.githubusercontent.com/python-websockets/websockets/16.1.1/src/websockets/asyncio/client.py)
- [Kubernetes Pod-local storage](https://kubernetes.io/docs/reference/storage/volume-types/#emptydir)
