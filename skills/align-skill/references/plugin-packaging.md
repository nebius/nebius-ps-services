# Repository plugin packaging

Repository-wide writable alignment prepares Codex and Claude packaging before
the user invokes `install-plugins`. This phase edits source metadata only.
Single-skill, restricted-path, remote and report-only requests report gaps without
writing outside their selected scope. Plain Agent Skills validation still needs
only a valid skill; a marketplace is not a universal skill-format requirement.

## Workflow

1. Capture the explicitly selected Git repository root and inventory existing
   skills, manifests and marketplaces. Preserve existing package boundaries.
2. Inspect with this skill's private helper. It has no sibling-skill dependency:

   ```bash
   python3 -B <align-skill-root>/scripts/plugin_packaging.py <repository-root>
   ```

3. Resolve blocked metadata before writing. Use the declared repository owner;
   when missing or ambiguous, ask for that name and pass the private `--owner`
   input. Do not guess author, license, credentials or repository provenance.
4. For writable repository-wide alignment, run the same helper with its private
   `--apply` switch. This is an internal helper action, not a public skill flag.
   It validates the complete planned metadata set and checks input preimages
   before writing. Report-only work never uses this switch.
5. Inspect again and require no planned changes. Validate each canonical skill
   with the existing structure/host checks. Those validators are independent of
   repository packaging and do not recursively discover a repository's `skills/`.
6. Report source packaging separately from installation, native trust, MCP
   authentication, fresh triggering and output quality. Installation is a
   subsequent `install-plugins` action.

## Defaults and preservation

For a new standard repository with `skills/<name>/SKILL.md`, prepare a portable
root `plugin.json`, `.agents/plugins/marketplace.json`, and Claude's
`.claude-plugin/plugin.json` and `marketplace.json`. Default to one plugin named
after the normalized repository directory, marketplace `<name>-local`, and
version `0.1.0`. Existing identities and versions remain authoritative.

Existing portable or host-specific manifests retain their format, fields,
custom metadata, component declarations and package boundaries. Never add a
portable manifest over an existing flat native package: its fixed `skills/`
discovery would change the package. Never manufacture equivalent hook or MCP
behavior when another host's declaration is missing; review that configuration
and add the correct declaration under the same source-alignment authority.
This includes declarations in a separate Codex overlay and onboarding skills.
Missing-host preparation also preserves the effective skill selection: portable
packages use `skills/`, while Claude adds its default `skills/` directory to any
custom manifest paths. If generating a host declaration would change that
selection, return `HOST_CONFIGURATION_REQUIRED` for an explicit host mapping.

The helper preserves unchanged JSON bytes. It makes no version bump, skill
copy, relocation, native registration, dependency installation or server launch.
Its transaction checks captured preimages, uses no-follow metadata reads, and
rolls back only unchanged files it wrote. `RECOVERY_REQUIRED` means concurrent
edits were preserved; inspect the listed paths before retrying.

For an unpackaged flat or ambiguous layout, return the exact proposed moves
into `skills/`, affected references and regression checks before moving anything.
Do not introduce wrapper scripts, duplicate source trees or compatibility
manifests to avoid this decision. Existing valid flat packages remain valid.

## Discovery links and resources

Repository discovery aliases can remain at `.agents/skills/<name>` and
`.claude/skills/<name>` when they point directly to a real packaged skill of the
same name. The local installer validates those aliases separately. It rejects
broken, cyclic, external, chained and required-resource symlinks. Canonical skill
payload checks, including npx copy checks, remain strict.

Codex copies the native payload without symlinks. Current Claude local
marketplace loading can use the source directory itself; Claude 2.1.332 was
also observed preserving the exact aliases in a copied cache. Source integrity and
installed payload parity therefore need separate checks; neither proves model
activation. Remote-source symlink restrictions remain unchanged.

## Validation

```bash
python3 -B scripts/test-plugin-packaging.py
```

The suite covers preparation, repair, multi-plugin preservation, read-only and
narrow scope, nonstandard layouts, host overlays and effective skill selection,
unsafe metadata paths, concurrent edits, rollback and byte-identical repeat
application. Use synthetic repositories and
disposable host homes for installation qualification; never start target servers.

Official references checked 2026-12-07:

- [OpenAI plugin packaging](https://developers.openai.com/plugins/build/plugins)
- [Claude marketplace format](https://code.claude.com/docs/en/plugin-marketplaces)
- [Claude manifest format](https://code.claude.com/docs/en/plugins-reference)
- [Claude local loading](https://code.claude.com/docs/en/plugins/loading)
