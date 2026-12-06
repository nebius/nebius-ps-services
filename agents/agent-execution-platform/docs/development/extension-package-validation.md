# Instruction-only upload package structure

`ai_support.extensions.package_validation.inspect_upload_package` accepts an
external `ExtensionPackage` JSON byte string and one immutable ZIP byte string.
It validates the existing packaged contract and the initial upload-only profile.
It performs no extraction, content execution, network access or installation.

The carrier SHA-256 must equal the package, upload source and every skill artifact
digest. All skills name the upload's artifact reference and declare null source
commits. Independent version labels and unverified metadata/evidence declarations
are preserved in immutable canonical manifest bytes. This proves internal
consistency only, not authenticated provenance or upload ownership.

Files form an exact, disjoint inventory over the archive. Every skill owns its
`SKILL.md` entrypoint. Hashes cover raw bytes, preserving Unicode and newlines.
Dependencies are unique in-package skill IDs, with no self-reference or cycle;
topological ordering breaks ties lexically. Other component types, execution
profiles, executable skills and external tool requirements fail explicitly.

## Bounds and archive profile

| Input | Limit |
| --- | --- |
| External manifest | 1 MiB |
| ZIP carrier | 8 MiB |
| Expanded content | 16 MiB total; 1 MiB per file |
| Regular files and file declarations | 500 each |
| Path depth | 16 segments |

Only ordinary single-disk stored and deflated entries are supported. Headers use
the fixed layouts in PKWARE APPNOTE 4.3.7, 4.3.12 and 4.3.16. Local and central
metadata/names must match, and records must cover the complete carrier without
gaps, overlap, prefixes, hidden records or trailing data. ZIP64, descriptors,
encryption, extras and comments fail. Supported flags are the UTF-8 name indicator
and, for deflate only, its two compression-option bits. Creator systems are DOS
and Unix; unknown attribute interpretations fail. Unix file types must be absent
or regular, with no execution or special permission bits. DOS directory/volume
and unsupported attribute bits fail.

All headers, declared sizes and coverage are checked before decompression. Raw
standard-library zlib decoding counts actual output and requires the complete
compressed stream's EOF with no remainder. This avoids the high-level ZIP
reader's advertised-size stopping behavior. Exact length, CRC32 and declared
SHA-256 must agree. Processing retains one bounded expanded file at a time.

Paths use the existing ASCII schema, disallow ambiguous segments, backslashes,
percent escapes, case-fold aliases and file/directory prefix collisions. Only
exact `.md` and `.txt` suffixes are accepted. Text must be strict UTF-8, without
NUL, C0/C1 controls except tab/CR/LF, or a leading shebang (including after a UTF-8
BOM). Text is neither interpreted as instructions nor decoded as embedded content.

## Embedded-secret rejection

The validator applies the information-boundary scanner's shared pure text rules
to every decoded manifest string and every complete expanded text file. Manifest
JSON escapes are decoded before inspection. Stored and deflated entries use the
same rules after bounded decompression and UTF-8 validation. No content prefix
is substituted for the full bounded file.

The existing rules reject private-key header markers and literal assignments to
API-key, access/refresh-token, token, password/passwd, client-secret and secret-key
names. Reference prefixes `<`, `${`, `secret:` and `secret://`, and the
case-insensitive values `null`, `none` and `placeholder`, retain their existing
exceptions. They are syntax exceptions, not verified secret-store references.
Rejections use only `extension_secret`, without matched text or metadata values.
ZIP comments and extra fields remain structurally unsupported.

## Result and proof boundary

The frozen result contains the canonical manifest digest/bytes, carrier digest,
sorted file identities and deterministic skill order. Its scope is
`instruction-only-upload-structure`; `qualified_for_runtime` is always false.
Errors use content-free codes. Callers must keep input and metadata untrusted and
must not log uploaded content.

Success does not establish comprehensive secret safety, authentic evidence,
current authority, policy approval, installation rights, executable containment
or readiness. These finite rules do not identify every possible credential or
decode concealed material. Authority joins remain separate. No receipt, active
head, effective bundle, timestamp or result self-digest is created.

The focused unit tests use real Python ZIP writers and independent raw records,
including a counterexample accepted by the high-level ZIP reader, malformed
streams, hostile headers, exact/overflow bounds and immutable observations. They
qualify this local structure boundary only, not hosted installation or W-01
containment. Secret-rejection controls cover both supported compression methods,
decoded metadata, reference exceptions and the bounded content tail; the existing
boundary-scanner tests retain its redacted findings and archive behavior.

References: [Python 3.12 zipfile](https://docs.python.org/3.12/library/zipfile.html),
[PKWARE APPNOTE](https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT).
