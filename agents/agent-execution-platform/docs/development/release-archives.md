# Local signed chart archive inspection

`ai_support.release_archives.verify_release_archives` composes the existing
manifest signature, catalog, inventory and payload verifiers. Supply their
original manifest, detached signature metadata, independent trust policy/public
key, verification bundle, pinned local Cosign executable, exact catalog/schema
bytes, artifact root and digest-to-relative-path mapping. A caller's earlier
verification result or success flag cannot replace these inputs.

After payload verification, each signed chart's exact `archive_digest` is read
again through the existing protected file reader. The bounded byte-consumer
path reopens and rehashes the file and checks size and timestamps; it does not
reuse earlier path observations as authority. HTTPS chart digests and OCI Helm
content-layer bindings retain their existing owners. Missing or substituted
bytes reject before inspection.

The inspector requires one complete gzip stream and traverses its entire TAR
archive before accepting metadata. It rejects appended gzip streams, invalid
or truncated framing, unsafe or duplicate member paths, multiple chart roots,
links, devices, sparse members, file/directory conflicts, incomplete members and
non-padding or concatenated TAR remainders. Only regular files and directories
are accepted. It never extracts files, follows member links, fetches content,
runs Helm, renders templates or executes artifacts.

Raw TAR traversal is shared with the information-boundary scanner. That scanner
keeps its own compression handling, credential and private-path rules, metadata
classification and recursive archive inspection. Chart inspection does not
disable or substitute for those rules; it does not classify secrets.

## Metadata and observations

`Chart.yaml` must be strict UTF-8 and a single mapping document. PyYAML's safe
parser is used through a private loader, without changing global constructors.
Parser events are bounded before construction. Anchors, aliases, duplicate
decoded keys, non-string keys, merge keys, unsupported tags and non-JSON values
reject, including timestamps, binary values, sets, objects and nonfinite
numbers. The chart root, metadata name and exact string version must agree with
the signed artifact. First-party charts require `apiVersion: v2` and a nonempty
string `appVersion`. The latter remains descriptive and never selects image
bytes. Upstream charts can retain their own conventions, including v1 metadata
without an application version.

After complete archive validation, first-party charts must contain these exact
regular files beneath their signed chart root: `Chart.yaml`, `values.yaml`,
`values.schema.json`, `README.md`, `templates/_helpers.tpl` and
`templates/NOTES.txt`. This is the product's selected first-party convention,
matching paths in the shipped foundation chart; it is not a universal Helm
requirement. Missing files reject with `chart_first_party_files` (the existing
`chart_metadata_missing` error remains for absent `Chart.yaml`). Directories do
not satisfy file presence, and another chart root is rejected by archive
validation. Upstream metadata-only archives retain their own conventions.

No source test directory, template-fixture filename, foundation-specific resource
template name or unconditional `Chart.lock` is required by this presence gate.

The frozen result contains the authenticated payload observations and a tuple
of inspected charts. Each chart records its signed identity, exact archive
digest, bounded JSON metadata bytes, sorted paths of files actually present,
declared dependency JSON when supplied, and whether `Chart.lock` is present.
Directory entries are counted for the budget but are not reported as files.
The result records only actual file paths, including the required first-party
paths when applicable; it never invents template-fixture or resource paths.

File presence is an observation only. It does not establish values-schema
closure, README sufficiency, template safety or passing fixtures. Dependency
declarations and a lock file do not prove dependency resolution, alias/range or
repository mapping, or package-byte closure. Nested chart packages remain
opaque; they are never recursively qualified by this inspector.

`dependencies_verified`, `nested_charts_verified`, `evidence_verified`,
`rendering_verified` and `qualified_for_runtime` remain `false`. The nested
payload result retains its own `archive_contents_verified: false` boundary.
The new result's scope is `local-chart-archive-inspection`; it does not imply
image-layer inspection, evidence-issuer authenticity, installation, upgrades or
runtime qualification. As with payload verification, this is an observation of
bytes read, not a lease on mutable filesystem paths.

## Bounds and verification

The optional `limits` mapping has exactly `max_bytes`, `max_members` and
`max_depth`. Defaults are 16 MiB, 4,096 members and path depth 8. Hard ceilings
are 64 MiB, 10,000 members and depth 32. One budget spans all inspected charts
and charges compressed input, expanded TAR bytes and regular-member content;
depth includes the chart-root path component. `Chart.yaml` and its returned JSON
representation are each at most 1 MiB. YAML preflight permits at most 100,000
events and collection depth 32. Errors expose fixed codes, never member content.

Focused verification:

```bash
PYTHONPATH=src uv run --locked --no-sync pytest -q \
  tests/unit/test_release_archives.py \
  tests/unit/test_release_artifacts.py \
  tests/unit/test_information_boundary.py tests/unit/boundaries \
  tests/integration/test_boundary_cli.py
```

Unit mutations use an explicitly labeled manifest-authentication seam. Set
`AEP_COSIGN_EXECUTABLE` to the existing independently pinned local executable
to run native signature composition; absence produces an explicit skip.
The native test creates protected ephemeral signing material, removes it before
verification, and then exercises the real signature/inventory/payload/archive
chain. Native runs should retain OS network denial. Existing opaque payload
fixtures remain byte-proof cases and are not redefined as valid chart archives.

References: [PyYAML safe loaders and parser events](https://pyyaml.org/wiki/PyYAMLDocumentation),
[Python 3.12 TAR members](https://docs.python.org/3.12/library/tarfile.html),
[bounded gzip-stream decompression](https://docs.python.org/3.12/library/zlib.html),
and [Helm chart metadata](https://helm.sh/docs/topics/charts/).
