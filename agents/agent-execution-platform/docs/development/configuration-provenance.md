# Private configuration provenance

`ai_support.configuration_artifacts.verify_configuration_revision` authenticates
the exact canonical bytes of a `DesiredConfigurationRevision` and its separately
supplied payload. This is a library boundary; it adds no service, endpoint,
configuration loader or admission operation.

The caller supplies original revision and payload bytes, a local signature bundle,
one public PEM key, an independently approved `ConfigurationTrustPolicy`, a signer
selector, and independent expected repository-binding, environment and deployment
identities. The executable must be the pinned Cosign 3.1.6 binary for a supported
platform. There is no path, repository, credential or signature-bundle retrieval.

The payload is the canonical `DeploymentProfile` with exactly
`spec.configuration_digest` and `spec.release_manifest_digest` absent. Validation
derives a detached copy of the installed canonical schema, removes these two
properties and their required entries, and preserves every other constraint.
Either excluded property is rejected; no placeholder digest is injected.

The revision and policy must match the expected repository binding and environment.
Exactly one payload repository binding must match, and duplicate binding IDs are
rejected even when their other fields differ. The independent expected deployment
identity must match `metadata.name`; an environment identity is never substituted.
The payload's exact SHA-256 must equal the signed revision's configuration digest.

Signer identity is an untrusted selector attributed through the independently
approved identity/SPKI pair. One key cannot represent multiple identities in a
policy. Explicit rotation keys for one identity are supported. Public-release
trust is not reused. The shared internal protected-key primitive preserves the
release verifier's public behavior while both owners retain separate policies.

Revision and key inputs are limited to 16 KiB each; payload, bundle and policy to
1 MiB each. JSON remains subject to strict duplicate-key, depth and node limits.
Mutable policy objects are detached through a bounded concrete-JSON snapshot
before schema validation. Errors contain static codes, without supplied values.

The immutable result suppresses its representation and retains private original
bytes plus observed revision, payload, installed schema, derived payload schema,
policy, SPKI key, bundle and verifier hashes. `qualified_for_runtime` is always
false for a returned verification result. Keep these observations private.

Verification establishes signed content and policy-attributed key identity.
Commit, review-evidence identity and proposed generation remain signed claims.
Current protected head, review approval, ancestry, desired-generation CAS, complete
compilation, deployment authority and readiness remain with their existing owners.
The signed revision contains no release digest, so this operation establishes no
signed release/configuration pairing. The assembly entry point below invokes both
verifiers on original inputs; caller-created result objects grant no authority.

## Verified configuration assembly

`verify_and_assemble_configuration` composes the private verifier and existing
release-inventory verifier from their original inputs. It requires independent
configuration and release trust policies, signatures and public keys, explicit
packaging/deployment catalog bytes, the expected private scope and the pinned
local executable. It accepts neither supplied schemas nor verification records.

The operation captures installed configuration-schema bytes once, bounded to
2 MiB. Private payload validation, authenticated inventory schema binding and
complete-profile validation all use that capture. Their observed schema hashes
must agree. The release verifier retains its separate installed manifest-shape
validation; the entire composed call does not claim only one schema-file read.

Assembly inserts exactly `spec.configuration_digest` from the authenticated private
payload hash and `spec.release_manifest_digest` from the authenticated manifest
hash. It validates the complete profile and applies the same resource/budget
semantic helper as the existing compiler and startup authoring projection. Those
existing callers retain full-schema validation. Database, namespace and origin
semantics remain with the deployment compiler; there is no application dependency
on the deployment package.

Both policy objects and detached release-signature metadata are copied through
bounded concrete-JSON snapshots before validation. Revision, keys and signature
metadata are limited to 16 KiB; policies, payload, manifest, bundles and catalogs
to 1 MiB. Canonical assembled output is limited to 1 MiB too.

The frozen, slotted `VerifiedConfigurationAssembly` suppresses its representation
and contains private `profile_bytes`, `profile_sha256`, `schema_sha256`, the private
configuration observations, release-inventory observations and
`qualified_for_runtime=false`. The assembled-profile hash differs from the private
payload digest. Independent signature success does not establish a signed pairing,
current Git head, review approval, desired-generation CAS, complete compilation or
activation. No service, route, loader, storage or network discovery is added.

