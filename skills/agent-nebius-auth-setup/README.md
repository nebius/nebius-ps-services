# Agent Nebius Auth Setup

## Using this skill

Open the intended Nebius project and run `$agent-nebius-auth-setup`. Identify the agent
and the project access it needs. Verify the resulting project-scoped access in that
agent session before using it for a live test.

`agent-nebius-auth-setup` is the ordinarily explicit-only mutation path for persistent
Codex Agent authentication. `agent-nebius-auth-diagnose` remains the implicit,
read-only entry point.

An authorized `test-live-on-nebius` run may delegate one exact-project/tenant
`ensure` without another confirmation. This named exception grants no repair
lease, hook installation, unrelated credential replacement or tenant write role.
Standalone metadata remains explicit-only; diagnosis stays read-only.

## Managed State

For one authoritative project, setup manages:

- one project-parented `codex-agent-sa` service account;
- one deterministic tenant-parented custom group;
- exactly `admin` on the project and `viewer` on its parent tenant;
- one service-account membership in that group;
- one project-bound credential and Nebius CLI profile.

Tenant `viewer` supplies the read-only tenant access needed to list quota
allowances, but it is broader than quota access alone. Setup therefore does not
create a quota-specific group. It rejects extra or duplicate permits on its
managed group, rejects extra or duplicate members, and never grants tenant
`editor` or `admin`.

The managed group name is derived only from the project ID hash, so project
renames do not change its identity. Old groups, direct grants, credentials, and
memberships created by other workflows are outside automatic cleanup. Review
or remove them separately.

## Setup

Explicit invocation itself authorizes the bounded convergence; there is no
second prompt or confirmation digest:

```bash
bash scripts/agent-nebius-auth-setup.sh ensure \
  --project-id <project_id>
```

Use `--tenant-id` only as an exact tenant assertion. The service-account name
is fixed to `codex-agent-sa`. Use `--dry-run` for a read-only preview, including
any conditional one-time credential replacement that live convergence could
need after profile rebuilding.

The live path locks first and selects the effective non-agent human profile.
When the runtime selects an agent profile, it uses the configured active profile
only if that profile is non-agent. It does not switch profiles or search other
stored identities; missing or agent-only selections stop before IAM. It validates
the selected human profile with
`nebius iam get-access-token` while discarding the token, resolves the project
once, and converges in one pass. Human-profile authentication owns project/IAM
discovery, service-account and group convergence, and authorized-key generation
until the agent profile is ready; setup never prints or persists the human
token. Live `ensure` permits browser sign-in with a three-minute authentication
bound and suppresses provider authentication diagnostics. An expired human
session therefore does not require a separate manual terminal command or
another authorization prompt. Dry-run and repair-lease checks remain
non-browser. Group membership is checked before adding missing permissions,
preventing an unexpected member from receiving those permissions before rejection.
The post-permit membership check remains in place to detect concurrent drift.
Project metadata reads use `nebius iam v2 project get`.

If an existing credential's service-account ID returns the provider's exact
RPC/API `NotFound` classification, explicit setup treats that identity as
deleted. It creates or reuses a distinct fixed account, reconciles its exact IAM
shape, generates and checks one new authorized-key credential, then makes one
mode-`0600` backup and atomically replaces the stale file before rebinding the
profile. Permission, authentication, transport, parse, generic "not found",
and other unclassified failures remain fail-closed. If a current canonical
credential instead fails with a classified authentication error, setup backs
it up and replaces it at most once during that invocation. Profile write errors
and transient or unclassified token failures never trigger key replacement.
Setup never loops on key creation or automatically revokes credentials.

Read-only runtime verification requires no administrative profile:

```bash
bash scripts/agent-nebius-auth-setup.sh verify \
  --project-id <project_id>
```

It verifies credential safety, exact profile-to-credential service-account
identity, project access, project-to-tenant ancestry, and tenant
quota-allowance listing. It does not reconcile or enumerate IAM.

## Optional Repair Lease

An explicitly requested repair lease needs no additional confirmation:

```bash
bash scripts/agent-nebius-auth-setup.sh repair-lease \
  --project-id <project_id> \
  --ttl-seconds 43200
```

The lease can authorize only mode-`0600` correction of the exact credential
and rebuilding its exact profile. IAM, credential generation or rotation,
identity changes, and hook changes remain excluded.

## Runtime Hook

Hook installation is separate and explicit:

```bash
python3 -B install-plugins/scripts/install_plugins.py --local
```

Commands with an explicit task project use:

```bash
CODEX_NEBIUS_PROJECT_ID=<project-id> <command>
```

When that selector is absent, the hook clears ambient Nebius auth variables,
uses `nebius profile current` to resolve the config-owned default profile, and
reads only that profile's configured `parent-id`. It then injects the matching
renewable project/profile/credential context. Explicit task selectors still
win, malformed selectors fail closed, and raw-token children require an
explicit selector.

For selector-format denials, split local preparation and Nebius-sensitive work
into separate calls, leaving local calls unprefixed. Reuse an authoritative
task project without rediscovery or `verify`, then retry the corrected payload
once. Resolve absent or conflicting task project evidence through read-only
diagnosis. The denied payload never ran, including any local preparation.
This correction needs no setup, credential change or IAM operation.

## Validation

Hook installation regressions cover the complete source bundle, including hook
test modules, and verify that a repeated installation reports no changed files
or registrations.
Shared policy and nested-hook checks use the retained Worktree source after
SDLC skill retirement.
Setup tests exercise GNU and BSD file metadata reads, discard output from failed
probes, and retain rejection of foreign-owned credentials and unsafe modes.

```bash
python3 -B scripts/test_agent_nebius_auth_setup.py
python3 -B scripts/test_pre_tool_use_nebius_auth.py
python3 -B scripts/test_nebius_auth_runtime.py
python3 -B scripts/test_install_hook_registration.py
python3 -B scripts/test_agent_nebius_auth_contract.py
python3 -B ../align-skill/scripts/validate-skill-structure.py \
  . ../agent-nebius-auth-diagnose
```
