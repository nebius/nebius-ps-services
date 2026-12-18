# Local source composition

The application and deployment packages carry exact copies of the canonical
domain schema. Their prior copies omitted the never-enrolled disconnected
credential-connection branch, so a packaged validator could reject valid
metadata. Both copies now retain the canonical strict branch, including its
generation, null custody fields, empty scopes and disconnected blocker.
Default packaged-registry regression checks cover acceptance and forged
enrollment rejection. Ordinary wheel smoke checks own installed-resource proof.

Independent Python and browser checks cover 208 foundation definitions and
29 additional browser controls. They compare the 60 deployment-only
definitions with the packaged server schema and verify their absence from
the browser. The specialist probe adds exact closures for agent tool
setup, model-catalog observations and extension lifecycle/package records. These
literal inventories remain independent of the generator's root list and reject
missing, changed and unreviewed additions. Extension evidence still declares
`qualified_for_runtime: false`.

The current specialist API comparison retains its original 1,218 members:
1,165 unchanged and 53 exact reviewed changes, plus 64 declared additions.
The retained corpus, original API file and interface-wrapper guards are
unchanged. Earlier evidence for 183 definitions and the prior API inventory
keeps its original source boundary; updating these guards grants no new runtime
or historical qualification.

## Current and historical evidence

The prompt-cache validation driver uses a strict reviewed-current composition
profile. Fourteen explicitly reviewed postimages and the human-access source
supplement its retained original input inventory. It accepts only the current
bytes, rejects mixed or historical inputs, and names the input profile in
diagnostics and its result. The original frozen-input verifier remains available
for historical evidence checks; a current pass is not historical acceptance.
The human-access generation oracle is mandatory alongside OpenAPI and schema
generation, and actual native-signature obligations remain mandatory.

The Python inventory also verifies the versionless local deployment dependency:
its exact lock source, dynamic-version project declaration and installed direct
URL must identify the frozen snapshot's deployment directory. Exactly one
non-editable installation is required. Missing, duplicate, editable or foreign
sources fail; ordinary dependencies still require their exact locked versions.
This uses the [Python direct-URL metadata contract](https://packaging.python.org/en/latest/specifications/direct-url-data-structure/)
and [uv local dependency behavior](https://docs.astral.sh/uv/concepts/projects/dependencies/).
Source metadata verifies local composition, not signed wheel provenance.
The deployment wheel also includes its `py.typed` marker so application type
checks can consume the package's existing inline annotations. Its artifact smoke
check requires the marker in both the source archive and installed wheel.

The historical login fixture similarly binds reviewed current callers and the
current manifest/lock pair without regenerating original inventory rows,
producer records or historical package metadata. Its actual producer still
requires the qualified Python 3.12 interpreter. Pure guard tests explicitly
model that interpreter branch; those tests do not qualify an interpreter.

The current-profile refresh retains the existing cache definitions and their
enclosing records while admitting the accepted model-catalog, tool-setup,
extension, native-resource and budget-policy contracts. It also binds the current
strict-JSON node-limit parameter and package/catalog proof cases. The frontend
source pin names this reviewed composition; it does not replace the frozen
corpus or the original driver inventory.

Permission-projection unit fixtures disable browser activity recording and
supply a current idle-expiry observation. The real session-activity check and
all permission/resource expectations remain active; activity recording and
authentication retain their dedicated tests.

## Test preparation and boundaries

Local OIDC/TLS certificates include CA subject-key identifiers and critical
certificate-signing key usage, plus leaf authority-key identifiers. These meet
strict X.509 verification used by Python 3.13 without changing product TLS
settings, certificate names or protected-file custody. Fresh native TLS and
workspace identity tests validate the repaired fixture; broader OIDC runtime
qualification still requires its separately declared current source snapshot.

Prepare locked dependencies through the project Makefile. The Temporal check
requires its exact local Go toolchain. For native signature and chart-render
components, supply the existing qualified tools explicitly:

```sh
export AEP_COSIGN_EXECUTABLE=/absolute/path/to/pinned/cosign
export AEP_TEST_HELM=/absolute/path/to/pinned/helm
export AEP_HELM_EXECUTABLE="$AEP_TEST_HELM"
export AEP_TEST_DEPLOYMENT_PYTHON="$PWD/deployment/.venv/bin/python"
PYTEST_ADDOPTS='--assert=plain --tb=line' make check-offline
```

`make sync-temporal` prepares dependency-test packages through the same
`go mod tidy -diff` check later used offline. Preparation rejects manifest drift
without rewriting the committed module or checksum files; offline checks retain
their disabled-download policy.
The Case worker imports the Temporal Go SDK. Keep `go.temporal.io/sdk`
v1.44.0 in the direct requirements of `deploy/temporal/go.mod`. Marking it
indirect makes the offline check fail even with a complete module cache.

The Case command-loader fixture resolves the temporary parent before
creating its private directory. The worker still refuses symlinks anywhere
in the protected input path. For the local Activity checks, use the
compiled `internal/caseworker` test binary and the application and deployment
source trees from the same snapshot. These checks use synthetic prior
records and disposable PostgreSQL. They do not start a Temporal cluster.

The native product-preview component prepares exact current schema, permission
and runtime-lock bytes in a test-owned package directory. This supplies the
ordinary-wheel resource input without adding a checkout fallback to product
code. Actual signatures, rendering, archive-tamper rejection and ownership
assertions remain intact. Installed-wheel qualification is a separate check.
The additional isolated installed-registry check compares the canonical schema
with source archive, wheel and installed bytes, accepts the disconnected
reservation and rejects all seven forged-enrollment variants. It uses the
default registry and verifies imports originate in the installed environment.

Model validation and protected publication-storage integration use actual local
HTTPS and PostgreSQL, with explicitly synthetic authority predecessors where
declared. SQL storage tests do not issue a genuine grant or prove model/provider
qualification, publication, installation lineage, recovery or gateway loading.
Preserve failed trials, exact source bindings and independent resource-cleanup
observations separately from passing evidence. Full FR, FF, Phase 8A/8B and
production acceptance remain open.

## Linux package and pending-process check

The backend image's locked dependency validation needs the local deployment
peer's static `pyproject.toml`, even though the peer is excluded from the build-tool
installation and ordinary runtime. The closed context allowlist also includes
the model-credential approvals schema declared by the ordinary package manifest.
Neither correction changes the root lock or adds deployment code to the image.

The actual Linux/amd64 recipe and a fresh installed-image trial pass under ARM64
Docker Desktop emulation. The trial checks 40 exact distributions, seven package
resources, installed import origins, constrained non-root/read-only execution,
fixed live/pending-ready responses and CLI statuses, refused HTTP/CLI inputs,
ten seconds of stability and bounded SIGTERM. Exact container and output-image
absence is independently verified. Earlier build and harness failures are retained.
This extends local composition evidence to the installed pending process;
Kubernetes/gVisor, native AMD64 performance, enrollment and application authority
remain separate.
