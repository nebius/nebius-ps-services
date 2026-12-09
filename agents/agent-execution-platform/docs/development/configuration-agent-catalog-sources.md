# Authenticated agent-catalog sources

`configuration_artifacts.verify_configuration_agent_catalog_sources` composes the
original-input configuration reference verifier with exact catalog-source checks.
Pass every original argument of `verify_configuration_references` plus the
required `raw_agent_catalog_sources_by_path` dictionary. Both original signature
chains and the existing model, permission, budget and workload-identity checks
remain necessary. No supplied verification object or flag replaces them.

## Inputs and capture

The source map contains immutable bytes at these exact keys:

| Key | When required | Release carrier |
| --- | --- | --- |
| `agent-templates.json` | Always | First-party HTTPS/blob `policy:aep-policy` |
| `capabilities.json` | Always | First-party HTTPS/blob `policy:aep-policy` |
| `support-agent-skills/catalog.json` | A registry role is outside the core role set | First-party HTTPS/blob `skill_bundle:aep-skills` |

The two core sources are mandatory even for an empty role selection. Each source
is nonempty and at most 1 MiB; at most three sources and 3 MiB total are accepted.
The exact registry bytes remain bounded to 1 MiB. Extra keys, path aliases, custom
containers and mutable values reject before resource reads or signature checks.
Inputs and JSON structure are bounded before use.

Core roles come from `role_id` in the core entries of `templates`. Authoring
profiles and template names do not define role identities. The same detached
registry snapshot determines conditional support capture and enters the original
verification path. General-only and empty selections neither read nor require a
support resource or artifact. A noncore role still has to resolve in the support
catalog; providing that catalog does not make an unknown role valid.

The facade captures fixed ordinary-wheel resources once, before signature
verification, with bounded no-follow regular-file reads. It does not look in a
checkout or accept a resource-root override. Later path replacement cannot change
the retained input snapshot. Cancellation is checked throughout the composition.

## Content and identity checks

Supplied source bytes must exactly equal their installed resources, including
whitespace. Their full raw SHA256 digests must each match exactly one artifact in
the authenticated release manifest with the required family, kind, origin,
transport and blob semantics. The result retains actual artifact IDs separately
from family IDs. Missing, ambiguous or mismatched carriers reject. Source carriers
must be distinct from one another and from the authenticated registry carrier.
Artifact locations are not fetched.

Duplicate core role IDs, duplicate support role IDs and core/support collisions
when support is selected reject. Registry role IDs must be unique and every
selected role must resolve. Each selected `RoleBinding.catalog_digest` must equal
the authenticated profile's `role_catalog_digest`. This comparison checks
consistency of signed declarations; it does not verify a compiled catalog digest.

The immutable private result contains the original verified references, sorted
source observations and selected core/support role IDs. Source observations retain
path, artifact ID, exact bytes, raw SHA256 and packaged SHA256. New result types
suppress content in representations and fix `qualified_for_runtime` to `False`;
errors contain static reason codes rather than private input content.

## Packaging and proof boundary

The existing `tools/specialist-contracts/generate.py` projects exact canonical
source files from `docs/contracts` into package resources. Its `--check` mode
compares bytes without writing. The source distribution and ordinary wheel must
contain both core catalogs and the nested support catalog without changing their
bytes. Source, distribution and installed checks are separate evidence.

This component authenticates catalog sources. It does not compile general and
subsystem roles, define general-role tool ceilings, verify instruction-file
closure, grant tools or establish current active selection. Neither authoring
requests nor capability availability supplies a role grant. Human permissions
retain their separate owner. The result cannot satisfy
`dependency_closure_verified`, authorize import or activation, or prove mandatory
inheritance or hosted execution.

The [selected support instruction source verifier](configuration-support-instruction-sources.md)
extends this original-input path with exact mandatory instruction/reference file
observations. Its separate content boundary still provides no runtime authority.
