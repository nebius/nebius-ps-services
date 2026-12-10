# Complete intent for private native compilation

`_ConfigurationDatabase.compile_current_configuration_change()` checks a complete
`ConfigurationChangeCreate` against the original installation's current desired
configuration. Its private caller supplies an actual Domain/Request, tenant and
project, expected desired generation and canonical intent bytes. The operation
shares [current native review](current-native-review.md)'s original custody,
bounded current authorization, head locking, exact history and cancellation owner.

## Exact immutable context

This operation permits changes only to `selection.native_resource_revisions`.
All other required selection arrays are immutable global base context:

| Intent field | Retained source |
| --- | --- |
| `integration_profiles` | Complete payload `spec.integration_profiles` |
| `role_bindings` | Complete authenticated `RegistryBundle.roles` |
| `service_bindings` | Payload `spec.services` filtered by the existing `CapabilityServiceBinding` kind enum |

Full records and array order must match. Missing, additional, changed, reordered
or duplicate identities refuse. The service enum excludes `gitlab`; excluded
services and all unrelated payload sections remain unchanged. An empty role
registry cannot satisfy the existing required selection and refuses without
placeholder roles or defaults. These comparisons establish neither project
ownership nor permission to expose global configuration. The general project
editable-section projection is not implemented by this private operation.

The project, environment, configuration repository, base commit and release
digest must agree with original custody and the locked desired import. Canonical
intent, manifest and registry inputs are each bounded to one MiB. The retained
transport and base64 checks apply before decoding. Manifest bytes must hash to
the imported release digest. A shared narrow correspondence check binds complete
registry bytes to the manifest's unique first-party HTTPS policy carrier and its
inner digest to the payload policy bundle. This consumes authenticated retained
declarations without repeating signatures or qualifying core roles.

## Result and boundaries

The returned private frozen observation contains:

- `intent_bytes` and its server-computed `candidate_digest`;
- `configuration_digest`, computed from `base.candidate.payload_bytes`;
- `base`, including the observed desired generation, head revision, import
  receipt, base digest/source commit and exact scope.

The representation is redacted, JSON/pickle serialization refuses, and runtime
qualification is fixed false. Complete payloads remain inside the trusted private
operator workflow. No HTTP response, download or logging route exposes them.
After the lock is released, the observation grants no continuing authority.
The [private draft owner](configuration-change-drafts.md) reuses the transaction-local
compiler inside its own current-authority committing transaction. Publication must
also establish its own authority. This observation operation writes no persistent
rows and advances no generation.

## Verification

Unit coverage exercises full intent schema/canonical bounds, every pin and
unchanged family, all role fields, duplicate/order and empty-role refusals,
registry/manifest digest correspondence and private results. Original trials
declare a complete role/model/policy fixture before signing, then use actual
product installation, login/project, three-kind draft history and signed import
on one database. Authentication does not qualify the declared catalog or roles.
Tests check exact bytes/digests, unrelated-section preservation, unchanged state,
current grants, stale generation, head contention and joined cancellation.

See [current status](current-status.md) for completed evidence. Protected draft
persistence and private retry/CAS have their own qualification boundary. Public API
idempotency, generic editing, signing, provider qualification, publication,
activation and full delivery-slice acceptance remain separate work.
