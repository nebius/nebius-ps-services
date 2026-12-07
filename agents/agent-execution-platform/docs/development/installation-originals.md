# Reviewed original installation inputs

`ai_support.deployment_control.installation_originals.review_installation_originals`
verifies complete original content and joins it to independently observed repository
review. It is the private preflight used by the
[original-state issuer](installation-issuer.md). It performs
authenticated repository reads and local verification, without changing Git,
Kubernetes, a database or the external reservation witness.

## Inputs and ownership

Supply original `InstallationOriginalInputs`, a `ProductPreviewSelection`,
`InstallationReviewInputs`, an `InstallationVerifier`, an empty private directory,
a cancellation event and a finite timeout. The content and selection inputs are
the same original bytes and exact values, history, build and release-owner inputs
used by [product preview](installation-preview.md). Verification objects and
retained receipts cannot substitute for original inputs.

Review inputs supply the existing reader's closed policy, repository and service
bindings, reader-secret reference, expected scope, repository/environment/deployment
identities, review request, application directory, TLS CA and its independent pin.
The optional previous desired commit retains the reader's ancestry requirement.
The selected review-evidence identity must match the signed revision. The release
manifest comes from the captured original content, not a second review argument.
This boundary accepts only the exact deployment/environment review scope, and all
review identity selectors must equal the original configuration selectors. A valid
project-scoped review does not satisfy installation input admission.

The caller resolves the transient reader credential through its existing protected
owner. Credential bytes are excluded from representations, result digests and
returned observations. The review projection omits the raw reader-secret reference
and full evidence bytes while preserving their exact nonsecret hashes and observed
review identities. Signed configuration content retains its normal reference
semantics; it does not carry resolved secret values.

The verifier specifies an absolute local Cosign path and SHA-256 pin. The preflight
captures the actual executable into the private directory and retains Cosign's
existing independent version/platform pin. The caller owns that directory and its
eventual disposal. This is not a public executable-upload or command endpoint.

## Verification and result

The shared content owner checks the original signature chains, reference closure,
compatibility and archives, complete retained history and canonical compiled plan.
It joins the configuration digest and exact selected values and validates the
selected product archive against the installed chart. Preview consumes the same
verified composition before its own local Helm rendering; it gains no remote
repository dependency from this preflight.

The preflight calls the actual repository reader with its existing supported
provider profile. The reader observes merged review state and current protection,
validates approvals and ancestry, reads exact source trees/blobs and recompiles the
approved application directory. One shared comparison requires agreement across
the signed merge commit, compiled configuration payload, original release manifest,
schema, repository/environment/deployment scope, directory, review request,
review-policy digest and reviewed head. Configuration-evidence persistence uses
that same comparison and retains ownership of its receipt and SQL writes.

The immutable result carries content observations, the bounded review projection,
exact nonsecret input hashes and observation times. It is neither retained SQL
evidence nor an approval token. Independently authorizing trust/review selections,
binding the original target and recovery domain, and issuing once-only installation
state remain with their existing owners. Reference integrity does not authenticate
every referenced release-qualification artifact. `apply_installation` remains
unavailable, and these observations grant no import, activation or runtime access.

## Cancellation and cleanup

The operation joins its actual content-verification worker and repository client
before ordinary completion, including repeated cancellation. If cleanup cannot be
confirmed, the error retains the responsible owner for recovery. Preserve that
owner and its protected files until its cleanup path confirms quiescence. A timeout
or cancelled caller alone does not prove that a verifier process or connection has
stopped.
An unfinished original client-close task may later confirm completion. A failed
close remains uncertain; repeating close against an emptied connection pool
cannot establish that the original connections stopped.

## Validation boundary

Focused tests exercise mismatched signed and observed content, scope and review
identities alongside unchanged preview and configuration-evidence behavior. Native
tests use the pinned signature executable and authenticated TLS repository fixtures,
with independent request and resource-cleanup observations. Controlled delay and
process-suspension fault trials remain distinct from ordinary verification.

A source trial may explicitly supply current package resources when the editable
checkout lacks generated package data. Installed-artifact replay must instead use
the built wheel's actual resources and exact authored source bytes. Synthetic
release payloads and repository fixtures establish local component behavior; they
do not qualify a hosted repository, release execution or complete installation.
