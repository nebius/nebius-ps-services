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

## Results and remaining boundaries

The frozen, slotted result retains the original instruction-source verification
and deterministic sorted binding observations. Each binding records its role ID,
selected profile IDs, declared ceiling IDs and selected root-only profile IDs.
The aggregate retains the joined registry SHA256 and unchecked core IDs. New
records suppress their representations and fix `qualified_for_runtime` to `False`
without accepting a constructor override.

This verifies declared support-role narrowing. The subsequent
[skill requirement verifier](configuration-support-skill-requirements.md) joins
mandatory skill dependencies and typed tool requirements to each role's actual
selected profiles. Typed skill artifact digests and file manifests,
workspace/model/policy/resource-scope narrowing, current grants, task-root
eligibility, mandatory runtime loading and activation remain separate. Core tool
ceilings and policy-ID-to-instruction-file mapping remain unresolved. The existing
support-only catalog compiler is not activated, and its catalog-only hash cannot
stand in for the composed `role_catalog_digest`.
