# Authenticated selected support-role bindings

`configuration_artifacts.verify_configuration_support_role_bindings` accepts the
same explicit keyword arguments as
`verify_configuration_support_instruction_sources`. It captures the concrete,
immutable registry bytes before invoking that verifier exactly once, preserving
both original signature chains and their existing content checks. The registry
must be nonempty and at most 1 MiB; its SHA256 must match the authenticated registry
observation before this component reads role bindings.

## Selection and narrowing

The registry's complete selected-role set must equal the retained core/support
partition, and its selected support roles must match the instruction-source
observations. For each selected support role, `RoleBinding.tool_profile_ids` must
be a duplicate-free subset of that role's authenticated catalog `tool_profiles`.
An empty subset is valid. Profiles belonging only to another role cannot expand
the selected role's ceiling.

Every profile in a selected role's declared ceiling must resolve to the retained
authenticated capability inventory with `consumer_class` equal to `agent_role`.
An `external_contributor` profile cannot satisfy that requirement. Skills, skill
dependencies, requested capabilities and naming conventions never add profiles.
The `root_only` value is retained for selected profiles as a constraint; it does
not establish task-root eligibility or a current permission grant.

Empty and core-only selections produce no support-binding observations and retain
explicit `unchecked_core_role_ids`. They preserve the original verifier's
conditional support-resource requirements. This component adds no resource opens,
schema reloads, network requests or execution, and accepts no caller-provided
trusted observation, ceiling, resource-root override or alternative source.

## Typed tool resolution

After all existing role, ceiling and subset checks pass, each selected profile
must resolve to exactly one `RegistryBundle.tool_profiles` definition. Every
tool ID in that definition must resolve to exactly one `RegistryBundle.tools`
entry. A profile or tool may be shared, but one role's selected tools never
satisfy another role's missing profile. Unselected ceiling profiles need no
typed definition, and unselected profiles' tool references receive no new
semantic resolution check. Their schema validation remains upstream.

When any support role is selected, typed profile identities are unique across
the complete typed inventory, including unselected profiles. Tool identity uses
the existing shared compiler predicate: unique tool IDs and exact
`(server_id, name)` pairs. MCP tools require a server ID; domain and runtime tools
use null and share that name namespace. Distinct MCP servers may use the same
local name. Names contain 1–128 characters matching `[A-Za-z0-9_.-]+` exactly;
wildcard names are unsupported. All identifiers remain exact lookup keys.

Typed inventories are checked even when a selected support role requests an
empty profile subset. Empty and core-only role selections retain the earlier
return before this component indexes typed profiles or tools. The existing
upstream schema and tool identity checks still apply in the original verifier.

## Workspace narrowing

After all role and typed tool checks pass, the selected `RoleBinding.workspace`
must fit that role's authenticated catalog `workspace`:

| Catalog ceiling | Selected workspace | Result |
| --- | --- | --- |
| `read-only` | `read-only` | Accept |
| `read-only` | `isolated-write` | Reject |
| `isolated-write` | `read-only` | Accept narrower choice |
| `isolated-write` | `isolated-write` | Accept |

Both values must be concrete strings with exactly these spellings. Missing or
malformed values fail without defaults or coercion. Empty tool-profile subsets
still receive this check, and another role's ceiling cannot authorize expansion.
Unselected support rows and core roles receive no new workspace semantics;
upstream schema validation remains in place. Earlier role and tool failures keep
their original precedence. This checks declarations, not mounted filesystem
permissions or sandbox containment.

## Release artifact references

After every role, typed-tool and workspace check, the verifier joins the selected
tool union to the retained authenticated release. This covers MCP, domain and
runtime tools, including tools outside `IntegrationProfile` selections.

| Tool field | Required release declaration |
| --- | --- |
| `input_schema` | Exact artifact ID and digest; kind `schema`, digest kind `blob` |
| `output_schema` | Exact artifact ID and digest; kind `schema`, digest kind `blob` |
| `model_metadata` | Exact artifact ID and digest; preserve kind and digest kind; exclude registry carrier |

