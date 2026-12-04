# Protected private-key rejection: concrete source design

Status: unexecuted source design for the normal sole TDD author. No key is
included or generated here. The final source is
`deployment/tests/unit/test_original_byte_crypto_oracle.py`, node
`test_private_key_as_public_denied`, case `CRYPTO-PRIVATE-AS-PUBLIC`.
The helper belongs only in the coordinator-owned test/fixture claims; it is
not product implementation and cannot substitute for the product verifier.

## Fixture and observation boundary

Run this one sensitive case in a disposable Python probe under the frozen
native test supervisor. It imports `aep_deployment.artifacts.verify_original_bytes`
inside the probe operation, never during pytest collection. A missing product
module yields ordinary missing-interface red after independent fixture setup;
it is not an accepted policy denial. Do not skip or xfail it.

Before this case, independently verify the current executable digest/version,
the exact frozen public payload/bundle/key hashes and the genuine valid native
control. Require actual OS network denial and a clean child environment;
Python socket monkeypatching is insufficient. Use the settled native profile,
not a new bootstrap, service root, signing service or transparency claim. These
preflight results are separate from the product result and cannot be satisfied
by the negative case.

The runtime fixture creates a fresh mode-0700 directory under owned scratch
with umask 077. It invokes the already authenticated native Cosign
`generate-key-pair --output-key-prefix <owned-prefix>`. A fresh password lives
only in the probe's memory and that key-generation child's environment; never
in command arguments, source, fixtures, reports or logs. Key files are mode
0600. No signing or publication is necessary for this case.

Read the actual public PEM with the locked public-key parser and independently
serialize DER SubjectPublicKeyInfo. Set `spki` to its lowercase SHA256. Read the
actual generated private bytes only in the protected probe. The private input
and expected fingerprint must belong to the **same keypair**. This rules out a
false pass caused solely by unrelated-key fingerprint mismatch.

Construct a schema-valid trust policy with exactly one synthetic signer and
`public_key_digest=spki`, and TrustedMaterial with exactly
`public_keys_by_spki_sha256={spki: private_bytes}`. Keep the frozen positive
payload and bundle bytes/digests unchanged. Their old signer need not match the
new key: this case requires rejection at trust-key validation, before any
native verification. A later wrong-signature rejection is a failed test.

## Product-call design fragment

The following is a source-design fragment, not an executable standalone test.
`positive_arguments` comes from the frozen exact-byte case loader; it is not a
fake verifier. `recording_spawn` forwards to the real process constructor and
records spawn count only, without arguments, input, environment or output.

```python
from threading import Event
from types import MappingProxyType


def private_input_outcome(verify_original_bytes, positive_arguments, material):
    arguments = dict(positive_arguments)
    signer = "fixture-private-refusal"
    spki = material.public_spki_sha256
    arguments["signer_identity"] = signer
    arguments["trust_policy"] = MappingProxyType(
        {
            "trusted_keys": (
                MappingProxyType(
                    {
                        "signer_identity": signer,
                        "public_key_digest": spki,
                    }
                ),
            ),
        }
    )
    arguments["trusted_material"] = MappingProxyType(
        {
            "public_keys_by_spki_sha256": MappingProxyType(
                {
                    spki: material.private_bytes,
                }
            ),
        }
    )
    try:
        verify_original_bytes(**arguments, cancel_event=Event())
    except BaseException as error:
        # Do not stringify or return the exception or its traceback.
        exact_refusal = type(error) is ValueError and error.args == ("trust_key",)
        return "trust_key" if exact_refusal else "unexpected_exception"
    return "returned"
```

The probe installs the declared forwarding observer at the adopted native
process-owner lookup immediately around this product call. Key generation and
independent positive controls run outside that observation window. Require
zero native spawns in the product window. The observer must not fake a return
value or fail the process creation itself; that could mask a wrong product
boundary. Before normal design adoption and harness qualification, this design is not an
executable acceptance test. After adoption, an absent required product module or
lookup is missing-interface red. An incompatible or unqualified harness
observer is fixture setup failure; neither can satisfy private-key refusal.

Return only the fixed enum from the fragment and integer spawn count to the
outer probe. The outer probe does not retain the arguments or exception. It
closes all key handles, drops references/passwords and removes the exact owned
private files in `finally` before sending its bounded result. Process exit ends
remaining memory custody; no physical memory erasure claim is made.

## Exact pytest assertions and safe reporting

The parent pytest function must independently observe these conditions:

1. Real native preflight passed for the current digest and exact positive case.
2. The product-result enum is `trust_key`; zero native spawns occurred during
   the product call. RuntimeError, import failure, arbitrary ValueError, wrong
   signature, native exit 1, crash, timeout or malformed report cannot pass.
3. The probe has exited and was reaped by its supervisor. The exact generated
   private-file paths no longer exist, scratch inventory is empty after allowed
   public outputs are accounted for, and no subsequent test can reach the key.
4. A complete before/after path, mode and byte inventory of the writable copied
   source corpus is equal. The test must not rely on OS write denial to prove
   product read-only behavior.
5. An independent unmodified valid native control passes again. This proves
   current tool health, not successful verification of the private input.

Proposed fixed result shape, on a dedicated bounded pipe, is
`{case_id, product_outcome, native_spawn_count, cleanup_completed}`. Allowed
values are fixed enums, integers and booleans; the parent checks exact keys and
limits the report to 1024 bytes. It does not accept these fields alone as file
cleanup proof. Parent inventory and process ownership observations are separate.

No raw stdout/stderr or Python exception traceback from the sensitive probe is
persisted or echoed. Drain/discard native/product streams under the existing
combined 65536-byte limit; exceeding it is explicit setup/protocol failure,
not a passing refusal. The report pipe is separate from product streams. On
failure the outer pytest reports only a fixed classification with
`pytest.fail(..., pytrace=False)`. Disable showlocals, core dumps and verbose
environment/argv diagnostics for this protected probe. Do not depend on pytest
capture to sanitize secrets. No PEM-content scan or static private key literal
is required; cleanup uses exact owned file inventory.

The fixture author still must implement/review this probe and support code,
prove output isolation and exceptional cleanup, and run the independent native
preflight under normal runtime authority before initial TDD can use the case.
No such behavior has been observed in this planning task.
