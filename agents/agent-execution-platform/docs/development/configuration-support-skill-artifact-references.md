# Selected skill artifact references and entrypoint hashes

`configuration_artifacts.verify_configuration_support_skill_artifact_references`
accepts the same 25 explicit keyword arguments as
`verify_configuration_support_skill_requirements`. It captures concrete immutable
registry bytes before invoking that verifier exactly once and retains the exact
result. Both original signature chains and earlier content checks remain in
effect. Callers provide original inputs, never preverified observations.

The captured registry SHA256 must agree with the retained configuration and
skill-requirement observations. The manifest comes from the verified result;
its retained bytes must match both its recorded hash and the configuration's
manifest reference. Later changes to caller maps cannot replace these inputs.

## Two independently checked references

For each selected role's mandatory skill closure, the typed definition's
`artifact_id` must resolve to a unique signed manifest artifact of kind
`skill_bundle`. Its SHA256 must equal the definition's `artifact_digest`.
The checker does not fetch that artifact or inspect its archive.

The same definition must declare exactly one file with its exact canonical
entrypoint path. That file's hash must match the recomputed bytes of the retained
authenticated instruction source, including both retained source hashes.
Entrypoints retain the existing `skills/<skill_id>/...` Markdown path convention.

The declared bundle and individual instruction blob may have different artifact
IDs. The result retains both IDs. Matching their separate references does not
prove that the bundle contains the entrypoint. Complete archive contents,
membership and file coverage require their own checks before full qualification.

## Selection and file declarations

The checker compares the union of each selected support role's required skills
with the authenticated instruction selection. Shared dependencies produce one
skill observation. Optional skills become mandatory when reached from a
mandatory root; unreached definitions' artifact and file declarations are not
examined. Skill dependencies continue to grant no tool profiles.

Every file declaration in a selected definition has an exact relative ASCII
path and lowercase SHA256. Empty path components, dot or parent components,
absolute paths, backslashes and percent escapes fail. Duplicate paths fail even
when their hashes differ, including duplicates outside the entrypoint. Paths
are never normalized or extracted. Non-entrypoint file hashes remain signed
declarations whose content is not verified here.

Empty and core-only selections return no support-skill observations and retain
explicit unchecked core roles. They add no support catalogs, typed files or
instruction resources. The added checker opens no resources, reloads no schema,
makes no network requests and executes no content. Earlier composed verifiers
retain their existing verification behavior.

## Bounds and observations

The existing strict JSON parser bounds duplicate members, depth and node count.
The new checker uses concrete containers and the following limits:

- 1 MiB each for retained registry and manifest bytes.
- 500 typed skill definitions and 200 manifest artifacts with unique IDs.
- 30 selected roles and 64 required skills per role and in their union.
- 64 retained instruction blobs, 1 MiB each and 8 MiB in aggregate.
- 1–500 file declarations per selected skill, with paths up to 512 characters.
- 256 characters for the established canonical ASCII entrypoint path.
- 512 characters for nonempty UTF8 identifiers without NUL.

Complete typed-definition shape remains owned by the earlier schema validator.
Cancellation is checked around composition and throughout bounded processing.
Errors use static `configuration_support_skill_artifact_references_` reason codes
without supplied content.

Each skill observation contains the skill ID, declared artifact ID and digest,
entrypoint path and hash, and the individual instruction carrier ID. The aggregate
retains selected support roles, unchecked core roles and joined registry and
manifest hashes. Records are frozen and slotted, suppress representations, and
fix `qualified_for_runtime` to `False` without a constructor override.

These observations do not qualify archive membership, complete files, individual
versions, compiled role catalogs, core ceilings, current grants, task-root
eligibility, mandatory runtime loading or activation. The support-only compiler
and public runtime dispatch are not enabled by this component.

The subsequent [skill archive verifier](configuration-support-skill-archives.md)
accepts a separate map of signed bundle bytes and verifies selected namespace
membership and complete declared files. It retains this result unchanged and
keeps unselected content and runtime qualification outside its proof boundary.
