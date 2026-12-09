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

## Results and remaining boundaries

The frozen, slotted result retains the original instruction-source verification
and deterministic sorted binding observations. Each binding records its role ID,
selected profile IDs, declared ceiling IDs and selected root-only profile IDs,
plus required `resolved_tool_profiles`, `resolved_tool_ids`, `selected_workspace`
and `declared_workspace_ceiling`. Each resolved profile records its ID and sorted
tool IDs; the role's tool IDs are its own
sorted union. The aggregate retains the joined registry SHA256, binding the full
typed definitions, and unchecked core IDs. Records suppress representations and
fix `qualified_for_runtime` to `False` without a constructor override. The new
observation fields are required; there is no legacy constructor path.

This verifies declared support-role narrowing and selected tool references.
MCP server availability, trusted runtime/domain routes and schema or metadata
artifact contents remain separate. The subsequent
[skill requirement verifier](configuration-support-skill-requirements.md) joins
mandatory skill dependencies and typed tool requirements to each role's actual
selected profiles. Typed skill artifact digests and file manifests,
model/policy/resource-scope narrowing, current grants, task-root
eligibility, mandatory runtime loading and activation remain separate. Core tool
ceilings and policy-ID-to-instruction-file mapping remain unresolved. The existing
support-only catalog compiler is not activated, and its catalog-only hash cannot
stand in for the composed `role_catalog_digest`.

## Local qualification

Fresh locked source and ordinary noneditable installed-wheel runs passed the same
1,288 ordered cases across 14 complete test modules, including the role-binding,
skill-requirement, artifact-reference, archive, content and instruction-source
pairs and the original configuration-reference and release-manifest modules.
Each run passed all 3,864 setup, call and teardown phases without skips or expected
failures, with 30 verified product-module origins.
Original signature paths and input, dependency, fixture, package and import-origin
guards remained active. The wheel was rebuilt from its source distribution.

The workspace cases cover all four ceiling/selection combinations, empty subsets,
role isolation, preceding-error priority, immutable observations, cancellation and
retained snapshots. Schema-invalid values still fail at the original schema owner.
This qualifies local declaration narrowing. Runtime and the broader design
boundaries above remain unresolved.
