# Startup agent authoring choices

The API can expose resource and budget choices from an explicit optional
`Settings.deployment_profile`. The operator supplies the complete
`DeploymentProfile` when constructing the application. This adds no environment
loader, configuration service, database table or discovery mechanism.

At startup, the API validates the profile and requires its `spec.public_origin`
to equal the API's configured public origin exactly. Malformed input fails startup;
absent input leaves choices unavailable. The API retains only immutable canonical
bytes containing the allowlisted choices and their source identity. Mutating the
caller input or one returned response cannot change later responses.

## Route and authority

`GET /v1/tenants/{tenant_id}/projects/{application_project_id}/agent-authoring-options`
returns the canonical `AgentAuthoringOptions` DTO. It requires a current session
with `project.agents.read` in the exact tenant/project. Authorization, project
suspension and current grants are checked before returning choices or a `503`
unavailable response. It accepts no query parameters or pagination. Responses use
`Cache-Control: no-store` and a server-generated `X-Request-ID`.

The response contains:

- The exact tenant/project, existing release identity and
  `source: startup_configuration`.
- `declared_configuration_digest`, copied from the supplied profile, and
  `deployment_profile_sha256`, computed over the complete canonical profile.
- `resource_profiles`, sorted by ID, containing only runtime profile IDs and
  their `requests` and `limits` resource quantities; at most 32 entries.
- `budget_profiles`, sorted by ID, containing the existing bounded integer
  budget fields; at most 64 entries.
- `projection_sha256`, computed over the complete canonical scoped response
  excluding that digest field, and `qualified_for_runtime: false`.

Declared identity and computed hashes do not verify a signature, identify a
currently active configuration, or supply a configuration generation. A hidden
source-field change changes the source and projection digests even if the visible
choices stay the same. Different tenant/project scopes have different projection
digests. An empty runtime choice list stays empty; no default is inferred.

The response excludes endpoints, namespaces, service bindings, SecretRefs, private
paths and internal reserve/pressure policy. Profile IDs and quantities are the
existing authored values. The API invents no display labels or recommendations.

## Shared validation and draft boundary

`configuration.agent_configuration_profiles` supplies the compiler and startup
projection with one validation/indexing path. It checks the complete profile's
schema and canonical JSON, exact integer resource/policy/budget fields, duplicate
IDs and child-budget ordering. It also checks node/sample ordering, request/limit
ordering, full memory reservation, positive required limits, ordered watermarks,
the calculated response reserve, storage/PID/inode reserves and stream bounds.
Malformed unselected profiles reject the input too. The independent synthetic
design predicate remains a separate oracle, with no runtime import dependency.

The shared policy also checks all eight `distributed_execution` quantities as
exact integers within the canonical schema limits and requires pending-Run caps
to satisfy project <= tenant <= global. Equal caps and lower limits are allowed;
floats, booleans, strings, missing fields and contradictory caps are rejected.
The input is never clamped or filled with defaults. These checks also apply to
verified signed-configuration assembly. Distributed limits stay out of the
authoring response, while the complete source digest binds their exact values.

These checks do not observe resource availability, reserve capacity or enforce
runtime limits. The startup projection grants no model/tool access or spending
authority. The initial validation route authenticates an explicitly selected candidate and
keeps missing-authority blockers. Successful complete validation and activation
still require all applicable current grants and readiness.

Draft persistence remains independent. Existing draft commands can save incomplete
intent and unresolved references without an active-configuration token or a
projection digest. Missing choices do not prevent those API saves. New revisions
remain `draft` with `configuration_not_checked`; no activation or execution follows.
The new-draft UI can require explicit available choices for its own flow without
changing that API contract.

## Authenticated validation candidate

The optional protected `Settings.agent_validation_candidate` is loaded by the
agent-validation owner before pools open. It is a closed mapping of the existing
assembly inputs: `raw_revision`, `raw_payload`, `configuration_trust_policy`,
`configuration_signer_identity`, `configuration_public_key_pem`,
`configuration_bundle_bytes`, `raw_manifest`, `release_signature`,
`release_trust_policy`, `release_public_key_pem`, `release_bundle_bytes`,
`packaging_catalog_bytes`, `deployment_catalog_bytes`, `repository_binding_id`
and `cosign_executable`. Original blobs are concrete bytes; trust/signature
records are bounded JSON objects and selectors/executable are strings. This is
an input to the existing application constructor, not a public API or new loader.
No supplied verification object or qualification flag is accepted.

The loader reuses the assembly owner's per-input limits and enforces a 16 MiB
aggregate limit before either signature verification. It requires the existing
DeploymentProfile and explicit environment_id. Physical deployment identity is
`deployment_profile.metadata.name`; `Settings.deployment_id` remains the release
ID. The assembled profile must equal the canonical startup profile, its public
origin must match exactly, and the signed release ID must match the application
release. Repository/environment/deployment bindings are checked by the original
assembly verifier. Both signature chains run outside SQL, before pools open.
Invalid or partial configuration fails startup; absent input disables these
reference checks without disabling draft persistence.

The retained immutable bytes and digests authenticate the selected candidate for
checking. They do not activate it or provide current model, grant or installation
authority. The existing authoring projection remains unqualified. There is no
hot reload, duplicate configuration store or HTTP candidate selection. A new
process may receive another protected candidate, while authorized exact retries
still return their original stored validation projection.

## Verification

```sh
uv run --locked pytest tests/unit/test_agent_configuration.py \
  tests/unit/test_agent_configuration_profiles.py \
  tests/unit/test_agent_authoring_options.py \
  tests/integration/backend/test_agent_authoring_options.py

# Existing pinned local Cosign is required; without it native cases skip.
AEP_COSIGN_EXECUTABLE=/absolute/path/to/qualified/cosign \
  uv run --locked pytest tests/unit/test_configuration_assembly.py
```

The unit tests cover original independent resource-policy counterexamples, numeric
and relationship rejection, allowed boundaries, sorting, bounds, exact digests,
detached responses and startup failure. HTTP tests use actual HTTPS and disposable
PostgreSQL with a controlled issuer. Startup profile injection and SQL grant/status
changes are fixture setup; observed product workflows are authorized GET choices
and saving an unresolved draft while choices are unavailable. These are local
projection and draft-persistence checks, not signed-configuration, activation or
runtime qualification.

Distributed-policy cases cover integer representation, all schema boundaries,
inverted project/tenant/global caps, equal and lowered limits, and unchanged
inputs. The native authoring-options case supplies lowered limits before startup
and observes exact source/projection digests and no GET-induced database writes.
Signed assembly separately exercises authentic signatures over invalid ordering
and valid lowered limits; a valid signature does not excuse an invalid policy.