## Validation

```sh
AEP_COSIGN_EXECUTABLE=/absolute/path/to/pinned/cosign \
  uv run --locked pytest tests/unit/test_configuration_artifacts.py \
  tests/unit/test_configuration_assembly.py tests/unit/test_release_manifest.py
```

Without that explicit executable, native tests are skipped and no signature proof
is claimed. The focused suite covers actual signature success and tampered
revision/signature/key rejection, independent scope and deployment binding,
ambiguous attribution, explicit rotation, strict canonical bytes, bounded mutable
policy handling, derived-schema negatives, private immutable results, fixed local
arguments and temporary-file cleanup. It preserves the existing release tests.

`test_native_network_denial_is_measured` owns a fresh isolated Python child that
both measures kernel `EPERM`/`EACCES` at socket creation or connection and invokes
the production `verify_configuration_revision` with the freshly signed test inputs
and actual pinned Cosign. A refused connection or a flag does not establish denial.
No outer-sandbox environment flag or exclusion is required. The child closes
inherited descriptors, uses non-socket standard streams, and installs denial before
application imports. Input and output are bounded; errors do not expose inputs.
The parent retains the proof child and the observed exact Cosign process group,
which the production verifier creates separately, for timeout/cancellation cleanup.
Cancellation and the 60-second operation deadline keep draining bounded identity
metadata. The fixed child retains its actual verifier handle through cleanup and
uses reserved exit status 70 only for a failed operation whose retained handle has
been positively reaped, including when stdout is broken. Successful verification
still requires exit 0 and the complete identity/result records. The parent never
force-kills a proof child with unresolved verifier custody. Abnormal cleanup may
outlive the operation deadline; missing or malformed custody evidence and any
unqualified exit retain the cleanup owner instead of claiming process absence.

Darwin uses the fixed `/usr/bin/sandbox-exec` profile
`(version 1)(allow default)(deny network*)`. Linux/x86_64 uses a fixed seccomp-BPF
filter after `no_new_privs`, checks `AUDIT_ARCH_X86_64`, rejects x32, and returns
`EPERM` for socket operations and `io_uring` setup/enter/register. The
[kernel seccomp documentation](https://docs.kernel.org/userspace-api/seccomp_filter.html)
defines filter inheritance across fork/exec; the
[seccomp ABI guidance](https://man7.org/linux/man-pages/man2/seccomp.2.html) and
[Linux v6.12 syscall table](https://github.com/torvalds/linux/blob/v6.12/arch/x86/entry/syscalls/syscall_64.tbl)
define the fixed architecture and syscall selection. Unsupported hosts or failure
to establish denial fail this case. There is no configurable command or policy.

These mechanisms constrain this trusted test and verifier path; they are not
general containment for untrusted programs. This proof is local content
authentication with synthetic private keys generated only in test memory. It
does not qualify protected Git review, deployment or runtime behavior. Actual
Linux execution remains unqualified on a Darwin host; structural filter tests
cannot replace that platform proof.

The fixed local key and bundle verification path follows the
[versioned Cosign blob verifier](https://github.com/sigstore/cosign/blob/v3.1.6/cmd/cosign/cli/verify/verify_blob.go).

The original provenance slice passed 87 focused cases and 640 affected release,
admission and compiler regression cases with no skips under network denial.
Its sdist-to-wheel build and isolated installed consumer passed: imports originate
in the wheel environment, the installed
schema hash matches the captured schema, and actual pinned signature verification
succeeds with network denial independently measured. These checks establish
installed library behavior, without expanding the authority described above.

The assembly slice passes 156 focused assembly/private/release cases and 384
existing inventory, compiler, authoring and admission regression cases, with no
skips under network denial. Cases include independently signed schema mismatch,
schema replacement after capture, conditional full-profile rejection, shared
semantic failures, exact 1 MiB assembled output and a one-byte excess. Its separate
sdist-built installed wheel composes two independent real signatures with measured
network denial, exact installed module/schema origins, unchanged inputs and exactly
the two expected inserted digests. It imports no deployment package. These checks
remain local composition evidence, without review or runtime qualification.