Matching content digests, catalog IDs, names or versions cannot replace exact
artifact identity. Metadata may reference an OCI manifest; this does not qualify
its payload contents. The checker receives the original verifier's retained
`VerifiedManifest` privately and joins its bytes to both recorded manifest hashes.
It introduces no public argument, artifact fetch or schema reload.

Empty and core-only selections, or selected roles resolving no tools, produce
empty artifact observations without new manifest semantics. Shared tool IDs are
checked once; different fields or tools sharing one artifact retain distinct
observations. Earlier failures retain their precedence, and unselected reference
fields gain no new semantics.

## Model references

After all release-artifact checks, each selected support role's
`model_profile_id` must resolve in the original authenticated
`ConfigurationReferences.model_references` mapping. The reference owner already
joins each model profile to its exact registry wire contract and checks protocol
and provider-revision agreement. This stage consumes that retained result without
another wire verifier, public input, resource open or schema reload.

The complete mapping must be a concrete tuple of at most 30 concrete two-element
tuples containing valid identity strings. Model-profile IDs must be unique, even
for unused or identical rows. Unsorted rows and shared wire IDs are valid. Every
mapping row is validated before selected-role resolution. Malformed mappings use
the `model_references` reason code; a malformed selected model ID retains the
existing `identity` reason, and a valid missing ID uses `model_reference`.

Selected support roles with no tools still require a model reference. Empty and
core-only selections retain the earlier return without inspecting this mapping.
Unselected roles gain no new checks. All preceding failures keep their priority,
with cancellation checked throughout the bounded join and before publication.

## Model eligibility

After model-reference resolution, each selected support role must occur exactly
in its chosen authenticated model profile's `role_ids`. The facade passes the
profile bytes already retained by the original assembly through a required
private argument. Public inputs and output shapes are unchanged; the checker
opens no resource and does not repeat wire or protocol verification.

The profile must be concrete nonempty bytes of at most 1 MiB. Its raw SHA256 must
match `ConfigurationReferences.profile_sha256` before strict JSON parsing.
The root and `spec` must be objects, with a concrete `model_profiles` list of at
most 30 concrete rows. Profile IDs use the existing identity predicate and must
be unique, including unused rows. All selected model IDs must resolve before
their eligibility lists are checked, in sorted unique model-ID order.

Only selected models' `role_ids` lists are inspected by this stage. Each must be
a concrete list of at most 30 valid identities; every selected list is validated
before membership decisions. Duplicate role entries are valid and count toward
the raw bound. An empty list permits no selected role. Matching is exact, without
case folding, aliases or wildcard meaning. Roles sharing a model each require
their own membership, including roles with no tools.

Static reasons under the existing error prefix are `profile_bytes` for the byte
bound, `profile_digest` for the authenticated byte join, `model_profiles` for
parsing, structure, duplicate IDs and selected-list defects, `model_profile` for
a missing selected profile row, and `model_eligibility` for absent membership.
All earlier checks retain priority. Empty/core-only selections return without
inspecting this input. Cancellation is checked around hashing/parsing, throughout
bounded loops and before publication, and is never translated into validation
failure. The existing observations remain immutable and runtime qualification
remains false.

## Selected schema content

`configuration_artifacts.verify_configuration_support_tool_schemas` is the
original-input successor for input/output schema payloads. It accepts all
support-role verifier arguments plus the required keyword-only
`raw_tool_schema_bytes_by_artifact_id`. The concrete dictionary is detached before
the original verifier runs exactly once. Both signature chains and every earlier
role, workspace, tool-artifact and model check retain their precedence over new
content validation. Invalid byte-map shape fails before authentication.

The key set must equal the distinct selected input/output artifact IDs exactly.
Shared schemas are checked once; every tool/field reference is retained separately.
Empty, core-only and zero-tool selections require an empty map. Model-metadata
references do not add payloads. Their content interpretation remains separate.

