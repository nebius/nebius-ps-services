# Config Claude

## Using this skill

In the Claude environment you intend to configure, run `$config-claude` with the
settings or hooks you want inspected. Verify the selected home and load the resulting
configuration in the indicated session.

The native global template includes a compact always-on skill and hook repair
rule. It routes confirmed encountered defects, including small tasks and
non-blocking defects, to global-context-management's source-first procedure.
A selected policy update patches only native global instructions; it does not
bootstrap the rest of the home. The installer refreshes selected payloads but
does not apply global instructions or prove fresh-session activation.

Optional Tavily setup uses a pinned OAuth bridge and preserves unrelated configuration.
Its strict checks validate executable paths and native wiring; the macOS OAuth
fixture is a manual qualification step documented in [the bridge guide](references/tavily-bridge.md).
Global documentation routing prefers vendor tools available in the current
session, then Tavily against official sources, then disclosed official-web
fallback. Small documentation lookups follow the same route. Search,
Extract, Map, Crawl and Research are purpose-specific choices, not a required
pipeline. See [research routing and OAuth setup](references/research-routing.md)
for setup commands, private per-host file storage and separate verification lanes.

An explicit setup skill for Claude Code, usable from Codex or Claude. It
preserves personal settings while reconciling native instructions, three
read-only roles, shared hooks and private task-state storage. The source folder
is a sibling of `config-codex`; neither skill redirects the other's home.

Invoke `$config-claude` from Codex, `/config-claude` for a direct Claude skill,
or `/skills:config-claude` from the repository's Claude plugin. Describe whether
you want inspection, setup, reconciliation or missing-settings recovery. Help
performs no inspection. Installing the skill does not configure the machine.

`nebiusDocs` is available in the optional MCP catalog at
<https://docs.nebius.com/mcp>. Selected setup uses native user scope; global
`CLAUDE.md` guidance prefers available documentation tools, then Tavily reads
of official pages, then disclosed official-web fallback. It does not install an
unselected integration. See
[Nebius MCP setup](references/mcp.md#nebius-documentation).

The global instruction template reuses task authorization for necessary new
credentials and secrets, permits only secure operational storage of values,
and avoids repeated confirmation for the same action. Explicit requests may
repair restrictive human-owned project rules; generated regions retain their
owning workflow. Uncovered access expansion, destructive credential replacement
and secret disclosure remain outside ordinary task authority.

## Behavior

- Existing `CLAUDE.md` and `settings.json` receive narrow patches. Personal
  content, values and formatting remain intact. Aligned reruns make no changes
  or extra backups.
- Recovery creates missing settings exclusively with private permissions;
  existing or concurrently created files are not replaced.
- The trusted-local full-access profile, delegation policy, Implement
  storage and each MCP integration are optional and explicitly selected.
- Roles use native Markdown with inherited models and only Read/Grep/Glob
  tools. Effective project, CLI and managed overrides need runtime verification.
- Structural checks reject malformed role frontmatter and require task-state
  and selected Implement storage roots to be actual private directories.
  Managed instructions inside fenced examples do not count as active policy.
- Native instruction guidance covers Claude's conditional `AGENTS.md` loading
  from version 2.1.277 without importing Codex override precedence.
- Full hook setup reuses the existing complete package and installer, or the
  enabled native plugin. This skill adds no duplicate hook bundle.
  Its data-only checker matches the host adapter's omission of Codex-only
  `additionalContextLimit` from Claude hook registrations.
- Fresh setup creates a disabled delegation policy before hook installation
  unless delegation was selected. Reinstallations preserve operator policy.

## Resources

- [Skill contract](SKILL.md)
- [Native setup and checker options](references/local-setup.md)
- [Missing-settings recovery](references/config-recovery.md)
- [Selected MCP integrations](references/mcp.md)

Use the repository installation instructions for local, plugin or skills-CLI
delivery. A standalone copy supports native inspection/recovery, but complete
hook setup must first resolve the full package dependencies. The local
installer still defaults to Codex; `--agent claude` selects Claude.

## Verification

From the repository's `skills/` directory:

```bash
python3 -B config-claude/scripts/test-check-local-idempotency.py
python3 -B global-context-management/scripts/test-claude-roles.py
python3 -B align-skill/scripts/validate-skill-structure.py \
  --agent codex --require-evals config-claude
python3 -B align-skill/scripts/validate-skill-structure.py \
  --agent claude --require-evals config-claude
```

The checker reports structural convergence only. Unit tests use disposable
homes; trigger and quality definitions are shared across both invoking hosts.
Actual role/hook execution requires a fresh native session. Comparative quality
requires an independent baseline; unavailable authenticated runners are not
reported as passing. Configuration applied by an agent remains distinct from
the read-only checker and the deterministic recovery helper.

The shared case files express invocation intent using Codex's dollar form.
For native Claude trials, submit the same case arguments through
`/config-claude` (or `/skills:config-claude` for the plugin). This explicit-only
skill is hidden from automatic selection. The shared print-mode runner's
dollar-form probe does not establish native slash-command dispatch; record
that loading evidence separately before claiming a Claude runtime pass.
See [native invocation control](https://code.claude.com/docs/en/skills#control-who-invokes-a-skill).

## Headless browser default

The Playwright MCP template uses `@playwright/mcp@0.0.81 --headless --browser
chrome --isolated`. Install Chrome locally. Isolated session storage is discarded
on close; this does not connect to a personal Chrome profile. Existing config
is patch-only and requires an explicit request to change its values. Restart
the client/MCP session after applying a config change. Agent exploration through
MCP is separate from required Playwright Test acceptance and its evidence.

### Adaptive research routing

Global guidance preserves vendor documentation tools first and built-in search
for unrelated quick facts. Substantial work uses adaptive evidence checkpoints,
not fixed query/page quotas. Tavily Research receives public briefs, uses only
exposed controls, avoids duplicate jobs after uncertain completion, and requires
verification of decisive claims in original sources. A job count is not an
enforced cost or service-internal work limit. See
[research routing](references/research-routing.md) for selected-scope refresh
and separate static, native and quality evidence.

### Host memory headroom

The global policy warns at **4 GiB or less** and continues the task and new
launches while headroom exceeds **2 GiB**. At **2 GiB or less**, the agent stops
its owned work safely and tells the user the host is running out of memory.
Unknown visibility pauses heavy work separately. A focused request patches
only this policy, preserving partial homes, permissions, hooks and settings.
The shared [host memory helper](../global-context-management/references/host-memory.md)
samples available/reclaimable RAM and supervises explicitly launched foreground
jobs. Policy checks, installed parity and fresh-session behavior are separate
proofs; the setup skill does not add an always-running daemon.
