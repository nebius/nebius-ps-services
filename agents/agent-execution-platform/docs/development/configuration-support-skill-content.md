# Curated mandatory support-file content

`configuration_artifacts.verify_configuration_support_skill_content` composes
the [archive verifier](configuration-support-skill-archives.md) exactly once,
using the same 26 explicit keyword arguments and both original signature chains.
The result retains that prior verification unchanged and adds observations for
the `curated-mandatory-markdown-v1` profile. This component adds no resource
reads, archive reparsing, extraction, execution or runtime admission.

## Reviewed file coverage

The content authority is the exact packaged mandatory instruction source already
authenticated by the same invocation. Recomputed source hashes must equal both
retained source and packaged-source hashes. Registry and manifest hashes,
selected role and skill identities, typed definitions and archive observations
must agree.

Each selected skill has exactly `skills/<skill_id>/SKILL.md` as its entrypoint.
Its archive file set must equal all retained mandatory source paths inside that
namespace. Every file path, hash and size matches the actual retained bytes.
Entrypoint identity and independent instruction carrier also match the archive
result. The typed definition agrees on content kind, artifact identity and
digest, entrypoint and complete file declarations.

The supported additional files are mandatory `.md` files under that skill's
`references/` directory. An extra declared file fails even when its archive hash
is correct and its mode is non-executable. Missing mandatory references also
fail. Assets, editor metadata, scripts and evaluation files are unsupported by
this initial profile. No source discovery follows Markdown links.

A required reference may belong to a skill outside the selected mandatory skill
set. Such paths appear in `unarchived_required_reference_paths`; their existing
source authentication remains distinct from archive membership and curated-file
eligibility. No entrypoint, typed skill or archive is invented for their owner.
Other unselected archive content retains the predecessor's structural-only
claim. Empty and core-only selections need no support sources and explicitly
retain unchecked core roles.

Typed skill-ID indexing applies when support roles are selected. The original
input chain always validates the registry schema; an empty or core-only result
does not add a global uniqueness claim for unselected skill IDs.

## Text and native identity

Selected bytes must be nonempty strict UTF-8 text, without a leading byte-order
mark, leading shebang, or C0/C1 controls other than tab, carriage return and line
feed. Ordinary Markdown examples and code blocks are allowed. These checks do
not prove arbitrary text inert: exact reviewed source identity is the content
boundary, and the verifier never executes the text.

The native header supports the current first-party canonical form:

```markdown
---
name: support-example
description: "Describe the skill and when to use it."
---

Instruction body.
```

There are exactly four LF-delimited header lines, with the two fields in the
shown order. The closing delimiter requires a terminating line feed; an
additional blank line before the body is optional. The body must contain
non-whitespace text. The complete header, including its closing line feed, is
at most 8,192 UTF-8 bytes.

The name is 1–64 ASCII lowercase letters, digits and hyphens, with no leading,
trailing or consecutive hyphens. It equals the selected skill ID and containing
directory and is unique across selected skills. The description is one JSON
string with 1–1,024 Unicode characters, non-whitespace content and no controls or
trailing tokens. Extra fields, duplicates, comments, aliases, tags, block
scalars and general YAML interpretation are unsupported. Body text cannot supply
missing metadata.

This application profile uses the identity fields in the
[Agent Skills specification](https://agentskills.io/specification), while
deliberately supporting a narrower header than general YAML frontmatter.

## Signed versions and observations

Each observation retains the exact signed `SkillDefinition.version`: a nonempty,
UTF-8-encodable string of at most 512 characters without NUL. Whitespace is
preserved. There is no normalization, semantic-version comparison, equality
with a bundle version or rollback-protection claim. Content digests remain the
identity boundary.

Per-file observations retain path, hash, size and instruction carrier. Per-skill
observations retain skill/version, native name/description, artifact identity,
digest, entrypoint and ordered files. The aggregate retains selected roles,
unchecked core roles, unarchived required references and input hashes. Records
are frozen and slotted with suppressed representations. Runtime qualification
is fixed false, and the aggregate profile ID is fixed without constructor
overrides.

The preceding bounds remain: 1 MiB per registry, manifest or instruction source;
8 MiB aggregate sources; 64 sources and selected skills; 30 selected roles; and
500 declared files per skill. These are independent ceilings, not a claim that
every combination can succeed. Archive budgets and the mandatory-source limit
can impose tighter combined bounds. Cancellation is checked throughout bounded
work. Errors use static `configuration_support_skill_content_` codes without
untrusted values or parser exception text.

## Verification boundary

The local component passes the same 753 ordered cases in fresh source and
ordinary installed-wheel environments. These include 128 new defensive cases
and 70 new assembly cases, alongside the complete archive, instruction-source,
configuration-reference and release-manifest modules. Each run records 2,259
passing setup, call and teardown phases, without failures, skips or xfails.

Signed semantic negatives observe the actual preceding archive verifier
complete and both original signatures verify before the new content boundary
rejects them. Earlier-owner rejections remain separately labelled. Constructed
records test defensive predicates; they do not establish signature evidence.

The ordinary build creates a source distribution and rebuilds its wheel from
that distribution. A separate environment installs that wheel without editable
source access. Byte, dependency, fixture, case-outcome and module-origin guards
pass, as does `pip check`. The package contains 394 product files, 37 resources
and 26 mandatory instruction files; 93 third-party distributions match the lock.
The inspected generated commit identifier becomes `None` in the wheel, with
the distribution version and all other generated-version bytes unchanged.

Scoped lint, formatting, type checks, documentation checks and independent
code/security reviews pass. Runtime loading, current grants, role composition,
activation, behavioral compliance and whole-slice acceptance remain separate.