Each schema must match its signed raw SHA256, parse as strict canonical JSON and
pass the existing configuration model-artifact owner's closed offline Draft
2020-12 profile. The root is an object; nested boolean schemas are allowed.
All schema nodes and references are checked, including unused definitions.
References must resolve to schema nodes in the same document. External references,
IDs, anchors, dynamic references, unknown keywords and containment/reference
cycles are rejected. Annotation values remain data; this does not validate tool
instances, enforce formats or qualify an execution route.

Inputs are bounded to 200 entries, 1 MiB each and 16 MiB total. IDs are concrete
nonempty UTF8 strings of at most 512 characters without NUL. Existing strict JSON
parsing enforces depth 32, with the root at zero, and 100,000 nodes per payload
before canonicalization. The new stage additionally limits total inspected JSON
nodes to 100,000 across distinct artifact IDs before schema inspection. The
authenticated manifest's separate 200-artifact ceiling includes other carriers;
the byte-map limit does not promise 200 selected schemas fit every configuration.

The immutable result retains the original role-binding result, sorted schema
observations with exact bytes and hashes, all sorted input/output consuming
references and the aggregate node count. Records suppress content representations
and fix `qualified_for_runtime=False` without a constructor override. Static
errors use the `configuration_support_tool_schemas_` prefix. Cancellation is
cooperative around bounded synchronous parsing/schema checks and within loops.
The added stage opens no resources, reloads no schemas, fetches nothing and
executes no schema content. It does not establish complete dependency closure,
core-role ceilings, current grants, provider availability or activation.

Local qualification exercised this successor and its role-binding predecessor
with 661 identical ordered cases in fresh locked source and ordinary noneditable
wheel environments. Each recorded 1,983 passed setup/call/teardown outcomes, no
skips or expected failures, stable input bytes and 95 installed distribution
records, and checked origins for all 31 loaded package modules. Both original
native signatures and correctly signed negative cases were exercised. The wheel
was rebuilt from its sdist, with all 395 shipped package files checked against
the reviewed inputs; only the exact generated version commit-attribution field
differed. This is component evidence, not tool execution or runtime qualification.

## Bounds and validation

The component accepts at most 30 selected roles, 30 requested profiles per role,
20 ceiling profiles per selected support role and 1–100 capability inventory
rows when support is selected. Containers must be concrete lists or dictionaries.
Identifiers must be nonempty, UTF8-encodable strings of at most 512 characters
without NUL. Profile identities and requested profiles must be unique.

Each inventory row has exactly `profile_id`, `resolution`, `root_only` and
`consumer_class`. Resolution must be `exact-reviewed-release-definitions`,
`root_only` must be a boolean and consumer class must be `agent_role` or
`external_contributor`. All inventory rows are validated when support is selected;
only selected support roles' ceiling declarations are evaluated. Cancellation is
checked around composition and during bounded processing. Errors use static
`configuration_support_role_bindings_` reason codes without supplied content.

Typed profile and tool inventories each contain at most 500 concrete rows.
A selected typed profile contains 1–100 unique tool IDs. These bounds coexist
with the logical inventory and per-role limits above; they do not imply every
combination can succeed within the registry-byte ceiling. Consumed identity
fields are checked before the shared predicate, with cancellation checked
during indexing and resolution and around that bounded predicate call.

For nonempty tool selections, the manifest uses the existing 1 MiB byte limit
and contains 1–200 concrete artifact rows with unique bounded IDs. Consumed
digests are concrete lowercase 64-hex strings. Selected artifact kinds and digest
kinds retain the existing release schema enums. Cancellation is checked while
indexing and joining these bounded inputs.

## Results and remaining boundaries

