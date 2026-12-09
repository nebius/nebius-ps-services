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

## Selected core-role dependencies

`verify_configuration_core_role_dependencies` retains all 24 required arguments
of the catalog-source verifier and adds the required concrete dictionary
`raw_core_tool_schema_bytes_by_artifact_id`. It detaches that map and the bounded
immutable registry before invoking the catalog verifier exactly once. Both
original signatures and every predecessor check run before the added dependency
stage. The result retains the actual predecessor under `catalogs` and private
frozen observations under `dependencies`.

The checker binds registry and profile bytes to their authenticated digests and
requires exact agreement between registry roles and the selected core/support
sets. For each core role, it resolves requested tool profiles through the
authenticated capabilities inventory, rejects external-contributor profiles,
and joins exact typed profiles and tool definitions. Per-role profile/tool
mappings and shared tools remain explicit. Root-only profiles remain constraints;
they do not prove that the role is currently a root or authorize delegation.

Each selected core role's model must resolve through the authenticated model-to-
wire mapping, and that exact model profile must list the role in `role_ids`.
This applies even with no optional tools. Shared models are valid; case folding,
aliases and inferred models are not used. The check establishes declared model
eligibility, not current model access or provider qualification.

All selected tools' input/output schema and model-metadata IDs and digests must
match the authenticated release. This includes domain/runtime tools outside MCP
integration selections. Input/output declarations require schema blobs; metadata
retains its declared artifact kind and digest semantics and cannot name the
registry carrier. The schema map must equal the exact selected input/output ID
union. Shared IDs are hashed and parsed once, while every consuming tool edge is
retained. Metadata payloads and other uses of a shared artifact remain outside
the content claim.

Schema content uses the same closed offline Draft 2020-12 profile as the model,
support-tool and MCP checks: canonical JSON, object roots, nested boolean schemas
and local schema-node references, with no IDs, anchors, external/dynamic
references, unsupported keywords or cycles. Bounds remain 200 artifacts, 1 MiB
each, 16 MiB total, strict depth 32 and 100,000 aggregate parsed nodes. Exact
nonempty UTF-8 IDs are limited to 512 characters and exclude NUL. Role and typed
inventory bounds follow the existing contracts: 30 roles, 30 requested profiles
per role, 100 capability profiles, 500 typed profiles/tools, 100 tools per profile,
200 release artifacts and 30 model profiles.

The shared `configuration_role_dependencies` owner supplies staged checks and
generic immutable records with a fixed diagnostic prefix per caller. The support
verifier preserves its established order: registry/selection agreement, the
empty-support return, every ceiling/subset check, typed resolution, every
workspace check, artifact references, model mapping and model eligibility.
Moved private definitions have one canonical owner with no aliases. The core
result leaves support roles explicitly unchecked; an empty core set requires an
empty schema map and adds no support dependency claim.

Core templates provide no fixed tool or workspace ceilings. This component does
not fabricate them or interpret instance/attachment authority. It does not prove
mandatory platform-policy content, effective extension closure, compiled catalog
or task-bundle digests, current tool availability or runtime admission. The added
stage performs no I/O, retrieval or execution. New results fix runtime
qualification false and suppress content in representations; cancellation and
static errors remain observable throughout the original-input composition.

Focused tests use constructed private observations and separately compiled,
independently signed original inputs. They cover all four core role IDs, mixed
and empty selections, shared dependencies, zero optional tools, missing joins,
model eligibility, unsigned substitutions, signed invalid content, original
signature failures, snapshot retention, no added I/O and cancellation. These
component observations are distinct from full configuration or runtime proof.

Local qualification passed the same 1,052 ordered tests across 12 complete
modules against source and the ordinary application wheel built through its
source distribution. Each run passed all 3,156 test phases without skips or
expected failures, checked 35 application import origins and retained 95 unchanged
installed dependencies. Source, tests and authenticated fixture bytes stayed
unchanged throughout both runs. All 399 shipped package files matched source
apart from the precisely checked generated version commit attribution. The
65 focused core tests include 27 original-input signed assembly cases; the
broader run also exercises support roles, support schemas, skill requirements,
catalog sources and MCP schema consumers. The earlier test-only stale monkeypatch
failure remains separate retained evidence. These results qualify this component
boundary locally; full role bundles, current authority and runtime admission
remain unproven.
