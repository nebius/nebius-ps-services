# Agentic SDLC Hook Bundle

This directory is the source bundle for the optional Agentic SDLC runtime
hooks. Keep hook fixes here first, then deliberately sync the bundle into a
local Codex home.

## Files

- `pre_tool_use_sdlc_policy.py`: PreToolUse guardrail for active SDLC runs.
- `stop_sdlc_continue.py`: Stop hook continuation guard for active SDLC runs.
- `lib/__init__.py`: package marker for static import resolution.
- `lib/sdlc_policy.py`: shared policy helpers.
- `lib/sdlc_state.py`: shared state and Git helpers.
- `tests/test_sdlc_hooks.py`: local unit tests for the hook bundle.

## Maintenance Contract

- Hooks are runtime guardrails, not skills. They must not make workflow phase
  decisions that belong to `sdlc-start`.
- The Stop hook must route continuation through the explicit objective-bound
  `sdlc-start continue [project-folder]` action and use canonical `sdlc-*` skill names in prompts. Short phase
  aliases may be accepted as input, but they must not be emitted as the next
  recommended skill.
- When `current-state.json` has an
  `agentic-sdlc/repair-state-pointer-v1`, the Stop hook validates that its
  `failure-event-v2`, optional `diagnosis-v3`, and `repair-control-v3` remain
  inside the run and agree on feature, event, and stable blocker identity. It
  stops on exhausted budgets or semantic-cycle status, requires
  diagnosis-required work to route to `troubleshoot`, and requires a recorded
  diagnosis to return through `sdlc-classify-failure`. After successful repair,
  it also enforces the authoritative revalidation cursor so commit, UAT, PR,
  and publication cannot bypass invalidated validation, test, evaluation,
  documentation, alignment, or commit evidence.
- `STEERING.md` pause and PR-control text, including `Pause after the current
  feature. Do not create a PR.`, must trigger a continuation through
  the objective-bound `sdlc-start continue [project-folder]` command so the coordinator can persist the
  paused or no-PR decision.
- Runs without a valid binding to the current native session and accepted
  objective are not owned by this hook invocation. Ignore them without inferring
  intent, selecting a run, or synthesizing a continuation. Explicit workflow
  intake remains responsible for rejecting unsupported private state.
- The PreToolUse hook does not block file targets by path. Repo files,
  outside-repo files, credential directories, Codex runtime files, global
  `AGENTS.md`, locked SDLC plans, `$CODEX_HOME/task-state`, and private SDLC
  state are all path-allowed for operator flexibility.
- A user-level registration is matched by tool name before the hook can inspect
  SDLC state. When no active run covers the current working directory, the
  PreToolUse hook exits successfully without applying SDLC policy. Keep its
  optional registration free of a static SDLC status message so ordinary tasks
  are not mislabeled in the UI.
- The PreToolUse hook must still block secret-bearing payloads, dangerous shell
  patterns in Bash tool payloads, and guarded Git/GitHub actions during an
  active run. Patch content that merely contains a shell command is not
  executed and remains governed by patch target, secret, and spec checks.
  Ordinary outbound network commands are not restricted by the hook unless
  they match one of those unsafe checks.
  Public Nebius profile, project, and credential-file path assignments are
  metadata rather than secret material. All other long Nebius assignments,
  including token material, remain fail-closed.
  Generic credential-assignment screening recognizes complete, bounded,
  unquoted lookup/call expressions, including CSRF DOM lookups with one trailing
  JavaScript semicolon. It never evaluates those expressions. Literal values,
  ambiguous syntax and provider-specific credential patterns remain blocked;
  placeholder text elsewhere on a line cannot exempt a credential assignment.
  Only the actual `apply_patch` tool branch enables recognition of complete
  native Add-file bodies; patch-looking text and payload flags cannot opt in.
  Complete native Add-file patches can contain exact unquoted identifier
  references in single-line Python call keyword arguments and function parameter
  defaults. The complete added body must parse as Python within a 1 MiB patch
  bound, and each reference line is limited to 4 KiB. Original diagnostic
  coordinates are retained. Update/Move hunks, bare Write/Edit text, shell/MCP
  fragments, quoted defaults, standalone assignments, multiline expressions and
  incomplete source regions receive no identifier-reference exemption.
  Every adjacent assignment and provider pattern is still screened independently.
- An active run also covers coordinator-registered integration and worker
  worktrees outside the original checkout. The hook verifies canonical Git
  root/common directory, branch, and recorded HEAD before sensitive Git actions.
- Coordinator-created task commits, integration merges, non-force resource cleanup, and
  ff-only feature promotion require short-lived action-scoped authorization
  matching the worktree, branch, common directory, expected HEAD, expiry, and
  exact command/target. Force cleanup and identity drift remain denied.
