# Authenticated selected support instruction sources

`configuration_artifacts.verify_configuration_support_instruction_sources` accepts
every explicit argument of the agent-catalog source verifier plus the required
`raw_support_instruction_sources_by_path` map. It detaches that concrete byte map
before invoking the original catalog verification path exactly once. Both original
signature chains and the existing reference/content checks remain necessary.

## Selection and limits

Required paths come from authenticated selected support roles: traverse their
`required_skills` through capability skill dependencies, include each entrypoint,
and add the roles' explicit `required_references`. Shared dependencies and paths
are deduplicated. Optional skills are not implicitly selected. A dependency reached
from a mandatory root is required. Markdown links and frontmatter never create
discovery or execution authority.

General-only and empty selections require an empty map and perform no support
instruction resource reads. Selected support sources must match the required path
set exactly, with no missing or extra files. Keys are normalized ASCII relative
Markdown paths beginning with `skills/` and the declared skill identifier, rooted
under the fixed packaged `data/support-agent-skills` directory. Absolute paths,
empty/dot/parent components, backslashes, encoded aliases and custom conversion
objects reject.

The boundary accepts at most 64 files, 1 MiB per file and 8 MiB total; paths are
bounded to 256 characters. Catalogs contain at most 256 declared skills and 256
roles. Mandatory closure is bounded to 64 skills and depth 32. Unknown mandatory
identities, reachable cycles, duplicate identities or entrypoints and executable
skill declarations reject.

## Capture and signed content

After authenticated selection, each required fixed package resource is captured
once. Reads use bounded descriptor-relative no-follow access to regular,
non-executable files, checking identity stability and cancellation. Later path
replacement cannot alter the retained snapshot. There is no caller resource-root
override, checkout fallback, fetching, hook execution or instruction execution.

Supplied and captured bytes must match exactly, including whitespace. Each raw
SHA256 matches exactly one individually signed release source-blob carrier with
family `skill_bundle:aep-skills`, kind `skill_bundle`, first-party origin, HTTPS
transport and blob digest semantics. Observations retain actual artifact IDs.
Source carriers must be distinct from one another and from the original catalog
and registry carriers. Missing, ambiguous, mismatched or reused carriers reject.

This is the existing single-blob convention applied to individual source files.
A whole multi-file bundle digest or a `SkillDefinition.files` declaration is not
accepted as individual-file proof.

## Results and packaging

The immutable result retains the original verified catalog result, sorted source
observations, selected support-role IDs, required skill IDs and explicit reference
paths. Each source observation contains its path, artifact ID, exact bytes and
source/package hashes. Content is suppressed in representations; new result
records fix `qualified_for_runtime` to `False`. Errors expose static reason codes.

The support bundle's 0.4.1 catalog declares orchestration's existing delegation
reference for the eight roles that require that skill. Schema 3 and tool profiles
are unchanged. The existing specialist-contracts generator projects the exact
structured mandatory inventory: 17 skill entrypoints and nine references. Its
read-only check detects missing or stale extra projected files. Distribution and
installed checks compare the complete inventory and bytes with canonical sources.

These observations do not establish tool grants or ceilings, combined catalog
compilation, a verified compiled digest, current selection, mandatory runtime
inclusion, activation, inheritance or behavioral effectiveness. They cannot satisfy
`dependency_closure_verified`. Separate core policy IDs still lack a concrete
instruction-file mapping; prior authenticated inline template content does not
resolve that missing mapping.

The separate [support-role binding verifier](configuration-support-role-bindings.md)
composes this verifier to check selected support-role tool-profile subsets against
authenticated declared ceilings. It retains this source evidence and adds no
runtime grants or core-role ceiling proof.
