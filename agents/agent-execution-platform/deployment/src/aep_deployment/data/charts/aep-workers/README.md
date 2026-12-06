# Pending Case worker

This chart renders exactly one Deployment and one dedicated ServiceAccount.
The worker answers liveness while readiness stays `credential_pending`, even
when certificate files are present. It does not enroll, poll, apply Cases, or
establish Kubernetes, issuer, I-09, configuration or runtime qualification.

Supply every value through `aep_deployment.worker_chart.compile_worker_values`.
The adapter consumes the explicit workers/install plan instance, DeploymentProfile,
original ReleaseManifest bytes, environment ID, control resource-profile ID,
non-default service-account name and existing public-issuer ConfigMap name. It
joins the plan's actual artifact ID to the unique first-party Linux/amd64
`image:aep-backend` OCI artifact. Output includes immutable input digests and
`qualified_for_runtime=false`; environment is declared intent, not authenticated
scope. No production resource sizes, names or image defaults are supplied.

For local validation, save `result.canonical_bytes` as `worker-values.json` and
use the exact plan release name and control namespace:

```sh
helm template worker-release ./aep-workers --namespace control \
  -f worker-values.json
```

The placeholder release and namespace must be replaced with those in the values.
These commands render locally; deployment/apply remains separately authorized.
For `helm lint --strict`, compile a separate local validation input with the
release name `test-release` (Helm's lint release), retain its control namespace,
and pass that namespace with `--namespace`. Do not deploy the lint input.
Helm validates the closed [values schema](https://helm.sh/docs/topics/charts/#schema-files).
Unknown settings, alternate commands, extra mounts, a default service account,
mutable images and mismatched release/resource coordinates are refused.

The fixed process and probes use `/opt/aep/venv/bin/python -I -B -m
ai_support.case_worker` with `run`, `live` and `ready`, respectively. There is no
Service, ingress, RBAC, token mount, sidecar or init-container. Both the Pod and
ServiceAccount [disable token automounting](https://kubernetes.io/docs/tasks/configure-pod-container/configure-service-account/#opt-out-of-api-credential-automounting).
The process runs as UID/GID 65532 with a read-only root, dropped capabilities and
RuntimeDefault seccomp. Pod termination grace is ten seconds; process shutdown
grace is five seconds. Exec probes allow two seconds around the fixed one-second
loopback request and bounded response.

Only this container mounts the fixed memory-backed 1 MiB identity volume. Its
private child and files must satisfy the existing exact 0700/0600 custody rules.
No fsGroup is set; an admission-mutated Pod remains subject to enrollment refusal.
The existing approved public-issuer ConfigMap provides only `issuer.pem`, mode
0444, read-only at `/run/aep/worker-trust/issuer.pem` with literal `subPath`.
[ConfigMap subPath mounts do not receive automatic updates](https://kubernetes.io/docs/concepts/storage/volumes/#configmap);
replace the Pod when changing this trust profile. No private key belongs in values
or the ConfigMap. Actual Linux/Kubernetes ownership, modes and link counts require
separate runtime proof.

Only consumed resource quantities are checked here: positive safe integers,
requests within limits, equal memory request/limit and room for the identity tmpfs.
Complete policy arithmetic, capacity, reserves, measured admission and namespace
placement remain their existing owners' obligations. The foundation chart is a
separate component and is unchanged.