The frozen, slotted result retains the original instruction-source verification
and deterministic sorted binding observations. Each binding records its role ID,
selected profile IDs, declared ceiling IDs and selected root-only profile IDs,
plus required `resolved_tool_profiles`, `resolved_tool_ids`, `selected_workspace`
and `declared_workspace_ceiling`. Each resolved profile records its ID and sorted
tool IDs; the role's tool IDs are its own
sorted union. The aggregate retains the joined registry SHA256, binding the full
typed definitions, and unchecked core IDs. Its required `tool_artifact_references`
tuple records `tool_id`, `field`, `artifact_id`, `digest`, `kind` and `digest_kind`,
sorted by tool ID then field. Field names are `input_schema`, `model_metadata` and
`output_schema`. Existing per-role tool mappings identify the consumers.
The required `model_references` tuple retains each selected role's `role_id`,
`model_profile_id` and `wire_contract_id`, sorted by role ID. Roles sharing a model
retain separate observations.
Records suppress representations and fix `qualified_for_runtime` to `False`
without a constructor override. The new observation fields are required; there
is no legacy constructor path.

This verifies declared support-role narrowing, selected tool/model references and
model role eligibility.
MCP server availability, trusted runtime/domain routes and schema or metadata
artifact contents remain separate. The subsequent
[skill requirement verifier](configuration-support-skill-requirements.md) joins
mandatory skill dependencies and typed tool requirements to each role's actual
selected profiles. Typed skill artifact digests and file manifests, other model,
policy and resource-scope narrowing, provider availability, current grants, task-root
eligibility, mandatory runtime loading and activation remain separate. Core tool
ceilings and policy-ID-to-instruction-file mapping remain unresolved. The existing
support-only catalog compiler is not activated, and its catalog-only hash cannot
stand in for the composed `role_catalog_digest`.

## Local qualification

Fresh locked source and ordinary noneditable installed-wheel runs pass the same
1,589 ordered cases across 14 complete test modules, including the role-binding,
skill-requirement, artifact-reference, archive, content and instruction-source
pairs and the original configuration-reference and release-manifest modules.
Each run passes all 4,767 setup, call and teardown phases without failures, errors,
skips or expected failures, with 30 verified final product-module origins.
Original signature paths and input, dependency, fixture, package and import-origin
guards remain active. The wheel is rebuilt from its source distribution.

The model-eligibility extension adds 99 cases: 77 constructed-record cases and
22 original-input native cases. They cover the exact retained profile-byte and
digest joins, strict parsing and indexing, selected-model resolution, selected-only
eligibility lists, exact role membership, shared models, duplicate eligibility
entries, 30/31 bounds, empty/core and zero-tool behavior, cancellation, preceding-error
priority and no additional I/O. Native composition retains actual predecessors
and both original signature verifiers; constructed records establish defensive
behavior only. The retained-profile assertion independently accounts for the
configuration and release-manifest digest fields added by assembly.

The preceding model-reference extension's 90 cases remain: 70 constructed-record
cases and 20 original-input native cases covering model-to-wire joins, shared
models and wires, complete mapping validation, unused duplicates, bounds,
immutable observations, cancellation and preceding-error priority.

The ordinary package contains 394 product files, 37 resources and 26 mandatory
instruction files; 93 third-party distributions match the frozen lock. Both
package modes retain version `0.0.1.dev464+unknown`. The only generated difference
is `commit_id`, from `g66f0da254` in source to `None` in the sdist-built wheel.

The preceding artifact-reference cases cover selected tools outside integration
profiles, exact retained-manifest and artifact joins, schema and metadata kinds,
shared references, empty selections, cancellation and prior-error precedence.
Isolated RegistryBundle carrier-predicate coverage uses constructed records; the
native self-reference case is compound digest/self-reference rejection evidence.
Workspace cases retain all four ceiling/selection combinations and role isolation.
Schema-invalid values still fail at the original schema owner.

These results qualify local declaration checks, reference existence and role
membership in authenticated configuration. Artifact payloads, current model
permissions and grants, provider availability, runtime activation and the broader
design boundaries above remain unresolved.
