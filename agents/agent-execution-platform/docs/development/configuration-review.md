# Private configuration review observations

`configuration_review.py` validates protected policy and supplied observations,
then composes direct-Git intent through the existing two-file source compiler.
`configuration_review_reader.py` obtains observations with fixed GET requests.
Neither module approves a review, authenticates Git content, admits an import,
publishes configuration, advances a generation or activates a deployment.

## Independent protected inputs

Installation supplies the original policy, ConfigurationRepositoryBinding,
ServiceBinding and exact reader SecretRef as bounded JSON bytes. Expected
repository binding, environment, deployment and project/deployment review scope
are separate required inputs. Configuration source cannot select the reader's
endpoint, credential, policy or scope. Source proposals are compiled as content;
later admission still owns authorizing-binding immutability.

The policy has explicit provider user IDs, positive counts and author/committer
flags. IDs are not inferred from names, native review counts or requested
reviewers. Reader and publisher SecretRefs must have different physical
namespace/name/key tuples, even when consumer IDs differ. Different references
do not prove different credential material or provider privileges.

The existing secret owner resolves the approved reader reference. Pass that
credential only as immutable bytes to `read_configuration_review`; it is never
included in policy, observation, intent, error text or credential hashes. Do not
log call arguments or retain credentials with evidence.

TLS requires explicit CA PEM bytes and their independently expected SHA-256.
The reader verifies the digest before network IO and builds a private
`SSLContext(PROTOCOL_TLS_CLIENT)` with only those certificates, hostname checking
and `CERT_REQUIRED`. It rejects private-key material. It uses no ambient CA
store, proxy environment, key-log file, credential discovery, caller-supplied
mutable client/context, redirect or automatic retry. HTTPX receives that context
and `trust_env=False`.

## Supported initial profiles

| Provider | Supported policy |
| --- | --- |
| GitLab API v4 | Open MR, project-backed regular explicit-user rules with overrides disabled; complete literal-only, noninherited protection visibility; no user/group/deploy-key/custom-role exceptions. |
| GitHub REST 2026-03-10 | Classic branch protection, complete empty active-rules collection, administrator enforcement, no review bypass, matching positive count 1..6 and independent explicit users. |

GitLab matches effective `approval_state` rule IDs directly to project rule IDs.
Stored MR approval rules are not queried as authority. Null `source_rule` is
supported; a reported pointer is metadata only. Project and MR eligibility are
captured independently and may be different valid subsets of configured users.
Both must support the configured count. All required approval settings and their
inheritance/lock metadata must be visible. GitHub records reviews without
interpreting them as approval evidence. Unknown policy types, missing visibility,
unsupported protections and contradictory identities fail closed.

Actual GitLab offering/version/tier, GitHub server/API support, complete effective
protection visibility, reader secret provenance and provider permission scope
remain deployment qualification obligations. Local fixture success cannot satisfy
them. Qualification failure must block later import; this library performs no
IAM repair.

## Consistency and resource limits

Each of two sequential passes reads opening anchors, complete bounded policy and
review collections, then closing anchors. All semantic identities, protections,
settings and review state must agree. Identity sets are unique and sorted; only
decorative data and response ordering are omitted. Two equal passes establish a
stable observed window, not an atomic snapshot, absence of ABA changes or future
authority. Later import must recheck original current authority, protected head,
policy and ancestry before its existing CAS.

Limits are 64 KiB per protected JSON input, 1 MiB per provider response, 8 MiB
aggregate, ten pages/1,000 records per collection and 128 total GETs. Each page
requests 100 records. Pagination stays on the approved origin/base/route and
rejects duplicates, contradictory links or incomplete termination. Bodies are
bounded while streaming; compressed bodies and non-200 responses are refused.
The overall asynchronous deadline is the lesser of the explicit positive safe
integer operation budget and 60 seconds. A slow trickle cannot extend it.

## Private APIs and results

`read_configuration_review` accepts the protected JSON/expected scope inputs,
request ID, resolved credential, CA bytes and expected CA digest. It returns a
frozen, repr-suppressed policy/observation record with input/schema digests,
profile and observed times. `resolve_configuration_review_policy` performs the
same validation on supplied raw observation bytes without retrieval; those bytes
do not become authenticated evidence merely by passing validation.

`compile_direct_git_intent` also receives the original two source files,
`raw_manifest` and one exact allowed application directory. It invokes the
existing compiler, retains the original immutable source bytes, and binds the
compiled configuration/release digests to the policy and observed target-base,
merge-base and head identities. There is no caller-supplied compiled-record or
digest shortcut. The candidate digest hashes canonical intent bytes. All result
records have `qualified_for_runtime=False`; constructing a record grants nothing.

Approval activity changes the observation digest, not the policy digest. Final
ConfigurationReviewEvidence belongs to a later qualified approval observer: its
commit is the verified protected merge commit, distinct from the review head.
Original signature verification remains independent.

## Focused verification

Run the three dedicated test modules with the locked environment:

```sh
uv run --locked pytest --assert=plain --tb=short \
  tests/unit/test_configuration_review.py \
  tests/unit/test_configuration_review_reader.py \
  tests/integration/test_configuration_review_reader.py
```

The integration module uses the repository's `local_network` marker and only an
owned loopback HTTPS listener. Runtime-generated credentials stay in memory;
temporary TLS files are private and removed before serving requests. Every case
joins/closes its server resources. These tests cover actual HTTP/TLS failures,
not a live Git provider. The private wheel consumer separately checks original
two-file compilation through policy/observation validation into intent outside
the source checkout; it makes no approved-review or admission claim.

## Primary references

- [Python 3.12 SSL contexts and certificate loading](https://docs.python.org/3.12/library/ssl.html)
- [HTTPX SSL configuration](https://www.python-httpx.org/advanced/ssl/), [environment control](https://www.python-httpx.org/environment_variables/) and [timeouts](https://www.python-httpx.org/advanced/timeouts/)
- [GitLab approval rules/state](https://docs.gitlab.com/api/merge_request_approvals/), [approval settings](https://docs.gitlab.com/api/merge_request_approval_settings/) and [protected branches](https://docs.gitlab.com/api/protected_branches/)
- [GitHub branch protection](https://docs.github.com/en/rest/branches/branch-protection), [active rules](https://docs.github.com/en/rest/repos/rules) and [reviews](https://docs.github.com/en/rest/pulls/reviews)
