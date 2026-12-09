# Selected support-skill tool requirements

`configuration_artifacts.verify_configuration_support_skill_requirements`
accepts the same 26 explicit keyword arguments as
`verify_configuration_support_role_bindings`. It captures concrete immutable
registry bytes before invoking that verifier exactly once. Both original
signature chains and all earlier source checks remain in effect. The captured
registry must be nonempty, at most 1 MiB, and match the registry SHA256 retained
by both the configuration and role-binding observations before parsing.

## Mandatory skills belong to a role

For each selected support role, the verifier reads that role's `required_skills`
from its authenticated catalog and follows the authenticated capability
inventory's dependency declarations. It computes each role's closure separately;
the instruction verifier's aggregate skill union is checked against the combined
closures afterward. Shared dependencies may belong to several closures.

A skill listed as optional becomes mandatory when a mandatory skill depends on
it. Unreached optional skills need not have typed definitions for this check.
References and instruction prose cannot declare new dependencies or permissions.
Missing dependencies, cycles and conflicting identities fail.

Every reached skill must resolve to one signed registry `SkillDefinition`.
Its identity, `instruction_only` content kind, entrypoint and dependency set must
match the authenticated source declaration. Dependency ordering is immaterial;
duplicates are rejected. Entrypoints use the exact canonical source-relative
`skills/<skill_id>/...` Markdown path, without prefix conversion or aliases.
The corresponding authenticated instruction source must be retained. Catalog
bundle versions do not establish individual typed skill versions.

## Tool requirements narrow the selection

Each reached definition's `required_tool_profile_ids` must fit the same role's
actual `selected_tool_profile_ids`. A profile allowed by the role's catalog
ceiling but omitted from its selection does not satisfy the requirement.
Another role's selection and a dependency cannot confer that profile.

For example, when a role selects only `read`, a mandatory skill requiring
`write` fails even if the role's catalog ceiling contains both profiles.
Selecting `write` for another role does not change this result. Empty tool
requirements are valid.

Empty and core-only selections produce no support requirement observations and
retain explicit unchecked core IDs. They add no support catalog, typed skill or
instruction-resource requirements. The added skill-requirement checker opens no
resources, reloads no schema, performs no network requests and executes no
content. Callers provide original inputs through the public facade, never
preverified observations.

## Bounds and observations

Processing uses concrete containers and bounded UTF8-encodable identifiers of
at most 512 characters without NUL. Source paths retain the existing
256-character ASCII constraint. Limits are:

- 500 typed registry skill definitions, with globally unique skill IDs.
- 256 entries per source or role catalog and 30 selected roles.
- 64 mandatory roots or reached skills per role, and 64 skills in their union.
- 32 dependency edges from a mandatory root along any path.
- 100 unique dependency IDs or required profile IDs per reached definition.

Complete typed-definition shape is checked by the existing schema validator.
Cancellation is checked before and after composition and throughout traversal.
Errors use static `configuration_support_skill_requirements_` reason codes
without supplied content.

The result retains the unchanged role-binding verification. Per-role records
contain sorted mandatory roots, transitive skill IDs, required profiles and
selected profiles. The aggregate retains the registry SHA256 and unchecked core
IDs. New records are frozen and slotted, suppress representations, and fix
`qualified_for_runtime` to `False` without a constructor override.

This verifies signed dependency and tool declarations against authenticated
individual instruction blobs. It does not verify typed skill artifact digests,
complete file manifests, whole archives or version semantics. Core ceilings,
compiled role-catalog admission, workspace/model/policy/resource restrictions,
current grants, task-root eligibility, mandatory runtime loading and activation
remain separate. The existing support-only catalog compiler is not activated.

The subsequent [artifact reference verifier](configuration-support-skill-artifact-references.md)
checks the selected typed artifact references and exact entrypoint hashes while
preserving this verifier's behavior. Complete archives and runtime authority
remain separate even after those additional checks.
