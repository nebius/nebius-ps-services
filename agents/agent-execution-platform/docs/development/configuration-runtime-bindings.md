# Authenticated runtime declarations

The configuration-reference facade requires the ordinary wheel's fixed
`ai_support/data/agent-runtime.uv.lock` resource. It captures nonempty raw bytes
once, before either original signature path, through a bounded read of a regular
non-symlink descriptor. The 1 MiB limit and descriptor/path identity checks reject
oversized or changing observations. Missing resources fail explicitly: there is
no caller-supplied path, checkout fallback or deployment-package dependency.

Each selected `ModelExecutionPolicy.sdk_policy.dependency_closure_sha256` must
equal the raw resource SHA-256. The lock is not parsed into another dependency
graph. When models are selected, exactly one artifact in the entire authenticated
`image:aep-agent-runner` family is required before any digest comparison. Its
attributes must be first-party image, OCI transport, OCI-manifest digest and
platforms exactly `[linux/amd64]`. Each selected policy and wire runtime digest
must equal that artifact's bare SHA-256 value. An equal digest in another family
does not qualify, and a second runner-family row remains ambiguous even when its
digest differs.

Empty model selection needs no runner observation, but the fixed lock resource
is still required. The existing immutable model-content observations retain its
raw bytes/hash and the selected runner artifact ID/digest, if any. Private bytes
remain excluded from representations and `qualified_for_runtime` remains false.

This verifies authenticated declaration identity against the installed package
resource. It does not establish OCI payload equivalence, installed optional SDK
dependencies, Linux execution, capabilities, current grants, configuration import
or full dependency closure.

## Verification boundaries

Unit fixtures explicitly materialize a synthetic fixed package resource. They
exercise invalid files, bounded no-follow reads, changes during capture, capture
ordering, selected and empty models, ambiguous runner families and mismatched
declarations. Existing model, budget, permission and signature negatives remain
part of the affected regression scope.

Installed qualification separately consumes the accepted producer's ordinary
wheel outside the checkout, with exact resource/module identities and original
independently signed configuration/release bytes. OS network denial, process
ownership and cleanup remain required. A synthetic unit resource is not installed
consumer or platform qualification.