- Active-run Git pushes, `gh pr create`, and GitHub PR-creation MCP calls
  require short-lived `create-pr` authorization whose branch and expected HEAD
  match the clean promoted checkout and whose UAT disposition and policy digest match the accepted objective. Pending
  or unrequested UAT permits eligible delivery; observed failures remain enforced. GitHub PR
  reads and review inspection remain read-only and do not consume PR-creation
  authorization. The push must target exactly `origin` plus one
  `HEAD:<authorized-branch>` refspec; CLI `--head` and MCP `head` values must
  name that same branch, and extra refs are denied. Sensitive Git/GitHub
  actions must be one direct shell action; executable wrappers, absolute
  executable paths, prepended commands, shell operators, and redirections are
  denied.
- The classifier evaluates the literal tool payload. It is not a shell sandbox
  and cannot prove the behavior of a guarded action synthesized indirectly
  through variable expansion, command substitution, an interpreter, or another
  generated program. Workflow skills must issue only the canonical direct
  commands and must not construct guarded actions indirectly.
- Obvious-path extraction recognizes a leading standalone Python stdin heredoc
  with a quoted delimiter and UTF-8 source. It masks validated Python comments
  and screens each supported multiline text literal as one complete value,
  preserving path strings without treating words in literal prose as operands.
  Actual code and following shell commands retain their path screening;
  genuine home operands and unknown named homes keep their original behavior.
  Unsupported recognized headers, source encodings, dynamic or combined
  multiline literals, incomplete bodies and invalid Python deny.
  Secret, dangerous-command and Git checks still inspect the original payload.
- Active-run raw merge, approval and workflow-dispatch commands are denied,
  including CLI wrappers, REST/GraphQL and MCP variants. Caller-written passed
  labels and legacy command authorization files cannot permit them.
- `sdlc-merge-pr` uses the SDLC-owned protected delivery adapter. Accepted run
  intent scopes repository, default branch, delivery slice and live/merge effects;
  independent qualification and exact review admission precede broker dispatch.
  Queues are unsupported. Ambiguous submissions reconcile without resubmission;
  dependent slices wait for independently verified merge results.
- Stop follows the coordinator's recorded phase. Aggregate feature-status labels
  must not select UAT or override that route.

## Validate

From the `skills/` directory:

```bash
python3 sdlc-start/assets/hooks/tests/test_sdlc_hooks.py
python3 - <<'PY'
from pathlib import Path

for path in (
    Path("sdlc-start/assets/hooks/pre_tool_use_sdlc_policy.py"),
    Path("sdlc-start/assets/hooks/stop_sdlc_continue.py"),
    Path("sdlc-start/assets/hooks/lib/sdlc_policy.py"),
    Path("sdlc-start/assets/hooks/lib/sdlc_state.py"),
):
    compile(path.read_text(encoding="utf-8"), str(path), "exec")
print("hook scripts parse")
PY
```

## Install To Local Runtime

The default full-catalog installation also installs and registers reviewed
hooks. Use the explicit options below for a hooks-only refresh:

```bash
./install-skills.sh --install-all-hooks --register-hooks --refresh-hook-registrations
./install-skills.sh --install-hooks sdlc-start/assets/hooks --register-hooks --refresh-hook-registrations
```

Set `CODEX_HOME` first to target a non-default Codex home. The all-hooks form
syncs every reviewed hook-only bundle under the source skills folder. The
single-source form copies only the SDLC hook scripts and tests into
`${CODEX_HOME:-$HOME/.codex}/hooks`. Add `--register-hooks` when the installer
should merge the SDLC `PreToolUse` and `Stop` entries into `hooks.json`.
`--refresh-hook-registrations` replaces only a differing same-event,
same-script SDLC registration with the same handlers, allowing only
`statusMessage` metadata to differ and preserving unrelated entries; use it
when refreshing an existing registration. Add
`--replace-hooks-json` only when intentionally replacing `hooks.json` with a
clean file built from the selected source manifests. Registration is
idempotent, does not trust hooks or install skills, refuses duplicate Python
hook files within the same hook event, and reports extra installed hook files
or `hooks.json` entries for manual review instead of removing them by default.
After syncing, restart Codex and review the PreToolUse and Stop hook entries in
`/hooks`.

### Repair dispatch completion

The feature dispatch ceiling blocks new repair admissions. The last admitted
repair may finish under its existing authority and complete required
revalidation. Over-limit counts and missing dispatch or cursor authority remain
blocked. Successive classifications retain earlier invalidations, and the
current successful repair must rerun their ordered gates before resolution.
