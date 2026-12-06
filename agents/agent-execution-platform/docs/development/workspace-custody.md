# Workspace byte custody

`cloud_workspaces.custody.S3Custody` is the private byte adapter for the explicit
`private-text-v1` local qualification profile. The workspace API owns authority,
durable attempts, transfer capacity, spool creation and cleanup, publication,
retention and deletion eligibility. Constructing the frozen records in
`upload_types.py` grants none of those rights.

## Binding and caller contract

Construct `S3Custody(ObjectStoreBinding.from_mapping(protected_mapping))` with
these required binding fields: `storage_binding_id`, `endpoint_url`, `region`,
`bucket`, `namespace`, `access_key_id` and `secret_access_key`. Optional fields are
`session_token` and `ca_bundle`. Unknown fields fail closed. Keep the mapping in
the existing protected runtime configuration owner; never place credentials in
API inputs, manifests, logs, command arguments or Git. A custom CA must be an
absolute regular file without group/world write permission. TLS verification is
always enabled. Plain HTTP is accepted only for explicit loopback fixtures.

The stable storage binding identity identifies the capacity and custody owner;
credential rotation must not manufacture a new capacity identity. Keys are
derived below the fixed namespace from server-generated object IDs. Public
artifact versions remain opaque application IDs; the private `StorageVersion`
contains the real non-null provider version.

All four methods accept an aware UTC deadline with at most ten minutes remaining:

- `put_once(intent, spool, deadline)` sends one conditional create. An
  acknowledged version is only a candidate until exact readback verifies it.
- `recover(intent, destination_fd, deadline)` performs one exact-key HEAD and one
  bounded version-list request, then reads the sole matching version explicitly.
- `read_verified(custody, destination_fd, deadline)` verifies that exact version
  again; it never substitutes the latest object.
- `delete_exact(version, deadline)` deletes only that version and verifies its
  absence. The API must already hold the publication/GC fence.

Source spools are private regular files owned by the process, with no additional
hard links and an `O_RDONLY` descriptor. Both `0400` and `0600` modes are accepted;
the API closes every writable descriptor before handing over the sealed source.
The child independently hashes and measures the source before sending. `pread`
preserves the caller's descriptor offset. Destination spools must be empty,
private regular writable files. The adapter uses bounded writes and leaves
descriptor closing, sealing, reopening and unlinking to the API. Failed reads
can leave partial bytes and never return verified custody.

## Effects and uncertainty

Each operation executes the installed module in one owned child with fixed
arguments, explicitly passed descriptors and a private bounded control pipe.
Credentials never enter argv or environment. The child uses explicit SDK
credentials, endpoint and region, with ambient profiles, endpoint overrides and
proxies disabled. SDK connect/read inactivity timeouts are five/thirty seconds;
the parent additionally enforces the whole-operation deadline and the child has
its own finite wall timer. Expiry never grants a replacement send.
The timing proof covers the running SDK child and its reaping, not a hard
operating-system process-creation latency guarantee.

The qualified SDK pair is exactly Boto3/Botocore `1.44.18`, declared directly in
package metadata and locked for deployment. Other versions fail closed. A small
instance-owned SDK guard intercepts metadata/error buffering before parsing and
limits it to 64 KiB; file bodies keep the bounded streaming path. This guard uses
a verified private SDK seam, so an SDK upgrade requires the focused actual-wire
qualification suite before changing the declared pair.

The SDK sends `If-None-Match: *`, exact length, SHA-256 checksum and persisted
operation/intent metadata. There is no multipart uploader or transfer manager.
The adapter rejects redirects, endpoint changes and a second SDK wire send.
Recovery requires a single non-null version, no delete marker or truncation,
agreement with HEAD and independent exact-version content hashing. ETag, HEAD,
metadata, timeout and a missing object alone cannot establish custody.

`local_quiescent=True` proves only that this operation's SDK child was positively
reaped, or no child was created. A lost PUT response can leave a remote writer
unknown after local cleanup. Its no-delete fence and durable accounting remain;
readback can settle custody without proving that writer stopped. The adapter
never releases quota or capacity. `close()` attempts to reap only this adapter's
unresolved local children and reports whether that cleanup succeeded.

Provider permissions must include narrowly scoped version discovery, version
read and exact-version deletion alongside conditional object creation. These
permissions and enabled bucket versioning require the deployment owner's
qualification; this adapter performs no IAM or bucket configuration.

## Verification boundary

`tests/unit/test_workspace_custody.py` exercises closed configuration, bounds,
immutable records and pre-send refusal. `tests/integration/test_workspace_custody_wire.py`
uses the actual locked SDK against a controlled loopback peer to observe request
counts, redirects, environmental isolation, lost responses, malformed custody,
exact versions and independent child deadlines. It does not simulate a qualified
provider or prove the full workspace upload workflow.

`tests/integration/test_workspace_custody_s3.py` uses the already prepared,
input-bound local MinIO image. It observes concurrent conditional creation,
non-null versions, immutable reads despite a later version, exact deletion,
credential rejection and a streamed 100 MiB file with independent readback.
Fixture setup enables versioning and uses generated fixture-administrator
credentials; it does not qualify deployment IAM policies. Teardown checks the
exact owned container is absent and removes its protected credential file.

Run the focused tests with the project-owned environment and normal test network
guardrails. The local-network marker grants only loopback. The SDK child uses the
explicit fixture endpoint; this permission is not cloud authorization. Real
provider, deployed runtime, scanner containment, current HTTP authorization and
PostgreSQL publication checks remain separate proof boundaries.

## Vendor references

- [Boto3 conditional PutObject and checksums](https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/s3/client/put_object.html)
- [Botocore retries and client configuration](https://botocore.amazonaws.com/v1/documentation/api/latest/reference/config.html)
- [Boto3 exact-version GetObject](https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/s3/client/get_object.html)
- [Boto3 exact-version DeleteObject](https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/s3/client/delete_object.html)
- [Nebius S3 compatibility](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility)

These references explain SDK/provider semantics; they do not replace actual
qualification of the selected object store, policy and versioning configuration.
