# Prompt-cache validation driver

The [conformance modes](prompt-cache-contracts.md#local-conformance-commands-and-evidence)
retain their existing commands, shape corpus and acceptance criteria. The `all`
mode also requires the actual local Cosign executable described in
[release manifest verification](release-manifest-verification.md). Supply its
absolute path explicitly:

```bash
AEP_COSIGN_EXECUTABLE=/absolute/path/to/cosign \
  python3.12 -B tools/prompt-cache-validation/check.py all
```

The driver captures this prerequisite before starting its sanitized child
processes. Missing, relative, symlink, directory and non-executable paths fail
before any child starts. Only the backend oracle receives the validated path;
other caller `AEP_*` values remain excluded. The canonical verifier and native
tests independently enforce the pinned executable digest and version. The driver
does not download a tool, accept a historical result or substitute a mock.
`server`, `client` and `components` do not need this native prerequisite.

Execution uses the strict `reviewed-current-composition` input profile described
in [local source composition](local-composition.md). Diagnostics identify that
profile. The original frozen inventory and its historical verifier remain
unchanged; current postimages are accepted exclusively, and mixed or historical
bytes fail current composition. The current human-access generation case joins
the mandatory OpenAPI and domain-schema generation cases. Current postimages
also bind the accepted catalog/extension contracts, strict-JSON node limits and
package/catalog proof cases. They bind the current duty-policy identity,
access catalog, generated client checks, package resources and release
verifier cleanup cases. The original release test hash remains in the
historical inventory. Current validation requires its reviewed successor
and the same mandatory signature checks. The client domain pin follows
that source. Both parity tests bind the 243 browser definitions, including
the six Run, task group and task projection types. They check
that the 60 server-only definitions remain outside the browser schema.
Changing either test invalidates the current composition. The frozen
corpus and historical inventory remain unchanged.
Matching pins alone cannot qualify the full driver.
The driver requires Python 3.12, uv 0.13.10, Node 26 and npm 11.20.0. Use the
exact tools in a scoped environment; newer global installations do not satisfy
these version checks. Its local deployment dependency is verified against the
frozen source directory and non-editable installation metadata, while ordinary
installed dependencies must match their exact locked versions.

## Preserved release-binding obligations

The original eight RSA-era cases now map to the canonical manifest verifier and
the role artifact's local file-consumer checks. Names in the table are test
functions; `foundation` means `tests/unit/test_foundation_contract.py`, and
`manifest` means `tests/unit/test_release_manifest.py`.

| Original case | Mandatory current coverage |
| --- | --- |
| `valid` | foundation `test_role_artifact_composes_real_cosign_verification`; foundation `test_role_file_consumer_controls_after_unit_only_verified_seam[valid]`; manifest `test_real_signature_binds_original_bytes_and_evidence` |
| `file_digest` | foundation `test_role_file_consumer_controls_after_unit_only_verified_seam[file_digest]` |
| `manifest_tamper` | foundation `test_role_artifact_requires_canonical_trust_before_file_access[manifest_changed]`; manifest `test_changed_original_bytes_never_reuse_signature[whitespace,reserialized,field]` (three cases) |
| `signature` | manifest `test_substituted_signature_with_rebound_digests_fails_actual_crypto` |
| `untrusted_key` | manifest `test_independent_trust_cannot_come_from_artifact_metadata[wrong_key,revoked_key]` (two cases); manifest `test_wrong_key_even_when_trusted_fails_actual_crypto` |
| `path_escape` | foundation `test_role_file_consumer_controls_after_unit_only_verified_seam[path_escape]` |
| `symlink` | foundation `test_role_file_consumer_controls_after_unit_only_verified_seam[symlink]` |
| `executable_mode` | foundation `test_role_file_consumer_controls_after_unit_only_verified_seam[executable_mode]` |

The file-consumer seam deliberately isolates path and byte controls. Its mocked
verifier never supplies cryptographic proof. The separate native role composition
and manifest signature cases must collect exactly once and pass. The backend
inventory retains its other 29 obligations and replaces the eight retired cases
with 15 current cases, for 44 mandatory cases. All tests in the selected files
run; skips, errors, failures, expected failures and missing mandatory cases fail
the report even if pytest itself exits successfully.

## Frozen input changes

`FROZEN_INPUTS` binds exact bytes. An intentional source change requires review of
the affected obligation before its pin changes; refreshing every current hash is
not a validation procedure. The canonical manifest test file has its own static
pin because it now owns mandatory replacement cases. The original criterion
hashes, shape corpus, other test inventories and command argument prefixes stay
unchanged.

Focused driver regressions run with:

```bash
uv run --locked pytest tests/unit/boundaries/test_prompt_cache_driver.py
```

Their synthetic executable and report fixtures test prerequisite transport and
failure reporting only. Actual native proof requires the unmodified product
tests and real pinned tool. Neither the driver regressions nor a backend-only
run establish the complete conformance lane or deployment qualification.
