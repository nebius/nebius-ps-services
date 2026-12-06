# Extension ZIP quarantine

The project `tools/uploads` and tenant `foundation/uploads` POST operations
accept a raw `application/zip` body and return `201 ExtensionUploadReceipt`.
Project uploads require current `project.tools.install`; foundation uploads
require current `tenant.tools.manage`. Both require the current session, CSRF,
contract identity and a scoped idempotency key.

An upload stores inert bytes. It does not extract, inspect, validate, install or
execute an extension. Even a ZIP containing an unsafe path remains quarantined
and must pass the separate package-validation owner before further use.

## Protected configuration

The API's protected `extension_quarantine` setting selects `inert-zip-v1` and
requires all of `object_store`, `max_bytes`, `max_objects` and `max_transfers`.
The object-store binding uses the shared explicit `ObjectStoreBinding` fields;
credentials belong only in the protected runtime settings. There are no ambient
credentials, workspace quota defaults or public API configuration controls.
Absent configuration leaves the routes unavailable after authorization;
malformed or partial configuration fails startup.

Use a dedicated namespace in a regular versioned S3 bucket. Every upload requires
enabled bucket versioning and a non-null version ID. The transport uses the
locked boto3/botocore version and bounded owned child processes. Local MinIO
qualification does not establish Nebius Object Storage qualification.

Migration 46 creates one installation-wide pool shared by all tenant and project
uploads. Its physical binding, namespace, profile and limits are pinned by the
first admission transaction. Changing an alias or restarting an API process
cannot reset or multiply capacity. Credentials and CA trust may rotate without
changing that physical identity. Changing the pinned identity or limits requires
an explicit migration, which this prerequisite does not implement.

Database triggers own capacity accounting; the runtime cannot edit the counters
or configuration. Claims are bound to the exact parent project, including the
tenant foundation scope. Deferred constraints prevent releasing a retained
charge while a custody-bearing attempt is active. Historical receipt retries
may still claim bounded temporary transfer capacity after object collection.

Admission reserves 50 MiB and one retained object slot before receiving bytes.
Each active upload, replay or collector also reserves a durable transfer slot.
An input spool is limited to 50 MiB; each transfer has a 600-second deadline
(collection uses 60 seconds). The configured byte limit must be at least 50 MiB,
the object limit is 1 through 1,000,000, and the transfer limit is 1 through 64.
For example, a 100 MiB pool with two object slots and two transfer slots permits
two retained uploads and up to 100 MiB of concurrent temporary input spools.
These are conservative reservations: a small archive still occupies its full
retained reservation until proven cleanup.

## Custody, retries and cleanup

A sealed private spool supplies one conditional PUT. Its durable dispatch claim
is committed before remote I/O. An independent exact-version GET verifies the
stored length, SHA-256, media type and immutable scope metadata before receipt
publication. Authorization is checked again before publication. Logout during
streaming cannot authorize a write or receipt.

Retries use the original scope, principal and key. Completed retries hash the
incoming body under bounded transfer capacity and compare the original bytes
before returning the same receipt. Different bytes conflict, including for a
known expired identity. `Idempotency-Key-Expires-At` preserves the original
24-hour deadline. There is no upload status resource, so the optional Location
and Retry-After headers are omitted.

An uncertain PUT is never resent. Recovery can establish exact stored custody
and return a receipt while the remote writer remains unresolved. Local child
termination alone never settles that writer. Its retained charge and collection
fence remain in place.

The original 24-hour expiry makes an artifact eligible for collection; it is
not deletion evidence. Before a new admission, a bounded collector may retire
one expired artifact in the caller's currently authorized scope. It requires
no retained reference or active attempt and a positively settled writer. A row
lock fences consumption before exact-version deletion. Independent absence,
worker termination and spool cleanup precede one capacity release. References,
ambiguous deletion, crashed workers and unknown writers retain their charges.
Cleanup joins blocking owners even under direct asyncio or AnyIO cancellation.

No automatic crashed-owner takeover, cross-scope administrative collector,
installation consumer, complete inventory, validation or activation API is
provided by this upload prerequisite. An operator must not clear a charge or
claim solely because its deadline elapsed. Retry tombstones preserve uncertain
and historical identities instead of silently admitting new work.

## Verification boundaries

The focused tests use the real TLS API, PostgreSQL and a versioned object-store
fixture, observing object bytes, versions, journal rows and capacity independently.
They cover scoped authorization, exact replay, multiple API owners and revoked
sessions. Separate controlled trials explicitly discard a PUT observation or
advance only the collector's eligibility clock; neither is production failure
or elapsed-time qualification. Full extension installation and containment
acceptance remain separate from these local upload checks.
