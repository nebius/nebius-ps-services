# Current merged configuration review observations

`ai_support.configuration_review_evidence.read_configuration_review_evidence`
reads one bounded GitHub REST 2026-03-10 observation of current merged content.
Call it with original protected repository, service, review-policy and reader
bindings, independent expected scope, resolved credential and explicit CA bytes,
request ID, an exactly allowed application directory and original manifest bytes.
The optional prior desired commit is only an ancestry comparison input.
Installation owns the protected inputs and credential provenance.

The observer requires the protected branch tip to equal the closed PR's final
commit, whose two distinct parents are exactly `[B, H]`. It records the merge-base
of immutable `B...H` and optionally proves the supplied prior commit is an
ancestor of the final commit. This relation does not establish a historic merge
strategy or queue behavior.

Both head and merged commit trees must contain the same exact `application.yaml`
and `release.yaml` bytes at the allowed directory. Only ordinary 100644 blobs
are accepted there. Raw blob GETs use `application/vnd.github.raw+json`; the
observer recomputes each SHA-1 Git blob identity and SHA-256 byte digest, and
independently invokes the existing two-file compiler for both trees. Git IDs
must be lowercase 40-hex. The supplied release manifest remains unauthenticated.

Current complete classic protection must match the explicit-user policy. The
observer rejects active rules and last-push approval requirements, whose pusher
identity these endpoints cannot establish. It folds complete review history by
user and time: a later substantive decision replaces an earlier approval, and a
dismissal cannot resurrect one. Counted approvals must come from configured
users other than the author, at exact H, no later than merge time. Pending
configured users, unresolved requested changes and ambiguous timestamps fail.

Two complete semantic passes, each fenced by opening and closing PR/ref reads,
must agree. Raw response hashes are retained independently of semantic equality.
This establishes a stable observed window, not an atomic snapshot, absence of
intervening ABA changes, historical policy continuity or future authority.

The existing transport owns one credential/CA context and deadline for JSON and
raw GETs: at most 60 seconds or the lower binding budget, 128 requests, 8 MiB in
aggregate and 1 MiB per response. Release blobs have a narrower 16 KiB limit.
Trees have at most 1000 entries, paths at most 16 components, and review lists
at most ten pages/1000 rows. There are no retries, redirects, ambient proxies,
credential discovery or compressed responses. Errors and reprs omit source and
credential contents.

The frozen result contains canonical evidence and intent bytes and digests,
input/schema/manifest pins, commit identities, approval identities and times;
tree, blob and source digests are inside the canonical evidence. Its
`qualified_for_runtime` field is false. It has no `evidence_artifact_id` and
creates no durable review artifact, import, desired generation or activation.
The selected protected C10 retention owner will bind these bytes to an immutable
deployment/environment/review-evidence record and normalize the existing evidence
contract. Its evidence_artifact_id resolves that C10 record, separately from the
tenant/project Artifact DTO. Retention implementation remains pending and grants
no current-head or runtime authority; a later importer must observe current
authority again before its CAS.

The existing open-request GitHub and GitLab policy APIs remain unchanged.
GitLab approved-content observation fails before credential/network use with
`unsupported_approval_provenance`: the selected approval responses do not bind
each approval to a source SHA. Local fixtures cannot qualify a deployed GitHub
offering, reader permissions, policy visibility or GitLab approval provenance.

Focused tests are in `tests/unit/test_configuration_review_evidence.py` and
`tests/integration/test_configuration_review_evidence.py`; the latter use owned
loopback TLS fixtures. Existing policy and reader regressions remain required.
An installed-wheel consumer must also exercise the real observer outside the
source checkout before claiming package-level proof.

Official API references: [raw blobs](https://docs.github.com/en/rest/git/blobs#get-a-blob),
[nonrecursive trees](https://docs.github.com/en/rest/git/trees#get-a-tree),
[commit comparison](https://docs.github.com/en/rest/commits/commits#compare-two-commits)
and [review records](https://docs.github.com/en/rest/pulls/reviews#list-reviews-for-a-pull-request).
