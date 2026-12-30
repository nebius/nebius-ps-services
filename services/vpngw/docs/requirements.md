<!-- markdownlint-disable MD001 MD013 MD024 MD041 -->
<!-- maintain-project-specs:requirements:start schema=maintain-project-specs/requirements-v2 -->
<!-- REQUIREMENT: REQ-001 status=active priority=P1 type=feature -->
### REQ-001: Preserve the supported Python project contract during hardening

#### User Story

Maintain the existing Python package, CLI, test, build, and release contracts while applying conservative project hardening for current users. Constraints: Preserve supported public import paths, console scripts, CLI syntax and exit behavior, Python 3.10 through 3.12 support, configuration schemas and defaults, persisted formats, packaged systemd assets, SCM-derived versions, release tags, and upgrade paths, except for the explicitly approved VM-HA clean break in REQ-008 and the explicitly approved region-terminology and pre-adoption VM-HA command cleanup in REQ-015, customer-owned SSH filtering in REQ-024, and the approved operator, replacement and review repairs in REQ-030 through REQ-036 and the shared path selection and manual BGP failback ordering amendments in REQ-025. Keep one canonical implementation rather than adding compatibility shims. Non-goals: Replacing the established project scaffold, changing runtime cloud or networking behavior, raising the Python floor, adopting a new framework or build backend, or performing broad dependency upgrades.

#### Acceptance Criteria

- PEP 621 metadata, the `src/nebius_vpngw` layout, Typer entrypoints, Pydantic configuration, setuptools/setuptools-scm packaging, split unit/integration tests, Ruff, mypy, pytest, coverage, and current CI lanes remain the canonical project structure.
- Source-checkout version discovery has a finite direct Git-probe timeout and falls back through the existing metadata/generated/unknown sequence without changing successful version results.
- Regression tests bind the supported Python range, console-script mappings, SCM tag/version-file contract, package discovery, and Makefile verification/build targets.
- SCM tag matching uses the supported nested configuration model, and source-checkout runtime version discovery emits no dependency deprecation warnings while preserving the established tag format and resolved versions.
- Unit tests remain isolated from real networks and cloud APIs; integration tests remain explicitly marked and separated from the fast unit lane.
- Standard local coverage, tox, and nox artifacts are ignored without hiding project source or public examples.
- Runtime package metadata and the development lock must exclude cryptography
  versions affected by CVE-2026-69247: require cryptography 50.0.0 or newer,
  below the next major release, while retaining Python 3.10 through 3.12 support.
- Development and isolated-build requirements, plus the development lock, must
  exclude setuptools versions affected by GHSA-xmj3-9gf7-h52w by requiring
  setuptools 84.1.0 or newer, without broad dependency upgrades.

- The declared and locked Nebius Python SDK must provide the VPC subnet pool
  and route status types used by workload routing. Verify both source and wheel
  dependency bounds against the tested SDK.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run the focused runtime-version and Python-project contract tests, a warning-strict source-checkout version probe, repository-native Ruff and mypy checks, full unit and integration suites, CLI help/version smoke tests, wheel-build regressions, and the canonical `make all` workflow.

#### Test Method

- Run the focused runtime-version and Python-project contract tests, a warning-strict source-checkout version probe, repository-native Ruff and mypy checks, full unit and integration suites, CLI help/version smoke tests, wheel-build regressions, and the canonical `make all` workflow.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-001 -->

<!-- REQUIREMENT: REQ-002 status=active priority=P1 type=feature -->
### REQ-002: Reduce pytest feedback time without weakening correctness

#### User Story

Improve the established pytest unit-test feedback loop only where repeatable measurements identify a cumulative bottleneck and a like-for-like optimization is safe. Constraints: Preserve collected tests, outcome counts, assertions, failure diagnostics, unit-test network isolation, registered markers, integration classification, serial debugging, coverage, and the complete correctness gate. Keep the existing Python 3.10 through 3.12 support and avoid new dependencies unless separately justified and approved. Non-goals: Hiding failures with skips, xfails, or reruns; deleting or combining tests for timing; relabeling integration behavior as unit behavior; accessing live cloud or shared services; or treating a reduced selection as a full-suite speedup.

#### Acceptance Criteria

- Baseline and candidate measurements use the same frozen non-candidate source state, with the exact candidate patch as the only intentional difference, plus the same interpreter, pytest/plugin configuration, cache policy, selection, instrumentation, collected count, and outcome counts. Record identities for both compared test-file states.
- Startup/collection and setup/call/teardown costs are distinguished, and changes target ranked cumulative cost rather than only the single slowest test.
- Any accepted optimization has at least five comparable before/after samples with non-overlapping or clearly material timing evidence; inconclusive candidates are reverted or left unadopted.
- The canonical local serial unit command remains available, CI parallelism remains bounded by validated isolation, and full unit/integration correctness checks remain authoritative.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Record median and range for comparable unit-suite samples, run duration diagnostics, then rerun the complete unit and isolated integration lanes plus Ruff, mypy, and diff-integrity checks after any change.

#### Test Method

- Record median and range for comparable unit-suite samples, run duration diagnostics, then rerun the complete unit and isolated integration lanes plus Ruff, mypy, and diff-integrity checks after any change.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-002 -->

<!-- REQUIREMENT: REQ-003 status=active priority=P1 type=feature -->
### REQ-003: Guide configuration creation without breaking automation

#### User Story

Make interactive `nebius-vpngw create-config CONFIG_FILE` use a guided wizard that produces an ordered, schema-valid VPN gateway configuration and explains each required input, while preserving the deterministic template generator for automation; REQ-024 removes guest SSH source filtering and public-IP detection. Constraints: Preserve the positional output path, `--force`, non-`.config.yaml` warning, exact-template no-op, noninteractive output and exit behavior, configuration schema v1, public `prep-network` command, and explicit default-disabled VM-HA semantics. A non-TTY invocation or explicit `--no-interactive` uses the current template path; `--interactive` forces the wizard. The wizard may collect a literal PSK only through hidden input and a mode-`0600` output file; it must never echo or render that value, write an incomplete candidate, infer VM-HA, or perform cloud mutation before a separate explicit confirmation. Non-goals: Removing or deprecating `prep-network`; introducing a second configuration schema, resumable draft format, live provider-discovery dependency, new prompt framework, or implicit network/IAM mutation; changing apply, deployment, tunnel-HA, or VM-HA runtime behavior.

#### Acceptance Criteria

- The wizard never asks for SSH source CIDRs or detects an outgoing public address. Customer-owned desired Security Group references are optional.

- The wizard guides project context, gateway/network/routing, repeatable connections and tunnels, and an optional advanced phase; invalid typed or cross-field values are explained and reprompted, and back/quit controls never write a partial candidate.
- The completed in-memory candidate passes the existing Pydantic schema before an atomic file replacement. A hidden PSK answer matching the uppercase environment-name grammar is stored as `${NAME}`; any other value of at least eight characters is stored literally, while blank accepts the generated environment placeholder for later completion. Validation and failure output omit Pydantic input values and all PSK bytes, and interrupted or rejected overwrite attempts preserve the original file byte-for-byte.
- Fresh wizard output uses provider-neutral `site-N`, `generic`, tunnel, and PSK-variable defaults. Routing mode is selected before routing-specific fields; the gateway local ASN is asked once on the first BGP connection and is not prompted for a static-only candidate.
- After a valid file is written, network preparation is offered with default No and an explicit description of authentication, subnet, route-table, public-allocation, and YAML effects. Both entrypoints use one internal preparation path. Standalone `prep-network` supports TTY-default `--interactive/--no-interactive` allocation selection while noninteractive automation remains prompt-free.
- Network preparation is convergent and fail-closed: it reuses an exact-name explicit-CIDR subnet when CIDR is omitted, treats the configured prefix as creation-only, verifies or repairs one exact default-egress route without changing unrelated routes, selects or creates one distinct public allocation per VM/NIC, conditionally publishes the complete YAML matrix, and succeeds only after authoritative rereads. Observation failures, shared/conflicting route tables, foreign allocation bindings, or concurrent YAML changes exit nonzero without claiming completion.
- VM-HA questions appear only after explicit enablement, require the existing exact two-member contract, and are never selected from instance count, tunnel roles, or public IP shape.
- Static, BGP, and mixed-routing wizard transcripts, hybrid-PSK and non-leakage paths, noninteractive compatibility, cancellation, overwrite safety, allocation selection, partial/rerun network reconciliation, route conflicts, YAML publication races, and omitted/disabled VM-HA behavior have regression coverage.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run focused wizard, CLI, schema/config-loader, network-preparation, allocation, and VM-HA compatibility tests; CLI help smoke checks; Ruff; mypy; the full unit and isolated integration suites; Markdown lint; and diff-integrity checks.

#### Test Method

- Run focused wizard, CLI, schema/config-loader, network-preparation, allocation, and VM-HA compatibility tests; CLI help smoke checks; Ruff; mypy; the full unit and isolated integration suites; Markdown lint; and diff-integrity checks.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-003 -->

<!-- REQUIREMENT: REQ-004 status=superseded priority=P1 type=feature -->
### REQ-004: Guide an ordinary gateway into explicit VM-HA

#### User Story

Add `nebius-vpngw configure-vm-ha --local-config-file SOURCE [--output DEST] [--force]` as a guided, two-phase conversion from one supported ordinary single-VM configuration to a new, schema-valid explicit two-member VM-HA candidate. Constraints: Preserve `SOURCE` byte-for-byte and preserve the supported `create-config`, `validate-config`, `prep-network`, and `apply` contracts. Admit only schema-v1 configurations with `instance_count: 1`, VM-HA omitted or explicitly disabled, and every tunnel owned by instance zero. VM-HA remains explicit and default-disabled. Treat raw YAML as the persistence authority so environment references and PSK references are never expanded into output. Never overwrite in place, follow a source or destination symlink, write through a hard link to the source, expose secret values, or publish an incomplete candidate. Any optional cloud operation requires a separate default-No confirmation and may prepare only the deterministic passive public allocation needed for the peer handoff. Non-goals: Mutating the peer provider, deploying or activating VM-HA, discovering or adopting an existing multi-VM topology, inferring VM-HA from instance count, public IPs, or tunnel roles, replacing `prep-network`, saving a schema-invalid draft, automating post-activation removal, or changing apply's approval, recovery, fencing, and lifecycle authority.

#### Acceptance Criteria

- The wizard preserves every existing member-zero and unrelated configuration value semantically, changes `instance_count` from one to two, adds the exact explicit active/passive VM-HA block, appends one instance-one counterpart for every existing instance-zero tunnel, appends only the passive external-IP row, and increases `max_tunnels` only when required. A mechanical structural allowlist rejects any other candidate mutation.
- The first phase derives deterministic member-one names, PSK environment references, and unique APIPA networks. It never asks for a runtime credential path and never creates an operator credential, directory, IAM resource, or key. Its summary displays the future managed credential location with a literal `~`; only a separately approved apply resolves the operator home and provisions runtime credentials. The user may then supply a passive public IP or explicitly request a passive-only Nebius reservation. The wizard prints a secret-free peer handoff and exits successfully without a candidate when the peer is not ready; a rerun reuses the exact deterministic allocation.
- The second phase requires the peer-provided remote public and inner tunnel endpoints, validates the complete in-memory candidate through the existing schema, presents a bounded redacted summary, and publishes only after explicit confirmation. The source remains unchanged on cancellation, EOF, interruption, validation failure, cloud failure, or publication failure.
- Candidate publication rejects canonical same-path, symlink, and same-inode source/destination relationships; detects concurrent source or destination changes; never clobbers a racing writer; and enforces mode `0600` regardless of process umask. A new destination is published atomically with a no-clobber link. Replacing an expected destination first quarantines that exact file in a private sibling directory, then publishes without clobbering; interruption can therefore leave explicit manual recovery state rather than claiming a single atomic replacement. Exact already-published output is an idempotent no-op only when its file safety invariants still hold.
- Passive allocation preparation selects only instance index one, preserves and does not query or validate instance-zero allocation state, uses the deterministic `<gateway>-1-eth0-ip` identity, rejects attached or foreign allocations, and never creates VMs, shared private aliases, managed routes, lifecycle state, host configuration, or deployment approval.
- A published candidate passes configuration loading, peer merging, and the existing `apply --dry-run` migration preview, which retains the ordinary active member and leaves all cloud and host mutation behind apply's existing explicit approval boundary.
- Static, BGP, multi-connection, multiple-tunnel, placeholder, redaction, cancellation, file-safety, passive-allocation retry, generated-candidate dry-run, CLI help, and unchanged ordinary-command behavior have regression coverage without live cloud access.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run focused conversion-wizard, CLI, schema/config-loader, selected-index allocation, migration dry-run, and VM-HA compatibility tests; CLI integration smoke checks; Ruff; mypy; the complete unit and isolated integration suites; Markdown lint; security/redaction review; and diff-integrity checks.
- Offline implementation evidence on 2026-08-18: Ruff and mypy passed, all 1,015 unit tests and 46 integration tests passed, focused generated-candidate tests exercised real configuration loading, peer merging, and the existing `apply --dry-run` migration boundary, and changed-scope Markdown and diff-integrity checks passed. No live Nebius authentication or cloud mutation was used.

#### Test Method

- Run focused conversion-wizard, CLI, schema/config-loader, selected-index allocation, migration dry-run, and VM-HA compatibility tests; CLI integration smoke checks; Ruff; mypy; the complete unit and isolated integration suites; Markdown lint; security/redaction review; and diff-integrity checks.
- Offline implementation evidence on 2026-08-18: Ruff and mypy passed, all 1,015 unit tests and 46 integration tests passed, focused generated-candidate tests exercised real configuration loading, peer merging, and the existing `apply --dry-run` migration boundary, and changed-scope Markdown and diff-integrity checks passed. No live Nebius authentication or cloud mutation was used.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-004 -->

<!-- REQUIREMENT: REQ-005 status=active priority=P1 type=feature -->
### REQ-005: Make every public command self-explanatory

#### User Story

Make the top-level `nebius-vpngw --help` output and every public command-group and executable-command help page provide accurate, practical invocation examples for the supported CLI workflows. Every operational command that selects a local configuration through `--local-config-file` must also accept the short `-c` spelling. Constraints: Preserve the 16 executable operations and two non-executable command groups, workflow-oriented command order, existing long option spellings, arguments, prompts, approvals, exit behavior, and compatibility contracts except for the additive operational `-c` alias, the explicitly approved failover/failback route migration in REQ-006, removal of the unpublished `vm-ha-recover` command in REQ-007, the clean-slate managed-mTLS interface in REQ-008, and command/region/rotation cleanup in REQ-015. Examples must use supported syntax, avoid secrets and environment-specific identifiers, and must not suggest bypassing confirmation, VM-HA migration approval, fencing, or other safety gates. Non-goals: Adding a root configuration option; adding `-c` or `--local-config-file` to positional `create-config CONFIG_FILE` or `validate-config CONFIG_FILE`; executing example commands; changing cloud, host, configuration, or persistence behavior; documenting the separate agent entrypoint; or replacing the README with generated CLI reference output.

#### Acceptance Criteria

- Top-level help contains a short quick-start sequence for configuration creation, validation, and a non-mutating apply preview.
- Top-level help identifies `--local-config-file` and `-c` as equivalent command-local spellings for operational commands, while `create-config` and `validate-config` retain their required positional `CONFIG_FILE` arguments. No root-level configuration option is registered.
- Every visible public command-group and executable-command help page contains an `Examples` section with at least one path-specific invocation whose syntax matches the registered arguments and options.
- The example contract is owned centrally and regression coverage compares it with the rendered public command tree, so a new visible command cannot be added without an example and an example cannot silently reference the wrong command.
- Mutating workflow examples retain the command's ordinary interactive confirmation or explicit approval boundary; no example contains credential material, customer data, live resource identifiers, or hidden bypass flags.
- README discovery guidance and the Unreleased changelog describe the aligned help surface without changing existing command semantics.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Render top-level help and every visible command help page through Typer's test runner; assert registry parity, successful rendering, command-specific example text, exact option aliases, equivalent long/short parsing, and rejection of root or positional-command `-c`. Run focused CLI tests, Ruff, mypy, the full unit and isolated integration suites, Markdown lint, security review, and diff-integrity checks.
- Offline implementation evidence on 2026-08-18: the root help and all 18 visible command help pages rendered with their canonical examples; Ruff and mypy passed; all 1,052 unit tests and 46 integration tests passed; README and changelog Markdown lint, canonical spec validation, changed-scope security review, and diff-integrity checks passed. No example command was executed against Nebius or a gateway VM.

#### Test Method

- Render top-level help and every visible command help page through Typer's test runner; assert registry parity, successful rendering, command-specific example text, exact option aliases, equivalent long/short parsing, and rejection of root or positional-command `-c`. Run focused CLI tests, Ruff, mypy, the full unit and isolated integration suites, Markdown lint, security review, and diff-integrity checks.
- Offline implementation evidence on 2026-08-18: the root help and all 18 visible command help pages rendered with their canonical examples; Ruff and mypy passed; all 1,052 unit tests and 46 integration tests passed; README and changelog Markdown lint, canonical spec validation, changed-scope security review, and diff-integrity checks passed. No example command was executed against Nebius or a gateway VM.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-005 -->

<!-- REQUIREMENT: REQ-006 status=active priority=P1 type=feature -->
### REQ-006: Organize failover and failback by resource

#### User Story

Replace the four flat failover/failback entry points with the canonical resource-scoped commands `nebius-vpngw failover vm`, `nebius-vpngw failback vm`, `nebius-vpngw failover tunnel [TUNNEL_NAME]`, and `nebius-vpngw failback tunnel [TUNNEL_NAME]`. Constraints: Remove `vm-ha-failover`, `vm-ha-failback`, flat `failover`, and flat `failback` without aliases or compatibility shims. Preserve every leaf argument, option, callback behavior, VM-HA request schema, ownership and fencing gate, tunnel selection rule, prompt, side effect, and exit behavior. Bare `failover` and `failback` groups must render help and exit nonzero without loading configuration, authenticating, opening SSH, querying cloud state, or contacting an agent. Removed or invalid paths must fail during parsing before any such effect. Non-goals: Renaming internal VM-HA intent or request types; changing automatic failover, rearm, status, tunnel HA, VM-HA configuration, cloud transfer, route, forwarding, readiness, or recovery semantics; adding aliases, deprecation wrappers, or a generic resource dispatcher.

#### Acceptance Criteria

- Root help exposes exactly one `failover` group and one `failback` group in their established workflow position; each group exposes `vm` before `tunnel`, and the old four paths are absent.
- The `vm` leaves invoke the unchanged planned VM-HA preparation and operator-request paths, including former-owner `Stopped`, candidate allocation ownership, route reconciliation, forwarding, generation, apply-lock, and readiness gates.
- `prefer tunnel TUNNEL_NAME` changes one forwarding gateway's BGP preference.
  `prefer tunnel --reset` restores configured roles. Require `--connection NAME`
  on ambiguous resets. Reject other combinations and Static targets before
  mutation. REQ-025 owns eligibility, authority and operation status.
- For BGP the supplied failover name identifies the exclusive path to keep,
  including the configured preferred path. REQ-025 owns selection and proof.
- The `failover tunnel` and `failback tunnel` leaves retain the optional tunnel-name argument, `--local-config-file`/`-c`, automatic single-tunnel selection, multi-tunnel diagnostics, and existing tunnel failover/failback execution behavior. Runtime guidance names the new resource-scoped syntax.
- One path-aware example registry owns root, group, and leaf help ordering and examples. Recursive tests prove registry/tree parity, deterministic ordering, successful help rendering, nested callback routing, and parse-time zero-effect rejection of removed and incomplete paths.
- README and the Unreleased changelog provide the exact old-to-new migration mapping and do not imply any compatibility alias.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run focused recursive CLI-tree, help, routing, zero-effect rejection, tunnel, and VM-HA safety tests; Ruff; mypy; the full unit and isolated integration suites; Markdown lint; security review; canonical-spec validation; and diff-integrity checks. Live cloud or gateway execution is not required because the approved change is limited to command routing and static guidance.
- Offline implementation evidence on 2026-08-18: recursive command-tree and parser tests proved the four nested leaves, deterministic `vm`-before-`tunnel` ordering, path-specific help, unchanged VM operator routing, request-free same-owner behavior, and effect-free rejection of bare and removed paths. Ruff and mypy passed, all 1,065 unit tests and 58 isolated integration tests passed, selected changed-document Markdown lint and diff-integrity checks passed, and changed-scope security review found no new trust, credential, network, or mutation boundary. No command was executed against Nebius or a gateway VM.

#### Test Method

- Run focused recursive CLI-tree, help, routing, zero-effect rejection, tunnel, and VM-HA safety tests; Ruff; mypy; the full unit and isolated integration suites; Markdown lint; security review; canonical-spec validation; and diff-integrity checks. Live cloud or gateway execution is not required because the approved change is limited to command routing and static guidance.
- Offline implementation evidence on 2026-08-18: recursive command-tree and parser tests proved the four nested leaves, deterministic `vm`-before-`tunnel` ordering, path-specific help, unchanged VM operator routing, request-free same-owner behavior, and effect-free rejection of bare and removed paths. Ruff and mypy passed, all 1,065 unit tests and 58 isolated integration tests passed, selected changed-document Markdown lint and diff-integrity checks passed, and changed-scope security review found no new trust, credential, network, or mutation boundary. No command was executed against Nebius or a gateway VM.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-006 -->

<!-- REQUIREMENT: REQ-007 status=active priority=P1 type=feature -->
### REQ-007: Consolidate VM-HA status into the ordinary status command

#### User Story

Make `nebius-vpngw status` the only public status interface and render one concise, authoritative VM-HA section when explicit VM HA is configured. Constraints: Remove the unpublished `vm-ha-recover` command and its private duplicate agent flag without an alias, replacement command, deprecation shim, or focused-view flag. Preserve the private canonical `--vm-ha-status` agent read, public `apply`, `failover vm`, and `failback vm`, ordinary non-HA status output, VM-HA fencing and mutation boundaries, and existing fatal setup/configuration/authentication exits. Unresolved environment references used only as tunnel PSKs are not setup errors for this read-only command; all non-secret placeholders and secret requirements of mutating commands remain strict. After successful command setup, HA health and member-observation failures remain informational. Non-goals: Adding `vm-ha-status`, `vm-ha-state`, `--vm-ha-only`, a machine-readable status schema, new cloud or gateway mutations, a metrics exporter, or changing any ownership-transfer, route, forwarding, rearm, configuration, or lifecycle record.

#### Acceptance Criteria

- Show concise release alignment and runtime health separately. Render validated
  healthy status labels consistently in green, including HA tunnel selection,
  while preserving structured values and readable no-color output. Reuse observed
  operator SSH and authenticated inter-gateway mTLS evidence without active probes.

- Explicit VM HA renders exactly one table titled `VM-HA Status — <OVERALL>` with the columns `Gateway`, `Role`, `mTLS credentials`, and `Ready`, plus exactly one row for each configured member; non-HA status performs no HA observation and renders no HA section.
- `Role` reports only the current operational relationship to authoritative cloud ownership: the exact owner is `active`, the other member is `standby`, and every member is `unknown` when no owner is proven. Configured active/passive preference is not rendered in this column and never overrides current ownership.
- Cloud and lifecycle evidence select the authoritative owner. Member records are validated as supporting evidence and cannot report healthy redundancy when they disagree with cloud ownership, aliases, identities, generations, required digests, locks, or forwarding authority. Every exact route target must expose the same non-empty managed-prefix set exactly once through the shared allocation; missing, duplicate, partial, or foreign-next-hop coverage blocks exact authority.
- Overall state uses conservative precedence: proven unsafe contradiction is `BLOCKED`; missing required evidence is `UNKNOWN`; an exact expected lifecycle, transfer, repair, rearm, or standby-policy operation is `TRANSITIONING`; an exact committed operator maintenance inhibition is `MAINTENANCE`; a safely serving owner without ready redundancy is `DEGRADED`; and only an exact ready owner/standby pair with enabled standby restoration is `HEALTHY`. A pending controller effect qualifies as expected only when its generated identity names a configured member and its encoded action kind is valid for the reported controller state.
- The aggregate title is green only for `HEALTHY` and yellow for `MAINTENANCE` or `TRANSITIONING`; `DEGRADED`, `BLOCKED`, and `UNKNOWN` are red. Per-member `mTLS credentials` is green only for an uninhibited `healthy` state, and `Ready` is green only for `yes`; every other semantic value is red. Gateway and Role remain neutral, and literal values remain visible without color.
- `Ready=yes` requires exact authority, role-specific safe readiness, and an aggregate state of `HEALTHY` or `DEGRADED`. `BLOCKED` and `TRANSITIONING` render `no`; unavailable evidence renders `unknown`. Missing member IP, trust, SSH, JSON, or valid status produces one sanitized unavailable row rather than omitting the member.
- Every status SSH probe uses the configured management username and private key. Explicit VM HA additionally resolves one immutable exact-pin policy per member, so a missing pin affects only that member's sanitized semantic row and never falls back to trust-on-first-use or disabled host verification.
- Cloud route authority distinguishes an inexact target set, malformed or duplicate managed records, missing or inconsistent prefix coverage, and a managed next hop that does not equal the shared allocation. Authority is scoped by the complete product-managed label set for the current cluster: a well-formed foreign-cluster record is ignored, while partial, malformed, current-cluster, target, kind, or allocation-label drift fails closed and prevents a healthy aggregate projection.
- The HA renderer exposes the configured member names, current operational roles, closed mTLS states, and conservative readiness in the existing four-column table, followed by one concise identity-free `Redundancy`/`Identity`/`Auto-healing`/`Action` summary. `Auto-healing` reports the closed two-member standby-restoration policy as `enabled` or `disabled` and reports `transitioning`, `blocked`, or `unknown` when exact committed agreement is unavailable; it never coerces incomplete evidence to a committed value. Rearm evidence remains internal classification authority, and maintenance state is expressed through Redundancy, Auto-healing, and Action rather than a permanent `Rearm` row. When Auto-healing is disabled for committed maintenance, Action renders the exact shell-quoted `nebius-vpngw apply --local-config-file <current-config> --standby-auto-healing enabled` command so the operator can re-enable restoration after maintenance. Only that disabled-maintenance Action may reproduce the local configuration path supplied to this status invocation; every other config-bearing action retains the `<file>` placeholder, and the summary never exposes configured role preference, cloud resource, allocation, node, generation, digest, revision, operation, epoch, fingerprint, raw agent/cloud payload, raw exception, or any other environment-specific command argument.
- `status` accepts a schema-valid local configuration whose tunnel PSKs remain exact unresolved environment references, never expands or renders those unused secret values, and still rejects unresolved project, topology, credential-path, or other operational placeholders required by its observation path. When PSKs are unresolved, each available member must report a self-consistent generation, both available members must agree exactly on generation and digests, and the locally derivable static-route and BGP-policy digests must still match; status must not synthesize an expected full configuration digest from placeholder text.
- `vm-ha-recover` and private `--vm-ha-recover` fail at argument parsing before configuration, authentication, SSH, cloud reads, or mutation. No public replacement or focused-view option is registered.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run pure validation/classification/render tests, forced-color and no-color rendering, mocked read-only status orchestration, two-member availability and redaction tests, command-tree/help and parse-time rejection tests, unchanged non-HA regressions, Ruff, mypy, full unit and isolated integration suites, Markdown lint, canonical-spec validation, security review, and diff-integrity checks. Live cloud or gateway execution is not required for this read-only presentation change.
- Offline implementation evidence on 2026-08-19: focused validation,
  classification, rendering, command-tree, public/private parser rejection,
  availability, redaction, exact short PSK-placeholder loading, and unchanged
  operator-path coverage passed. Ruff and mypy passed, all 1,098 unit tests and
  62 isolated integration tests passed, and no command was executed against
  Nebius or a gateway VM.
- Offline presentation-revision evidence on 2026-08-20: the renderer emits one
  aggregate-titled four-column table and exactly two semantic member rows;
  forced-style and no-color tests prove the green/red contract, missing-member
  projection, and absence of the former summary/details fields. Full Ruff and
  mypy passed, all 1,116 unit tests and 69 isolated integration tests passed,
  and no live cloud, SSH, service, route, or gateway operation was performed.
- Offline Role-correction evidence on 2026-08-20: five focused regressions
  failed on configured-preference suffixes, then passed with authoritative
  `active`/`standby` reversal in both ownership directions and `unknown` roles
  without an owner. All 26 focused VM-HA status tests, 1,116 unit tests, and 69
  integration tests passed with Ruff, mypy, compilation, documentation, and
  diff-integrity checks. No live gateway command was run.

#### Test Method

- Run pure validation/classification/render tests, forced-color and no-color rendering, mocked read-only status orchestration, two-member availability and redaction tests, command-tree/help and parse-time rejection tests, unchanged non-HA regressions, Ruff, mypy, full unit and isolated integration suites, Markdown lint, canonical-spec validation, security review, and diff-integrity checks. Live cloud or gateway execution is not required for this read-only presentation change.
- Offline implementation evidence on 2026-08-19: focused validation,
  classification, rendering, command-tree, public/private parser rejection,
  availability, redaction, exact short PSK-placeholder loading, and unchanged
  operator-path coverage passed. Ruff and mypy passed, all 1,098 unit tests and
  62 isolated integration tests passed, and no command was executed against
  Nebius or a gateway VM.
- Offline presentation-revision evidence on 2026-08-20: the renderer emits one
  aggregate-titled four-column table and exactly two semantic member rows;
  forced-style and no-color tests prove the green/red contract, missing-member
  projection, and absence of the former summary/details fields. Full Ruff and
  mypy passed, all 1,116 unit tests and 69 isolated integration tests passed,
  and no live cloud, SSH, service, route, or gateway operation was performed.
- Offline Role-correction evidence on 2026-08-20: five focused regressions
  failed on configured-preference suffixes, then passed with authoritative
  `active`/`standby` reversal in both ownership directions and `unknown` roles
  without an owner. All 26 focused VM-HA status tests, 1,116 unit tests, and 69
  integration tests passed with Ruff, mypy, compilation, documentation, and
  diff-integrity checks. No live gateway command was run.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-007 -->

<!-- REQUIREMENT: REQ-008 status=active priority=P1 type=feature -->
### REQ-008: Manage VM-HA mutual TLS without operator PKI

#### User Story

Make VM-HA mutual TLS completely product-managed: each member generates and retains an independent self-signed identity, exact peer leaf certificates are exchanged only through pre-established exact-pinned SSH, initial enrollment and member replacement are automatic under `apply`, and both identities rotate only through the explicit `apply --rotate-mtls` operation. Constraints: VM-HA has no compatibility obligation because no user depends on its existing configuration, credential bundle, persisted mTLS, or peer-wire formats. Replace those HA-only contracts without aliases, legacy readers, dual modes, or migration shims; a stale configuration receives only actionable conversion guidance. Preserve explicit default-disabled VM HA, all non-HA behavior, exact SSH host verification, former-owner fencing, cloud ownership, routes, forwarding, rearm authority, and secret-redaction boundaries. Do not use an external CA, CA private key, Vault, KMS, trust-on-first-use, certificate discovery from an untrusted channel, automatic renewal, or scheduled rotation. Non-goals: Repairing or enrolling SSH host trust during mTLS rotation; learning SSH identity from a gateway or unauthenticated scan; starting a stopped member; changing Compute, allocation, VPC route, firewall, or forwarding state during mTLS rotation; exporting VM private keys; supporting more than two members; preserving mixed mTLS protocol versions; or claiming a physically simultaneous two-machine key switch. REQ-013 assigns bounded operator-side SSH trust creation and repair only to `apply`.

#### Acceptance Criteria

- VM-HA member configuration contains only stable node identity, instance index, and role; it has no credential path, CA, certificate, private-key, or generic `credential_sources` field. Both wizards and examples use that single public shape. Apply derives one operator-side credential source and manifests/runtime bindings contain only the two protected node-local installed references; removed public credential fields fail schema validation without a compatibility reader.
- Each member generates an unencrypted PKCS#8 ECDSA P-256 key from the OS CSPRNG and a SHA-256 self-signed CA-false certificate with a random positive serial, fixed historical `notBefore`, `9999-12-31T23:59:59Z` `notAfter`, digital-signature usage, client/server EKUs, the exact node DNS SAN, and URI SAN `urn:nebius-vpngw:node:<node_id>`. Member SPKI fingerprints must differ.
- Root-owned node-local state uses immutable identity and peer-certificate objects plus atomic active and transaction records. Private keys are mode-restricted, no-follow, single-link files and never cross SSH, enter YAML/manifests/status/logs, or return from an agent command. Only validated public certificates, fingerprints, transaction receipts, and secret-free status may leave a VM.
- TLS retains `CERT_REQUIRED`, peer hostname/URI identity validation, and exact DER leaf-fingerprint validation. Every new transport connection selects one immutable managed snapshot, carries a protocol-v2 mTLS epoch bound to the actually presented certificate, and disables reusable old sessions so trust pruning cannot preserve an obsolete authenticated channel.
- Initial HA apply generates both identities, cross-installs direct peer pins, proves fresh bidirectional TLS, and only then activates HA. An unchanged healthy apply performs no mTLS mutation. Exact member replacement generates only the replacement identity after the former Compute is authoritatively stopped or absent and network-fenced, preserves the survivor identity, uses temporary old/new overlap trust, proves fresh replacement traffic, and prunes the former leaf.
- `nebius-vpngw apply --rotate-mtls --local-config-file FILE [--dry-run] [--approve PLAN_DIGEST]` rotates both members and has no target flag. The option is an exclusive action mode: candidate `--output`, `--force`, `--standby-auto-healing`, explicit `--region`, and JSON output are rejected before conversion, authentication, SSH, cloud reads, or mutation. Dry-run performs no key, journal, lock, or inhibition write. Interactive execution confirms a secret-free plan; noninteractive execution requires a digest bound to current config, cluster, members, Compute identities, owner/allocation observation, fingerprints, epochs, and exact phases, and any drift invalidates it. Default output is concise human-readable text: state the expected passive-first availability behavior at startup, show a bounded plan summary and exact digest without raw preview/result JSON, animate active work on an interactive terminal, and leave one terminal success or failure row.
- Rotation requires ACTIVE lifecycle, exact cloud/member ownership, both members Running and reachable through exact-pinned SSH, one owner and one alias-free non-owner, and no competing writer. Before rendering an executable plan or requesting approval, it requires both installed agents to advertise the exact split rotation-inhibition/controller-quiescence capability through the fixed read-only capability document and requires the same capability in status persisted by each running controller process; missing, malformed, unavailable, or restart-skewed evidence fails before inhibition with actionable same-version `apply` guidance and no mixed-version fallback. Under the shared writer lock it durably inhibits the passive first, waits for the exact controller-processed operation with no pending controller or cloud/rearm effect and the former owner still Running, then applies and proves the same barrier on the owner before preparing either identity. Controller transfer effects, rearm, apply locking, and inhibition installation share the node-local writer lock and re-read apply/mTLS inhibition inside that critical section, so a controller decision made before inhibition cannot execute afterward. Apply and rotation inhibition are mutually exclusive. Rotation then prepares pending identities, expands trust to old/new, switches passive then owner, and commits only after independently reread active slots plus three consecutive fresh epoch-and-fingerprint-bound authenticated observations in both directions. Rotation inhibition is distinct from an apply lock: it blocks competing transfer and rearm effects but does not fence the healthy current owner, change forwarding or routes, withdraw BGP exports, or suspend tunnels. Independent cloud-ownership and safety failures retain authority to fence. Barrier drift before any identity prepare releases the exact inhibition and exits retriably; once prepare may have begun, failure retains inhibition for journal-based resume. After verification, rotation drains old connections, prunes obsolete public and private material, and releases inhibition.
- Rollback eligibility comes from independently reread served fingerprints and active slots, never the CLI's last acknowledgement. Before either new leaf is observed serving, rollback is permitted; afterward every retry rolls forward under overlap trust. The same operation and monotonic epoch resume idempotently after CLI, SSH, service, or host restart, including an inhibition-only interruption before prepare; status and the plan renderer classify that exact state as resumable rotation rather than an apply lock or transaction conflict.
- Broken current mTLS may be rebuilt through exact-pinned SSH when both exact members are Running and ownership is unambiguous. Missing SSH trust, a stopped member, a foreign or unfenced former member, corrupt cross-node identity, ambiguous ownership, or a competing apply/rearm/transfer blocks before mutation with a closed reason and safe action.
- Ordinary `status` remains read-only and reports each member's closed mTLS health state in the concise VM-HA table without epochs, fingerprints, transaction details, keys, internal paths, or cloud identities. Public `apply` delegates standby restoration to the internal sole Compute-start workflow and gains mTLS authority only when the operator explicitly selects `--rotate-mtls`; a bare invocation never rotates identities.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run direct-leaf TLS/profile/fingerprint tests across supported Python/OpenSSL lanes; state and SSH fault injection at every durable effect and lost acknowledgement; initial apply, no-op apply, member replacement, broken-mTLS recovery, approval drift, concurrency, and private-key non-export tests; composed old/overlap/mixed/new/pruned runtime tests; controller tests proving rotation inhibition blocks transfer without changing the active/passive dataplanes while a real apply lock still fences; concise-output and interactive-spinner tests; CLI/help/schema/wizard/package tests; Ruff, mypy, full unit/integration, Markdown, security, and changed-scope alignment gates. Live mutation remains a separately approved non-production acceptance trial.
- Offline implementation evidence on 2026-08-19: Ruff and mypy passed, all
  1,094 unit tests and 63 isolated integration tests passed, and 14 focused
  build/release tests passed. Direct-leaf handshakes, certificate profiles,
  private-key non-export, state recovery, inhibition, apply bootstrap/no-op/
  replacement, digest drift, passive-first rotation, heartbeat-v2 binding,
  status projection, and stale-schema rejection were exercised locally on
  Python 3.12/OpenSSL. README and changelog Markdown lint passed. No live
  Nebius, SSH, service, cloud, route, or gateway mutation was performed.
- Additional offline implementation evidence on 2026-08-25: full Ruff and
  mypy across 52 source files passed, all 1,627 unit tests and 79 isolated
  integration tests passed, and the independent final risk review found no
  remaining blocking correctness or availability issue. Focused regressions
  exercise controller-dispatch/inhibition interleaving, exact quiescence,
  pre-prepare cleanup, inhibition-only resume/status, human output, and
  progress cleanup. README, changelog, and requirements Markdown lint and diff
  integrity passed; `docs/design.md` retains its pre-existing first-heading
  and line-length baseline. No live cloud, SSH, service, route, or gateway
  operation was performed.
- Offline command-consolidation evidence on 2026-08-29: the public tree and
  built-release integration path expose rotation only as
  `apply --rotate-mtls`; the old standalone command fails during parsing, and
  exclusive-mode regressions prove rejected facade options cannot reach the
  rotation handler while bare `apply` cannot dispatch it. Ruff, mypy, all
  1,925 unit tests and 84 isolated integration tests passed. Focused approval,
  progress, controller, rearm, status-guidance, help, documentation, security,
  and diff-integrity checks found no introduced blocker. No live cloud, SSH,
  service, route, gateway, or mTLS mutation was performed.

#### Test Method

- Run direct-leaf TLS/profile/fingerprint tests across supported Python/OpenSSL lanes; state and SSH fault injection at every durable effect and lost acknowledgement; initial apply, no-op apply, member replacement, broken-mTLS recovery, approval drift, concurrency, and private-key non-export tests; composed old/overlap/mixed/new/pruned runtime tests; controller tests proving rotation inhibition blocks transfer without changing the active/passive dataplanes while a real apply lock still fences; concise-output and interactive-spinner tests; CLI/help/schema/wizard/package tests; Ruff, mypy, full unit/integration, Markdown, security, and changed-scope alignment gates. Live mutation remains a separately approved non-production acceptance trial.
- Offline implementation evidence on 2026-08-19: Ruff and mypy passed, all
  1,094 unit tests and 63 isolated integration tests passed, and 14 focused
  build/release tests passed. Direct-leaf handshakes, certificate profiles,
  private-key non-export, state recovery, inhibition, apply bootstrap/no-op/
  replacement, digest drift, passive-first rotation, heartbeat-v2 binding,
  status projection, and stale-schema rejection were exercised locally on
  Python 3.12/OpenSSL. README and changelog Markdown lint passed. No live
  Nebius, SSH, service, cloud, route, or gateway mutation was performed.
- Additional offline implementation evidence on 2026-08-25: full Ruff and
  mypy across 52 source files passed, all 1,627 unit tests and 79 isolated
  integration tests passed, and the independent final risk review found no
  remaining blocking correctness or availability issue. Focused regressions
  exercise controller-dispatch/inhibition interleaving, exact quiescence,
  pre-prepare cleanup, inhibition-only resume/status, human output, and
  progress cleanup. README, changelog, and requirements Markdown lint and diff
  integrity passed; `docs/design.md` retains its pre-existing first-heading
  and line-length baseline. No live cloud, SSH, service, route, or gateway
  operation was performed.
- Offline command-consolidation evidence on 2026-08-29: the public tree and
  built-release integration path expose rotation only as
  `apply --rotate-mtls`; the old standalone command fails during parsing, and
  exclusive-mode regressions prove rejected facade options cannot reach the
  rotation handler while bare `apply` cannot dispatch it. Ruff, mypy, all
  1,925 unit tests and 84 isolated integration tests passed. Focused approval,
  progress, controller, rearm, status-guidance, help, documentation, security,
  and diff-integrity checks found no introduced blocker. No live cloud, SSH,
  service, route, gateway, or mTLS mutation was performed.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-008 -->

<!-- REQUIREMENT: REQ-009 status=active priority=P1 type=feature -->
### REQ-009: Keep network selection progress accurate and concise

#### User Story

Keep `gateway_group.network_id` optional in schema-v1 local configurations and make `apply` report the selected gateway network accurately without repeating the same informational decision for internal safety rereads. Constraints: Preserve the established `default-network`, single-custom-network, and ambiguous-network selection order; preserve every authoritative cloud reread used by VM-HA fencing and lifecycle validation; preserve explicit `network_id` validation and failures; and do not infer, persist, or require a network identifier merely to silence output. Non-goals: Changing the YAML layout, removing safety rereads, caching mutable cloud observations, changing network/subnet selection, or adding a compatibility path.

#### Acceptance Criteria

- A schema-v1 file with `gateway_group.network_id` omitted remains valid and uses the documented discovery order.
- One `VMManager` reports a successful implicit or explicit network selection once while repeated internal resolutions still perform their authoritative SDK reads and return the current network identity.
- Existing-instance discovery never says the instances were found "for recreation" when `recreate` is false.
- Focused tests cover omitted and explicit network selection, repeated resolution output cardinality, preserved SDK call cardinality, and recreation wording without live cloud access.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run focused gateway-subnet, VM-manager, configuration-loader, and CLI-output tests, then Ruff, mypy, and the full unit lane. No live apply is required for source verification.

#### Test Method

- Run focused gateway-subnet, VM-manager, configuration-loader, and CLI-output tests, then Ruff, mypy, and the full unit lane. No live apply is required for source verification.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-009 -->

<!-- REQUIREMENT: REQ-010 status=active priority=P1 type=feature -->
### REQ-010: Keep the primary VPN status table concise and complete

#### User Story

Keep the primary `VPN Gateway Status` table compact and temporally truthful, display every configured tunnel name completely, and label its mode-aware tunnel/session duration as `Uptime` rather than `BGP Uptime`. Constraints: Preserve configured tunnel roles, IPsec/BGP/peer/encryption/uptime values and selection precedence, every success and error row, the separate `Traffic Override` warning, ECMP warnings, service/routing sections and displayed order, read-only behavior, and exit semantics. Keep the existing Rich-based responsive layout without assigning a brittle fixed tunnel width. Never infer recovery of one tunnel or service probe from a different VM-HA observation. Non-goals: Removing runtime override detection, changing tunnel selection or health classification, adding a replacement status flag, changing configuration or cloud state, or introducing a machine-readable status schema.

#### Acceptance Criteria

- Render validated healthy/Healthy table status labels in green through shared
  presentation behavior; retain their semantics and readable no-color output.

- The primary table has exactly `Tunnel`, `Configured Role`, `Gateway VM`, `IPsec`, `BGP`, `Peer IP`, `Encryption`, and `Uptime` in that order. BGP tunnels prefer current BGP-neighbor uptime and retain the existing IPsec-SA fallback when BGP uptime is unavailable; Static tunnels use IPsec-SA uptime. VM boot uptime is not reported.
- Tunnel values use folded overflow: the complete value remains on one line when space permits and wraps without an ellipsis on narrower terminals, including schema-valid 64-character names.
- Preferred, fallback, empty, timeout, parse-error, and exception paths emit exactly eight cells per row. Error rows render `-` in Uptime and place bounded sanitized diagnostics in status notes rather than a semantic uptime cell.
- Status buffers primary observations until one final reconciliation pass. When an exact standby tunnel or service probe failed and later VM-HA evidence indicates expected restoration or current readiness, status re-runs only that exact failed command once within its existing timeout. A tunnel retry replaces the stale aggregate error only when the identical command succeeds and returns recognizable established-SA evidence; empty, no-SA, connecting-only, or malformed output leaves the original failure visible. A service retry requires the expected active result. Only that semantically valid same-probe success may emit `Recovered during this status check`, while the independent VM-HA aggregate retains its own conservative state.
- Runtime role differences remain visible through the existing `Traffic Override` panel even though the per-row Traffic State value is removed.

- Label managed mTLS credentials separately from the TCP 9443 peer channel. Use
  the native current-boot freshness verdict, computed in the gateway monotonic clock
  domain, and preserve that observed assessment through delayed rendering. Show only
  concise channel status and any failure reason under `Peer channel · TCP 9443`,
  without direction, timestamp or age in table cells. Preserve direction in support
  bundle diagnostics. Keep green verified communication, red classified failures,
  and yellow unverified evidence. Never compare wall time with native monotonic timestamps.
  No extra refresh calls, generic closed-port inference, or changes to HA authority
  and machine-readable assessment codes. Verify the repaired status path live.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- The subsequent status-cell simplification on 2026-11-19 passed 171 focused
  release, archive and native-freshness tests plus Ruff. Colored/plain rendering
  passed at widths 60, 80, 120 and 160. The requested live status command exited
  successfully: both peer cells were green Open / mTLS verified without direction,
  time or age; the header was unchanged, HA HEALTHY and all six packet checks PASS.
  Support-bundle direction remained covered by existing archive regressions.

- The 2026-11-19 peer-channel correction passed 794 focused tests, including native
  freshness projection into the classifier, status collection/rendering and support
  archives; Ruff and all-source mypy passed. The requested read-only live status
  command exited successfully in plain and terminal modes. Both members displayed
  green Open / mTLS verified with direction and no timestamp/age; HA was HEALTHY
  and all six packet-check rows passed. No gateway mutation or upgrade was needed.

- Run focused table-construction, long-name rendering, preferred/fallback row, Traffic Override, and no-color tests, followed by Ruff, mypy, full unit and isolated CLI integration suites, Markdown lint, canonical-spec validation, security review, and diff-integrity checks. Live cloud or gateway execution is not required.
- Offline implementation evidence on 2026-08-20: the pure table constructor
  exposes the exact eight-column contract with folded Tunnel overflow; a
  64-character constrained-width regression proves lossless wrapping, and an
  AST row-arity check proves all seven preferred, fallback, and error branches
  emit eight cells. Traffic Override regressions remain green. Full Ruff and
  mypy passed, all 1,116 unit tests and 69 isolated integration tests passed,
  and changed-scope documentation, security, alignment, and diff-integrity
  checks found no introduced blocker.

#### Test Method

- Run focused table-construction, long-name rendering, preferred/fallback row, Traffic Override, and no-color tests, followed by Ruff, mypy, full unit and isolated CLI integration suites, Markdown lint, canonical-spec validation, security review, and diff-integrity checks. Live cloud or gateway execution is not required.
- Offline implementation evidence on 2026-08-20: the pure table constructor
  exposes the exact eight-column contract with folded Tunnel overflow; a
  64-character constrained-width regression proves lossless wrapping, and an
  AST row-arity check proves all seven preferred, fallback, and error branches
  emit eight cells. Traffic Override regressions remain green. Full Ruff and
  mypy passed, all 1,116 unit tests and 69 isolated integration tests passed,
  and changed-scope documentation, security, alignment, and diff-integrity
  checks found no introduced blocker.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-010 -->

<!-- REQUIREMENT: REQ-011 status=active priority=P1 type=feature -->
### REQ-011: Enforce owner-aware BGP export safety in VM-HA

#### User Story

Prevent unauthorized VM-HA origination and all export of peer-learned routes, make active/passive BGP export and routing-hygiene parity part of authoritative readiness, complete and periodically re-enforce passive routing hygiene after materialization, and make `list-routes-local` strictly observational. Constraints: Preserve established BGP sessions and imported remote routes on a warm passive member; preserve `gateway.local_prefixes`, connection-level `advertise_local_prefixes`, tunnel MED ordering, optional `remote_prefixes`, existing CLI arguments, route-table display columns, exit behavior, the four-column VM-HA status table, non-HA behavior, configuration schema, logical manifest format, and persisted runtime records. Only an explicit mutating workflow may upload configuration or reload a gateway. Gateway-level role labels must use authoritative current VM-HA ownership and remain distinct from configured per-tunnel active/passive preference. Non-goals: Requiring an inbound prefix whitelist, adding a list-command repair flag or compatibility alias, changing cloud ownership or VPC route semantics, enabling active-active forwarding, introducing a second BGP configuration owner, or treating configured active/passive preference as current ownership.

#### Acceptance Criteria

- A runtime preference changes local preference and outbound MED within the
  existing member tier. Preserve all permitted advertisements, owner fencing,
  disabled exports, filters and other connections. Only an exclusive override
  can narrow the set of advertising tunnels for this operation family.
- Every enabled BGP neighbor has exactly one outbound route-map. A peer whose connection policy and current runtime authority both allow origination receives only the normalized `gateway.local_prefixes` with the existing MED tier; every other enabled peer receives an explicit deny-all policy. Disabled tunnels create no neighbor or policy, but a BGP policy with no enabled tunnels still verifies that the live FRR peer set is empty and treats any stale peer as drift.
- A passive or blocked VM-HA member advertises an empty prefix set to every configured peer while retaining required BGP sessions and learned remote routes during normal operation. If exact deny-all installation cannot be proved at a failure boundary, stopping FRR is the fail-closed fallback until a required reconcile restores the warm sessions. The exact active owner advertises precisely the allowed local prefix set and never re-advertises peer-learned routes.
- Active enablement verifies exact owner exports while forwarding remains disabled. Passive materialization verifies the current-boot passive guard and disabled forwarding, refreshes the exact firewall, renders deny-all exports, removes table-220 rules/routes and only the broad `169.254.0.0/16` route while preserving peer `/32` routes, verifies postconditions, and writes its receipt last. Before requesting a new agent materialization in the same boot and generation, the controller durably invalidates the prior receipt and accepts only a newly written receipt after routing-lock handoff. Any failure leaves no success receipt and returns authority to `BLOCKED`.
- The controller derives its expected per-peer export set from the same resolved node `gateway.local_prefixes`, connections, and connection-level origination flags consumed by rendering. Missing or inconsistent resolved policy must fail closed; it must not be projected as an empty expected prefix set.
- Passive and blocked transition safety may prove zero exports before every peer establishes only when the live peer set is exact, every established peer has an empty Adj-RIB-Out, and the running FRR configuration binds every expected peer exclusively to the exact deny-all route-map. Missing or additional bindings, nonempty established-peer exports, unexpected peers, or unavailable running configuration still fail closed. Readiness and observational audit retain their existing `UNKNOWN` result for any non-established expected peer.
- The periodic routing owner accepts either exact current-boot active readiness or an exact current-boot passive guard with forwarding disabled, then rechecks that authority under the routing lock. Its passive branch may remove table-220 rules/routes and the broad `169.254.0.0/16` route, flush changed routing state, and restore exact product-owned physical-interface routes under REQ-044. Basic underlay maintenance does not grant active authority; it must not enable forwarding, rewrite forwarding sysctls, render protocol services, or mutate cloud/VPC state. Blocked, stale, mismatched, or lock-contended authority skips or fails without routing mutation.
- A DHCP/network renewal or other external writer that reintroduces table-220 state or the broad APIPA route after passive materialization is removed within the configured timer cadence. Route-only table-220 state is equivalent to a policy rule for cleanup and health. Until the exact postcondition is restored, local transfer/promotion readiness, heartbeat readiness, `standby_ready`, redundancy health, and operator status must remain degraded rather than reporting the member healthy. A broad APIPA route admitted by the DHCP renewal exception below does not degrade local transfer/promotion readiness, heartbeat readiness or `standby_ready`; cleanup still removes it on the timer cadence.
- Before committing a routing safety decision, check the latest observation
  after any tunnel recovery probe. Allow one verified DHCP cleanup per step,
  with two seconds total for writer locks, forwarding checks and route commands.
  Require an exact attached owner with a current or retained route receipt,
  or an exact fenced standby with the peer attached. Require current boot
  authority, intact destination protection, no competing writer, clean
  table 220 and one unchanged main-table broad route matching the physical
  interface's DHCP lease. During native path recovery, an owner retaining
  forwarding can remove only this route while its local identity, ownership
  epoch, route runtime and guard remain verified. General writer readiness
  and periodic maintenance rules stay unchanged. Verify absence and repeat
  the complete decision on fresh evidence. Any unresolved fault retains
  its ordinary safety response. Observational probes never request cleanup.
- A BGP-only VM-HA gateway in the active, warm passive or promotion phase may
  retain readiness when DHCP restores the broad APIPA route only if fresh
  native evidence proves it harmless: one exact networkd-owned DHCP route on
  the physical interface; every configured APIPA BGP peer, including down
  peers, has its configured source address, exact main-table XFRM `/32`,
  expected interface ID and matching unforced kernel lookup under only the
  canonical IPv4 local/main/default policy rules; and either no configured,
  learned or retained VPN workload prefix overlaps `169.254.0.0/16`, or the
  broad route duplicates the effective main-table default. Overlap includes
  covering defaults, split defaults and `/1`–`/15` prefixes. Equivalence
  requires one lowest-metric plain unicast default with the same gateway,
  device and preferred source, no selector-specific defaults, and no
  main-table `/1`–`/15` route covering APIPA. Refresh broad/default/covering
  route evidence after peer observations; unavailable evidence or observed
  divergence rejects the exception. A fresh empty broad-route inventory
  restores the ordinary clean condition. Table-220 exclusion, physical-route
  proof, destination protection, cloud ownership and forwarding authority
  remain mandatory. Static/mixed modes, cold standby, blocked authority,
  non-DHCP routes, and missing or ambiguous evidence retain strict rejection.
  The check is observational; periodic and passive cleanup keep their existing
  ownership. This exception does not itself authorize promotion, forwarding
  or cloud effects.
- Bounded per-peer Adj-RIB-Out evidence is compared as `MATCH`, `DRIFT`, or `UNKNOWN`. Missing or malformed output, a non-established expected peer, or unavailable/transitioning HA authority is `UNKNOWN`, never a match and never repair authority.
- Ordinary VM-HA `status` retains its exact table shape and redaction contract. Proven active-owner export drift is unsafe and blocks readiness; standby-only export or local routing-hygiene drift degrades an otherwise safe owner; unavailable owner/standby evidence follows the existing conservative `UNKNOWN`/`DEGRADED` precedence. Its routing table detects both a table-220 policy rule and route-only table-220 contents without performing repair. The routing-health table retains its existing error classification for a broad APIPA route; a DHCP protocol tag alone cannot establish harmlessness or eligible cleanup authority.
- `list-routes-local` performs no remote write, upload, service start/reload, or reconciliation wait. It preserves its route tables and exit semantics while reporting owner-aware advertisement `MATCH`, `DRIFT`, or `UNKNOWN` and directing repair to an explicit mutating workflow. Repair operates only on proven drift under one stable common owner, allocation, and generation plus each target member's stable local Compute ownership epoch. It reconciles only the already-installed configuration while holding the apply/rearm, mTLS-writer, and routing locks from the on-node authority recheck through rendering and persistence; forces a render even when the configuration hash is unchanged; and requires exact authority and advertisement rechecks after reconciliation. Configuration installation remains owned by `apply`.
- For explicit VM HA, `list-routes-local` derives every gateway heading from the same exact authority snapshot that survives the advertisement audit's post-read recheck: the owner is labeled `active` and rendered green, the other configured member is labeled `standby`, and both are labeled `unknown` when authority is absent or changes. It never infers ownership from route presence, BGP state, or tunnel `ha_role`; non-VM-HA gateway headings remain unchanged.

- An explicit owner-authorized origination phase may advertise permitted local
  prefixes while forwarding stays fenced. It is distinct from PASSIVE and ACTIVE.
  Require exact current owner incarnation, configuration generation, allocation
  attachment, writer exclusion and, on transfer, former-owner Compute Stopped
  evidence before preparation. Loss of authority or inhibition revokes preparation.
- Prepare local encrypted routing and origination before waiting for required
  remote prefixes. Verify required encrypted routes, reconcile and independently
  read back cloud routes, then enable forwarding. Keep PASSIVE/non-owner exports
  denied and preserve all required-prefix checks.
- Activation diagnostics preserve the first failing phase and predicate across
  unlock and lock reinstatement. Report apply-lock-held as a consequence when
  appropriate; distinguish unavailable reciprocal-policy evidence from malformed
  configuration. Established IPsec/BGP alone is not forwarding or route readiness.
  Historical customer causality remains unproven without a causal reproduction.
- Fenced activation verification tolerates slow post-activation convergence for
  five minutes per member before reporting operation-timeout. Expiry performs no
  rollback and leaves only exact-operation locked state that the unchanged apply
  command resumes idempotently.
- `status` distinguishes an interrupted apply-owned managed-mTLS transaction —
  one bound to the member's exact retained apply operation while that member
  stays apply-locked — as `managed-mtls-apply-interrupted` with a resume-the-apply
  action, from a foreign `managed-mtls-transaction-conflict`, which stays blocked
  for inspection. Rotation transactions keep their existing projection.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run focused FRR-renderer, mixed-connection, VM-HA runtime/readiness, passive-materialization, routing-hygiene, route-manager audit/repair, CLI/status/redaction, configuration compatibility, and composed-runtime tests; Ruff; mypy; full unit and isolated integration suites; Markdown lint; canonical-spec validation; security and alignment review; wheel build; and diff-integrity checks. Offline checks do not authorize or prove a live deployment.
- Offline implementation evidence on 2026-08-20: focused export-safety and composed-runtime coverage passed, including renderer-version upgrade, same-config forced reconcile, malformed FRR evidence, passive failure withdrawal, stopped-FRR recovery, and lock-held active promotion regressions. Ruff, mypy, the full serial unit and isolated integration suites, changed-scope Markdown lint, CLI help, wheel build, security review, and final risk review passed. No live cloud or gateway mutation was performed.
- Offline implementation evidence on 2026-08-21: the existing five-minute route
  timer now dispatches under the shared routing lock to ordinary, exact active,
  or narrowly fenced passive maintenance and rechecks authority before every
  mutating branch. Focused regressions prove recurring passive cleanup,
  exact tokenized table-220 detection that preserves unrelated priority-220
  and table-2200 rules, broad-APIPA detection, active/passive/blocked
  admission, forwarding and current-boot fencing, cold-standby readiness, and
  fail-closed local and remote status observation. Final risk review found and
  the implementation repaired priority/table-prefix false positives and an
  unsupported rearm recommendation. Ruff, mypy, all 1,335 unit
  tests, all 69 isolated integration tests, the wheel build, changed-scope
  documentation checks, security and alignment review, and diff-integrity
  checks passed. No live gateway, cloud, route, or SSH mutation was performed.
- Offline gateway-heading implementation evidence on 2026-08-21: the listing
  retains only the exact VM-HA authority that survives the advertisement
  audit's post-read recheck, renders that owner as green `ACTIVE`, renders the
  other member as `STANDBY`, and renders both as `UNKNOWN` when authority is
  unavailable or changes. Focused coverage proves both ownership directions,
  forced-color output, literal no-color labels, configured tunnel-role
  independence, unchanged non-VM-HA headings, and the preserved public audit
  return contract. The 181 route-manager selection and CLI route tests, Ruff,
  mypy, changed-scope Markdown lint, security review, and diff-integrity checks
  passed without live gateway, SSH, route, or cloud access.

#### Test Method

- Run focused FRR-renderer, mixed-connection, VM-HA runtime/readiness, passive-materialization, routing-hygiene, route-manager audit/repair, CLI/status/redaction, configuration compatibility, and composed-runtime tests; Ruff; mypy; full unit and isolated integration suites; Markdown lint; canonical-spec validation; security and alignment review; wheel build; and diff-integrity checks. Offline checks do not authorize or prove a live deployment.
- Offline implementation evidence on 2026-08-20: focused export-safety and composed-runtime coverage passed, including renderer-version upgrade, same-config forced reconcile, malformed FRR evidence, passive failure withdrawal, stopped-FRR recovery, and lock-held active promotion regressions. Ruff, mypy, the full serial unit and isolated integration suites, changed-scope Markdown lint, CLI help, wheel build, security review, and final risk review passed. No live cloud or gateway mutation was performed.
- Offline implementation evidence on 2026-08-21: the existing five-minute route
  timer now dispatches under the shared routing lock to ordinary, exact active,
  or narrowly fenced passive maintenance and rechecks authority before every
  mutating branch. Focused regressions prove recurring passive cleanup,
  exact tokenized table-220 detection that preserves unrelated priority-220
  and table-2200 rules, broad-APIPA detection, active/passive/blocked
  admission, forwarding and current-boot fencing, cold-standby readiness, and
  fail-closed local and remote status observation. Final risk review found and
  the implementation repaired priority/table-prefix false positives and an
  unsupported rearm recommendation. Ruff, mypy, all 1,335 unit
  tests, all 69 isolated integration tests, the wheel build, changed-scope
  documentation checks, security and alignment review, and diff-integrity
  checks passed. No live gateway, cloud, route, or SSH mutation was performed.
- Offline gateway-heading implementation evidence on 2026-08-21: the listing
  retains only the exact VM-HA authority that survives the advertisement
  audit's post-read recheck, renders that owner as green `ACTIVE`, renders the
  other member as `STANDBY`, and renders both as `UNKNOWN` when authority is
  unavailable or changes. Focused coverage proves both ownership directions,
  forced-color output, literal no-color labels, configured tunnel-role
  independence, unchanged non-VM-HA headings, and the preserved public audit
  return contract. The 181 route-manager selection and CLI route tests, Ruff,
  mypy, changed-scope Markdown lint, security review, and diff-integrity checks
  passed without live gateway, SSH, route, or cloud access.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-011 -->

<!-- REQUIREMENT: REQ-012 status=active priority=P1 type=feature -->
### REQ-012: Align every public command with topology and routing mode

REQ-025 defines shared connection-scoped tunnel selection for Single-VM and VM-HA
in both Static and BGP modes. VM ownership transfer remains a separate operation.
Historical validation entries below describe their dated baseline only.

#### User Story

Give every public `nebius-vpngw` command, subcommand, and flag one explicit, tested applicability contract across ordinary single-VM versus explicit VM-HA configurations and static versus BGP routing, and fail before authentication or mutation when a requested combination is unsupported or the installed gateway agent lacks the required private repair capability. Constraints: Preserve the existing public command tree, arguments, option names and aliases, configuration schema, ordinary single-VM workflows, VM-HA controller ownership, and observational list/status behavior. Preserve connection-level and tunnel-level static prefixes. A rejected tunnel restart/failover/failback applicability request exits exactly `1` with one plain action-specific stderr line and no loading banner, usage panel, generic error prefix, traceback, or success output. A failed route or advertisement operation exits nonzero and never prints a success-style completion message. Non-goals: Adding compatibility aliases or public repair flags, making list commands mutating, bypassing VM-HA authority with direct VPC route writes, using tunnel failover as VM ownership failover, silently accepting an older installed agent, or adding a second route or configuration owner.

#### Acceptance Criteria

- One centralized applicability policy covers every executable leaf and the action-specific `apply --rotate-mtls` constraints before authentication, prompts, SSH, cloud mutation, or agent requests. VM-only operations reject ordinary configurations; `destroy` is topology-aware and accepts ordinary or explicit VM-HA configurations through one canonical workflow. Tunnel restart rejects every explicit VM-HA configuration with one topology-first message that identifies the gateway as VM-HA-enabled, states that tunnel recovery is controller-owned, directs health inspection to `status`, and limits `apply` guidance to configuration convergence. Tunnel failover/failback support Static and BGP on both topologies through the shared selector and exact authority adapter. Ordinary tunnel restart remains supported for Static and BGP. Tunnel selection never changes VM ownership.
- `add-routes-local` uses the ordinary route owner for Static and BGP. When a Single-VM runtime binding exists, apply and manual route commands use its durable guest reservation and handoff; workstation locking alone is insufficient. For explicit VM HA, it never derives next hops from member primary allocations or mutates controller-owned VPC routes. Static-only mode may wait for the autonomous controller to reconcile only the already-installed exact generation, while BGP-only mode may repair only exact proven advertisement drift under the existing VM-HA authority contract; mixed VM-HA routing remains unsupported by this command.
- `--summarize`, `--swap-route-table`, and `--yes` are rejected for VM-HA route repair; `--yes` is also rejected when no route-table swap was requested. Rejection is parse- or plan-time and precedes every external effect.
- Any workflow that depends on a private installed-agent behavior or can invoke a private installed-agent action first performs a bounded read-only capability handshake on every affected gateway. Missing, malformed, or incomplete capability evidence reports installed/source skew, directs the operator to the supported apply workflow, and prevents all route or agent mutation.
- Every VM-HA route audit or repair freezes the exact immutable per-member SSH host-pin policy before authentication and uses the lifecycle hostname as the host-key alias for capability, status, FRR, and private repair requests. Missing, changed, or mismatched trust evidence fails before the first gateway request.
- Route target selection and remote-route listing use one canonical normalized remote-prefix resolver. Static prefixes are the union of connection-level prefixes and enabled, instance-scoped tunnel `static_routes.remote_prefixes`; BGP prefixes remain learned from the configured peers.
- Mixed ordinary static/BGP plans capability-probe and query FRR only on gateway members that own a configured BGP policy. A BGP policy whose tunnels are all disabled still verifies that its member has no stale live peers.
- Mutating route helpers return typed success or raise typed failure. Prerequisite, SDK, route-table, SSH, authority, repair, and postcondition failures propagate to a nonzero CLI result; success is rendered only after the complete requested workflow converges.
- VM-HA static convergence requires an `ACTIVE` lifecycle with no pending lifecycle effect, exact two-member installed-generation and policy-digest parity with the local plan, one stable owner and shared allocation, no writer inhibition, and an installed controller capability on both members. Route drift may temporarily remove active forwarding under the controller's existing fail-closed transition; the CLI neither requests a second writer nor promises disruption-free repair.
- VM-HA static convergence succeeds immediately when a fresh agent receipt and independent cloud observation already prove the installed static manifest. Otherwise it polls the unchanged authority for at most 120 seconds while the existing controller converges. Every expected static prefix must exist exactly once per declared target through the shared allocation, current-cluster managed static extras must be absent, an exact-prefix foreign occupancy blocks, and unequal foreign overlaps such as a more-specific `/32` remain untouched.
- Rendered help identifies ordinary Static/BGP restart and shared Single-VM/VM-HA
  Static/BGP tunnel failover/failback. Selection eligibility, complete destination
  coverage and owner authority remain explicit; VM ownership commands are separate.
- Matrix tests cover every executable leaf and relevant flag across ordinary-static,
  ordinary-BGP, VM-HA-static and VM-HA-BGP, including shared selector dispatch,
  exact VM-HA restart rejection, ordinary Static IPsec-only restart, invalid
  selection coverage, installed-agent skew, zero-effect rejection and no false success.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run focused applicability, static-prefix, route selection, advertisement repair, installed-agent parser/capability, help/flag-manifest, and four-mode CLI tests; Ruff; mypy; the full unit and isolated integration suites; Markdown lint; canonical-spec validation; security and alignment review; wheel build; and diff-integrity checks. Offline checks do not prove that an installed gateway has been upgraded or that a live route repair converges.
- Offline implementation evidence on 2026-08-23: static-only explicit VM-HA
  no-op, autonomous convergence, timeout, authority-race, exact receipt,
  exact-prefix conflict, managed-extra, and unequal-overlap regressions passed.
  Ruff, mypy, 1,451 unit tests, 70 isolated integration tests, wheel
  construction, CLI help rendering, changed-scope Markdown and diff checks,
  and changed-scope security and code-quality review passed. No live cloud,
  SSH, gateway, or route mutation was performed.
- Offline tunnel-transfer UX evidence on 2026-08-26: exact-output regressions
  covered failover and failback across VM-HA Static and VM-HA BGP, with and
  without a tunnel name, plus the distinct ordinary-Static rejection. Every
  case exits `1` with empty stdout, one stderr line, and zero authentication or
  SSH effects. Supported ordinary-BGP execution and both source help pages
  remained green. Ruff, full mypy, 1,641 unit tests, 79 isolated integration
  tests, canonical-spec validation, changed-document Markdown lint,
  changed-scope security/code review, and diff integrity passed. The existing
  `docs/design.md` first-heading and long-line baseline remains outside this
  change. No live cloud, SSH, gateway, route, or failover operation ran;
  installed-artifact parity was not separately claimed.
- Offline tunnel-restart UX evidence on 2026-08-26: exact-output and
  zero-effect regressions passed across VM-HA Static and VM-HA BGP with `all`
  and a named tunnel. Ordinary Static remained an IPsec-only restart without
  an FRR command, while the existing ordinary-BGP neighbor-reset and target
  selection tests remained green. The 107-test focused matrix, 1,645 unit
  tests, 79 isolated integration tests, targeted Ruff, mypy across 49 source
  files, source CLI help, changed-document Markdown lint, changed-scope
  security/code review, and diff integrity passed. The existing
  `docs/design.md` first-heading and long-line baseline remains outside this
  change. No live cloud, SSH, gateway, route, tunnel, or failover operation
  ran; installed-artifact parity was not separately claimed.
- Offline implementation evidence on 2026-08-20: the complete 18-leaf/four-mode applicability matrix, zero-effect rejection sentinels, capability-skew, static-prefix, mixed ordinary routing, exact VM-HA SSH trust, strict route outcome, public flag-manifest, and help regressions passed. Ruff, mypy, 1,283 unit tests, 69 isolated integration tests, changed-scope Markdown lint, security and code-quality review, wheel build/inspection, and diff-integrity checks passed. No live cloud, SSH, gateway, or route mutation was performed.

#### Test Method

- Run focused applicability, static-prefix, route selection, advertisement repair, installed-agent parser/capability, help/flag-manifest, and four-mode CLI tests; Ruff; mypy; the full unit and isolated integration suites; Markdown lint; canonical-spec validation; security and alignment review; wheel build; and diff-integrity checks. Offline checks do not prove that an installed gateway has been upgraded or that a live route repair converges.
- Offline implementation evidence on 2026-08-23: static-only explicit VM-HA
  no-op, autonomous convergence, timeout, authority-race, exact receipt,
  exact-prefix conflict, managed-extra, and unequal-overlap regressions passed.
  Ruff, mypy, 1,451 unit tests, 70 isolated integration tests, wheel
  construction, CLI help rendering, changed-scope Markdown and diff checks,
  and changed-scope security and code-quality review passed. No live cloud,
  SSH, gateway, or route mutation was performed.
- Offline tunnel-transfer UX evidence on 2026-08-26: exact-output regressions
  covered failover and failback across VM-HA Static and VM-HA BGP, with and
  without a tunnel name, plus the distinct ordinary-Static rejection. Every
  case exits `1` with empty stdout, one stderr line, and zero authentication or
  SSH effects. Supported ordinary-BGP execution and both source help pages
  remained green. Ruff, full mypy, 1,641 unit tests, 79 isolated integration
  tests, canonical-spec validation, changed-document Markdown lint,
  changed-scope security/code review, and diff integrity passed. The existing
  `docs/design.md` first-heading and long-line baseline remains outside this
  change. No live cloud, SSH, gateway, route, or failover operation ran;
  installed-artifact parity was not separately claimed.
- Offline tunnel-restart UX evidence on 2026-08-26: exact-output and
  zero-effect regressions passed across VM-HA Static and VM-HA BGP with `all`
  and a named tunnel. Ordinary Static remained an IPsec-only restart without
  an FRR command, while the existing ordinary-BGP neighbor-reset and target
  selection tests remained green. The 107-test focused matrix, 1,645 unit
  tests, 79 isolated integration tests, targeted Ruff, mypy across 49 source
  files, source CLI help, changed-document Markdown lint, changed-scope
  security/code review, and diff integrity passed. The existing
  `docs/design.md` first-heading and long-line baseline remains outside this
  change. No live cloud, SSH, gateway, route, tunnel, or failover operation
  ran; installed-artifact parity was not separately claimed.
- Offline implementation evidence on 2026-08-20: the complete 18-leaf/four-mode applicability matrix, zero-effect rejection sentinels, capability-skew, static-prefix, mixed ordinary routing, exact VM-HA SSH trust, strict route outcome, public flag-manifest, and help regressions passed. Ruff, mypy, 1,283 unit tests, 69 isolated integration tests, changed-scope Markdown lint, security and code-quality review, wheel build/inspection, and diff-integrity checks passed. No live cloud, SSH, gateway, or route mutation was performed.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-012 -->

<!-- REQUIREMENT: REQ-013 status=active priority=P1 type=feature -->
### REQ-013: Manage per-deployment gateway SSH host trust

#### User Story

When `VPNGW_SSH_KNOWN_HOSTS_FILE` is unset, resolve exact ordinary and VM-HA SSH host trust from a deterministic per-deployment operator-side store and let `apply` create or repair that store from previously validated exact pins, authoritative local key material, a safely snapshotted exact legacy pin in the user's default `~/.ssh/known_hosts`, or authenticated product provisioning evidence. For a genuinely fresh ordinary or VM-HA member, apply must pre-pin a product-owned server identity and install that exact private key through cloud-init before its first SSH connection. When `VPNGW_SSH_HOST_KEYS_DIR` is unset, use the deterministic per-deployment host-key namespace under the managed SSH product root, prepare missing private host keys only for genuinely fresh members, and recover an original retained or recreated product key only from exact matching persisted provisioning evidence. An exact approved `active-standby-replacement` may generate a new identity for its authoritatively absent non-owner and rotate only the product-managed pin when the original managed private key is gone. As the named `legacy-ordinary-network-enrollment-v1` exception, actual ordinary `apply` may instead pin the unchanged current Ed25519 host key of one exact retained pre-branch ordinary VM when no authoritative trust source remains. Constraints: Preserve exact host-key verification, immutable per-operation snapshots, fail-closed behavior, read-only status, explicit default-disabled VM HA, supported non-HA command behavior, the existing configuration schema and CLI surface, and explicit absolute environment overrides as highest precedence. Before an ordinary deployment has managed trust, non-apply consumers retain their existing system-known-hosts behavior. After apply publishes managed trust, every supported SSH consumer uses that scoped authority. An explicitly configured but invalid override never falls back. Never modify the user's general `~/.ssh/known_hosts`, use `ssh-keyscan`, disable verification, treat transport reachability alone as identity proof, or allow a recyclable management address to become the persistent identity owner. The named legacy enrollment admits the residual risk of an active transparent network attacker only for that first bounded transaction and never authorizes automatic relearning. Non-goals: Rotating or replacing the SSH identity of a present Compute, generating keys in an explicit operator-owned directory, modifying an explicit operator-owned trust file, accepting network-only evidence outside the named legacy ordinary enrollment, making dry-run, status, or route/list/transfer/mTLS commands persistent trust writers, automatically replacing a retained gateway when trusted evidence is absent, or changing VM-to-VM mTLS identity.

#### Acceptance Criteria

- The managed store is `~/.ssh/nebius-vpngw/<scope-sha256>/`, where the scope digest is derived deterministically from canonical tenant, project, region, gateway-group, and topology identity: the VM-HA cluster identity or the fixed ordinary topology discriminator. Its canonical v2 public-key-only receipt binds each stable member hostname and exact key to a closed authority kind, optional exact Compute-binding digest, and optional ordinary-predecessor receipt digest. A derived OpenSSH `known_hosts` projection carries that same key under the stable hostname plus the exact current configured or discovered management-address aliases needed by supported older releases; neither file contains private key bytes, credentials, peer certificates, or secret configuration. REQ-043 permits one validated apply-only conversion of legacy v1 receipts to canonical v2; non-mutating consumers never migrate trust and no mixed runtime receipt mode exists.
- Managed trust authority is keyed by each stable gateway hostname and carried to the discovered management address through `HostKeyAlias`; address changes do not silently create a new identity. An explicit source may name the exact hostname or current configured/discovered address, but all matching aliases must resolve to one unambiguous key before normalization. The non-authoritative projection may change when `apply` observes a new address, while the receipt identity remains unchanged.
- `VPNGW_SSH_KNOWN_HOSTS_FILE` remains the highest-precedence source. A missing, unreadable, malformed, symlinked, empty, incomplete, revoked, ambiguous, or mismatched explicit source fails without reading the managed store. A successful actual `apply` verifies retained members through those pins before importing only the exact member keys; it never rewrites the explicit file.
- When the explicit source is unset and a retained member lacks a managed pin, actual `apply` may read literal `~/.ssh/known_hosts` only as a one-time migration candidate. The source is opened without following symlinks, must be a current-user-owned single-link regular file with no group or other write access, and is held as an immutable content-and-file-identity snapshot. Only an exact stable hostname or exact current configured/discovered management-address record, including the equivalent OpenSSH hashed form, is eligible. An exact revoked record blocks; unrelated malformed records, wildcards, certificates, and other aliases grant no authority. One unambiguous raw Ed25519 candidate must be bound to the exact current ordinary Compute identity, or to the exact VM-HA Compute plus lifecycle or product-provisioning identity, verified through strict SSH, and re-read unchanged before only that normalized stable-hostname pin is imported. The general file is never created, repaired, rewritten, or used by non-apply commands.
- `VPNGW_SSH_HOST_KEYS_DIR` remains the highest-precedence private host-key directory when explicitly set; it must already exist as an absolute non-symlink directory and is never created or populated by the product. Otherwise the effective default is `~/.ssh/nebius-vpngw/host-keys/<gateway-group>/<scope-sha256>`, using the validated gateway-group name and the complete deployment-scope digest without mutating the process environment. Actual apply creates the missing default hierarchy as current-user-owned, owner-only, non-symlink directories and atomically prepares a missing unencrypted Ed25519 `<gateway-hostname>.key` only for a genuinely fresh member. Same-named gateways in different tenant, project, region, or cluster scopes never share private keys or a preparation lock. Every consumed key remains a current-user-owned, owner-only, single-link regular file matching the exact pin. An explicitly empty or invalid environment value fails instead of using the default.
- With no override, `apply` may recover public trust from a valid managed receipt/projection, a verified default-known-hosts migration candidate, or the public identity derived from exact authenticated product cloud-init. Cloud recovery accepts the current product key path and marker, or the legacy product path only when a separately hardened lifecycle record binds the exact project, gateway, cluster, member, Compute ID, topology, and allowed active state. A retained present member whose available authoritative sources disagree, or for which no authority remains, blocks before cloud mutation; apply never generates a replacement identity for it. A genuinely fresh member may reuse its valid persisted default key or receive one newly generated default key that is both pinned locally and installed by the existing provisioning path. An approved replacement or recreation with existing public authority still requires matching original private material unless it is the exact authoritatively absent non-owner in an `active-standby-replacement`, both trust and key storage use product-managed defaults, and the approval binds the old fingerprint, trust scope, predecessor trust-file digests, lifecycle predecessor, cloud observation, and rotation action. Explicit trust or key-directory overrides never enter this exception. Cloud-recovered private material may satisfy the ordinary requirement only when its derived public key matches every existing authoritative pin exactly.
- The named legacy ordinary enrollment is eligible only when exact read-only discovery finds one retained ordinary member, no explicit, managed, default-known-hosts, local private-key, or product-provisioning authority succeeds, no recreation is requested or required, and the same project/gateway writer lock covers the invocation. It observes Ed25519 H1, re-reads the complete Compute signature, observes identical H2, connects with H1 pinned and only the configured client identity, correlates guest IMDS identity or the bounded cloud-init instance ID to that Compute, and re-reads Compute again. Any member, key, Compute, address, guest, client-key, or configuration-change drift fails without publication or cloud/host mutation. A successful strict-policy rebuild publishes one `legacy-ordinary-network-enrollment-v1` authority and never relearns it automatically.
- Every SSH operation whose configuration includes `ssh_public_key` resolves exactly that public identity from the explicit owner-only `ssh_private_key_path`, one matching `ssh-agent` key, or one matching owner-only supported default private key. Paramiko and OpenSSH disable unrelated-key discovery, password, keyboard-interactive, and prompt fallback. Zero, multiple, encrypted, insecure, or mismatched candidates fail without logging key material, fingerprints, or local key paths.
- Every retained ordinary member's exact Compute ID, name, project, revision, management address, and cloud-init digest are bound during read-only discovery and rechecked for explicit, managed-receipt, managed-projection, default-file migration, and cloud-recovery trust before publication, cloud mutation, or later policy use. Apply's connectivity, cloud-init, ESP4, and package health probes use the configured management SSH username rather than a hard-coded image default.
- Before ordinary-source conversion may prompt, publish a candidate, or reserve a passive allocation, `apply` requires the ordinary managed receipt and directs the operator to actual ordinary `apply` when it is absent. During approved migration, apply imports the retained active's exact ordinary pin into the HA v2 receipt with `ordinary-migration-v1`, the ordinary predecessor receipt digest, and a freshly proved Compute-binding digest. That authority-bearing desired receipt digest is part of the public approval plan. After product-owned alias attachment and passive creation, apply must rediscover both exact members and rebuild the immutable SSH policy against their fresh Compute revisions while retaining the same managed pins before any staging SSH. An explicit candidate with no recoverable source path gives generic `<ordinary-source>` apply guidance and performs no migration effect.
- `apply --dry-run` validates and reports a secret-free trust action without creating directories, private keys, receipts, or persistent pins; it may use an ephemeral preview identity for a genuinely fresh member or an eligible absent-non-owner rotation. When the named legacy ordinary enrollment is required, dry-run reports that exact action and exits nonzero without observing a network key. Actual apply defers fresh-member default-key persistence to explicit trust publication after approval, verifies every retained present member, then publishes an owner-only authoritative receipt and derived projection with locked compare-and-swap and atomic per-file replacement before the first cloud mutation. For approved absent-non-owner rotation, the lifecycle journal first records the secret-free authorization, then stages one operation-derived retry-stable private key, binds its new fingerprint and successor receipt/projection digests, publishes the canonical key and managed trust, and marks publication complete before any replacement disk or Compute effect. The receipt is committed first, so an interruption can leave only a stale or missing reproducible projection, never partial authoritative receipt content; retries reuse the bound key and exact successor digests. Concurrent, symlink, hard-link, ownership, mode, predecessor-drift, or invalid existing-key failures block key preparation or publication without overwriting an existing foreign object.
- `status` and every non-apply ordinary or VM-HA command may consume an existing managed receipt through the same immutable snapshot policy but never create, import, repair, or persist trust. Missing trust remains isolated to the affected status member; mutating commands fail before authentication and direct the operator to `apply`.
- An existing deployment may migrate without changing YAML or setting an environment variable when its exact current member pin already exists in the safe default user known-hosts file and the deployment binding remains authoritative. Otherwise it may migrate through an explicit trust file, retained original private host key, authenticated product cloud-init, or the named bounded ordinary enrollment. Ordinary `apply` is the sole writer for all four paths and must complete before `apply` conversion. Older releases can consume the generated OpenSSH projection by explicitly pointing `VPNGW_SSH_KNOWN_HOSTS_FILE` to it; compatibility is verified against exact current address lookup rather than inferred from hostname-only content.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Cover deterministic ordinary and VM-HA scope identity, v2 authority and no-v1-reader validation, explicit and default private-key directory precedence, exact client-key resolution and fallback refusal, stable alias normalization, selective default-known-hosts parsing including hashed aliases and marker handling, source snapshot ownership/mode/link and change detection, cloud-init and lifecycle binding, H1/cloud/H2/guest/cloud enrollment ordering, active-MITM warning, atomic publication and concurrency, dry-run and status no-write behavior, retained/fresh/recreated recovery, approved absent-non-owner rotation, interruption at each rotation checkpoint, explicit-override rejection, stale approval and trust-predecessor rejection, ordinary-receipt conversion gating and HA import, mismatch rejection, Static/BGP parity, pre-cloud-mutation ordering, ordinary and VM-HA SSH consumers after publication, route and mTLS trust consumers, documentation, and packaging. Run Ruff, mypy, focused and full unit/integration suites, canonical-spec validation, Markdown lint, security review, alignment review, and diff-integrity checks. A live trust migration or gateway mutation remains separately authorized non-production acceptance work.
- Offline implementation evidence on 2026-08-22: focused literal and hashed
  default-known-hosts import, immutable-source reread, current and legacy
  Compute/cloud-init recovery, bounded duplicate-rejecting parsing, hardened
  lifecycle binding, deferred recovered-key publication, retained/fresh key
  separation, Static/BGP shared-path, pre-mutation, and exact CI-selection
  regressions passed. The final `make check` passed Ruff, mypy across 48 source
  files, and all 1,397 unit tests; all 70 isolated integration tests and the
  final wheel build/inspection also passed. Task-owned documentation changes
  have no Markdown diagnostics; unrelated existing `docs/design.md`
  diagnostics keep the repository-wide Markdown gate non-green. Focused
  security and code-quality review findings were corrected and revalidated.
  Installed-command and live gateway, SSH, or cloud validation were not run.
- Offline implementation evidence on 2026-08-30: focused coverage proves
  write-free rotation planning, approval binding to the managed predecessor,
  explicit-override refusal, traversal-safe intent validation, retry-stable key
  reuse, stale-trust rejection, receipt/projection publication, and lifecycle
  refusal to begin trust publication or cloud creation out of order. All 1,987
  unit tests and 84 isolated integration tests passed. Ruff, mypy across 57
  source files, VM-HA help rendering, changed-scope Markdown lint, and diff
  integrity passed; the pre-existing design-document heading and later
  long-line findings remain outside this change. No live gateway, SSH trust, or
  cloud mutation was performed.

#### Test Method

- Cover deterministic ordinary and VM-HA scope identity, v2 authority and no-v1-reader validation, explicit and default private-key directory precedence, exact client-key resolution and fallback refusal, stable alias normalization, selective default-known-hosts parsing including hashed aliases and marker handling, source snapshot ownership/mode/link and change detection, cloud-init and lifecycle binding, H1/cloud/H2/guest/cloud enrollment ordering, active-MITM warning, atomic publication and concurrency, dry-run and status no-write behavior, retained/fresh/recreated recovery, approved absent-non-owner rotation, interruption at each rotation checkpoint, explicit-override rejection, stale approval and trust-predecessor rejection, ordinary-receipt conversion gating and HA import, mismatch rejection, Static/BGP parity, pre-cloud-mutation ordering, ordinary and VM-HA SSH consumers after publication, route and mTLS trust consumers, documentation, and packaging. Run Ruff, mypy, focused and full unit/integration suites, canonical-spec validation, Markdown lint, security review, alignment review, and diff-integrity checks. A live trust migration or gateway mutation remains separately authorized non-production acceptance work.
- Offline implementation evidence on 2026-08-22: focused literal and hashed
  default-known-hosts import, immutable-source reread, current and legacy
  Compute/cloud-init recovery, bounded duplicate-rejecting parsing, hardened
  lifecycle binding, deferred recovered-key publication, retained/fresh key
  separation, Static/BGP shared-path, pre-mutation, and exact CI-selection
  regressions passed. The final `make check` passed Ruff, mypy across 48 source
  files, and all 1,397 unit tests; all 70 isolated integration tests and the
  final wheel build/inspection also passed. Task-owned documentation changes
  have no Markdown diagnostics; unrelated existing `docs/design.md`
  diagnostics keep the repository-wide Markdown gate non-green. Focused
  security and code-quality review findings were corrected and revalidated.
  Installed-command and live gateway, SSH, or cloud validation were not run.
- Offline implementation evidence on 2026-08-30: focused coverage proves
  write-free rotation planning, approval binding to the managed predecessor,
  explicit-override refusal, traversal-safe intent validation, retry-stable key
  reuse, stale-trust rejection, receipt/projection publication, and lifecycle
  refusal to begin trust publication or cloud creation out of order. All 1,987
  unit tests and 84 isolated integration tests passed. Ruff, mypy across 57
  source files, VM-HA help rendering, changed-scope Markdown lint, and diff
  integrity passed; the pre-existing design-document heading and later
  long-line findings remain outside this change. No live gateway, SSH trust, or
  cloud mutation was performed.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-013 -->

<!-- REQUIREMENT: REQ-014 status=active priority=P1 type=feature -->
### REQ-014: Keep VM-HA peer credential rotation provider-neutral

#### User Story

Allow an explicit two-member VM-HA deployment to stage any supported IPsec peer credential change at one successful, exact-generation, passively fenced checkpoint, independently of peer vendor and routing mode, before an operator updates the external peer and completes convergence with ordinary `apply`. Constraints: Preserve the existing configuration schema, supported vendor values, ordinary apply behavior, VM-HA owner and forwarding fences, explicit local-config requirement, non-VM-HA rejection, and migration/recovery/replacement approval isolation. The gateway appliance must not require peer-cloud credentials, call a peer-provider API, expose PSKs, infer a provider from routing mode, or add a second activation path. Existing provider helpers remain optional operator-side adapters. Non-goals: Automating every peer platform's credential API, promising zero downtime across peer products, adding a preparation path for ordinary single-VM gateways that lack the two-member lock/fencing contract, changing peer-side resources during ordinary apply, or weakening provider-specific helper validation.

#### Acceptance Criteria

- `apply --prepare-vm-ha-peer-rotation` admits an explicit local two-member VM-HA config for every supported `connection.vendor` value and for static-only, BGP-only, or schema-valid mixed routing; no vendor or routing mode controls admission.
- Preparation reuses canonical apply through bootstrap, staging, exact-generation locks, cloud-owner adoption, activation, exact locked-passive observations, and managed mTLS finalization, then returns before either lock is released or any active tunnel, BGP, route-receipt, or forwarding convergence is accepted.
- The successful output and CLI help describe an IPsec peer credential checkpoint without naming GCP or static routing. Repeating preparation with the same config is safe, and incompatible VM-HA approval flags still fail before effects.
- Peer mutation remains an explicit operator-owned step chosen for the peer platform. Provider adapters may update in place, replace one tunnel, recreate a tunnel, or reload local credentials, but must not become a dependency of the appliance core or receive authority from this flag.
- Ordinary `apply` with the same private config is the sole supported continuation. It re-establishes exact locks, releases only the cloud-selected owner first, requires the existing mode-appropriate IKE/XFRM/BGP/static-route receipt and forwarding gates, then releases and verifies the passive member.
- The GCP Classic rotation helper retains its exact GCP/static topology, retained-resource, confirmation-time identity, private-file, and fail-closed route-cleanup requirements; its narrower peer mutation contract does not narrow the appliance checkpoint.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Parameterize admission and the full preparation trace across supported vendor labels and static, BGP, and mixed routing. Preserve zero-effect rejection tests for implicit config, non-VM-HA plans, and every incompatible approval flag. Prove preparation clears no lock, ordinary continuation clears owner then passive and reaches `ACTIVE`, CLI help is provider-neutral, the GCP helper remains narrowly validated, and focused Ruff, mypy, unit, integration, documentation, security, packaging, and diff-integrity gates pass. Live AWS, Azure, Cisco, generic-appliance, and cross-mode peer trials remain separate acceptance evidence.
- Offline implementation evidence on 2026-08-23: the focused checkpoint oracle passed 21 tests across all supported vendor labels and static, BGP, and mixed routing, including repeated preparation, ordinary owner-first continuation, and direct fail-before-effects coverage for every incompatible approval flag; 67 existing GCP adapter tests passed unchanged. The final `make all` passed Ruff, mypy across 48 source files, all 1,433 unit tests, and wheel construction; all 70 isolated integration tests passed. The built wheel's `cli.py` SHA-256 matched the source exactly, focused diff integrity passed, and changed-scope security and code-quality review found no blocking issue. Task-owned README, requirements, and changelog additions have no Markdown diagnostics; unrelated existing `docs/design.md` diagnostics keep the repository-wide Markdown command non-green. Installed-command and live AWS, Azure, Cisco, generic-device, or mixed-routing gateway trials were not run.

#### Test Method

- Parameterize admission and the full preparation trace across supported vendor labels and static, BGP, and mixed routing. Preserve zero-effect rejection tests for implicit config, non-VM-HA plans, and every incompatible approval flag. Prove preparation clears no lock, ordinary continuation clears owner then passive and reaches `ACTIVE`, CLI help is provider-neutral, the GCP helper remains narrowly validated, and focused Ruff, mypy, unit, integration, documentation, security, packaging, and diff-integrity gates pass. Live AWS, Azure, Cisco, generic-appliance, and cross-mode peer trials remain separate acceptance evidence.
- Offline implementation evidence on 2026-08-23: the focused checkpoint oracle passed 21 tests across all supported vendor labels and static, BGP, and mixed routing, including repeated preparation, ordinary owner-first continuation, and direct fail-before-effects coverage for every incompatible approval flag; 67 existing GCP adapter tests passed unchanged. The final `make all` passed Ruff, mypy across 48 source files, all 1,433 unit tests, and wheel construction; all 70 isolated integration tests passed. The built wheel's `cli.py` SHA-256 matched the source exactly, focused diff integrity passed, and changed-scope security and code-quality review found no blocking issue. Task-owned README, requirements, and changelog additions have no Markdown diagnostics; unrelated existing `docs/design.md` diagnostics keep the repository-wide Markdown command non-green. Installed-command and live AWS, Azure, Cisco, generic-device, or mixed-routing gateway trials were not run.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-014 -->

<!-- REQUIREMENT: REQ-015 status=active priority=P1 type=feature -->
### REQ-015: Reconcile VM-HA through apply with canonical region terminology

#### User Story

Expose `nebius-vpngw apply` as the only public VM-HA setup, convergence, verification, standby-restoration, and explicit managed-mTLS rotation command. Each invocation must idempotently repair every currently recoverable HA issue through the canonical effect owners until the deployment is healthy, or stop at an exact approval, authority, safety, or external-prerequisite boundary with a typed reason and actionable next step. Use `--region` as the only public location override across `apply`, `apply`, `prep-network`, `status`, and `destroy`. Constraints: Remove the unpublished pre-adoption setup, rearm, and standalone mTLS-rotation command names and every public `--zone` option without aliases, deprecation wrappers, migration shims, or public migration guidance. Preserve the ordinary source, conversion file-safety and redaction rules, separate default-No passive-IP reservation, apply approvals, exact rearm authority, controller budgets, internal rearm module/service/schema names, and all non-HA behavior except the explicitly approved option spelling. Retain the persisted `region_id` and optional `gateway_group.region` keys as region values. Non-goals: Removing or duplicating the internal sole Compute-start writer, changing failover or failback, adding availability-zone selection, renaming persisted configuration keys, running a failover drill, or documenting a migration for VM-HA surfaces that have not shipped.

#### Acceptance Criteria

- The long-running standby rearm service must publish a closed blocked observation result when a Compute or allocation read fails, including a missing non-owner. It must remain available to reobserve on the next service cycle without failure handling submitting a Start, changing remaining recovery authority, or treating unavailable evidence as ownership drift. Completed operation settlement remains completed. Provider failures must not leak raw messages or crash the service; malformed parsed observations still fail closed.

- Root and leaf help expose exactly 15 executable operations; the three removed
  command names and `--zone` fail during parsing before configuration,
  authentication, SSH, cloud reads, or mutation.
- `apply` accepts explicit VM-HA input, or ordinary input with `--convert-to-ha`, and owns the existing
  conversion, exact-candidate reuse, passive-only allocation reservation,
  apply convergence, health proof, exact non-owner rearm delegation, and the
  exclusive explicit `--rotate-mtls` transaction. Rotation dispatches before
  ordinary conversion or convergence and uses the shared text/JSON result boundary and retains its
  passive-first, exact-digest approval contract. For
  every state it classifies as recoverable, the selected canonical owner drives
  that repair to its verified checkpoint and the façade re-observes authority
  before claiming health. Repeating the command from any durable checkpoint
  resumes without duplicating an effect, and an already healthy deployment is
  a verified no-op. A recognized planner, controller, apply, or rearm blocker
  is never collapsed into a generic convergence failure; terminal output
  preserves its sanitized typed reason and exact recovery action. `--force`
  repairs only an exact candidate and never replaces conflicting YAML.
- A VM-HA-owned convergence plan is classified `vm-ha-required`; the existing
  `apply-required` classification remains reserved for a genuinely separate
  apply workflow. When an interactive text invocation proves that the current
  non-owner Compute is absent, `apply` asks one default-No confirmation and,
  on `y`, creates and converges that member in the same invocation. That prompt
  does not expose the automation digest. JSON, non-TTY, and dry-run output stay
  noninteractive and retain the exact digest-bound `--approve` contract.
- A typed missing-peer Compute read may preserve the existing serving owner's
  observation only when two stable allocation reads and the running local VM's
  exact NIC prove local ownership. Represent the absent peer as unknown, never
  as stopped; a takeover still requires an authoritative former-owner stopped read.
- The normal absent-non-owner transaction keeps the serving owner forwarding,
  does not reinstall or restart owner services, creates only the fresh standby
  disk and Compute, activates only that standby, and publishes its exact new
  Compute identity through managed mTLS plus an atomic owner runtime-binding
  update. If the installed owner lacks the live-peer replacement capability,
  the plan instead binds one combined owner-upgrade/restart plus replacement
  approval and truthfully reports possible traffic interruption.
- Owner replacement inhibition is acknowledged with a bounded 60-second poll
  that spans one complete 30-second cloud-read deadline and controller retry,
  followed by one final exact observation when the last probe crosses the
  deadline.
  Only the typed not-yet-quiescent response is retried; identity, capability,
  or malformed-evidence failures stop immediately. Exhaustion preserves the
  exact lifecycle checkpoint and reports
  `standby-replacement-inhibition-not-ready` with owner-controller guidance.
- If the approved capability refresh restarts the exact authoritative owner
  behind an already installed replacement inhibition, the controller may
  replay only that owner's local dataplane preparation, route reconciliation,
  and forwarding restoration. The inhibition remains exact-operation-bound,
  every ownership-changing action stays fenced, and cloud replacement cannot
  begin until the owner is active and controller-quiescent.
- Before starting the fresh replacement's control services, policy adoption may
  accept the retained owner's exact canonical initialized or generation-rebound
  committed-enabled record without a peer acknowledgement. Persist the full
  original decision before adoption, including its predecessor; a rebound
  decision must retain its history. The fresh zero-predecessor default member
  acknowledges only that decision, then `apply` runs the canonical two-member
  enabled-policy transaction using its digest as predecessor before releasing
  replacement inhibition. Interrupted prepare or commit resumes only the
  deterministic successor proved by the persisted original record. Arbitrary
  unacknowledged, disabled, prepared, foreign or conflicting records remain blocked.
- A missing-non-owner resume paused before owner inhibition accepts only the
  exact guarded owner, route receipt, lifecycle operation, and pre-cloud
  frontier. It refreshes any owner lacking the current inhibition capability,
  then retires under the existing writer lock only a structurally valid
  terminal restoration superseded by a same-authority apply-owner-adoption
  receipt. Active, malformed, foreign, or differently owned authority remains
  blocked, and the original command resumes without an out-of-band state edit.
- `--region` overrides the optional group region and required top-level region
  for the affected command invocation. Without an override, the optional
  group value precedes the top-level value. Missing or unresolved region
  authority fails before cloud mutation; code and examples never synthesize an
  availability-zone suffix.
- The configuration wizard asks for one Nebius region, defaults examples to
  `eu-north1`, and does not add a separate VM-zone prompt. Existing schema
  field names and version remain unchanged.
- README, CLI help, requirements, design, and Unreleased changelog present only
  the final command tree and region terminology. They contain no public
  old-to-new migration mapping and no `eu-north1-c` region example.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run exact command-tree and option-manifest tests, zero-effect parser
  rejection, conversion/passive-allocation/rearm tests, region precedence and
  propagation tests, wizard/schema/default regressions, help and documentation
  stale-reference checks, retained internal rearm/systemd/package tests, Ruff,
  mypy, full unit and integration suites, wheel inspection, Markdown lint,
  security review, and diff-integrity checks. Live cloud or gateway execution
  remains a separate authorization boundary.
- Offline implementation evidence on 2026-08-26: the public tree contains 16
  executable leaves, both removed command names and every public `--zone`
  path fail during parsing, and `apply` owns the separately confirmed passive
  allocation callback plus sanitized reserved-or-may-exist continuation. The
  focused CLI/conversion/region/VM-manager suites, all 1,638 unit tests,
  all 80 isolated integration tests, Ruff, mypy across 49 source files, and
  wheel construction passed. README, changelog, and requirements Markdown
  passed; the design document retains its pre-existing first-heading and long-
  line diagnostics. No cloud, SSH, gateway, route, or failover mutation ran.

#### Test Method

- Run exact command-tree and option-manifest tests, zero-effect parser
  rejection, conversion/passive-allocation/rearm tests, region precedence and
  propagation tests, wizard/schema/default regressions, help and documentation
  stale-reference checks, retained internal rearm/systemd/package tests, Ruff,
  mypy, full unit and integration suites, wheel inspection, Markdown lint,
  security review, and diff-integrity checks. Live cloud or gateway execution
  remains a separate authorization boundary.
- Offline implementation evidence on 2026-08-26: the public tree contains 16
  executable leaves, both removed command names and every public `--zone`
  path fail during parsing, and `apply` owns the separately confirmed passive
  allocation callback plus sanitized reserved-or-may-exist continuation. The
  focused CLI/conversion/region/VM-manager suites, all 1,638 unit tests,
  all 80 isolated integration tests, Ruff, mypy across 49 source files, and
  wheel construction passed. README, changelog, and requirements Markdown
  passed; the design document retains its pre-existing first-heading and long-
  line diagnostics. No cloud, SSH, gateway, route, or failover mutation ran.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-015 -->

<!-- REQUIREMENT: REQ-016 status=active priority=P1 type=feature -->
### REQ-016: Destroy the exact configured gateway topology safely

#### User Story

Make `nebius-vpngw destroy` the single idempotent teardown workflow for ordinary and explicit VM-HA gateways. It must delete only the exact CLI-owned gateway Compute members, boot disks, managed route entries, member private allocations, and VM-HA shared private allocation, while retaining public allocations and VPC, subnet, and route-table containers. Constraints: Preserve the existing command name, options, default-No prompt, and `--yes/-y` automation. Serialize every topology through the canonical project/gateway writer lock, bind resources before effects, checkpoint every accepted cloud operation, fail closed on foreign routes or identity drift, and report success only after two agreeing fresh absence observations. Preserve local configuration, lifecycle receipts, trust material, peer-side resources, IAM, public allocations, and foreign routes. Do not add aliases, a separate legacy-cleanup mode, a second destroy command, or a dry-run/approval-digest mode. Non-goals: No additional non-goal was recorded in the canonical v1 record.

#### Acceptance Criteria

- Include replacement-created ordinary static private allocations across
  successive replacements even after Compute disappears. Only a connected
  chain of exact creation receipts and fresh resource evidence may authorize
  deletion. Verify detachment and removal of managed references before
  deleting each private allocation. Archive authority after verified teardown.

- Successful destroy retires repair and deployment authority for the deleted
  incarnation automatically, retaining evidence as history. Ordinary apply with
  the unchanged YAML creates fresh VMs without repair flags, stale-checkpoint
  errors or manual deletion of sidecars. Preserve reusable public addresses,
  networks and peer inputs while verifying all new identities.
- Destruction following interrupted repair settles the exact repair-owned cloud
  requests before final fencing. Stopped or absent Compute excludes guest
  workers without requiring SSH or repaired packages. Clean only receipt-bound
  repair quarantine resources; preserve terminal failures as evidence. Partial
  deletion and cleanup resume through their existing durable owners.
- Ordinary selection uses only configured member, disk, and allocation names;
  a gateway-name prefix never authorizes an extra resource. Existing ordinary
  routes are adopted only when their supported `vpngw-` management name and
  exact next-hop allocation agree; every other reference blocks allocation
  deletion and remains untouched.
- VM-HA route ownership accepts either complete exact HA authority labels or,
  when no HA authority label is present, the exact canonical ordinary
  `vpngw-<destination>` product name plus an exact lifecycle-bound private
  next-hop allocation. Partial or conflicting HA labels, noncanonical names,
  and foreign allocations remain blocking. This lets one destroy transaction
  remove product routes left across an ordinary-to-HA lifecycle without
  granting name-prefix authority over unrelated routes.
- VM-HA selection requires the current v4 lifecycle identity. A destruction
  successor may begin from provisioning, activating, active,
  removal-in-progress, or removed state. An accepted predecessor cloud
  operation is resolved first. Terminal success and terminal failure both
  release that predecessor checkpoint for a fresh exact inventory; any returned
  resource identity joins lifecycle authority, while an in-progress or
  unreadable outcome remains blocking. A guarded but unrecorded cloud effect
  also remains blocking. Missing lifecycle authority permits only a verified
  already-absent no-op.
- Member guest health, SSH reachability, controller readiness, and Compute
  runtime state are not teardown prerequisites. An already-stopped member is a
  sufficient fence; every other exact lifecycle-bound member is deleted by ID
  and proved absent before route deletion. Current, replacement, and retired
  Compute identities recorded by the lifecycle are all teardown targets after
  exact ID/name reproval. Managed routes are deleted before their private
  allocations; any remaining stopped Compute is deleted before its boot disk;
  the shared allocation is deleted only after members and route references are
  absent. Every private allocation must also be authoritatively detached at its
  delete submission boundary; a reassignment to any foreign Compute blocks
  teardown.
- Ordinary teardown uses an owner-controlled config-adjacent receipt. VM-HA
  teardown uses the canonical lifecycle transaction with approval kind
  `destruction` and terminal status `DESTROYED`. Reruns wait for accepted
  operations when lookup is supported; otherwise they replay only the exact
  checkpoint-bound idempotency key and require the same cloud operation
  identity. A submit, wait, or resume error completes an effect only when an
  exact authoritative reread already proves its postcondition. If a
  destroy-owned accepted operation is proven terminally failed and that
  postcondition is still false, its exact operation identity is durably
  superseded and the same effect advances to a new sequence-qualified
  idempotency key. In-progress or ambiguous operations remain bound and are
  never resubmitted. Reruns accept `NOT_FOUND` only for the exact bound identity
  and never delete a same-name replacement. A later
  ordinary recreation starts a new receipt operation for its new exact IDs; a
  later VM-HA apply starts a clean resource-empty provisioning successor from
  `DESTROYED` without inheriting deleted cloud identities. Each terminal
  observation must also prove every retained public allocation still has its
  exact identity and is stably detached, so a successful destroy leaves those
  allocations ready for immediate same-config apply. The clean provisioning
  successor must carry only those exact retained public-allocation bindings
  alongside its fresh route-target and credential bindings; deleted Compute,
  disk, private-allocation, shared-allocation, and route-runtime identities
  remain forbidden. Reuse must not depend on `external_ips` being explicit.
- Decline or EOF performs no destruction. Any failed stage exits nonzero,
  retains its checkpoint, prints no success message, projects a closed
  identity-free phase-specific destroy reason, and names a safe rerun.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Cover ordinary and VM-HA static/BGP admission, prompt behavior, exact scope,
  retention, route ownership, every lifecycle source state, operation resume,
  same-name identity replacement, canonical unlabeled product routes,
  noncanonical and partially labeled foreign routes, all Compute runtime
  states, present retired Compute, terminal failed predecessor operations,
  unsupported operation lookup replay, failure-after-effect postcondition
  recovery, terminal failed destroy-operation supersession for Compute and
  another resource class in both ordinary and VM-HA journals, absence of
  guest/controller readiness dependencies, failure at each ordered boundary,
  stable terminal verification,
  retained-public-allocation detachment, terminal rerun, and
  `DESTROYED`-to-apply convergence with explicit or implicit public IP
  selection, without config mutation or deleted resource bindings. Run
  focused destroy/lifecycle/route tests, Ruff, mypy, full unit and integration
  suites, release build, documentation alignment, security review, and diff
  integrity. Live cloud destruction requires separate action-specific
  authorization.

#### Test Method

- Cover ordinary and VM-HA static/BGP admission, prompt behavior, exact scope,
  retention, route ownership, every lifecycle source state, operation resume,
  same-name identity replacement, canonical unlabeled product routes,
  noncanonical and partially labeled foreign routes, all Compute runtime
  states, present retired Compute, terminal failed predecessor operations,
  unsupported operation lookup replay, failure-after-effect postcondition
  recovery, terminal failed destroy-operation supersession for Compute and
  another resource class in both ordinary and VM-HA journals, absence of
  guest/controller readiness dependencies, failure at each ordered boundary,
  stable terminal verification,
  retained-public-allocation detachment, terminal rerun, and
  `DESTROYED`-to-apply convergence with explicit or implicit public IP
  selection, without config mutation or deleted resource bindings. Run
  focused destroy/lifecycle/route tests, Ruff, mypy, full unit and integration
  suites, release build, documentation alignment, security review, and diff
  integrity. Live cloud destruction requires separate action-specific
  authorization.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: REQ-016 -->

<!-- REQUIREMENT: TI-REQ-001 status=active priority=P1 type=feature -->
### TI-REQ-001: Add opt-in two-node VM-level active/passive HA

#### User Story

Allow one gateway group to operate as exactly two stable VM members with one active owner and one passive candidate, independently of the existing per-tunnel active/passive roles. Constraints: VM-level HA must be explicit and default-disabled; omitting it must preserve supported configuration, CLI, allocation naming, planning, deployment, status, and route behavior for existing users. Non-goals: Active-active forwarding, ECMP, more than two HA members, legacy aliases, migration shims, or changes to existing tunnel-level HA semantics.

#### Acceptance Criteria

- A valid VM-HA configuration resolves two deterministic node identities and one shared cluster identity.
- After provisioning, each node receives one secret-free runtime binding that names the single shared secondary private-alias allocation, both authoritative Compute instance and NIC identities, peer endpoint and credential file references, and the route-runtime identity needed by the controller.
- Migrating one supported ordinary gateway retains its Compute instance, boot disk, NIC, primary private allocation, public allocation, and serving route attachments; it adds one passive member and one movable secondary private alias without rewriting either member's immutable primary address.
- Invalid member counts, ambiguous roles, or VM-HA and tunnel-role conflation fail before cloud or host mutation.
- Representative configurations without VM HA produce the same resolved plan and observable command behavior as before this feature.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run focused schema, template, and configuration-loader tests, including omitted-field golden regressions and invalid-topology cases.

#### Test Method

- Run focused schema, template, and configuration-loader tests, including omitted-field golden regressions and invalid-topology cases.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-001 -->

<!-- REQUIREMENT: TI-REQ-002 status=active priority=P1 type=feature -->
### TI-REQ-002: Apply one immutable cluster generation to both nodes

#### User Story

Compile canonical operator configuration into one cluster generation and digest, two node manifests, logical static-route and BGP-policy manifests, checksums, and node-local rendered artifacts. Constraints: Apply must stage and validate the passive before the active, commit each node durably and atomically, recover partial cross-node progress explicitly, and permit automatic failover only while both nodes report the same committed generation and required policy digests. Non-goals: Treating the active VM, observed kernel routes, or copied peer state as canonical configuration; introducing a second configuration owner.

#### Acceptance Criteria

- Each apply produces deterministic logical manifests and node-specific renderings from the same canonical input.
- A failure after one node commits leaves the serving generation unchanged, marks the newer node non-promotable, and recovers idempotently while retaining current, previous, and last-known-good generations.
- A generation becomes activation-eligible only after both nodes independently acknowledge the same committed generation and required policy digests.
- An ordinary-to-HA migration requires an exact desired-and-current-state plan plus interactive approval or `--approve-vm-ha-migration DIGEST`. The digest binds desired generation, topology, policies, resource names, mutations, rollback intent, retained cloud identities and revisions, shared-allocation state, and exact managed routes. It is recomputed immediately before durable intent; unchanged retries resume only the same checkpointed operation without creating duplicate resources.
- A durable operation-and-generation apply lock is installed and verified on both members before either HA runtime is activated. The lifecycle becomes `ACTIVE` only after exact node parity, active alias ownership, passive non-forwarding readiness, route cutover, and independent postcondition checks succeed.
- Each fenced apply declares the one cloud-observed current owner on that owner only. The declaration binds the exact lock operation, cluster, members, allocation, generation, and policy digests; the agent accepts it only while independent cloud observation confirms that same local owner. This declaration may establish ownership continuity for a promoted configured-passive owner across a generation change, but it grants no allocation movement or forwarding authority. A generation-current terminal receipt replaces it only after the ordinary owner, route, forwarding, no-lock, and no-pending-effect gates pass; malformed, foreign, mismatched, or orphaned declarations block safely.
- If the final `ACTIVE` persistence reports failure, apply re-reads the exact lifecycle record. It accepts only the exact `ACTIVE` successor plus fresh active/passive status proof, or the exact `ACTIVATING` predecessor followed by passive-first and then active exact-operation relocking and independent blocked/non-promotable proof. Missing, malformed, foreign, or other successor state is an unsafe blocker and is never reported as successful or safely locked.
- Generation or required-policy mismatch keeps the active serving, marks the passive non-promotable, and disables automatic failover until parity is restored.
- An explicitly authorized emergency active-only update also disables automatic failover until both nodes are synchronized.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run deterministic manifest, digest, passive-first apply, corruption, interrupted-write, and resynchronization tests using injected filesystem and node failures.

#### Test Method

- Run deterministic manifest, digest, passive-first apply, corruption, interrupted-write, and resynchronization tests using injected filesystem and node failures.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-002 -->

<!-- REQUIREMENT: TI-REQ-003 status=active priority=P1 type=feature -->
### TI-REQ-003: Prevent split brain with authoritative fencing and allocation ownership

#### User Story

Permit promotion only after Nebius Compute authoritatively reports the former owner stopped, the former secondary-alias attachment is absent, and the shared private alias allocation is independently confirmed on the candidate. Constraints: Peer heartbeat, local role, route state, transition journals, timeouts, and process failure are advisory only; ambiguous, unavailable, transitional, running, stopping, or error cloud states must block promotion. Non-goals: Consensus claims, lease authority derived only from the two VMs, simultaneous forwarding, or promotion based on loss of peer connectivity alone.

#### Acceptance Criteria

- Exactly one node may enable forwarding and owner-only reconciliation for each authoritative allocation snapshot.
- The enforced transition order is former owner stopped, former attachment absent, new attachment exact, ownership re-read exact, then candidate promotion.
- Ownership continuity is keyed by the exact attached candidate Compute resource revision read after assignment; allocation status alone and locally synthesized journals, hashes, or counters are not authoritative ownership epochs.
- Every HA member starts with forwarding and cluster tunnel initiation fail-closed; a boot, process restart, or automatic Compute recovery requires fresh role and cloud-ownership proof before the appropriate passive or active data plane is enabled.
- Every external side effect has durable before-and-after checkpoints and can be retried without skipping fencing or duplicating an unsafe mutation.
- Every provisioning effect declares an exhaustive normalized cloud-observation path set. Recovery accepts only the unchanged pre-state or that exact effect's permitted result; partial outcomes, unrelated drift, unstable rereads, unregistered effects, and extra changes fail closed before another mutation.
- Every accepted HA cloud mutation persists its exact cloud-operation identity before a bounded wait and resumes that operation after restart. The receipt clears only after the SDK reports terminal success; terminal failure or unavailable success status retains it and blocks. Request, authentication, retry, polling, and overall operation waits are finite and use the same replay-stable idempotency identity; ordinary non-HA SDK behavior is unchanged.
- Allocation transfer updates only the exact HA secondary alias and preserves both members' immutable primary addresses and all unrelated NIC fields and aliases.
- Fencing-critical SDK errors never enter permissive scaffold or best-effort fallback behavior.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run fake Compute and allocation tests for stopped, running, stopping, error, unavailable, permission, timeout, stale-read, foreign-owner, detached, partial-update, and crash-replay cases.

#### Test Method

- Run fake Compute and allocation tests for stopped, running, stopping, error, unavailable, permission, timeout, stale-read, foreign-owner, detached, partial-update, and crash-replay cases.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-003 -->

<!-- REQUIREMENT: TI-REQ-004 status=active priority=P1 type=feature -->
### TI-REQ-004: Reconcile routes only from authoritative desired and local learned state

#### User Story

Keep VPC route next hops bound to the shared private allocation while the verified owner reconciles static routes from the committed logical manifest and BGP routes from its own local FRR RIB. Constraints: A non-owner must not mutate managed VPC routes; takeover must preserve existing managed BGP routes during a configurable convergence window and resume withdrawal only after bounded stability observations. Non-goals: Copying kernel routes, FRR routes, or learned next hops from the active node to the passive; using the transition journal as route truth.

#### Acceptance Criteria

- Static logical-route digests match across nodes while node-local XFRM interface renderings may differ.
- BGP promotion readiness requires configured sessions, required prefixes, current import policy, and usable local XFRM next hops; optional-prefix parity is informational.
- Promotion preserves existing managed BGP routes during takeover hold-down, allows newly valid routes, and reconciles static routes from the committed manifest.
- Route completion is durable only when the runtime re-observes a success receipt bound to the exact controller operation ID and full current owner, allocation, ownership revision, generation, policy-digest, and ownership-incarnation context.
- Existing non-HA conflicting-next-hop rejection remains unchanged.
- Ordinary-to-HA keeps the existing serving routes unchanged while both nodes are staged and locked. Owner-gated reconciliation advances only after exact active authority; a failed managed-route replacement restores the exact removed route before the controller reports failure.
- Every managed-route delete, create, and restore persists a pending mutation before its request and uses a replay-stable idempotency identity. A timeout is resolved by authoritative reread and same-identity replay; restoration occurs only after terminal create failure and exact proof that the desired route is absent. Duplicate, stale, or conflicting outcomes remain blocked and operator-visible.
- The route-mutation v2 record stores exact rollback content, mutation phase, and accepted cloud-operation identity. Legacy v1 records remain readable without rewrite; recovery may upgrade a replacement only while the original route is still exactly observable, and blocks when neither original nor desired outcome can be proven.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run owner-gating, static-manifest, local-FRR, hold-down, stability, withdrawal, partial-failure, retry, and existing non-HA route-selection tests.

#### Test Method

- Run owner-gating, static-manifest, local-FRR, hold-down, stability, withdrawal, partial-failure, retry, and existing non-HA route-selection tests.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-004 -->

<!-- REQUIREMENT: TI-REQ-005 status=active priority=P1 type=feature -->
### TI-REQ-005: Recover a deterministic fail-closed HA controller

#### User Story

Implement one explicit controller for heartbeat evaluation, readiness, suspicion, fencing, ownership transfer, promotion, degradation, recovery, and manual failback. Constraints: Persist immutable revisions and transition checkpoints atomically; authenticate peer traffic; reject stale boot identities and heartbeat sequences; install a cold-start data-plane guard before strongSwan, FRR, or the gateway agent can use stale HA state; permit only deterministic node-local rendering and validation while that guard is blocked so clean members can establish readiness without enabling forwarding, tunnel initiation, firewall, route, allocation, or VPC effects; use bounded timers and injected clocks. Non-goals: Automatic VM ownership failback, distributed consensus storage, Object Storage as a correctness dependency, or the append-only journal as ownership authority.

#### Acceptance Criteria

- The controller exposes normal, suspect, fencing, ownership-transfer, promoting, active, degraded, and blocked outcomes with explicit prerequisites.
- On every boot or restart, the controller begins behind the cold-start guard, re-reads Compute and allocation ownership, and enables only the data-plane mode justified by fresh authoritative state.
- On a clean two-node bootstrap, both members can materialize and validate the current generation behind the blocked guard without depending on promotion readiness; the passive and any node without fresh ownership proof remain non-forwarding and effect-free.
- Automatic failover requires generation parity plus required static, BGP, XFRM, service-health, and cloud-ownership readiness.
- Restart at any checkpoint reconstructs the next safe action from committed local state and current cloud truth without enabling forwarding early.
- Controller checkpoint v2 durably binds each ownership transfer to the attach action, allocation, former and candidate nodes, generation and policy digests, ownership incarnation, and strictly advancing pre/post candidate Compute revisions. V1 checkpoints remain readable; legacy in-flight states without sufficient continuity stay guarded and require exact detach/reattach reproof, while a stable pre-existing active baseline remains adoptable without fabricating historical transfer proof.
- Authenticated heartbeats report role, owner observation, generation, policy digests, service health, route readiness, and promotion readiness without carrying secrets.
- Every forwarding writer, route timer, agent startup path, and service dependency remains behind the current-boot guard until the controller durably records and exposes the justified data-plane mode; controller stop, failure, or stale readiness restores the guard.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run table-driven state-machine, stale-heartbeat, boot-change, timeout-boundary, dual-suspicion, filesystem-fault, cloud-failure, route-failure, and restart tests.

#### Test Method

- Run table-driven state-machine, stale-heartbeat, boot-change, timeout-boundary, dual-suspicion, filesystem-fault, cloud-failure, route-failure, and restart tests.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-005 -->

<!-- REQUIREMENT: TI-REQ-006 status=active priority=P1 type=feature -->
### TI-REQ-006: Provide safe operations, security, and offline proof

#### User Story

Expose generation parity, observed owner, promotion readiness, fencing progress, degraded reasons, safe operator guidance, and manual failback through the existing operator workflow when VM HA is enabled. Constraints: Use the narrowest current Nebius permission boundary that covers the required Compute ownership and VPC allocation/route mutations, keep secrets out of manifests, journals, status, and logs, package all required services, and perform no live cloud mutation without a separately approved non-production trial. Every operator-command and staging SSH path must use one exact operator-configured or REQ-013 product-managed host-key trust source that is validated before any cloud mutation; trust-on-first-use, disabled host authentication, and permissive fallback are unsupported. Non-goals: Renaming or silently changing existing non-HA commands, proactive preference-based automatic VM ownership failback, production validation, or claiming live readiness from offline tests alone.

#### Acceptance Criteria

- Non-HA command syntax, defaults, output meaning, and exit behavior remain supported.
- When VM HA is omitted or disabled and no valid lifecycle record exists, ordinary apply performs no HA-specific Compute, VPC, allocation, SSH, or runtime discovery. Permission or availability failures in those HA-only APIs therefore cannot block a never-HA customer.
- The first ordinary-to-HA apply presents a mutation and rollback preview, requires confirmation or the exact shown `--approve-vm-ha-migration DIGEST`, and keeps the existing gateway and routes serving until the new pair is independently ready for reversible cutover. An interrupted no-lifecycle/two-VM topology requires the separately domain-bound `--recover-vm-ha-migration DIGEST`; the migration and recovery digests are never interchangeable. `--dry-run` produces the same plan without lifecycle or cloud mutation.
- Removing explicit VM HA first selects the requested service-account credential when configured, or the operator credential otherwise, so a default-disabled ordinary apply never requires broader operator Compute or VPC read authority merely to prove that no HA teardown is needed.
- Current managed HA state is selected by one secret-free v4 lifecycle transaction whose whole-record digest binds schema, monotonic revision, predecessor, status, project, gateway, approval and operation identities, effect checkpoints, path-level observation guards, accepted cloud-operation identity, route runtime, allocation, and both complete member identities. Writes are fsynced, reread, and compare-and-swapped under a canonical project-and-gateway apply lock. V2 and v3 records remain readable without rewrite on read or no-op; a quiescent approved transaction gains a v4 successor only before a new mutation, while a pending legacy effect blocks until its exact outcome is resolved. Activation persists `ACTIVATING` after exact provisioning and advances to `ACTIVE` only after active ownership/routes and passive unlocked non-forwarding are independently proven; removal advances `ACTIVE` or `ACTIVATING` to `REMOVAL_IN_PROGRESS`. A verified `REMOVED` tombstone makes later ordinary applies teardown-free and idempotent.
- An unchanged v4 `ACTIVATING` retry validates stable authoritative cloud and runtime identities and resumes only the host activation workflow. It does not re-enter VM provisioning, finalize provisioning again, or write a second `ACTIVATING` transition.
- If recovery outside the product workflow has returned an interrupted v4 `ACTIVATING` transaction to the exact configured-active cloud owner, ordinary retry remains blocked until the operator accepts a separate `--recover-vm-ha-migration DIGEST` preview. That approval may append one replacement `PROVISIONING` successor only when the desired generation and every project, gateway, cluster, allocation, member, disk, NIC, subnet, primary/public address, role, runtime, and route-target identity remain exact; Compute revisions have only advanced; the configured active alone owns the exact shared alias; no cloud effect or accepted operation is pending; and only host activation effects remain incomplete. The successor then resumes the canonical passive-first ensure, stage, lock, and activation workflow. An ordinary same-observation retry may durably rewind an incomplete later host-only activation effect solely to insert the newly required exact-lock-bound owner-adoption declaration; it never marks the interrupted effect complete, changes cloud bindings, clears a remote lock, or supersedes a cloud effect, and it replays that host verification after adoption. Any other drift or pending cloud work remains blocked.
- Before the first apply lock, writer stop, or owner-adoption declaration of a coordinated
  stopped-pair activation, apply re-reads the shared-allocation cloud owner. When it no longer
  matches the transaction's bound owner, apply refuses with the typed `apply-owner-changed` cause
  before any of those effects. While only staging (and the journal-only upgrade intent) has
  completed and no effect, rolling, replacement, or route-table authority is pending, the refusal
  first appends one validated owner-refresh successor that rebinds the observed exact member owner
  and its trusted cloud proof, admits drift only in shared-allocation ownership, member alias
  placement, advancing Compute revisions, and the exact displaced owner changing from running to
  stopped, requires the current owner running and the displaced owner running or stopped, rejects
  every other member-state transition, and keeps the displaced owner in an append-only audit record,
  so a plain rerun re-plans against the current owner. Otherwise the saved activation is unchanged
  and a rerun reports `checkpoint-binding-changed` until the bound owner is restored. The refresh
  never moves the allocation, reconciles routes, or enables forwarding.
- A v4 `PROVISIONING` transaction whose newly created passive cannot pass the SSH/bootstrap gate may expose one explicit passive-replacement preview and a domain-separated `--replace-failed-vm-ha-passive DIGEST` approval. The replacement must append exact intent, accepted-operation, retirement, and replacement receipts to the existing transaction; retain the active Compute, disk, NIC, revision, forwarding state, both members' primary/public allocations, the shared allocation and owner, route targets, desired generation, and original migration approval; delete only the receipt-bound passive Compute and task-created boot disk; and resume the ordinary passive-first provisioning path with the replacement identity. A stale or foreign digest, completed staging or activation effect, non-passive target, ambiguous resource, active/shared-allocation drift, or unrelated cloud change stops before mutation. Generic `--recreate-gw` is never this recovery path.
- The failed-passive replacement preview additionally requires a cycle-specific completed bootstrap-timeout effect written only after final health reads prove the active ready and only the passive unready. A resumed `PROVISIONING` checkpoint without that evidence must reuse the exact existing passive and continue the normal readiness wait.
- Only an unfinished replacement with intent recorded by the current
  transaction can resume from its saved approval. Retaining a completed
  cycle's identities in a later provisioning transaction grants no replacement
  authority, including during interrupted migration recovery.
- During ordinary route cutover, initial HA label synchronization may be deferred only for the exact migration-approval-bound predecessor whose identity, target, prefix, revision, and old ordinary-allocation next hop all match the lifecycle record. The mutation closure must reread and consume the ledger persisted by same-cycle migration adoption. The verified route plan must create the shared-allocation successor and then synchronize its complete authority labels before committing route state; every unrelated or partial mismatch fails closed.
- Every VM-HA Compute create accepts only the submitted boot disk, single NIC, project, gateway subnet, primary/public allocations, and pre-existing alias set; unrelated alias or resource substitution inside the nominal create footprint fails closed. Every HA-only Compute, VPC, allocation, operation-resume, and route-target observation uses the finite request/auth/retry policy, and long-running operation polling owns only the SDK poll-specific timeout and retry arguments.
- Direct explicit VM-HA `apply` suppresses only Nebius SDK diagnostics that
  announce an internal retry. If a bounded cloud request ultimately fails with
  typed `DEADLINE_EXCEEDED`, the command exits nonzero with one sanitized
  timeout and `apply` recovery guidance instead of a traceback. It does not
  reset the request deadline, add another retry loop, change cloud authority,
  or alter ordinary non-HA errors and output.
- Apply passes an explicitly supplied `NEBIUS_IAM_TOKEN` directly to every
  manager SDK client and never replaces it with broader ambient credentials.
  Without an explicit token, apply uses one SDK-native bearer backed by the
  supported current-profile `nebius iam get-access-token` command. Token
  acquisition is bounded, non-interactive, ignores an ambient
  `NEBIUS_IAM_TOKEN`, shares the acquired token across one manager SDK, and
  permits at most one forced refresh for a request rejected as
  `UNAUTHENTICATED`. The CLI profile may still select SDK endpoint context but
  is never asked to resolve credentials. No acquired token is exported into
  process environment state. Typed `UNAUTHENTICATED` during serialized VM-HA
  apply exits nonzero with redacted refresh guidance and never becomes
  member-absence or generic topology-classification evidence.
- With no valid lifecycle record, ordinary apply does not infer or discover former HA state. Missing-record recovery or cleanup requires an explicit operator command and exact identity evidence; allocation or member names alone never authorize adoption or teardown.
- Coherent two-member HA runtime evidence drives an exact allocation read plus repeated Compute, NIC, attachment, owner, and runtime identity checks. The migration persists and rereads `ACTIVE` provenance before change analysis or teardown; rejected change or confirmation paths leave both members untouched.
- An approved removal checkpoints `REMOVAL_IN_PROGRESS`, revalidates the complete evidence immediately before mutation, and installs the same exact-operation inhibition on both members under the shared writer lock. Both controllers must acknowledge the gate with no pending or accepted effect, then both rearm and safety-controller services must be stopped and proved inactive on every member before the first deactivation. A durable post-stop checkpoint makes a crash resume at idempotent deactivation without contacting an already-deactivated agent. Removal then clears HA-only systemd state and credential references and writes `REMOVED` only after both terminal non-HA states are independently verified. Ordinary provisioning begins only after that terminal proof, apart from selecting or creating the requested service account needed for the read-only migration probe.
- VM-HA status explains why a passive is promotable or blocked and names the safe operator recovery action.
- VM-HA status validates pinned transport, cluster, node, role, generation, manifest digest, operation identity, alias attachment, route-cutover state, and apply-lock state before reporting authority.
- Activation polling retries only well-formed same-node generation, apply-lock, and predicate convergence. Malformed status JSON/schema, foreign cluster/node/role/runtime binding, and foreign lock operations abort immediately, and a timeout retains the last typed stale diagnostic.
- Agent status projects the current durable writer inhibition and forwarding guard over the last successful controller snapshot. If a controller effect fails after a lock transition, the agent restores the guard and persists a closed, secret-free failure reason when possible, so polling cannot misclassify the failure as a stale lock state.
- Before owner route reconciliation, an obsolete local route-ledger identity may be retired only after its exact route target is reverified on each read and two identical authoritative route listings prove that identity absent. This local authority cleanup performs no cloud route deletion; unstable observations, malformed backend results, or a still-present mismatched route fail closed.
- If final `ACTIVE` persistence is ambiguous and the exact `ACTIVATING` predecessor remains, recovery restores and verifies the passive then active exact-operation apply locks. The passive must be non-forwarding; the exact owner may remain active only when its current owner and route-runtime receipt are independently exact.
- Manual failback follows the same fencing, ownership-transfer, readiness, and route-reconciliation invariants as automatic failover.
- HA activation aborts on the first critical remote failure, revalidates the remote generation and digest immediately before installation, and never reports success from stale staging acknowledgements or unverified guard/controller state.
- Apply rejects absent, unreadable, empty, malformed, ambiguous, conflicting, or unusable SSH trust when REQ-013 cannot reconstruct the complete exact policy from authoritative evidence. OpenSSH and Paramiko consume the same validated policy, and host-key rejection is reported distinctly from transport reachability failure.
- Manifests, status, journals, and logs contain only absolute credential references; credential material is installed separately with restrictive permissions, and HA IAM grants are selected only from a reviewed action-to-role allowlist.
- On the current Nebius IAM surface, VM-HA derives the dedicated service-account and group name `<gateway>-vm-ha`. That service account is the group's sole member and the group has exactly one project-scoped `editor` access permit. Apply also owns exactly one `<gateway>-vm-ha-runtime-key` non-expiring RSA-4096/RS256 authorized key. This is the minimum available permission boundary that covers Compute ownership transfer and VPC allocation/route mutation; unsupported service-specific editor roles and permits scoped directly to VPC route-table or network resources are rejected.
- VM-HA rejects `apply --sa`; ordinary gateways retain that option. Before approval, read-only inventory binds each deterministic labeled account, group, membership, permit, and authorized key to an exact create or reuse action and includes every observed reused identity in the plan digest. Reuse is complete and mutation-free; incomplete unjournaled state fails closed. After approval, current generated Nebius SDK resource clients execute only those planned creates, wait for each long-running operation to finish, and reread the exact graph. Journal-bound partial creation may resume, and a validated final credential may clean either sole enrollment residue after an interrupted cleanup. Missing impersonation, source drift, ambiguous or foreign identity, ownership-label drift, extra member/permit/key, unsupported role, or enrollment/readback failure stops before product cloud mutation and never silently falls back to a different identity.
- Offline two-node tests prove no forwarding or VPC-route mutation occurs before authoritative fencing and exact allocation ownership.
- The ordinary automated CI path selects the composed clean-bootstrap, passive non-forwarding, SSH trust preflight, and host-key mismatch regressions rather than leaving them manual-only.
- The ordinary CI lint gate runs the canonical all-source mypy check exactly once, and each mutually exclusive workflow lane builds the release wheel exactly once.
- A later live-ready claim requires a separately authorized non-production trial with independently observed cloud, allocation, forwarding, and route postconditions.

- Repeated standby replacement uses canonical positive decimal cycle identities without a digit-width limit. Discovery, approval lookup, current VM/disk selection, provisioning effect admission, teardown resource inventory and effect observation guards agree across 9-to-10 and 99-to-100 boundaries; preserve the existing unsuffixed first-cycle spelling and immutable prior history. Interrupted replacement retains exact operation, resource and artifact identity and never duplicates accepted creates.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run focused CLI, IAM, systemd, packaging, build, release, security, and deterministic composed failover tests, followed by the full unit and integration suites.
- Cover a nested typed exhausted deadline, retry-diagnostic suppression and
  filter restoration, explicit-token and renewable CLI-bearer SDK selection,
  bounded acquisition and refresh, ambient-token isolation, typed
  authentication redaction, and unchanged ordinary non-HA exception
  propagation.

#### Test Method

- Run focused CLI, IAM, systemd, packaging, build, release, security, and deterministic composed failover tests, followed by the full unit and integration suites.
- Cover a nested typed exhausted deadline, retry-diagnostic suppression and
  filter restoration, explicit-token and renewable CLI-bearer SDK selection,
  bounded acquisition and refresh, ambient-token isolation, typed
  authentication redaction, and unchanged ordinary non-HA exception
  propagation.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-006 -->

<!-- REQUIREMENT: TI-REQ-007 status=active priority=P1 type=feature -->
### TI-REQ-007: Live-validate the supported GCP multi-VM HA topology

#### User Story

Exercise the explicit two-node VM-HA product path against the authorized non-production GCP and Nebius projects, repair causal product defects, and independently prove steady state, automatic failover, and manual failback without creating a Nebius VPC ECMP data plane. Constraints: Freeze the candidate artifact and declaration before each trial; keep GCP fixture setup, environment recovery, product execution, and independent verification separate; retain one regional GCP HA VPN gateway and one Cloud Router for the target topology; preserve supported legacy single-peer helper behavior; and never expose tunnel secrets or credential material in commands, files, logs, status, or evidence. Non-goals: Production validation, active-active Nebius forwarding, proactive preference-based automatic VM ownership failback, treating fixture repair as product proof, deleting an unclassified GCP peer resource, or claiming a clean trial from a run whose product-owned transition was pre-satisfied externally.

#### Acceptance Criteria

- The GCP helper retains its existing single-Nebius-peer, two-tunnel mode and adds an explicit VM-HA mode for two Nebius public peer IPs, four unique HA VPN tunnels, four Cloud Router interfaces, four BGP peers, and distinct APIPA `/30` ranges.
- The VM-HA helper plan uses one regional GCP HA VPN gateway and one Cloud Router. It models the external peer resources required by the current GCP API separately from regional gateway count and fails closed on incompatible existing resource shape.
- GCP routes advertised toward the configured active Nebius member use a lower numeric Cloud Router advertised-route priority than the configured passive member. The helper documents that this affects GCP-to-Nebius advertisements only; Nebius-to-GCP path selection is independently owner-gated by the product.
- Only the authoritative Nebius VM owner forwards traffic or reconciles static and locally learned BGP routes into the Nebius VPC. The shared secondary alias remains the stable VPC route next hop and equal-best active Nebius route writers are never enabled.
- Ordinary `status` preserves non-HA output and, for a managed VM-HA gateway, conservatively reduces independently authenticated lifecycle, cloud, generation, ownership, forwarding, route-cutover, and promotion-readiness evidence to the aggregate title and four per-member semantic fields defined by REQ-007.
- Live configuration uses environment-backed secret references and restrictive local permissions. Every node receives exact pinned SSH trust and renewable Nebius credential references before product mutation; its mTLS private key is generated and retained locally through the REQ-008 enrollment transaction.
- A clean steady-state trial independently observes one active owner, one blocked passive, established tunnel/BGP health, active-pair route preference, shared-alias route targets, and bidirectional traffic.
- A clean automatic-failover trial observes the product fence the former owner to Compute `Stopped`, transfer and re-read the shared alias on the candidate, reconcile routes, enable forwarding only afterward, and restore bidirectional traffic. Manual failback repeats the same invariant chain as a separate trial.
- Each live trial records bounded convergence duration, candidate identity, approved migration digest, authoritative cloud and host observations, rollback checkpoint, and any intervening recovery action. The automatic-failover trial also records stimulus-to-five-sustained-replies, the exact lost ICMP sequence count from real workload VMs in both directions, and secret-free start/completion/failure timing for every product-owned transfer effect. Failed or intervened trials are reported as such and replayed from a known-good supported checkpoint.
- Successful and failed VM-HA effects emit structured, secret-free lifecycle events that identify the action, durable operation identity, acting node, result, and monotonic duration without including credentials, tunnel secrets, cloud values, or exception text.
- Manual failback keeps the request on the configured-active node. If that exact Compute is `Stopped` while the configured-passive member is the exact running shared-alias owner, the operator workflow starts only the alias-free configured-active Compute with a resource-revision-bound idempotency key, continuously reproves the unchanged passive owner through startup, waits for its pinned SSH identity, and then submits the existing fenced request. It never attaches the alias, enables forwarding, or mutates routes before the controller transfer.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run deterministic fake-`gcloud` helper tests, focused VM-HA CLI/status tests, all repository unit and integration gates, and an opt-in live runbook with independently captured GCP, Nebius Compute/allocation/route, host service/forwarding, and traffic postconditions.

#### Test Method

- Run deterministic fake-`gcloud` helper tests, focused VM-HA CLI/status tests, all repository unit and integration gates, and an opt-in live runbook with independently captured GCP, Nebius Compute/allocation/route, host service/forwarding, and traffic postconditions.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-007 -->

<!-- REQUIREMENT: TI-REQ-008 status=active priority=P1 type=feature -->
### TI-REQ-008: Repair fresh unhealthy owners before VM transfer

#### User Story

Distinguish a fresh unhealthy owner heartbeat from a missing heartbeat and allow exactly one bounded node-local repair attempt when the current owner, generation, guard, route authority, and shared-allocation ownership remain exact. Constraints: A repairable full data-plane outage receives one absolute five-second budget with one second reserved for verified local fencing; a repair attempt is bound to the exact cluster, allocation, owner, ownership revision, generation, boot, and first failure fingerprint; no command, new failure, process restart, or transient healthy sample may extend or reset that deadline. The VM-HA controller is the only repair writer in VM-HA mode. Heartbeat and repair state remain advisory, every wait requires an independent fresh cloud read proving the same owner and ownership revision, candidate promotion readiness remains mandatory, and automatic transfer still requires the former Compute owner to be authoritatively `Stopped` before alias transfer, route reconciliation, or forwarding. Non-goals: Repeated self-healing loops, treating tunnel count as path coverage, repairing cloud allocations or VPC routes, promoting to an unready candidate, using repair state as ownership authority, weakening missing-heartbeat fencing, or changing non-HA tunnel monitoring.

#### Acceptance Criteria

- Health classification separates redundant-path degradation, repairable full outage, unsafe local authority, and unreachable peer outcomes across StrongSwan/IPsec, FRR/BGP, XFRM, static routes, forwarding consistency, current route receipt, current-boot guard, durable state, and cloud ownership.
- One failed tunnel or BGP neighbor remains a tunnel-level event only when every required prefix and traffic selector still has an equivalent usable path. Loss of the sole usable path for any required prefix is a full outage.
- A repairable outage persists one idempotent attempt before executing the smallest currently supported node-local action: FRR reload or restart for a BGP-only failure, StrongSwan and FRR restart followed by StrongSwan reload for a service or XFRM failure, or gateway-agent reload or restart for a remaining local static-materialization failure. Loss of forwarding is already a physical fence and follows the canonical owner-verified passive-materialization and active-enable path. Repair never stops a VM, moves an allocation, or mutates a VPC route.
- Repair commands receive the remaining monotonic budget, are individually bounded, and stop early enough to disable and verify kernel forwarding by the absolute deadline. The emergency guard bypasses the ordinary routing lock and physically disables forwarding before best-effort persistence. The ordinary systemd stop path retains its existing forwarding guard; a short watchdog that could terminate legitimate long-running cloud effects is not part of this repair boundary.
- Successful repair requires two complete fresh healthy observations. The consumed attempt resets only after sixty seconds of continuous health or a new authoritative ownership incarnation; recurrence, fingerprint churn, or an added failure before then is treated as flapping and cannot obtain another repair window. Continuous health means complete required forwarding coverage with every current readiness and authority gate satisfied; a confirmed-down redundant BGP peer alone must not prevent the reset.
- A fresh authenticated heartbeat that reports unhealthy service, route, or promotion readiness starts the existing passive suspicion window while the exact owner uses the matching five-second local budget. A fresh healthy heartbeat cancels suspicion; no repair report, timeout extension, or additional takeover authority crosses the wire. Missing, stale, mixed-version, changed-owner, ambiguous-cloud, or retired-boot evidence receives no grace.
- Repair exhaustion never authorizes alias transfer directly. The owner disables forwarding by the reserved deadline, while a ready passive follows the existing strict Compute-stop, detach, attach, ownership-reread, route-receipt, and forwarding sequence after its suspicion window. If the candidate is not ready, no transfer occurs; the exact owner remains degraded or blocked and the repair attempt stays consumed.
- Structured effect events expose secret-free repair operation, owner revision, failure fingerprint, healthy-observation count, remaining budget, transition state, and action duration. Public VM-HA status exposes only the aggregate title and per-member role, mTLS, and readiness projection defined by REQ-007.
- VM-HA peers use the clean-break protocol-v2 heartbeat that binds the mTLS epoch to the presented leaf. Mixed protocol versions fail closed before transfer admission; local repair still grants no extra remote grace or ownership authority.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run deterministic fault-matrix, exact-deadline, emergency-fence, checkpoint-migration, crash-replay, flapping, prefix-coverage, candidate-readiness, no-cloud-effect, and two-node transfer tests with injected clocks and bounded command fakes. Live acceptance separately stops FRR and StrongSwan, removes redundant and sole required paths, and disables forwarding while recording bidirectional loss, repair duration, fencing order, authoritative ownership, and whether VM transfer occurred. A controller-hang trial remains outside this boundary until a watchdog can distinguish local repair work from legitimate long-running cloud effects.

#### Test Method

- Run deterministic fault-matrix, exact-deadline, emergency-fence, checkpoint-migration, crash-replay, flapping, prefix-coverage, candidate-readiness, no-cloud-effect, and two-node transfer tests with injected clocks and bounded command fakes. Live acceptance separately stops FRR and StrongSwan, removes redundant and sole required paths, and disables forwarding while recording bidirectional loss, repair duration, fencing order, authoritative ownership, and whether VM transfer occurred. A controller-hang trial remains outside this boundary until a watchdog can distinguish local repair work from legitimate long-running cloud effects.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-008 -->

<!-- REQUIREMENT: TI-REQ-009 status=active priority=P1 type=feature -->
### TI-REQ-009: Expose a safe planned VM ownership failover

#### User Story

Provide an explicit `failover vm` operator command that moves VM-HA ownership from the configured active member to the configured passive member through the same fenced controller path as automatic failover. Constraints: The command is distinct from tunnel-level `failover tunnel`; requires the exact active lifecycle, configured member identities, a running configured-active exact allocation owner, and a running alias-free configured passive; targets only the configured passive; and may bypass only fresh-peer suppression and the automatic suspicion delay. Generation parity, apply-lock, candidate readiness, former-Compute-`Stopped`, allocation detach/attach, ownership re-read, route reconciliation, and forwarding gates remain mandatory. Non-goals: Direct allocation, route, forwarding, or Compute mutation from the request path; role reversal in configuration; proactive preference-based automatic failback; or changing omitted, disabled, non-HA, or tunnel-HA behavior.

#### Acceptance Criteria

- The operator preflight is read-only and fails before request submission on lifecycle, member, role, Compute-state, allocation-owner, attachment, SSH-trust, or generation mismatch.
- The configured passive persists one strict cluster-, node-, role-, and generation-bound request. A conflicting failback request or a request on the configured active fails closed.
- The controller consumes the request only after the configured passive is the exact promoted owner and retains the canonical former-owner stop, allocation transfer, ownership confirmation, route, and forwarding order.
- Deterministic controller and composed two-node tests prove that a healthy peer does not suppress the planned request and that every ordinary promotion gate remains unchanged.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run focused request-schema, role-confusion, stale-identity, request-consumption, controller, CLI preflight, and composed failover tests, then the full unit and integration suites and a clean live planned-failover trial with bidirectional workload probes and independent cloud, route, and forwarding postconditions.

#### Test Method

- Run focused request-schema, role-confusion, stale-identity, request-consumption, controller, CLI preflight, and composed failover tests, then the full unit and integration suites and a clean live planned-failover trial with bidirectional workload probes and independent cloud, route, and forwarding postconditions.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-009 -->

<!-- REQUIREMENT: TI-REQ-010 status=superseded priority=P1 type=feature -->
### TI-REQ-010: Restore an exact stopped passive standby without promotion

#### User Story

Provide an explicit `vm-ha-rearm` operator command that restores the configured passive Compute to a verified running, non-owner, non-forwarding standby after a fenced transfer leaves it stopped. Constraints: Require the exact active lifecycle and member bindings, the configured active as the running exact allocation owner, and the configured passive to remain alias-free. Start only the stopped configured passive with a resource-revision-bound idempotency key, continuously re-prove the unchanged owner during startup, require pinned SSH, and finish only when the passive controller reports `normal`/`passive`, non-owner authority, and no apply lock. Non-goals: Moving the shared allocation, changing routes, enabling forwarding, accepting a foreign owner, re-arming an ambiguous topology, or using ordinary apply as an out-of-band recovery shortcut.

#### Acceptance Criteria

- Already-running safe passive members are verified without a Compute start; stopped safe passive members receive exactly one stable start operation for their current resource revision.
- Any owner, attachment, Compute-state, lifecycle, identity, or SSH-trust drift aborts before further progress and never mutates allocation, route, or forwarding state.
- A successful command leaves the configured active as the exact owner and the configured passive running in `normal` controller state with passive data-plane mode, no local ownership, and no apply lock.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run focused exact-owner, foreign-owner, stopped/running passive, stable-idempotency, pinned-SSH, and terminal-status tests, then prove the command live after failback and re-check bidirectional traffic and authoritative ownership.

#### Test Method

- Run focused exact-owner, foreign-owner, stopped/running passive, stable-idempotency, pinned-SSH, and terminal-status tests, then prove the command live after failback and re-check bidirectional traffic and authoritative ownership.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-010 -->

<!-- REQUIREMENT: TI-REQ-011 status=active priority=P1 type=feature -->
### TI-REQ-011: Restore role-neutral warm standby after every committed promotion

#### User Story

Unify planned and automatic VM ownership transfer around typed, durable intent, then automatically restore the exact non-owner Compute as a guarded warm standby after a terminally committed promotion. Constraints: Preserve the public `failover vm`, `failback vm`, and `apply` commands, both role-bound transfer-request schemas, deployment lifecycle v4, controller checkpoint v5 under REQ-033, strict former-owner `Stopped` fencing, and the single canonical allocation/route/forwarding cutover engine. Replace heartbeat v1 with the clean-slate epoch-bound protocol v2 required by REQ-008 and reject mixed versions. Automatic owner-loss takeover is role-neutral, but never moves a healthy owner merely to restore configured-role preference. Rearm is enabled whenever explicit VM HA is enabled, has no YAML setting, is independently inhibitable, and is the only Compute-start writer. Private transfer lineage, promotion, rearm, standby, and mTLS records are strict and separately versioned. Non-goals: Keeping the former owner running during allocation transfer, proactive or preference-driven automatic return to the configured active, changing detection or repair windows, adding active-active behavior, granting the rearm service stop/allocation/route/firewall/forwarding authority, inferring promotion from cloud topology, exposing resource identities, or adding a metrics exporter.

#### Acceptance Criteria

- Controller admission resolves exactly one `planned-failover`, `planned-failback`, or `automatic-failover` intent with trigger-specific request validation. Planned intents remain configured-role-bound. Automatic admission is role-neutral: whichever healthy exact non-owner detects that the current exact owner is stale or stopped may become the candidate after the unchanged suspicion, parity, readiness, and fencing gates. Automatic suspicion remains cancellable before the first accepted external effect; afterward the exact former-owner and candidate lineage is sticky until terminal recovery even if the initiating suspicion disappears. Repeating the same planned command after that first effect may reattach only by reusing the exact identity-valid request that predates and matches the same typed lineage; it never republishes the request or changes its fingerprint. Request publication and transfer-effect dispatch share the VM-HA writer lock, and dispatch revalidates the observed typed intent and effect-started state under that lock; a change after the controller decision skips the stale dispatch and forces a fresh observation before checkpoint replay. A missing or later request, an opposite or automatic intent, or invalid, stale, or foreign lineage evidence remains fail-closed.
- Every transfer uses the unchanged ordered engine: stop former owner, detach its shared alias, attach the candidate, authoritatively reread exact ownership, reconcile routes, and enable forwarding. Existing checkpoint, pending-action, and transfer-continuity evidence remain execution authority.
- Every controller and rearm Compute mutation keeps the complete internal action operation ID as checkpoint and accepted-operation identity, but the sole Nebius SDK metadata boundary must encode it as a provider-valid idempotency key. An already valid `[A-Za-z0-9-]+` ID remains unchanged; an ID containing any other character becomes the deterministic lowercase SHA-256 hex digest of the complete UTF-8 ID. The same logical action therefore retains one replay-stable provider key without weakening or rewriting durable controller identity, and no idempotency header is added when no action operation ID exists.
- A promotion receipt becomes durable only after exact candidate ownership, route receipt, active forwarding, matching transfer-request consumption when applicable, no pending effect, and no apply lock are all durable. Rearm never infers terminal promotion from topology alone.
- An independent systemd rearm service runs on both members without becoming a `Requires=` dependency of the safety controller. It acts only on the exact stable owner with a matching promotion receipt and has read/start capability only. Before its synchronous idempotent Compute-start call, it durably publishes the receipt-bound `starting` checkpoint and status so observers remain truthful while the provider operation is in flight; crash replay retains the same logical operation identity.
- The rearm service submits at most one idempotent logical start for each promotion receipt and stopped-resource revision, resumes an accepted cloud operation after crash, prevents retry storms, and adopts an already-running alias-free target without mutation. Unknown, stopping, error, ownership drift, apply/removal activity, ambiguous operations, corrupt evidence, or service inhibition block safely.
- Repeating planned failover or failback when the requested role is already the exact healthy owner succeeds as an explicit identity-free no-op, writes no transfer request, and leaves forwarding unchanged. An unhealthy or ambiguous same-owner observation fails without mutation.
- A recognized temporary SSH transport failure during the read-only same-owner status check is unavailable evidence, not unhealthy evidence. Retry the complete member read within the original preparation deadline, rechecking unchanged configuration/lifecycle authority and exact cloud ownership. Authentication, host-key, malformed, foreign, contradictory and unhealthy evidence remain immediate failures. Never retry a mutating agent request; deadline expiry reports an unverified no-op and status/retry guidance without publishing a transfer request.
- Planned failover and failback are two-milestone synchronous operator workflows: safely committed service cutover, then restored VM redundancy. Preparation, request-to-cutover observation, and post-cutover redundancy restoration receive independent fixed internal budgets of 300, 600, and 300 seconds respectively; time consumed by an earlier phase never reduces a later phase's budget, no observation or progress transition resets or extends a deadline, and every human progress and success line retains one monotonic total elapsed time from command start. Both commands expose one optional `--output-format text|json` selector whose default is `text`; invalid values fail during CLI parsing before authentication or any product effect. For a real transfer, default text mode suppresses the request record, emits the exact role-specific start message plus phase-labelled bounded elapsed-time progress to stderr, and does not print its terminal success message until both milestones are independently proven. TI-REQ-013 refines progress to exact lineage-bound phases when current evidence is available; otherwise it preserves `<Operation> in progress: <elapsed>s elapsed, cutting over...` before cutover and uses independently observed rearm and Compute state to report `starting former owner as standby...` or `waiting for standby readiness...` after cutover, with `restoring standby...` only when no more specific current restoration evidence is available. When the current exact transfer record reports `effect-failed` for the same operation that the controller checkpoint still owns as pending, the CLI reports that forwarding remains fenced and continues its existing bounded wait while the controller retries that durable operation; the CLI never submits the retry, restarts a service, invokes rearm, or treats progress as transfer authority. Missing, malformed, foreign-lineage, stale-boot, or pending-operation-mismatched retry evidence fails immediately with identity-free status and controller-journal guidance. If the exact controller retry remains pending through the cutover deadline, the command exits nonzero with its safe phase and the same guidance. An already-owner no-op in default text mode emits exactly `Failover not needed: the passive VM already owns the gateway.` or `Failback not needed: the active VM already owns the gateway.` to stderr and submits no request. Explicit `--output-format json` is the automation migration path and preserves the former sorted request or already-owner record bytes on stdout, including the request record when later observation fails; human start, progress, success, and failure output remains on stderr. Cutover requires a newly committed exact promotion receipt that proves the former Compute owner was `Stopped` and alias-free before transfer, plus fresh active status and cloud evidence that admit the former member already being automatically rearmed; the candidate exclusively owns the shared allocation, route reconciliation matches the current generation and ownership epoch, forwarding is active only on that owner, and no apply lock or controller effect is pending. Redundancy restoration then requires the former owner to be `Running` and alias-free, the current owner to report terminal `running` rearm with `redundancy_ready`, the returned member to report fresh guarded standby readiness, and a final stable agent/cloud reread. `failover vm` names the configured passive target and ends with `Failover to the passive VM is done successfully in <elapsed>s.`; `failback vm` names the configured active target and uses the corresponding active-VM text. A cutover timeout exits nonzero without a success message. A post-cutover restoration timeout or blocked rearm also exits nonzero, but explicitly reports cutover elapsed time, restoration elapsed time, and total elapsed time, states that standby restoration did not finish, and names `apply` as the supported retry. Request schemas, controller behavior, exit status, and all fencing and terminal redundancy gates remain unchanged.
- Read-only terminal agent timeouts, transient SSH/status failures, and typed
  retryable or ambiguous cloud-read failures are observation loss only: the
  CLI retries them inside the current cutover or restoration phase deadline
  without republishing a request or driving any controller, rearm, cloud,
  route, or forwarding effect. Permanent or malformed agent/cloud evidence and
  unexplained well-formed terminal drift still fail immediately. A validated
  target record may instead continue the bounded cutover observation when it
  proves the submitted request fingerprint, current runtime and member
  identities, a non-committed promotion, no apply lock, and only the closed
  controller-owned ownership-reproof path: candidate self-fencing, passive
  re-entry, detach-for-reproof, attach, ownership confirmation, tunnel
  preparation when required, route reconciliation, or forwarding enablement.
  During the exact candidate-local pending self-fence, the current guard may
  already report blocked while the cached action is still pending. Both active
  and blocked guard observations remain bounded waiting states, never success.
  That evidence authorizes observation only; it cannot complete the transfer,
  drive an effect, or change the fixed deadline. A terminal-looking agent read
  followed by cloud or final-agent disagreement continues only when one fresh
  validated target read proves that exact reproof path. If exact reproof is
  still the latest blocker through the cutover deadline, the command reports
  that cutover is not yet verified and may still be completing instead of
  claiming an operation failure. If the latest blocking
  observation remains unavailable through the cutover deadline, the command
  exits nonzero and reports that the outcome is not yet verified and that the
  controller may still be completing the transfer; after proven cutover it
  instead reports that standby restoration is not yet verified and may still
  be continuing in the background. Neither path exposes the underlying
  exception, claims product failure, or emits success, and an observation that
  completes after its phase deadline cannot authorize a cutover or
  terminal-success line.
- An explicit rearm retry request authorizes at most one logical start attempt. Its exact request identity is durably consumed before the cloud call; service restart may resume only the same accepted operation, while a definite failure requires a new request. A retained accepted-operation journal is cleared only after exact operation-status success, including when it belongs to the matching checkpoint from an earlier promotion; foreign, unbound, failed, or unavailable operation evidence remains blocked.
- Rearm, retry submission, apply-lock installation and removal, and VM-HA removal inhibition share one writer lock. The enabled marker and apply lock are rechecked immediately before Compute start. Removal installs and proves the same exact-operation gate on both members, stops both mutation services everywhere before any deactivation, checkpoints that barrier for crash-safe deactivation-only replay, retains the stable root-only lock inode and state directory, and clears every other rearm state entry while still holding that lock.
- Public `apply` delegates role-neutral restoration to the internal rearm engine, which submits an explicit retry request for whichever exact member is currently the non-owner and never starts Compute directly. Planned failover and failback share one preparation path that requests rearm for a stopped target, observes a starting target, waits for fresh `standby_ready` when running, then reproves ownership and readiness immediately before submitting the unchanged role-bound transfer request.
- Rearm is not a general setup reconciler. Missing SSH trust, stale or mismatched deployed generation, local route-hygiene drift on an already-running member, inexact cloud route authority, allocation drift, firewall drift, or forwarding drift fails outside its start-only authority and must be reconciled through the owning setup or apply workflow.
- Planned preparation uses one bounded deadline across Compute startup, pinned SSH, and repeated same-target standby-status reads. Valid not-yet-ready evidence may converge; malformed, mixed-identity, generation, digest, owner, or alias evidence fails immediately. The final request follows a fresh cloud reread and target-readiness reread.
- Preparation and remote-agent failures cross one closed public-command boundary. Text and JSON invocations emit one bounded identity-free stderr diagnostic without raw SSH, provider, remote-process, traceback, token, or local-variable content; JSON stdout remains empty before request publication and retains only the already-published stable request record after publication.
- Fresh `standby_ready` evidence binds the current boot guard, exact generation and required digests, passive data plane, running non-owner and alias-free state, route/XFRM readiness, and absence of apply locks or pending effects. Mixed-version, stale, malformed, or identity-drifting evidence fails closed.
- Heartbeat v2 preserves the existing health and `promotion_ready` semantics while adding the authenticated mTLS epoch. `promotion_ready` still represents either an exact active owner with active data plane or an exact alias-free non-owner with passive data plane, both with current service and route readiness; automatic promotion retains its independent readiness and fencing gates.
- Operator status integrates `redundancy_ready`, standby readiness reasons, rearm phase, inhibition or failure reason, and preparation, cutover, and redundancy-restoration durations into one concise VM-HA section without changing existing status meanings or revealing cloud resource identities. The controller and cold-start guard units retain writable current-boot runtime state through controller `ExecStopPost`, and VM-HA service ordering must remain acyclic while still starting the guard and controller before FRR can advertise routes.
- Automatic owner-loss takeover works in either ownership direction and retains heartbeat failure, bounded local repair, suspicion expiry, parity/readiness, and fencing admission. It never transfers away from a healthy current owner. Planned failback remains the only preference-driven ownership return to the configured active.
- The last accepted mTLS-authenticated peer heartbeat is persisted with a checksum and is valid after controller-process restart only when the durable anti-replay boundary still covers its exact peer boot and sequence. Restarted controllers may use that record as stale generation/digest parity evidence, but never as fresh peer liveness, health, readiness, or cancellation evidence. Missing, corrupt, wrong-peer, retired-boot, or replay-inconsistent records fail closed before transfer.
- TI-REQ-017 refines post-promotion restoration: when the cluster-wide policy is
  committed enabled, every planned or automatic transfer must capture exact
  replay-protected agreement before its first effect and carry a single-use
  authorization through committed cutover, Compute start, and fresh standby
  readiness. A stopped former owner's expired heartbeat after cutover cannot
  invalidate that exact authorization.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run unit and composed tests for trigger-role confusion, pre-effect cancellation, post-effect stickiness, exact same-request reattachment without republication, request-versus-first-effect serialization, all transfer crash points, promotion-receipt ordering, both ownership directions, synchronous terminal waiting, exact default-text stderr progress and elapsed-time output with empty stdout, exact no-op sentences, explicit-JSON request/failure/no-op byte parity, invalid-format pre-effect rejection, timeout and cloud/status drift, direct/automatic rearm concurrency, one-writer serialization, idempotency, accepted-operation replay, owner drift, transitional/error/flapping state, explicit retry, inhibition, corrupt state, apply/removal races, service isolation, mixed-version fail-closed behavior, deployment-only checkpoint v1-v4 conversion under REQ-033, packaging, and rollback with the rearm unit stopped. Follow with Ruff, mypy, full unit/integration, CLI/help, systemd, wheel, and changed-scope alignment gates.
- Cover one-shot and persistent terminal observation loss at every cutover and
  restoration agent/cloud read, permanent evidence and well-formed drift
  counterexamples, JSON stdout stability, redaction, and post-read deadline
  crossing without deadline reset, duplicate request, CLI-side effect, or
  false success.
- Prove provider-valid deterministic idempotency-key encoding for every stop,
  start, alias-attach, and alias-detach mutation, including accepted-operation
  replay, while the original action ID remains the durable journal identity.
- Cover exact current-lineage `effect-failed` plus same-pending-operation recovery through retry, committed cutover, and standby restoration. Counterexamples must prove that absent, malformed, foreign-request, stale, or pending-operation-mismatched progress cannot extend the wait; all paths remain deadline-bounded and identity-free.
- Live acceptance remains a separately authorized non-production workflow with at least three clean trials each for planned failover plus rearm, warm failback plus rearm, automatic failover plus rearm, repair success without transfer, and repair exhaustion followed by transfer. Probe bidirectionally at 5 Hz; recovery is five consecutive successes in the slower direction and loss is the exact missing sequence count. Report preparation, detection/repair, common cutover, total recovery, and redundancy-restoration separately. Under the same fixture, planned failover and warm failback median common-cutover time and directional loss, and automatic post-admission cutover, must remain within 20 percent; rearm traffic uses REQ-023's strictly-below-1% measured loss per direction, with no change to the serving owner, forwarding state, managed routes, or allocation ownership. Preserve complete phase observations and original failed verdicts; a measured loss pass does not establish its cause.
- Implementation evidence on 2026-08-27: exact same-request reattachment reuses the unchanged original fingerprint, while request publication and effect dispatch serialize through the existing writer lock. Focused negative control reproduced stale post-decision dispatch for planned failback and failover before the intent recheck was added, then passed for both directions. The complete 1,715-test unit suite, 83-test integration suite, Ruff, mypy, CLI help, and scoped diff-integrity checks passed. Whole-file formatter and Markdown checks retain unrelated pre-existing drift outside the added lines. Installed-package parity, deployment, and a clean live failback replay remain separately authorized and unverified.
- Implementation evidence on 2026-08-27: sanitized live status and a bounded
  controller-journal sample proved an automatic failover retained its pending
  `stop-former-owner` action while Nebius rejected the colon-delimited action
  ID as an idempotency key on every retry. The common SDK metadata boundary now
  deterministically encodes provider-invalid IDs while the durable action and
  accepted-operation journal identity remain unchanged. Focused stop, start,
  alias attach/detach, and replay tests passed along with all 1,722 unit tests,
  83 integration tests, Ruff, mypy, changed-scope security review, and diff
  integrity. Deployment and a clean live controller recovery remain separately
  authorized and unverified.
- Implementation evidence on 2026-08-24: Ruff, mypy, 1,474 unit tests,
  70 integration tests, CLI help, wheel build, changed-scope documentation,
  security, alignment, and diff-integrity gates passed. One clean planned static
  failover completed cutover in 216.5 seconds and terminal redundancy
  restoration in 271.9 seconds total; one clean planned static failback
  completed those milestones in 207.1 and 261.4 seconds. Independent status
  after each trial proved both Computes and required services running, exact
  single allocation ownership, one forwarding/tunnel owner, one alias-free
  guarded tunnel-cold standby, healthy routes, terminal rearm, and ready
  redundancy without manual VM start or recovery. Two earlier observer-invalid
  trials exposed and then drove repairs for a missing canonical controller
  state, stale prior-receipt rearm projection, and incomplete terminal runtime
  binding; they are excluded from clean acceptance evidence. The full
  three-trial-per-scenario live matrix remains outstanding.
- Additional implementation evidence on 2026-08-24: 1,507 unit tests, 70
  integration tests, full mypy, Ruff, and exact-wheel packaging passed after
  independent preparation/cutover/restoration budgets, restoration phase
  projection, pre-call rearm status durability, controller runtime-directory
  ownership, and acyclic service ordering were implemented. On the retained
  non-production static fixture, clean failover completed cutover in 213.8
  seconds and full redundancy in 270.1 seconds; clean failback completed those
  milestones in 210.7 and 261.2 seconds. Both commands displayed all strict
  cutover phases plus `starting former owner as standby` and `waiting for
  standby readiness`. Independent final status proved two running healthy
  members, exact active/standby readiness, healthy routes, and ready
  redundancy. `systemd-analyze verify` passed on both members after each exact
  wheel deployment and stop/start cycle, and current-boot controller/FRR
  journals contained none of the prior ordering-cycle, missing-runtime, or
  read-only-runtime errors. The full repeated acceptance matrix remains
  outstanding.
- Additional implementation evidence on 2026-08-24: 1,513 unit tests, 77
  integration tests, 362 focused VM-HA tests, full-source mypy, targeted Ruff,
  wheel packaging, and diff-integrity gates passed after role-neutral
  automatic admission and replay-covered peer-heartbeat persistence were
  added. On the retained static test fixture, a configured-passive current
  owner became unreachable; the configured-active survivor completed the
  canonical automatic stop, detach, attach, ownership-confirmation, tunnel,
  route, and forwarding sequence in 171.8 seconds from its first accepted
  effect, then automatically restarted the former owner. Final independent
  status proved two running healthy members, exact single allocation
  ownership, one forwarding/IPsec owner, one alias-free guarded standby,
  healthy routes, terminal rearm, and ready redundancy. Incident recovery and
  the failed external stop request are excluded from traffic-loss evidence;
  the optional observer VM was not accessible with the available pinned SSH
  identities, so no workload-traffic acceptance claim is made.
- Additional implementation evidence on 2026-08-25: a focused deterministic
  regression proved one exact current-request controller effect failure can
  remain fenced, retry the same durable pending operation, complete cutover,
  and restore standby redundancy without CLI-side mutation. Foreign request,
  mismatched pending operation, mislabeled operation action, absent progress,
  and bounded-timeout counterexamples remained fail-closed. Ruff, full mypy,
  1,548 unit tests, 78 integration tests, and the wheel build passed. The
  installed CLI/agent pair and a clean live replay were not changed or
  validated in this source-only repair.

#### Test Method

- Run unit and composed tests for trigger-role confusion, pre-effect cancellation, post-effect stickiness, exact same-request reattachment without republication, request-versus-first-effect serialization, all transfer crash points, promotion-receipt ordering, both ownership directions, synchronous terminal waiting, exact default-text stderr progress and elapsed-time output with empty stdout, exact no-op sentences, explicit-JSON request/failure/no-op byte parity, invalid-format pre-effect rejection, timeout and cloud/status drift, direct/automatic rearm concurrency, one-writer serialization, idempotency, accepted-operation replay, owner drift, transitional/error/flapping state, explicit retry, inhibition, corrupt state, apply/removal races, service isolation, mixed-version fail-closed behavior, deployment-only checkpoint v1-v4 conversion under REQ-033, packaging, and rollback with the rearm unit stopped. Follow with Ruff, mypy, full unit/integration, CLI/help, systemd, wheel, and changed-scope alignment gates.
- Cover one-shot and persistent terminal observation loss at every cutover and
  restoration agent/cloud read, permanent evidence and well-formed drift
  counterexamples, JSON stdout stability, redaction, and post-read deadline
  crossing without deadline reset, duplicate request, CLI-side effect, or
  false success.
- Prove provider-valid deterministic idempotency-key encoding for every stop,
  start, alias-attach, and alias-detach mutation, including accepted-operation
  replay, while the original action ID remains the durable journal identity.
- Cover exact current-lineage `effect-failed` plus same-pending-operation recovery through retry, committed cutover, and standby restoration. Counterexamples must prove that absent, malformed, foreign-request, stale, or pending-operation-mismatched progress cannot extend the wait; all paths remain deadline-bounded and identity-free.
- Live acceptance remains a separately authorized non-production workflow with at least three clean trials each for planned failover plus rearm, warm failback plus rearm, automatic failover plus rearm, repair success without transfer, and repair exhaustion followed by transfer. Probe bidirectionally at 5 Hz; recovery is five consecutive successes in the slower direction and loss is the exact missing sequence count. Report preparation, detection/repair, common cutover, total recovery, and redundancy-restoration separately. Under the same fixture, planned failover and warm failback median common-cutover time and directional loss, and automatic post-admission cutover, must remain within 20 percent; rearm traffic uses REQ-023's strictly-below-1% measured loss per direction, with no change to the serving owner, forwarding state, managed routes, or allocation ownership. Preserve complete phase observations and original failed verdicts; a measured loss pass does not establish its cause.
- Implementation evidence on 2026-08-27: exact same-request reattachment reuses the unchanged original fingerprint, while request publication and effect dispatch serialize through the existing writer lock. Focused negative control reproduced stale post-decision dispatch for planned failback and failover before the intent recheck was added, then passed for both directions. The complete 1,715-test unit suite, 83-test integration suite, Ruff, mypy, CLI help, and scoped diff-integrity checks passed. Whole-file formatter and Markdown checks retain unrelated pre-existing drift outside the added lines. Installed-package parity, deployment, and a clean live failback replay remain separately authorized and unverified.
- Implementation evidence on 2026-08-27: sanitized live status and a bounded
  controller-journal sample proved an automatic failover retained its pending
  `stop-former-owner` action while Nebius rejected the colon-delimited action
  ID as an idempotency key on every retry. The common SDK metadata boundary now
  deterministically encodes provider-invalid IDs while the durable action and
  accepted-operation journal identity remain unchanged. Focused stop, start,
  alias attach/detach, and replay tests passed along with all 1,722 unit tests,
  83 integration tests, Ruff, mypy, changed-scope security review, and diff
  integrity. Deployment and a clean live controller recovery remain separately
  authorized and unverified.
- Implementation evidence on 2026-08-24: Ruff, mypy, 1,474 unit tests,
  70 integration tests, CLI help, wheel build, changed-scope documentation,
  security, alignment, and diff-integrity gates passed. One clean planned static
  failover completed cutover in 216.5 seconds and terminal redundancy
  restoration in 271.9 seconds total; one clean planned static failback
  completed those milestones in 207.1 and 261.4 seconds. Independent status
  after each trial proved both Computes and required services running, exact
  single allocation ownership, one forwarding/tunnel owner, one alias-free
  guarded tunnel-cold standby, healthy routes, terminal rearm, and ready
  redundancy without manual VM start or recovery. Two earlier observer-invalid
  trials exposed and then drove repairs for a missing canonical controller
  state, stale prior-receipt rearm projection, and incomplete terminal runtime
  binding; they are excluded from clean acceptance evidence. The full
  three-trial-per-scenario live matrix remains outstanding.
- Additional implementation evidence on 2026-08-24: 1,507 unit tests, 70
  integration tests, full mypy, Ruff, and exact-wheel packaging passed after
  independent preparation/cutover/restoration budgets, restoration phase
  projection, pre-call rearm status durability, controller runtime-directory
  ownership, and acyclic service ordering were implemented. On the retained
  non-production static fixture, clean failover completed cutover in 213.8
  seconds and full redundancy in 270.1 seconds; clean failback completed those
  milestones in 210.7 and 261.2 seconds. Both commands displayed all strict
  cutover phases plus `starting former owner as standby` and `waiting for
  standby readiness`. Independent final status proved two running healthy
  members, exact active/standby readiness, healthy routes, and ready
  redundancy. `systemd-analyze verify` passed on both members after each exact
  wheel deployment and stop/start cycle, and current-boot controller/FRR
  journals contained none of the prior ordering-cycle, missing-runtime, or
  read-only-runtime errors. The full repeated acceptance matrix remains
  outstanding.
- Additional implementation evidence on 2026-08-24: 1,513 unit tests, 77
  integration tests, 362 focused VM-HA tests, full-source mypy, targeted Ruff,
  wheel packaging, and diff-integrity gates passed after role-neutral
  automatic admission and replay-covered peer-heartbeat persistence were
  added. On the retained static test fixture, a configured-passive current
  owner became unreachable; the configured-active survivor completed the
  canonical automatic stop, detach, attach, ownership-confirmation, tunnel,
  route, and forwarding sequence in 171.8 seconds from its first accepted
  effect, then automatically restarted the former owner. Final independent
  status proved two running healthy members, exact single allocation
  ownership, one forwarding/IPsec owner, one alias-free guarded standby,
  healthy routes, terminal rearm, and ready redundancy. Incident recovery and
  the failed external stop request are excluded from traffic-loss evidence;
  the optional observer VM was not accessible with the available pinned SSH
  identities, so no workload-traffic acceptance claim is made.
- Additional implementation evidence on 2026-08-25: a focused deterministic
  regression proved one exact current-request controller effect failure can
  remain fenced, retry the same durable pending operation, complete cutover,
  and restore standby redundancy without CLI-side mutation. Foreign request,
  mismatched pending operation, mislabeled operation action, absent progress,
  and bounded-timeout counterexamples remained fail-closed. Ruff, full mypy,
  1,548 unit tests, 78 integration tests, and the wheel build passed. The
  installed CLI/agent pair and a clean live replay were not changed or
  validated in this source-only repair.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-011 -->

<!-- REQUIREMENT: TI-REQ-012 status=active priority=P1 type=feature -->
### TI-REQ-012: Isolate and live-validate GCP Classic static VM HA

#### User Story

Support and independently validate a static-only two-node VM-HA deployment against an isolated GCP Classic VPN fixture without sharing gateway members, cluster identity, peer resources, routes, or configuration with the BGP deployment. Constraints: Preserve existing non-HA static behavior, BGP VM-HA warm-tunnel behavior, supported mixed-connection configuration, public commands, and record formats. The static-only VM-HA standby is Compute-warm but tunnel-cold because GCP considers a Classic tunnel usable whenever its IKE SA is established. Only the exact forwarding owner may keep the Classic IKE SA established. Every static promotion must retain former-Compute-`Stopped`, shared-allocation transfer and reread, route, and forwarding gates; candidate tunnel activation occurs only after exact ownership confirmation and while forwarding remains fenced. Do not place GCP credentials or a GCP route writer on gateway VMs. Keep PSKs and cloud identities out of committed files and public evidence; an ignored, regular, non-symlink, mode-`0600` operator config may hold literal PSKs for an explicitly requested rotation. Non-goals: Hybrid BGP/static live validation, changing the validity of existing mixed-mode configs, GCP route mutation from a Nebius gateway, proactive preference-based automatic VM ownership failback, active-active or ECMP forwarding, treating fixture recovery as product proof, production validation, deleting the retained gateway/address/forwarding-rule fixture, or rotating tunnels implicitly during ordinary idempotent apply.

#### Acceptance Criteria

- `nebius-gcp-ha-new-vpn.config.yaml` resolves only BGP connections. A separate ignored mode-`0600` `nebius-gcp-classic-vpn.config.yaml` resolves only static connections, may retain its two PSKs as literal values rather than environment references, and uses a distinct Nebius gateway name, VM-HA cluster and members, subnet/allocation identities, public addresses, and GCP resource names.
- A dedicated Classic helper plans, previews, applies, and reports two one-to-one GCP Classic gateway/tunnel paths plus explicit static routes without a Cloud Router, BGP peer, or HA VPN gateway. Ordinary apply remains idempotent and non-deleting. An explicit `--psk-source-config` opens one private mode-`0600` VPNGW YAML through a no-follow file descriptor, proves that the opened inode is the inspected regular file, reads exactly the two planned named tunnel PSKs without printing them, and topology-binds the helper plan to that config's enabled two-member VM-HA declaration, GCP/static connection identity, local and remote prefixes, member public endpoints, tunnel-to-member bindings, inner links, and observed GCP peer addresses before rotation. Explicit `--rotate-existing-tunnels` is required before any compatible existing tunnel is recreated.
- Rotation validates both replacement PSKs and requires every retained address, target gateway, and forwarding rule to be present and compatible before the first mutation; only planned tunnels and routes may be absent as retry state. It requires a successful explicit static VM-HA peer-rotation preparation, re-reads and identity-binds the exact graph immediately after operator confirmation, deletes only the planned static routes and planned existing tunnels, recreates both tunnels before restoring any route, and preserves the retained infrastructure. Any failure after mutation begins, including deletion or final authoritative verification failure, removes every observed planned route and refuses a retryable result unless their absence is proven, so no newly routed one-path graph is exposed.
- The GCP Classic workflow invokes the provider-neutral `apply --prepare-vm-ha-peer-rotation` checkpoint from REQ-014 with its explicit local static-only config. The checkpoint performs normal bootstrap, staging, exact-generation lock, declared-owner adoption, and activation work; verifies both members passively fenced under the exact locks; and exits before releasing the owner lock or attempting tunnel, route, or forwarding convergence. This fixture remains static-only even though the core checkpoint also admits other supported vendors and routing modes. Ordinary `apply` retains its existing behavior and is the only supported continuation after peer recreation: it re-establishes the exact locks, releases only the current-owner lock, and requires current-owner IKE/XFRM readiness plus the exact route receipt before forwarding.
- A static-only passive member keeps forwarding disabled, preserves generation and passive materialization evidence, and has no established IKE SA or XFRM path. That tunnel-cold state is promotable only for the static-only contract and is reported distinctly from BGP warm-tunnel readiness.
- Static promotion preserves the canonical stop, detach, attach, and ownership-confirmation chain, then performs one checkpointed candidate-tunnel preparation effect while forwarding is disabled. Route reconciliation requires fresh established-IKE, XFRM, and static-prefix readiness; forwarding still occurs only after the exact current route receipt.
- Automatic rearm starts or adopts the exact non-owner Compute without re-establishing its Classic tunnel. Planned failover, planned failback, and automatic failover therefore leave exactly one established Classic tunnel aligned with the current forwarding owner.
- Clean live trials independently prove initial steady state, planned failover plus rearm, planned failback plus rearm, and automatic failover plus rearm. Each trial verifies former owner `Stopped` before transfer, exact allocation ownership before tunnel preparation, current-owner-only IKE, route receipt before forwarding, GCP selected next hop, unchanged BGP fixture state, and bidirectional workload recovery.
- Any out-of-band GCP route/tunnel repair or Nebius ownership intervention marks that trial intervened. Recovery is performed separately and the affected criterion is replayed from a newly proven checkpoint.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run static-only schema/config goldens, controller crash and effect-order tests, tunnel-cold passive/rearm tests, strongSwan activation and fencing tests, fake-`gcloud` Classic helper tests, CLI/status/help, Ruff, mypy, full unit/integration, packaging, security, and changed-scope alignment gates. Follow with the separately authorized clean non-production trials and independent cloud, host, route, tunnel, and traffic postconditions.
- The explicit rotation path is implemented and covered offline by focused fake-`gcloud` tests for retained-resource admission, private-config VM-HA/topology binding, post-confirmation resource-identity drift, every mutation-phase cleanup boundary, and retry convergence, plus Ruff, mypy, Bash and ShellCheck validation, changed-document Markdown validation, canonical spec validation, and diff-integrity checks. The retained private Classic config contains two distinct literal replacement PSKs, no PSK environment references, and remains mode `0600`.
- An explicitly authorized isolated recovery run completed the new preparation checkpoint, the two-tunnel peer recreation, and the ordinary apply continuation. Independent verification proved exact installed-source parity on both members, one unlocked active owner with current route receipt and established XFRM state, one unlocked tunnel-cold passive member with zero XFRM state, healthy services and routing, and five bidirectional workload probes whose ten packet increments appeared only on the owner. This recovery lineage is not evidence for the still-required clean failover/failback trials. The post-confirmation and injected-failure hardening is offline-proven only; independent inventory also found older route records outside the helper's planned names, and their cleanup was not authorized or performed.

#### Test Method

- Run static-only schema/config goldens, controller crash and effect-order tests, tunnel-cold passive/rearm tests, strongSwan activation and fencing tests, fake-`gcloud` Classic helper tests, CLI/status/help, Ruff, mypy, full unit/integration, packaging, security, and changed-scope alignment gates. Follow with the separately authorized clean non-production trials and independent cloud, host, route, tunnel, and traffic postconditions.
- The explicit rotation path is implemented and covered offline by focused fake-`gcloud` tests for retained-resource admission, private-config VM-HA/topology binding, post-confirmation resource-identity drift, every mutation-phase cleanup boundary, and retry convergence, plus Ruff, mypy, Bash and ShellCheck validation, changed-document Markdown validation, canonical spec validation, and diff-integrity checks. The retained private Classic config contains two distinct literal replacement PSKs, no PSK environment references, and remains mode `0600`.
- An explicitly authorized isolated recovery run completed the new preparation checkpoint, the two-tunnel peer recreation, and the ordinary apply continuation. Independent verification proved exact installed-source parity on both members, one unlocked active owner with current route receipt and established XFRM state, one unlocked tunnel-cold passive member with zero XFRM state, healthy services and routing, and five bidirectional workload probes whose ten packet increments appeared only on the owner. This recovery lineage is not evidence for the still-required clean failover/failback trials. The post-confirmation and injected-failure hardening is offline-proven only; independent inventory also found older route records outside the helper's planned names, and their cleanup was not authorized or performed.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-012 -->

<!-- REQUIREMENT: TI-REQ-013 status=active priority=P1 type=feature -->
### TI-REQ-013: Make planned VM transfer phases and traffic recovery observable

#### User Story

Report the current safety-critical phase during planned VM failover and failback, and provide an opt-in test-only workload probe that measures end-to-end recovery without participating in promotion authority. Constraints: Preserve the public commands, default text and explicit JSON output modes, sorted JSON record bytes, request schemas, exit behavior, monotonic total elapsed-time origin, fixed independent 300-second preparation, 600-second cutover, and 300-second restoration deadlines, controller checkpoint and transfer-lineage formats, strict former-owner `Stopped` fence, exact candidate allocation reread, owner-only static tunnel activation, route receipt, forwarding gate, and sole rearm Compute-start writer. Fine progress is private, additive, sanitized, bounded, and presentation-only. Exact current-request progress may corroborate a closed controller-owned ownership-reproof state only to keep the observer inside the already-fixed cutover window; it never extends that window or gains completion/effect authority. Missing, stale, malformed, or mixed-version progress falls back to the existing coarse cutover phase and cannot block, accelerate, replay, or complete a transfer; it does not suppress independently valid restoration phases. Test endpoints, credentials, host pins, and raw evidence are never product defaults or committed artifacts. Non-goals: Using ICMP as a health signal or forwarding gate, adding test-VM knowledge to the gateway product, enabling forwarding before authoritative tunnel and route readiness, prewarming the static standby tunnel, parallelizing stop/detach/attach, changing automatic failover policy, or claiming one-way diagnostic traffic as bidirectional live acceptance.

#### Acceptance Criteria

- The candidate controller publishes a strict private transfer-progress projection bound to the exact cluster, candidate and former member, generation and digests, allocation, controller boot, ownership incarnation, planned-request fingerprint, transfer-lineage first operation, and current action operation. It retains enough ordered transitions for a five-second CLI poller to observe short phases without becoming execution authority.
- An action becomes visible as attempting only after its pending checkpoint is durable and before its external effect begins. Completion is visible only after the existing authoritative postcondition clears that exact action. The projection contains closed phase and state values plus bounded timing and sanitized failure classification, never exception text, credentials, cloud payloads, or public resource details.
- Planned failover and failback render role-specific progress for stopping the current owner, unassigning the shared IP, assigning it to the candidate, confirming ownership, establishing the VPN when required, reconciling routes, enabling forwarding, starting the former owner as standby, and waiting for standby readiness. Each newly observed phase is emitted immediately and the current phase repeats approximately every five seconds using the existing monotonic total elapsed clock. Restoration phase selection is independent of whether exact cutover progress was ever available.
- Default text output keeps stdout empty. Explicit `--output-format json` preserves the existing request or no-op record bytes on stdout. Start, progress, cutover, partial-completion, failure, no-op, and terminal-success semantics remain on stderr and retain the existing terminal authority checks.
- An exact current-request ownership reproof after an apparent activation is
  rendered as continued bounded progress and cannot emit a cutover or terminal
  success milestone. Missing or foreign request/runtime binding, an unexpected
  blocked reason or pending action, an apply lock, malformed evidence, or any
  state outside the closed reproof path remains an immediate safe failure.
- A generic opt-in live-trial helper outside the installed product runtime can run a declared one-way workload probe while an operator invokes an exact existing failover or failback command separately. It requires a literal target, pinned known-hosts file, and explicit current-user-owned private identity with no group or other permissions; disables ambient SSH configuration, identities, proxies, password, and keyboard authentication; records source timestamps and the complete transmitted sequence domain; and reports timestamped unique replies, five-success recovery after the final loss, and exact missing sequences. It neither invokes nor reads the product command; trial analysis may correlate its timestamps with independently captured product phase, cutover, and redundancy-restoration output.
- Probe loss or recovery is diagnostic evidence only. The product command never reads it. SSH failure, missing terminal summary, malformed or localized output, send failure, incomplete sequence accounting, excessive timing uncertainty, or out-of-band recovery invalidates the trial instead of becoming packet loss or product success evidence.
- Latency changes are admitted only after at least five comparable before and after samples identify a dominant local delay and show a material improvement without weakening any safety or terminal postcondition. Provider long-running-operation time and genuine IKE establishment remain measured rather than bypassed.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run focused private-record, status-validation, action-order, crash-replay, phase-rendering, JSON-parity, mixed-version, independent phase-budget, timeout, rearm-start publication, systemd ordering/runtime-directory, and deterministic probe-parser tests. Follow with Ruff, mypy, full unit/integration, CLI/help, packaging, security, documentation, and changed-scope alignment gates.
- In the separately authorized non-production fixture, run clean planned failover and failback trials with the diagnostic probe active before CLI invocation. Independently verify Compute fencing, exclusive allocation ownership, owner-only IKE/XFRM, route receipt before forwarding, restored two-VM redundancy, and bidirectional workload recovery before making a live acceptance or optimization claim.
- Offline implementation evidence on 2026-08-24: strict request fingerprint, bounded progress transition, exact pending-checkpoint projection and terminal suppression, postcondition-observer ordering, role-specific immediate phase rendering, stale-evidence coarse fallback, JSON/text output, exact-identity SSH, and ping runtime-error rejection passed together with focused VM-HA controller/agent/CLI regressions, Ruff, and mypy. No live cloud, gateway, or traffic trial was run, so no latency reduction or live acceptance claim is made.

#### Test Method

- Run focused private-record, status-validation, action-order, crash-replay, phase-rendering, JSON-parity, mixed-version, independent phase-budget, timeout, rearm-start publication, systemd ordering/runtime-directory, and deterministic probe-parser tests. Follow with Ruff, mypy, full unit/integration, CLI/help, packaging, security, documentation, and changed-scope alignment gates.
- In the separately authorized non-production fixture, run clean planned failover and failback trials with the diagnostic probe active before CLI invocation. Independently verify Compute fencing, exclusive allocation ownership, owner-only IKE/XFRM, route receipt before forwarding, restored two-VM redundancy, and bidirectional workload recovery before making a live acceptance or optimization claim.
- Offline implementation evidence on 2026-08-24: strict request fingerprint, bounded progress transition, exact pending-checkpoint projection and terminal suppression, postcondition-observer ordering, role-specific immediate phase rendering, stale-evidence coarse fallback, JSON/text output, exact-identity SSH, and ping runtime-error rejection passed together with focused VM-HA controller/agent/CLI regressions, Ruff, and mypy. No live cloud, gateway, or traffic trial was run, so no latency reduction or live acceptance claim is made.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-013 -->

<!-- REQUIREMENT: TI-REQ-014 status=active priority=P1 type=feature -->
### TI-REQ-014: Bind VM-HA runtime credentials to one authenticated identity

#### User Story

Give every VM-HA gateway one product-managed renewable Nebius service-account credential source on the operator machine, install a separate protected copy on each member during apply, and prove that exact identity before apply and at every controller start. Constraints: Remove runtime credential paths from public YAML and both wizards without a legacy reader. Derive the operator path as `~/.config/nebius-vpngw/credentials/<project>/<gateway>/nebius-credentials.json`, displaying literal `~` but resolving the actual operator home with `Path.home()`. Derive the service-account/group name `<gateway>-vm-ha` and authorized-key name `<gateway>-vm-ha-runtime-key`, with deterministic bounded names when needed. VM-HA rejects `apply --sa`; ordinary gateways retain it. Keep credential bytes out of YAML, manifests, lifecycle records, status, logs, errors, and approval records; retain root-owned mode-`0600` immutable on-node bundles; use bounded SDK authentication and request timeouts; and do not weaken any stopped-owner, shared-allocation, route, or forwarding gate. Non-goals: Migrating to instance-attached service accounts, adding periodic identity probes after startup, automatic key rotation or account rebinding, deleting managed credentials or IAM state during destroy, provisioning credentials during either wizard, weakening IAM to accommodate drift, exposing identity or digest values in public status, or introducing a second runtime-auth path.

#### Acceptance Criteria

- `create-config` and ordinary-to-VM-HA conversion ask no credential question,
  create no credential directory/file, and perform no IAM/key provisioning.
  Their redacted summary contains one line showing the derived managed path.
- Pre-approval apply inspection is read-only. Its exact secret-free plan records
  `create` or `reuse`, project, deterministic resource names, display path,
  RSA-4096, RS256, and no expiry. Dry-run and declined approval have zero local
  credential or IAM effects.
- After approval, current generated Nebius SDK clients create or reuse exactly
  one product-labeled service account, same-name group, sole membership, one
  project `editor` permit, and one non-expiring RSA-4096/RS256 authorized key.
  Foreign or incomplete labels, identities, members, permits, keys, or key data
  fail closed; apply never deletes or silently adopts them.
- New enrollment atomically publishes one current-user-owned mode-`0600`
  credential file below owner-only managed directories. A protected pending
  private key and secret-free journal make crashes resumable against the same
  cloud public key. Missing, unpaired, unsafe, or mismatched resume state blocks
  without generating a replacement identity.
- Before lifecycle, cloud, SSH, or gateway mutation, apply reads the one managed
  source, obtains its service-account and authorized-key identifiers through
  the supported SDK credential reader, and performs a forced-renewal
  `SDK.whoami()` with finite timeouts. Both member projections must share the
  exact source, byte digest, service-account ID, authorized-key ID, and project.
- A provisioning, activating, or active cluster cannot silently change its
  bound account, key, or source digest. Missing or mismatched operator state
  blocks apply; there is no automatic repair, rotation, or rebinding.
- The service-account ID, authorized-key ID, canonical installed paths, and
  one shared credential digest are secret-free immutable inputs to the runtime
  binding, apply operation, staging receipts, and lifecycle resource bindings.
  Apply installs separate generation- and node-bound copies on both members;
  staging rereads the source and rejects digest or identity drift.
- After the current-boot guard and before cloud observation, route mutation, or
  forwarding admission, each controller proves `whoami()` against its exact
  installed bundle and immutable binding. Normal systemd startup may reuse only
  a recent current-boot, current-generation, node-, path-, and digest-bound
  secret-free attestation; direct controller start must perform the same proof.
- Missing, malformed, expired, unauthenticated, wrong-project, wrong-account,
  wrong-key, or drifted identity evidence keeps the node fenced, emits only a
  closed reason, exposes an additive identity-safe runtime status state, and
  relies on the existing service retry policy without cloud or forwarding
  effects. Destroy retains the local managed source and managed IAM resources.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run focused managed-enrollment, credential-reader, SDK-whoami,
  apply/lifecycle binding, staging-TOCTOU, startup-attestation, status,
  wizard/config, packaging, and composed VM-HA tests. A separately authorized
  non-production apply is required before claiming live IAM enrollment,
  two-member installation, or end-to-end health for this revised contract.

#### Test Method

- Run focused managed-enrollment, credential-reader, SDK-whoami,
  apply/lifecycle binding, staging-TOCTOU, startup-attestation, status,
  wizard/config, packaging, and composed VM-HA tests. A separately authorized
  non-production apply is required before claiming live IAM enrollment,
  two-member installation, or end-to-end health for this revised contract.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-014 -->

<!-- REQUIREMENT: TI-REQ-015 status=active priority=P1 type=feature -->
### TI-REQ-015: Provide one idempotent VM-HA lifecycle command

#### User Story

Add a top-level `apply` command that safely converges an ordinary single-VM gateway into managed warm-standby VM HA and repeatedly verifies or heals an existing VM-HA deployment through the product's authoritative conversion, apply, status, controller, and rearm boundaries. Constraints: Require an explicit local configuration file; preserve an ordinary source file and publish a deterministic separate VM-HA candidate; expose no separate setup or rearm command; keep failover and failback as separate explicit operations; never reset or duplicate the controller's one-attempt repair budget; never mutate IAM, SSH trust, peer-provider infrastructure, shared-allocation ownership, routes, or forwarding outside their existing owners; and require an exact digest-bound approval when the exact plan is destructive, may interrupt VPN traffic, or creates cloud resources. A plan may run without a second confirmation only when its typed impact explicitly proves no destructive change, no expected VPN traffic interruption, and no resource creation; missing or unknown impact fails closed to approval. Retain the existing exact non-owner rearm authority. The private VM-HA lifecycle and request formats are not yet customer-supported and may make one explicitly approved clean break to a single canonical format. REQ-015 owns the approved command and region-option break; YAML field names remain compatible. Non-goals: Exercising failover as a health check, claiming failover was tested from passive inspection, inventing missing credentials or trust, silently normalizing IAM or external peer resources, bypassing current stopped-owner/allocation/route/forwarding gates, adding an `ensure` subcommand, or removing the internal sole-start-writer rearm engine.

#### Acceptance Criteria

- `nebius-vpngw apply --local-config-file FILE` accepts an ordinary or explicit
  VM-HA configuration. Ordinary input is converted with the existing
  allowlisted semantics; the source is never overwritten, the default
  candidate name is deterministic, `--output` selects another destination,
  `--region` selects the Nebius region used by passive allocation preparation,
  and `--force` replaces only an exact safely classified candidate.
- A noninteractive or JSON invocation that needs conversion answers reports
  `action-required` without prompting or mutating. An exact existing candidate
  is reused, while conflicting, foreign, stale, ambiguous, or unsafe files
  fail closed.
- Interactive conversion completes configuration-resolution progress before
  entering the blocking wizard and never keeps an animated progress renderer
  active while waiting for terminal input. A separately confirmed passive-IP
  cloud preparation uses its own progress phase; cancellation or interruption
  before that confirmation performs no cloud or candidate-publication effect.
- Every exact material plan carries typed impact metadata that separately states
  whether it is destructive, whether VPN traffic may be interrupted, and
  whether it creates cloud resources, plus
  one concise operator-facing impact sentence. Apply-plan impact is digest-bound;
  the safe standby-policy impact is fixed by its closed policy kind and exact
  revalidation. Impact is never inferred by parsing effect names. The
  `artifact-standby-recovery` sentence states that VPN traffic may be briefly
  interrupted while the serving owner is upgraded and that no gateway VM or
  disk is deleted.
- An interactive text invocation prompts only when the exact plan requires
  approval. It displays the exact approval kind, digest, concise impact, and
  sanitized effect list, then asks once with a default-No `[y/N]`
  confirmation. Explicit `y` continues in the same invocation through the
  existing lock-bound digest revalidation; No performs no mutation, reports
  `operator-declined-approval`, and exits `3`. A plan explicitly classified as
  non-destructive with no expected VPN interruption and no resource creation
  skips the prompt and uses the same lock, exact replan, artifact verification,
  execution, and terminal health proof. `--approve`, `--dry-run`, JSON, and noninteractive invocations
  never prompt; JSON and noninteractive executions automatically run only that
  explicitly safe class and otherwise return the approval-required result.
- The command performs strict authoritative inspection, classifies the next
  product-owned action, executes at most one safe action at a time, and
  reinspects until healthy, blocked, failed, or exact operator approval/input
  is required. A bounded transition count and repeated-state detector prevent
  self-healing loops. When exact cloud authority proves that a non-owner still
  reports active forwarding, the continuously running controller remains the
  sole safety-fence owner. `apply` classifies the state as a controller
  transition, recognizes only its exact `blocked:disable-active` operation
  targeting that reporting non-owner, and observes bounded progress without
  prompting or executing apply, rearm,
  route, allocation, or direct forwarding effects. Traffic incorrectly using
  that non-owner may be interrupted by the safety fence; the authoritative
  owner is preserved. Repeated unchanged evidence stops with controller-journal
  guidance.
- A stopped exact non-owner is restored only through the existing sole-start-
  writer rearm engine. Existing controller repair or route reconciliation is
  observed rather than restarted. Missing credentials, pinned trust, IAM, or
  external peer inputs produce sanitized owner-specific guidance and no
  automatic mutation. For an authoritatively absent replacement member whose
  product-managed public pin has no matching managed private key, the exact
  `active-standby-replacement` plan includes a managed identity rotation and
  `apply --approve DIGEST` owns the checkpointed repair. If either SSH source
  is explicitly operator-owned or the managed predecessor is not exact, the
  command instead reports `replacement-ssh-identity-unavailable`, directs the
  operator to restore the matching key, and never classifies the condition as
  authentication failure.
- Agent-artifact approval requires one existing regular non-symlink project
  wheel whose metadata, package record, actual agent capability entry point,
  file identity, and digest agree. Planning artifact failures have zero effects.
  An artifact failure after execution begins states that convergence effects
  may have started and directs the next invocation to re-inspect and resume from
  durable checkpoints; it is never reported as authentication failure.
- Initial standby creation and interrupted provisioning resume through the
  existing apply transaction. For an already-active lifecycle, `apply` may
  replace exactly one authoritatively absent current non-owner after proving the
  other member is the stable shared-allocation owner. The exact cloud-missing
  member identity overrides any stale configured public IP and prevents an SSH
  probe of that absent member. It emits the closed
  `active-standby-replacement` creation plan. Interactive text asks one
  default-No confirmation and, on `y`, continues in the same invocation without
  displaying the digest; JSON, non-TTY, and dry-run output retain the exact
  digest and `--approve DIGEST` automation contract. The durable transaction
  first re-proves the frozen owner and detached retained allocations. When the
  absent member's original managed private SSH key is unavailable, the approval
  additionally binds the exact trust predecessor and permits one product-managed
  key rotation. The journal stages and binds the new key fingerprint and
  successor public-trust digests, publishes that trust, and re-resolves strict
  SSH before any cloud creation. It then installs a capability-gated,
  operation-bound transfer inhibition that keeps the serving owner's forwarding
  active during the cloud replacement effects while quiescing transfer/rearm
  writers. A live-peer-capable owner is not reinstalled or restarted: only the
  replacement standby is installed and activated, managed mTLS publishes its
  new Compute identity live, and the owner config is committed atomically
  without reload. An older owner selects a distinct combined approval that first
  upgrades and restarts its control services and truthfully reports possible
  brief VPN interruption. The transaction creates a configured-name Compute
  with a new deterministic cycle-qualified boot disk, reuses the retained
  primary and public allocations, and resumes the canonical passive-first apply.
  Accepted cloud-operation result IDs bind every same-name disk or Compute
  adopted after a lost acknowledgement. It never selects the target from
  configured role and never reads, adopts, reuses, or deletes an old disk. The
  old Compute and disk IDs remain private lifecycle audit evidence. Interrupted
  retries resume the same approved transaction without a second approval, and
  the owner's exact inhibition is released through a durable idempotent receipt
  only after both members pass terminal verification.
- Material plans expose one closed approval kind, exact effect summary, typed
  impact, and approval-required decision. Apply-plan digests bind the effective
  configuration, lifecycle state, authoritative cloud revisions, proposed
  effects, and impact metadata; the safe standby-policy impact is invariant for
  its closed kind. `--approve DIGEST` authorizes only the unchanged risky domain;
  a reread mismatch, including apply-plan impact drift, rejects it before
  mutation. Dry-run always remains read-only, including for safe plans.
- Text output is human-oriented. A healthy terminal result emits only
  `VM-HA is healthy now.` after progress, without repeating its classification,
  health, effective config, or passive verification scope. Other text outcomes
  retain the context needed for action. `--output-format json` writes one stable
  `nebius-vpngw/vm-ha-result-v1` object to stdout and progress only to stderr;
  it retains the complete outcome, health, passive verification scope,
  effective config path, actions, reasons, optional approval with impact and
  approval-required metadata, and next action without cloud identifiers,
  secrets, raw exceptions, or provider payloads.
- Progress reports every meaningful inspection, plan, healing mutation,
  managed-service action, authority check, and verification phase with at most
  one persistent row per phase. Interactive terminals may update the current
  started or waiting row in place with an animated spinner rather than a
  literal ellipsis; noninteractive streams emit only the terminal row. The
  spinner is removed when the phase ends and becomes one green `✓` success row
  or one fully red `✗` failure row. Nested unfinished phases close once as
  failures. Long waits update the same live row at a bounded cadence rather
  than adding one line per poll. A step is completed only after its
  authoritative checkpoint succeeds. While a spinner is active, routine raw
  apply, Rich, provider, VM-manager, SSH-push, per-member readiness, and
  per-member package-preparation output never writes through or concatenates
  with the managed row. Both members' successful config-push readiness is
  coalesced into one concise green completion row, and exact agent-package
  preparation likewise completes as one managed row. Ordinary `apply` keeps
  its existing diagnostic output; VM-HA warnings and failures remain available
  through the sanitized terminal result after the spinner is stopped.
- A required remote activation-command failure preserves one bounded,
  sanitized command class and exit result while raw apply, provider, SSH, and
  remote output remains suppressed. Apply-owned activation failures classify
  as safe convergence failures with status and service-journal guidance;
  only failures originating at the authentication boundary use authentication
  recovery guidance. Retriable Nebius SDK diagnostics, including their raw
  exception tracebacks, never interrupt or leak into the managed progress row.
  The suppression is scoped to known retry records and never hides the final
  exception or changes SDK retry, deadline, or authority behavior.
- Manual failover and failback admission rejects a new request whenever an
  exact durable transfer lineage already exists. During upgrade recovery, the
  controller may retire only an exact contradictory manual request whose
  request time proves it was written after that lineage began; an earlier,
  malformed, stale, or foreign conflict remains fail-closed.
- Every service that shares `/run/nebius-vpngw` preserves that systemd runtime
  directory across stops and restarts. A controller failure or restart cannot
  remove the routing-lock directory from the guard or another running service.
- Exit status is `0` for healthy or a successful dry-run plan, `3` for
  operator input or approval required, `1` for blocked or failed convergence,
  `2` for usage errors, and `130` for interruption.
- Terminal success requires two consecutive fresh exact observations that
  agree on lifecycle, cloud owner/allocation, generation, mTLS and runtime
  identity, routes, forwarding, configured IPsec/BGP/static readiness, and the
  warm standby. It reports `verification_scope=passive-current-state-v1` and
  `failover_tested=false`.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run deterministic command-planner and CLI tests for ordinary conversion,
  exact-candidate reuse, no-op health, dry-run, rearm, in-progress controller
  observation, domain-bound approvals, stale approval rejection, bounded-loop
  detection, stable JSON and text output, redaction, interrupts, and every
  exit class. Run focused conversion/apply/status/rearm regressions followed by
  Ruff, mypy, the complete unit/integration suites, packaging, CLI/help,
  security, and documentation alignment gates. Treat installed parity and a
  separately authorized non-production convergence run as later proof levels.
- Implementation evidence on 2026-08-25: Ruff, mypy across 52 source files,
  1,604 unit tests, 79 integration tests, focused command/status/apply tests,
  CLI/help smoke checks, and wheel construction/content inspection passed.
  Alignment regressions proved exact-candidate-only force, same-invocation
  apply-plan binding, raw engine-output suppression, and canonical provisioning
  from a verified removed tombstone. The final approval matrix additionally
  proved default-No refusal, explicit acceptance, explicit-approval and dry-run
  no-prompt behavior, JSON stdout purity, interruption safety, truthful failed
  phases, and bounded elapsed updates from the underlying reachability, pinned
  SSH, bootstrap, rearm, and agent-status polling loops. Security and
  correctness review found no unresolved blocking issue. That initial gate did
  not perform installed-parity or live cloud/gateway convergence.
  Follow-up progress and activation regressions proved one persistent terminal
  row per phase, full-row red and green rendering, bounded PTY failure
  classification, apply-owned convergence guidance, and unchanged
  authentication guidance.
  A separately authorized live static VM-HA recovery then proved the retained
  controller conflict, deployed the request-admission and shared-runtime fixes
  to both members, completed the exact `apply` resume transaction, and
  completed a separate clean `apply`. Independent current-boot checks found
  both controllers, guards, rearm services, and agents healthy with no restart
  loop; the owner was forwarding with exact routes and the peer was passive and
  standby-ready. Failover was not exercised.
  The spinner and retry-diagnostic refinement then passed 50 focused VM-HA
  command tests, Ruff, mypy across 52 source files, 1,612 unit tests, 79
  integration tests, wheel construction, and a read-only interactive
  `apply --dry-run` against the retained healthy deployment. The live command
  visibly replaced each spinner with one green terminal row and exited
  healthy; deterministic command tests injected the installed and current SDK
  retry wordings with exception tracebacks and proved both successful retry
  suppression and preserved red, nonzero terminal failure handling. No
  failover or gateway mutation was part of this presentation-only proof.
  The 2026-08-28 presentation-boundary repair first reproduced Rich replacing
  the process streams while a status was active, then proved the non-proxying
  live display preserves the facade capture across nested spinner transitions.
  Regression coverage also proved one completed row for two-member config-push
  readiness, one for exact agent-package preparation, and no leaked apply,
  provider, VM-manager, or SSH-push chatter. The 703-test affected VM-HA
  matrix, Ruff format/check, mypy, CLI help, and an isolated wheel build passed.
  Markdown lint retained only pre-existing `docs/design.md` heading and
  line-length debt. Installed-package parity, live convergence, and failover
  were not run.

#### Test Method

- Run deterministic command-planner and CLI tests for ordinary conversion,
  exact-candidate reuse, no-op health, dry-run, rearm, in-progress controller
  observation, domain-bound approvals, stale approval rejection, bounded-loop
  detection, stable JSON and text output, redaction, interrupts, and every
  exit class. Run focused conversion/apply/status/rearm regressions followed by
  Ruff, mypy, the complete unit/integration suites, packaging, CLI/help,
  security, and documentation alignment gates. Treat installed parity and a
  separately authorized non-production convergence run as later proof levels.
- Implementation evidence on 2026-08-25: Ruff, mypy across 52 source files,
  1,604 unit tests, 79 integration tests, focused command/status/apply tests,
  CLI/help smoke checks, and wheel construction/content inspection passed.
  Alignment regressions proved exact-candidate-only force, same-invocation
  apply-plan binding, raw engine-output suppression, and canonical provisioning
  from a verified removed tombstone. The final approval matrix additionally
  proved default-No refusal, explicit acceptance, explicit-approval and dry-run
  no-prompt behavior, JSON stdout purity, interruption safety, truthful failed
  phases, and bounded elapsed updates from the underlying reachability, pinned
  SSH, bootstrap, rearm, and agent-status polling loops. Security and
  correctness review found no unresolved blocking issue. That initial gate did
  not perform installed-parity or live cloud/gateway convergence.
  Follow-up progress and activation regressions proved one persistent terminal
  row per phase, full-row red and green rendering, bounded PTY failure
  classification, apply-owned convergence guidance, and unchanged
  authentication guidance.
  A separately authorized live static VM-HA recovery then proved the retained
  controller conflict, deployed the request-admission and shared-runtime fixes
  to both members, completed the exact `apply` resume transaction, and
  completed a separate clean `apply`. Independent current-boot checks found
  both controllers, guards, rearm services, and agents healthy with no restart
  loop; the owner was forwarding with exact routes and the peer was passive and
  standby-ready. Failover was not exercised.
  The spinner and retry-diagnostic refinement then passed 50 focused VM-HA
  command tests, Ruff, mypy across 52 source files, 1,612 unit tests, 79
  integration tests, wheel construction, and a read-only interactive
  `apply --dry-run` against the retained healthy deployment. The live command
  visibly replaced each spinner with one green terminal row and exited
  healthy; deterministic command tests injected the installed and current SDK
  retry wordings with exception tracebacks and proved both successful retry
  suppression and preserved red, nonzero terminal failure handling. No
  failover or gateway mutation was part of this presentation-only proof.
  The 2026-08-28 presentation-boundary repair first reproduced Rich replacing
  the process streams while a status was active, then proved the non-proxying
  live display preserves the facade capture across nested spinner transitions.
  Regression coverage also proved one completed row for two-member config-push
  readiness, one for exact agent-package preparation, and no leaked apply,
  provider, VM-manager, or SSH-push chatter. The 703-test affected VM-HA
  matrix, Ruff format/check, mypy, CLI help, and an isolated wheel build passed.
  Markdown lint retained only pre-existing `docs/design.md` heading and
  line-length debt. Installed-package parity, live convergence, and failover
  were not run.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-015 -->

<!-- REQUIREMENT: TI-REQ-016 status=active priority=P1 type=feature -->
### TI-REQ-016: Control automatic standby restoration for maintenance

#### User Story

Add an explicit, durable, cluster-wide maintenance policy that lets an operator disable and later re-enable automatic starting of the exact VM-HA non-owner standby through `nebius-vpngw apply --standby-auto-healing enabled|disabled` while keeping new deployments enabled by default. Constraints: Preserve automatic owner-loss failover, former-owner fencing, exact shared-allocation ownership, route and forwarding authority, the rearm service as the sole Compute-start writer, existing `apply` approval/output/exit contracts, and the current no-YAML policy boundary. The option is canonical with no alias. Disabling never stops Compute, never cancels an accepted provider operation, and never authorizes maintenance until both members agree and accepted start work is quiescent. Missing, corrupt, stale, foreign, unsupported, or split policy inhibits ordinary starts rather than enabling them; only an explicit digest-bound `enabled` recovery may initialize a missing exact-owner record and arm the single-use rearm exception. The pre-adoption private policy protocol may clean-break to one canonical v2 format with no legacy reader, mixed-version fallback, or migration shim. Non-goals: Disabling automatic owner-loss failover, adding scheduled expiry, a YAML setting, a second public maintenance command, direct CLI Compute start/stop authority, a one-shot policy override, changing controller transfer action order, or claiming availability while the standby is intentionally stopped.

#### Acceptance Criteria

- Initial VM-HA activation atomically installs an explicit committed `enabled` policy on both members before either rearm service can start. Ordinary apply, package restart, and same-deployment regeneration preserve and rebind the exact committed policy; member replacement installs it before activation. Removal clears it only after the existing two-member mutation-service quiescence barrier.
- Policy change uses one strict operation-bound two-member compare-and-swap transaction. A deterministic coordinator derived from the stable member identities prepares first and commits last; the peer prepares second and commits first. Every new transaction proves the same committed predecessor on both members, while a partial transaction admits only the exact same operation and desired state. Prepared state inhibits ordinary starts immediately, and terminal success requires both members plus a fresh current-owner reread to agree on deployment, generation, desired state, operation, phase, predecessor, and digest. A partial or conflicting transaction remains blocked and recoverable without a permissive fallback.
- Rearm rechecks the committed local policy and fresh authenticated matching peer-policy evidence under the existing writer lock immediately before Compute start. Automatic transfer admission and fencing remain unchanged; only standby restoration is inhibited.
- An enabled-policy transfer authorization accepted before the first automatic
  or planned transfer effect remains authoritative only for that exact
  promotion and standby restoration. A partially prepared disable cannot
  revoke an already accepted restoration after automatic promotion wins the
  authority race; the interrupted policy transaction must re-plan after
  redundancy returns. A transfer begun from committed disabled, missing,
  corrupt, or split policy never receives that authorization.
- `disabled` produces terminal maintenance-ready success only after both members commit disabled, ownership remains stable, and no accepted rearm cloud operation or transitional target remains. An earlier accepted start is observed to a bounded terminal result or returns nonzero action-required guidance; it is never cancelled or compensated.
- `enabled` may plan from the exact Running owner plus either its jointly acknowledged disabled policy or an unambiguously missing generation-bound local record when the non-owner is proven alias-free and `Stopped`. The missing-record plan predicts the canonical enabled initialization transaction from the exact cluster, generation, and member set and lists both member initializations as material effects. After exact approval, it initializes only the owner, verifies that receipt against the predicted transaction, and then persists one single-use recovery intent bound to the transaction, owner/allocation authority, stopped target revision, policy predecessor, and approval digest. The existing rearm service consumes that intent and remains the sole Compute-start writer; the CLI never starts Compute directly. After the peer reaches fresh current-boot standby readiness, the command idempotently initializes the peer, requires the same predicted transaction, waits for accepted-start quiescence and fresh two-member agreement, and clears recovery state only after terminal agreement. Corrupt, stale, foreign, prepared, or conflicting policy evidence remains blocked and is never bootstrapped. If final clear is interrupted after enabled agreement commits, the next explicit non-dry-run `enabled` or `disabled` invocation recognizes every present exact member-local completed recovery associated with that committed enabled operation. A recovery may carry either writer-valid policy binding: the committed decision when armed during the same enabled operation, or that decision's predecessor when armed to exit maintenance. Cleanup requires the two current policy records to agree on cluster, generation, members, operation, coordinator, predecessor, and decision; sends one full observed recovery-record digest to each member that owns a completed record; requires every requested compare-and-clear to succeed; rereads both policy records; and then completes the requested same-state no-op or opposite-state transaction in that invocation. Dry-run never clears recovery state and instead reports cleanup plus the requested policy outcome as one ordered no-effect plan. Any approval digest for such a combined plan binds the pre-cleanup authority, exact sorted recovery digest set, ordered cleanup effects, and requested policy effects, so a stale or clean-state approval cannot authorize cleanup. Missing, changed, foreign, inconsistent, active, or otherwise unsafe cleanup evidence remains blocked without starting the requested transition. The same bounded recovery path may resume an already-started partial policy transaction after a member loss, but only with a fresh authority-bound approval for that exact operation and desired state. Omitted policy input never changes policy; ordinary `apply` may report an already-ready no-op but cannot start while disabled. Planned failover/failback rejects disabled maintenance before effects; automatic failover remains enabled and retains the disabled or partial policy after any emergency promotion.
- Policy preparation, commit, and recovery admission execute under the existing node-local writer lock and compare exact lifecycle generation, policy predecessor, apply/removal lock, mTLS inhibition, accepted rearm work, and pending or accepted controller-effect evidence before every write. Apply, replacement, removal, and mTLS admission symmetrically reject prepared policy or active recovery state. No persistent policy lock may inhibit automatic owner-loss transfer; if automatic transfer wins a race, the policy command stops before its next cross-node effect and requires a newly bound approval to resume.
- The option accepts only `enabled|disabled`, rejects invalid values before authentication, permits the existing `--dry-run`, `--approve`, `--output-format`, config, and region surfaces, and rejects candidate-conversion `--output` or `--force`. Interactive execution retains default-No confirmation; JSON and noninteractive execution never prompt. Exact plans bind desired policy, both member states, ownership, generation, in-flight operation evidence, and proposed effects. A same-state request exits successfully and says that standby auto-healing is already enabled or disabled. A completed opposite-state request exits successfully and says that standby auto-healing was enabled or disabled successfully. After the direct two-member transaction proves terminal agreement, the command may perform a bounded read-only reread while the public VM-HA projection's sole divergence is `standby-auto-healing-policy-invalid` under the exact owner and frozen cloud observation digest captured before the transaction. Every observed sample, including an otherwise terminal projection, must retain that owner and digest; this admits peer-heartbeat propagation but never repeats a policy mutation. Any authority change, additional reason, or exhausted observation budget fails closed. Human output does not expose internal recovery-cleanup steps; structured output retains bounded action codes for automation.
- Status exposes the closed policy through an `Auto-healing` summary value of `enabled` or `disabled`, preserves `transitioning`, `blocked`, or `unknown` when committed agreement is unavailable, and renders the exact config-bound enable command only for committed disabled maintenance. In that maintenance projection, the second-column `Redundancy` value `maintenance` and `Auto-healing` value `disabled` render in red so the intentionally reduced redundancy is conspicuous; the `Identity` value, explanatory details, Action command, status classification, and JSON remain unchanged. That maintenance Action is emitted on its own non-ellipsizing soft-wrapped line so the complete shell-quoted command remains copy/pasteable at narrow terminal widths. It never publishes internal policy records, operation identities, digests, raw exceptions, cloud identifiers, or paths other than the shell-quoted local configuration path in that disabled-maintenance Action; every other config-bearing action is parsed as shell syntax, replaces the complete config argument structurally with `<file>`, and never exposes a quoted path suffix. Local policy transitions emit bounded sanitized journal diagnostics without secrets or environment-specific identities.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Run focused CLI, planner, agent, rearm, status, apply, replacement, removal, heartbeat, and composed-runtime tests for parsing, approvals, idempotency, offline stopped-member enable, single-use recovery, every recovery and prepare/commit crash point, partial writes, opposite and concurrent operations, ownership/allocation/target-revision change, accepted-start overlap, missing/corrupt/stale policy, reboot and generation change, mTLS/apply/removal exclusion, and proof that automatic failover and fencing remain unchanged. Run Ruff, mypy, complete unit/integration suites, packaging, help, security, and documentation alignment. Installed parity and a separately authorized non-production maintenance cycle remain distinct proof levels.
- Offline implementation evidence covers the private v2 policy schema, deterministic coordinator-first/last CAS order, fresh authority checks before every remote CAS mutation, stable authority-independent transaction identity, exact approval-bound cancellation of an unconsumed recovery after pre-start authority drift, single-use recovery consumption and stopped-revision rejection, rearm crash-safe resume, mTLS/apply/removal writer exclusion, capability advertisement, strict enum parsing, maintenance/status behavior, and mode-neutral uptime. The terminal offline run passed 229 focused tests, 1,688 unit tests, 83 integration tests, Ruff, mypy, wheel construction, CLI/agent help checks, scoped diff integrity, and changed-line security review. Follow-up alignment added public dry-run and approved-policy coverage, exact completed-recovery cleanup retry and dry-run/opposite-transition guards, and established-SA retry validation; `make check` passed 1,701 unit tests with Ruff and mypy across 53 source files, all 83 integration tests passed, and wheel/help, spec, diff, and security checks remained green. Repository-wide Markdown format checking still reports pre-existing long-line and first-heading findings outside this task-owned section; no installed or live gateway behavior is inferred from local tests.
- Final remediation evidence passed Ruff, mypy, all 1,915 unit tests, all 84
  integration tests, focused narrow-terminal path-redaction and
  authority-drift projection regressions, diff integrity, and scoped security
  review. The editable
  installed CLI then completed a live disable/repeat-disable/status and
  enable/repeat-enable/status cycle on the reachable HA configuration: both
  opposite-state requests reported successful completion, same-state requests
  reported already set, disabled status printed the complete config-bound
  enable command, and final status was healthy with Auto-healing enabled and
  Action none. The second supplied configuration remained read-only because
  exact SSH trust was unavailable; no failover was exercised.

#### Test Method

- Run focused CLI, planner, agent, rearm, status, apply, replacement, removal, heartbeat, and composed-runtime tests for parsing, approvals, idempotency, offline stopped-member enable, single-use recovery, every recovery and prepare/commit crash point, partial writes, opposite and concurrent operations, ownership/allocation/target-revision change, accepted-start overlap, missing/corrupt/stale policy, reboot and generation change, mTLS/apply/removal exclusion, and proof that automatic failover and fencing remain unchanged. Run Ruff, mypy, complete unit/integration suites, packaging, help, security, and documentation alignment. Installed parity and a separately authorized non-production maintenance cycle remain distinct proof levels.
- Offline implementation evidence covers the private v2 policy schema, deterministic coordinator-first/last CAS order, fresh authority checks before every remote CAS mutation, stable authority-independent transaction identity, exact approval-bound cancellation of an unconsumed recovery after pre-start authority drift, single-use recovery consumption and stopped-revision rejection, rearm crash-safe resume, mTLS/apply/removal writer exclusion, capability advertisement, strict enum parsing, maintenance/status behavior, and mode-neutral uptime. The terminal offline run passed 229 focused tests, 1,688 unit tests, 83 integration tests, Ruff, mypy, wheel construction, CLI/agent help checks, scoped diff integrity, and changed-line security review. Follow-up alignment added public dry-run and approved-policy coverage, exact completed-recovery cleanup retry and dry-run/opposite-transition guards, and established-SA retry validation; `make check` passed 1,701 unit tests with Ruff and mypy across 53 source files, all 83 integration tests passed, and wheel/help, spec, diff, and security checks remained green. Repository-wide Markdown format checking still reports pre-existing long-line and first-heading findings outside this task-owned section; no installed or live gateway behavior is inferred from local tests.
- Final remediation evidence passed Ruff, mypy, all 1,915 unit tests, all 84
  integration tests, focused narrow-terminal path-redaction and
  authority-drift projection regressions, diff integrity, and scoped security
  review. The editable
  installed CLI then completed a live disable/repeat-disable/status and
  enable/repeat-enable/status cycle on the reachable HA configuration: both
  opposite-state requests reported successful completion, same-state requests
  reported already set, disabled status printed the complete config-bound
  enable command, and final status was healthy with Auto-healing enabled and
  Action none. The second supplied configuration remained read-only because
  exact SSH trust was unavailable; no failover was exercised.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-016 -->

<!-- REQUIREMENT: TI-REQ-017 status=active priority=P1 type=feature -->
### TI-REQ-017: Durably restore redundancy after every enabled-policy promotion

#### User Story

After any planned failover, planned failback, or automatic owner-loss promotion admitted while the cluster-wide standby auto-healing policy is committed enabled, automatically return the exact stopped former owner as a guarded warm standby without requiring another operator command. Constraints: Preserve the controller's stopped-former-owner, exclusive allocation, route, and forwarding order; keep rearm as the only Compute-start writer; keep `apply` as the one public conversion, recovery, and convergence command; and preserve the existing planned-command phase budgets, result schema and exit codes, default-No approvals, configuration schema, and public status table. An artifact-changing approval adds the exact local wheel SHA-256 to its existing approval object without adding a command or flag. Do not widen the peer-heartbeat freshness window, use stale heartbeat liveness as authority, derive authority from presentation progress, add a compatibility reader, or let apply-owner adoption arm restoration. Non-goals: Making committed-disabled maintenance self-heal, retrying a permanent or identity-ambiguous start forever, hiding a safe cutover failure, adding a new public command or flag, changing automatic-failover admission, or granting rearm stop, allocation, route, firewall, or forwarding authority.

#### Acceptance Criteria

- At an admitted first transfer effect after a generation change, retire only
  the exact receipt-bound completed restoration before removing its prior
  promotion receipt. Preserve active, blocked, foreign or unreadable records.
  Optional cleanup failure must not expand restoration authority or veto an
  otherwise authorized automatic promotion; required durable transfer writes
  remain mandatory before external effects. Existing public interfaces,
  persisted formats, non-HA behavior and policy/fencing checks are unchanged.
- A strict replay-protected policy-agreement certificate is created only from
  the exact committed enabled local policy and a fresh accepted peer heartbeat
  whose cluster, members, generation, policy digest, boot identity, sequence,
  and authenticated mTLS identity remain covered by the durable replay
  boundary. Planned requests capture it under `rearm.lock`; automatic transfer
  dispatch captures it immediately before the first accepted effect.
- Before the first external transfer effect, the controller durably arms one
  `standby-restoration-authorization-v1` bound to the exact intent, optional
  planned-request fingerprint, candidate and former owner, first effect,
  cluster, member set, generation and configuration digests, allocation,
  policy decision, and agreement certificate. It writes the terminal promotion
  receipt first, then advances that same authorization to committed before
  releasing the writer boundary. Restart recovery may advance only an exact
  receipt-plus-armed pair. Apply-owner adoption never creates an authorization.
- Repeating terminal receipt publication preserves the original receipt bytes
  and timestamps. Recognize exact already-committed transfer identity for all
  three transfer intents independently of wall-clock order. Complete restoration
  bookkeeping and lineage retirement under the existing writer lock; contention
  cannot turn a proven completed transfer back into an unfinished takeover.
  Foreign or changed ownership, generation, digests or first-operation identity
  cannot authorize completion or cleanup. Never recreate restoration authority
  from a receipt alone.
- The authorization advances monotonically through `ARMED`, `COMMITTED`,
  `START_ACCEPTED`, `RUNNING`, `AWAITING_STANDBY`, and `COMPLETED`, or terminal
  `BLOCKED`. `START_ACCEPTED` is durable after the rearm `start-requested`
  checkpoint and before the `starting` checkpoint or provider call. One logical
  restoration retains one operation identity and provider idempotency key
  across restart and retry.
- While that authorization is active, rearm may bypass only the peer-policy
  heartbeat age check. Planned failover, planned failback, and operator retry
  must still reprove the exact local committed-enabled policy and decision
  digest. Only an already committed automatic-failover authorization may also
  retain authority through an exact prepared-disable successor whose
  predecessor is that accepted enabled-policy digest; an armed authorization,
  prepared enable, committed disabled policy, another predecessor, or another
  restoration source fails closed. Every admitted path still reproves the
  immutable receipt and current owner/allocation authority, including permitted
  controller revalidation, target identity and alias absence, lifecycle generation,
  apply/removal/mTLS quiescence, and accepted cloud-
  operation lineage immediately before start. Missing, corrupt, foreign,
  mismatched, superseded, or replay-invalid evidence fails closed.
- Retriable and ambiguous provider start failures use the same logical
  operation within a durable 300-second elapsed window and at most 60 submissions,
  spaced five seconds after failed submissions. Each submission has one SDK attempt.
  A permanent failure blocks immediately; elapsed-time or submission exhaustion
  becomes `automatic-retry-exhausted`. Once Compute
  is Running, fresh standby readiness has an independent 300-second deadline.
  Expiry becomes terminal `BLOCKED`; it never moves ownership or disables the
  serving owner.
- A planned command exits `0` only after committed cutover and completed fresh
  standby restoration. If its restoration wait expires first, it exits nonzero
  and reports that safe cutover completed while durable background retries
  continue. The CLI deadline never cancels or consumes the authorization.
  `apply` joins and observes active recovery; for an exact blocked or exhausted
  enabled-policy authorization it may render a digest-bound default-No
  operator-restoration plan. Missing, corrupt, disabled, or split policy
  requires the existing explicit `--standby-auto-healing enabled` recovery.
- Status is `TRANSITIONING` while authorized restoration or retry is active,
  `DEGRADED` after a safe blocked or timed-out restoration, and `HEALTHY` only
  after exact current-receipt `COMPLETED` plus the existing two-sample fresh
  owner/standby proof. Logs emit secret-free phase transitions and retry
  decisions without one-message-per-loop noise. The public status rows and JSON
  schemas remain unchanged.
- Every running controller status used to report `apply` healthy or admit a
  planned transfer advertises `vm-ha-standby-restoration-v3`, and the fixed
  installed-agent capability document advertises the same feature. Missing or
  stale capability is apply-owned drift: `apply` must not report healthy and a
  planned failover/failback must stop before its request or any transfer effect.
  Matching package versions or configuration generations never substitute for
  this runtime proof. VM-HA package preparation must reject fallback to the
  artifact recorded by the existing installation, bind the selected local wheel
  by SHA-256, verify the uploaded bytes before installation, and require a fresh
  installed-agent capability document containing the restoration feature.
- Before approval or bounded automatic admission, resolve one exact CLI-compatible
  wheel from explicit selection, verified installation provenance, the standalone
  bundle, or a frozen editable-source build. Cache immutable bytes by digest and
  bind the exact SHA-256 into the operation authority. Planning may populate that
  cache but must not delete or replace a referenced artifact. Revalidation under the canonical apply lock must
  rehash the same regular file before the first effect, and every member upload
  must verify those exact bytes. A missing, changed, ambiguous, symlinked, or
  capability-incomplete artifact fails before gateway mutation and requires a
  fresh plan.
- An exact ACTIVE deployment with one Running allocation owner and an alias-free
  Stopped peer must receive an approval-bound artifact recovery plan when the owner
  lacks the current restoration capability. Normal apply verifies retained policy,
  promotion receipt and member identity privately, including revision-drift and
  exhausted recovery. It observes accepted Start outcomes before fencing, retains
  predecessor history, acquires the exact apply lock, drains writers, installs and
  converts the approved artifact, verifies fenced startup and releases runtime and
  lock inhibition. The controller alone publishes fresh operator recovery authority;
  rearm remains the sole Start writer. The unchanged request ID spans CLI restarts,
  retry delays and operation observation without a new allowance. After exact SSH
  and completed standby restoration, normal non-owner-first apply upgrades both
  packages and verifies two-sample health. Additional identity, policy, ownership,
  writer or artifact conflicts fail closed. The original promotion receipt remains
  immutable. No package conversion runs concurrently with either installed writer.
- Active authorization blocks conflicting apply, removal, mTLS, policy, and
  replacement writers. `COMPLETED` is inert. `BLOCKED` grants no automatic
  start authority and can be retired only by an exact `apply` recovery or a
  superseding current-authority plan, so it cannot deadlock maintenance
  indefinitely.

#### Negative Criteria

- No additional negative criterion was recorded before migration.

#### Validation Method

- Add strict store tests for certificate replay binding, exact identities,
  authorization transitions, corruption, retirement, and every crash point.
  Exercise the production policy path for planned failover and failback with a
  stopped-peer heartbeat older than 30 seconds, both ownership directions,
  automatic failover under enabled/disabled/missing/partial policy, typed
  retries and exhaustion with one provider key, CLI timeout with continuing
  service recovery, `apply` join/operator recovery, writer races, status, logs,
  packaging, and service wiring. Run focused suites, Ruff, mypy, complete unit
  and integration suites, wheel/help checks, security review, documentation
  alignment, and diff integrity. Installed parity and clean non-production live
  planned/automatic trials remain separately authorized proof levels.
- Offline source/static implementation evidence on 2026-08-30: four frozen
  v1 receipt-digest goldens, exhaustive durable receipt/authorization tamper
  rejection, automatic-failure disablement across consecutive controller
  steps, deterministic SDK cleanup, nested command lifetimes, and tokenized
  Ruff-root parity passed with all 1,963 unit tests and 84 isolated integration
  tests. Ruff passed over `src tests misc`; cache-free mypy passed 56 source
  files; `uv lock --check`, workflow parsing, ten wheel/release-build checks,
  diff integrity, and changed-scope correctness/security/alignment review were
  green. README and changelog Markdown lint passed; repository-wide design lint
  retains the pre-existing first-heading and post-contract long-line baseline
  outside these task-owned additions. An isolated wheel build/install smoke
  proved the new internal module was packaged and the expected capability was
  executable, but it is not installed gateway parity. No live cloud, gateway,
  route, credential, or failover operation was run.

#### Test Method

- Add strict store tests for certificate replay binding, exact identities,
  authorization transitions, corruption, retirement, and every crash point.
  Exercise the production policy path for planned failover and failback with a
  stopped-peer heartbeat older than 30 seconds, both ownership directions,
  automatic failover under enabled/disabled/missing/partial policy, typed
  retries and exhaustion with one provider key, CLI timeout with continuing
  service recovery, `apply` join/operator recovery, writer races, status, logs,
  packaging, and service wiring. Run focused suites, Ruff, mypy, complete unit
  and integration suites, wheel/help checks, security review, documentation
  alignment, and diff integrity. Installed parity and clean non-production live
  planned/automatic trials remain separately authorized proof levels.
- Offline source/static implementation evidence on 2026-08-30: four frozen
  v1 receipt-digest goldens, exhaustive durable receipt/authorization tamper
  rejection, automatic-failure disablement across consecutive controller
  steps, deterministic SDK cleanup, nested command lifetimes, and tokenized
  Ruff-root parity passed with all 1,963 unit tests and 84 isolated integration
  tests. Ruff passed over `src tests misc`; cache-free mypy passed 56 source
  files; `uv lock --check`, workflow parsing, ten wheel/release-build checks,
  diff integrity, and changed-scope correctness/security/alignment review were
  green. README and changelog Markdown lint passed; repository-wide design lint
  retains the pre-existing first-heading and post-contract long-line baseline
  outside these task-owned additions. An isolated wheel build/install smoke
  proved the new internal module was packaged and the expected capability was
  executable, but it is not installed gateway parity. No live cloud, gateway,
  route, credential, or failover operation was run.

#### Evaluation Method

Evaluate the acceptance criteria using the recorded verification method.

<!-- /REQUIREMENT: TI-REQ-017 -->
<!-- REQUIREMENT: REQ-017 status=active priority=P0 type=reliability -->
### REQ-017: Complete fail-closed Nebius collection discovery

#### User Story

As an operator, I need every `nebius-vpngw` command to classify the complete
Nebius resource set before it reports status or authorizes a mutation, so a
resource located after the first API page cannot be overlooked, duplicated,
or contradicted by a partial inventory.

#### Acceptance Criteria

- AC-001: Every production list-based Nebius discovery path used by a public
  command requests pages until the provider returns an empty continuation
  token, while preserving the request's parent, filter, and retry parameters.
- AC-002: A missing or non-iterable item collection, a non-string continuation
  token, a repeated token, a bounded-page exhaustion, or a duplicate stable
  identity fails the whole inventory with a sanitized context-specific error;
  no partial result is returned.
- AC-003: Discovery of a configured resource with a known parent and name uses
  the provider's exact-name lookup when available, validates the returned ID,
  name, and parent binding, and treats only typed `NOT_FOUND` as absence.
- AC-004: Read-only commands buffer a complete inventory before rendering it
  and distinguish unavailable evidence from an empty collection. Mutation
  commands acquire every decision-relevant inventory before their first
  effect, and any later inventory failure stops subsequent effects and cannot
  produce a success result.
- AC-005: Regression coverage exercises later-page matches and conflicts,
  cyclic and malformed pagination, provider failure after an earlier page,
  exact-name identity mismatch, and the affected status, preparation, apply,
  route, destroy, VM-HA, failover, and failback command paths.

#### Negative Criteria

- NC-001: The change does not add or alter public commands, flags,
  configuration keys, or persisted-state schemas.
- NC-002: The change does not add a legacy pagination path, SDK compatibility
  shim, or best-effort fallback from exact lookup to partial enumeration.
- NC-003: No create, update, delete, route reconciliation, or ownership
  transfer may be authorized from a partial or ambiguous collection.

#### Validation Method

Audit every public command leaf and every reachable Nebius collection read,
then run focused pagination and command regression tests plus the complete
unit, integration, Ruff, mypy, documentation, packaging, and alignment gates.

#### Test Method

Use deterministic multi-page and failing-page fakes around the shared helper
and each affected orchestration boundary. Assert complete request sequences,
stable sanitized errors, zero effect calls before full preflight, and no false
empty or success projection.

#### Evaluation Method

Map all public command leaves to either a hardened collection path, an exact
lookup, or a documented no-collection path, and confirm that every affected
test demonstrates the fail-closed postcondition independently of live cloud
state.

<!-- /REQUIREMENT: REQ-017 -->
<!-- REQUIREMENT: REQ-018 status=active priority=P0 type=reliability -->
### REQ-018: Apply compatible gateway updates with exact confirmation

#### User Story

Operators can apply the current release to existing ordinary and HA gateways
without changing their configuration schema, persisted formats, cloud identity,
SSH trust, or ownership contracts. This explicit compatibility requirement also
covers previously released agents. Missing new capabilities require an approved
in-place upgrade, never an automatic recreation or a version-only rejection.

#### Acceptance Criteria

- Ordinary apply inspects configuration, installed artifact contents and
  dependencies, and local runtime before changes. Healthy unchanged gateways
  receive fresh verification without config writes, installation, or restarts.
- Potential VPN interruption requires default-No interactive confirmation or
  `--approve-disruption` with the exact plan digest. Dry-run reports that plan.
  Approval binds target identities, predecessor observations, desired artifacts,
  dependencies, and effects; stale approval fails before gateway mutation.
- Successful ordinary deployment requires a bounded synchronous agent receipt
  matching the request, exact configuration bytes, boot, and installed artifact.
  Required local reconciliation and verification errors exit nonzero. Peer
  reachability, established SAs, and BGP sessions remain informational.
- Installation, publication, reconciliation, service activation, and final
  verification are serialized and bounded. State is saved only after local
  invariants pass. Failure reports partial progress and stops later targets.
- Ordinary operations have inclusive 300-second reconciliation, 600-second remote
  and 630-second client deadlines. Accepted systemd jobs and networkd changes
  outlive command processes; unresolved work retains durable exclusive admission
  after process locks are released. Every product ordinary writer checks it under
  the routing lock. No uncertain submission is blindly retried or cancelled.
- A root-owned journal binds intent before effects to the operation, boot, exact
  owner/process identity, predecessor and desired artifacts. Success requires
  independently observed settlement and durable journal completion. Corrupt or
  ambiguous evidence blocks mutation. Read-only inspection never clears evidence.
- Previous-release management writers must be quiescent before upgrade publication.
  Durable inert startup preconditions precede reservation so a reboot during a
  partial package upgrade cannot restart an old unguarded management service.
  Ordinary service units and the product bootstrap drop-in must not implicitly
  start dataplane services before guard admission. Established HA ownership remains
  unchanged; conversion admits no unresolved ordinary operation.
- Recovery requires fresh current observations and disruption approval bound to
  the previous journal. Dead owners, absent jobs, elapsed time or a reboot alone
  never authorize clearing it. No automatic reboot, rollback or dataplane shutdown
  is added. Normal product Nebius Ubuntu/networkd gateways are the supported scope.
- Raw SDK stubs receive protobuf requests within the existing SDK constraint.
  New-VM bootstrap installs FRR before assigning its account-owned files and
  propagates required-step failures. Missing disks, targets, or readiness and
  failed provisioning or SSH deployment cannot produce a success banner.
- HA fencing, controller-only activation, staged receipts, and existing exact
  lifecycle approvals remain authoritative. No upgrade can bypass them.
- Normal apply remains usable for both regular single-VM gateways and VM-HA.
  Package-preparation errors identify the failed member and a product-owned,
  sanitized reason, preserving the existing safe stop and lock state. Diagnostic
  improvements add no flags, approval gates, retries, or operator workarounds;
  untrusted exception and remote output remain undisclosed.

- HA package planning binds immutable artifact, dependency, environment, target and
  configuration predecessors independently from runtime admission. The retained
  ordinary handoff owns package effects; its approved journal and service-stop
  transitions cannot invalidate its own package plan. Unrelated drift still fails.
- Interrupted conversion selects recovery from exact operational evidence, never
  SSH provenance alone. Pre-marker recovery retains ordinary exclusion; after the
  marker, canonical HA recovery owns repair. Marker presence alone grants no authority.
- An unfinished conversion may repair the retained host's damaged package, including
  failed product imports, only with fresh exact approval, both exact-generation
  apply locks, current-boot forwarding exclusion and settled authoritative effects.
  Durable startup exclusion and a package-independent cold guard survive interruption.
  Repair preserves configuration, credentials, cloud identity and controller ownership.
- Pending handoffs recover after completed package writes or first-start interruption.
  Completed handoffs do not require repair locks for healthy HA convergence. Initial
  checkpoint publication uses canonical empty state and never replaces durable
  controller evidence or manufactures readiness.

- Approved ordinary applies retire obsolete IPv4 static remote routes only with
  validated predecessor configuration and exact current kernel ownership evidence.
  Prefix removal, tunnel disabling/removal, positional reuse and static-to-BGP
  transitions are covered. Desired, foreign and FRR-owned routes are preserved.
- Route retirement evidence survives partial publication and state replacement.
  Fresh approval and settled prior writers are required for recovery; retained
  absence history never grants automatic deletion authority. Unchanged older
  gateways and route-equivalent upgrades remain supported without historical state.
- Route cleanup preserves interface/address/neighbor resources, public formats and
  HA authority. Background reconciliation cannot acquire implicit retirement approval.

#### Negative Criteria

- No automatic failed-cloud-init repair, gateway recreation, rollback, fleet
inventory requirement, SDK migration, or SSH multi-key expansion is included.
An actual upgrade does not promise zero traffic interruption.

#### Validation Method

Run real serializer, generated-shell failure injection, exact-receipt,
no-mutation approval/no-op, prior-release upgrade, timeout, and composed HA
regressions. Run source gates and isolated wheel tests across the supported
SDK range. Live compatibility requires separately authorized gateway trials.

#### Test Method

Use deterministic local subprocess and SSH fixtures with effect spies; reject
stale, malformed, incomplete, or failed evidence. Keep cloud calls disabled.

#### Evaluation Method

Distinguish source, installed-wheel, CI, and live evidence. Do not infer live
compatibility or non-interruption from offline tests.

`ALIGN-JOB-001` is implemented and locally verified with a durable admission
journal, exact systemd submissions, action-specific results, networkd convergence,
previous-release startup protection and an exclusion handoff to existing HA
activation authority. The isolated Linux lane proves a manager job can finish
after its caller dies while another ordinary writer remains blocked. It also
covers failed reloads, lost replies, interrupted handoff recovery, old/partial
package startup, effective dependencies and native Netplan behavior. Source,
installed-wheel, CI and live evidence remain distinct; CI execution and live
ordinary/HA upgrade canaries have not been performed in this implementation turn.

`ALIGN-WIRING-001` is implemented with composed migration and HA package-repair
regressions, including fresh approval after interruption and damaged-import recovery.
The final local gates passed 2,423 unit tests, 100 integration/build checks and
12 isolated systemd/networkd checks. The same installed wheel passed 87 focused
checks for each supported SDK sample (0.3.18, 0.3.40 and 0.3.101), along with
installed-origin, dependency, capability and CLI-help verification. Canonical
controller, credential, cloud and lifecycle authority remain unchanged. This
requirement stays active pending independently authorized live compatibility trials.

The subsequent alignment passed 2,536 host tests and 14 isolated systemd/networkd
tests after repairing ordinary whole-process-group settlement, stale-route
verification on configured static interfaces and empty table-220 cleanup.
`ALIGN-ROUTE-002` was deferred by that alignment until predecessor-bound ownership
could authorize exact cleanup and negative verification.
The accepted route-retirement remediation is now implemented: approved, exact
ordinary static route cleanup precedes interface reuse, and durable evidence proves
absence across success, unchanged checks and interrupted retries. Fresh validation
passed 2,578 host tests (including installed-wheel and frozen-binary checks) and
16 isolated Ubuntu systemd/networkd tests with real XFRM interfaces. Ruff, mypy,
Markdown and paired-spec checks passed. No live gateway or remote CI trial was run;
this evidence does not establish live compatibility or satisfy this requirement.

A follow-up alignment repaired full-source SSH argument overflow and fresh-retry
proof binding after a lost final reply. Source and JSON use bounded binary stdin
within the original remote deadline; active mutating retries publish the new
operation binding even when the preceding runtime proof remains valid. Fresh
validation passed 2,581 host tests and three isolated Linux transport tests.
The earlier 16 systemd/XFRM cases were not repeated in this follow-up. Remote CI
and live gateway validation remain outstanding.

Subsequent read-only verification of an operator-updated retained HA pair confirmed
the expected generation, established IPsec/BGP sessions, exclusive forwarding,
cloud allocation ownership and released operation locks. The exact issue-190
lookup succeeded against both members with SDK 0.3.101; the former facade request
still failed the local raw serializer. This proves the lookup boundary and current
HA state, not fresh provisioning or an independently observed upgrade transition.
An additional planning defect was repaired: missing disk evidence for an existing
VM can no longer become a new-VM creation plan. Both modes inspect the exact
Compute-attached disk and reject missing or inexact evidence before deployment.
Fresh validation passed 2,598 host tests and 76 focused checks on SDK 0.3.18.
The 19 dedicated Linux cases were not repeated in this investigation. Fresh
ordinary creation/recreation, interrupted live apply, workload forwarding and
reboot/failover acceptance remain unverified; this requirement remains active.

A subsequent fresh ordinary gateway exposed admission failures on the supported
Ubuntu/FRR environment: a pre-package agent restart wait and an absent optional
FRR failure handler. The repair admits only process-free, job-free management
restart waits for planning; the existing journaled stop and strict settlement
remain mandatory before publication. Inactive unit definitions are loaded for
inspection, and exact failure-handler absence is bound to the approval evidence.
Agent units wait for their first resolved configuration. Focused host regressions
and real systemd admission/startup checks pass; the subsequent isolated live
lifecycle replay completed as recorded below.

The ordinary reapply trial also exposed URL policy checks running before optional
dependency markers. Inspection now excludes inactive environment and extra
requirements first, preserving rejection of active direct URL requirements. Two
new negative-oracle regressions reproduced the failure; all 94 affected host
checks pass after the private dependency-inspection repair.

Ordinary-to-HA conversion must admit the apply planner's exact `migration` /
`migrate` managed-trust action through the existing migration approval. The
public command previously rejected this required handoff before provisioning.
The trust receipt remains bound to the approval digest and the whole plan is
revalidated under the deployment lock and at the apply pre-effect boundary.
Other trust repairs, identity rotations and destructive plans remain gated.

Migration approval must remain stable across unchanged read-only plans when the
standby has no adopted identity. Bind exact retained trust and predecessor
evidence plus the scoped intent to generate a default product-owned Ed25519 key
for the absent member. Dry-run must not persist that key. Execution still
publishes and verifies an exact generated identity before SSH; operator-supplied
keys and already-adopted member pins remain bound exactly.

The final durable-intent check must preserve ordinary admission evidence already
revalidated by the exact held reservation while freshly checking cloud authority.
The holder's own journal transition must not invalidate its approval, and cloud
identity drift after reservation must still prevent durable intent publication.

The one validated management public-key record must remain an exact YAML string
in ordinary and HA cloud-init, including YAML-sensitive comments. Existing
single-key client admission must reject multi-key input before provisioning.

The completed isolated Classic VPN trial exercised actual guided configuration,
validation, fresh ordinary apply/status, ordinary-to-HA conversion and final
status. Both fresh VMs completed bootstrap without cloud-init errors. Real route
creation with SDK 0.3.101 passed. The resulting HA pair had one cloud-confirmed
forwarding owner, a ready cold static standby, healthy mTLS, complete ordinary
handoff and no pending apply operation. The workload route followed the shared
allocation, and gateway-originated private-peer pings passed before and after
conversion. The preexisting HA pair remained healthy. Product retries performed
all recovery; no guest guard, service or journal was manually changed.

This closes the declared creation/conversion trial, not all compatibility
acceptance: destructive recreation, forced failover, post-deployment reboot,
workload-originated forwarding and remote CI remain unverified. Source regression
coverage includes the other PR-179 failure branches and safe SSH-key YAML rendering;
PR-179's multi-key extension is excluded by the existing single-identity contract.
The requirement remains active for its broader acceptance criteria.

Ordinary and HA `apply`, including dry-run, must report missing environment
placeholders as a concise nonzero configuration error before acquiring a writer
lock or entering cloud/deployment work. The diagnostic may name missing variables
and explain shell setup, but must not expose configuration or secret values.
Missing credentials remain blocking; existing literal and environment-reference
configuration behavior is preserved.

Focused verification covers ordinary/HA and dry-run missing-variable admission,
safe diagnostics, zero pre-admission effects and valid-input continuation. The
operator-approved private configuration also completed live apply with its PSK
environment variables absent, preserving the existing configuration generation.

Ordinary static tunnels sharing an identical IPv4 destination retain the existing
last-enabled-tunnel selection in resolved per-VM order. Verification must require
that effective owner and reject remote routes on superseded static interfaces.
Distinct overlapping networks remain independent. Connected inner-subnet exceptions
require kernel protocol, link scope, the configured interface and no gateway or
multipath. Full historical claims, route-retirement formulas, persisted schemas,
approval and recovery rules remain unchanged; HA and BGP arbitration are unaffected.
Acceptance covers the shipped shared-prefix example, wrong-owner rejection,
transitions, unchanged reapply and old-format interrupted-operation recovery, plus
real XFRM route replacement in the isolated Linux lane.

Source regressions, existing-record recovery, unchanged reapply and package checks
pass for this correction. The four shared-static kernel cases also pass on each
of two existing HA test gateway standby kernels, using current source and synthetic
ordinary configuration in private namespaces. Gateway configuration, service and
network snapshots remain unchanged, and both deployments remain healthy afterward.
This verifies route writing and verification on real XFRM interfaces; the complete
systemd suite, ordinary deployment lifecycle and HA failover are separate evidence.

Package-preparation diagnostics are implemented with product-owned safe errors,
member identification, and redaction of unexpected exceptions. Fault injection
covers the first non-owner and later owner, artifact drift, permissions, timeouts,
SSH authentication/channel failures, early connection closure, and required remote
steps while retaining safe stop and existing lock behavior. The same safe details
survive VM-HA convergence, owner refresh and artifact recovery; migration handoff
preserves its fixed package rejections. The alignment passed 800 distinct focused
unit and integration tests, including ordinary single-VM and package transactions,
plus scoped lint/type checks and rebuilt wheel/source parity. The subsequent
repository PR gate passed all 2,769 unit tests and 101 integration checks,
including standalone binary startup and embedded-source verification using
locked optional PyInstaller tools in a temporary directory. The 31 Linux fixture
checks were skipped on the local macOS host and remain a separate CI lane.

Before this diagnostic alignment, a scoped non-production HA apply using the
rebuilt wheel completed, two independent observations agreed HEALTHY, and an
unchanged apply verified both members without deployment effects. The latest
reporting changes were validated offline only. The original generic package
failure did not reproduce, so its triggering cause remains unproven; this evidence
does not claim a live ordinary deployment.

<!-- /REQUIREMENT: REQ-018 -->
<!-- REQUIREMENT: REQ-019 status=satisfied priority=P1 type=feature -->
### REQ-019: Configurable receive replay window and concise packet health

#### User Story

Operators can tolerate legitimate reordered IPsec packets by selecting a receive
replay window per tunnel and can observe current receive drops without interpreting
unrelated cumulative counters. Existing ordinary and HA configurations stay valid.

#### Acceptance Criteria

- Optional `connections[].tunnels[].replay_window` accepts strict integers 32 through
  1024 inclusive. Reject null, booleans, strings, fractions and out-of-range values.
  Omission preserves strongSwan inheritance and existing serialized configuration,
  rendered configuration and generation/hash inputs. Explicit 32 remains explicit.
- The interactive wizard prompts each concrete tunnel. Enter preserves its existing
  value or omission; explicit input is retained. Manual YAML, resolution, peer merge,
  conversion, ordinary apply and HA apply preserve the receiver-local selection.
- A selected deployment artifact must prove support before an explicit setting can
  cause effects. Old installed agents remain upgradeable. Existing disruption approval,
  fencing, ownership, standby and recovery contracts stay authoritative.
  A stale selected wheel or unavailable ordinary replay-window wheel fails with an
  actionable rebuild/selection diagnostic and no traceback containing configuration
  values; VM-HA reports an artifact prerequisite for its incompatible selected wheel.
  Planning does not rebuild or silently replace the selected HA artifact.
- A configuration-generation change preserves HA health after a completed restoration.
  Exact fenced owner adoption retires the prior terminal restoration before its promotion
  receipt. Interrupted retirement of a completed prior-generation authorization is
  recoverable only under the same cluster, member, allocation and unchanged cloud ownership
  epoch, with independently valid committed receipt identity. Active, foreign, malformed
  or current-generation authority remains blocking; normal receipt-bound reads stay strict.
  Apply-lock admission may classify that exact completed residue as quiescent without
  retiring it or granting authority, so the fenced recovery path remains reachable.
- Normal status adds a compact packet-health table after the existing tunnel table,
  using a fresh three-second observation. Show effective inbound window and concise
  late/duplicate/integrity drop reasons, idle, mismatch or incomplete evidence.
  `--packet-details` replaces the compact packet table and verbose counter dump with
  gateway-grouped tunnel delta checks and one gateway sequence check per host.
  Fixed zero-error thresholds produce green PASS at zero and yellow WARN above zero;
  accepted packets are informational. Missing, reset or partial evidence is never zero
  or PASS; preserve confirmed increases and distinguish idle and proven cold standby.
  Interface counters remain labelled context, including shared bindings; never sum
  overlapping scopes. Narrow terminals split SA and interface checks without omission.
  Existing status exit behavior, primary columns and HA readiness remain unchanged.
- Collection uses trusted SSH and a CLI-bundled standard-library probe on older and
  newer agents. Collect only key-free XFRM data; do not read configuration or credentials,
  import the installed agent, change state, retry with key-bearing output, or expose
  unfiltered remote output. Bound gateway concurrency to four and each probe to 30 seconds.
- Attribute inbound SAs by CHILD identity, SPI, reqid, endpoints and interface binding.
  Handle extended windows, overlapping SAs, reset/rekey, partial evidence and warm/cold
  standby conservatively. Preserve observed positive drops even in partial samples.
  Gateway-global and interface counters are context, never tunnel-specific invariants.

#### Negative Criteria

- No automatic tuning, restart or failover; no new global default, disabled replay
protection, outage-duration promise, or claim that a larger window locates reordering.

#### Validation Method

Run focused compatibility, parser, classification, CLI, artifact and HA regressions,
then existing source and packaging gates. Keep offline and live evidence separate.

#### Test Method

Use synthetic key-free observations and effect spies. Compare omitted-field outputs
against existing fixtures; test explicit values, invalid types, ambiguity and failures.

#### Evaluation Method

Require correct effective-state reporting and zero probe mutations. Local source,
synthetic observation, CLI and packaging checks pass, including omission compatibility
and rejection of unsupported artifacts before effects. An authorized non-production
HA apply verified four effective receive windows of 1024, established IPsec/BGP,
healthy services/routes and HA readiness, enabled auto-healing and no new receive drops
during the three-second traffic sample. Normal apply recovered the product-created
interrupted retirement checkpoint without manual guest-state changes. Forced failover,
load performance and other deployments remain outside this live qualification.

The stale selected-wheel diagnostic correction is verified locally: explicit settings
remain blocked before deployment, while source-matching rebuilt artifacts pass the
same admission for the original configuration and resolved members. Public apply and
structured VM-HA diagnostics have regression coverage; traceback locals are suppressed
on both the installed older supported Typer and the project test environment. This
correction does not add a new live deployment or HA health qualification.

Follow-up alignment covers unavailable ordinary replay-window wheels with the same
safe diagnostic before provisioning, including dry-run and recreation. Local regression
and packaging checks pass; no additional live deployment is claimed.

The packet-report presentation amendment is verified locally on 2026-11-19:
all 8,305 unit tests pass, including scoped counter classification, reset/rekey and
partial evidence, shared interfaces, gateway sequence checks, responsive tables and
no-color output. Ruff and mypy pass. No new live traffic qualification is claimed.

<!-- /REQUIREMENT: REQ-019 -->
<!-- REQUIREMENT: REQ-021 status=active priority=P1 type=bugfix -->
### REQ-021: Tunnel host firewall rule installation and repair

#### User Story

Gateway operators need configured tunnel host access to converge before devices exist
and after kernel-only rule loss, without changing existing configuration or weakening
customer firewall policy and VM-HA fencing.

#### Acceptance Criteria

- Install configured INPUT and OUTPUT tunnel permits before XFRM devices exist,
  deriving names and disabled-tunnel exclusions from the canonical tunnel mapping.
- Repair missing live permits during unchanged-configuration reconciliation even
  when UFW already persists them; verify the live filter table before success.
- Replay only affected existing UFW host chains from saved policy in saved order.
  Preserve saved customer rules, unrelated chains, built-in policies, forwarding,
  mangle/MSS rules, management access and VM-HA peer access and authority.
- Preserve supported CLI, schema, configuration defaults, persisted formats and
  ordinary BGP/static and VM-HA upgrade paths. Existing customers use normal apply;
  no new flags, configuration migration or compatibility shim is required.
- Mandatory isolated Linux CI runs actual UFW and fresh TCP/179 traffic for late
  interface creation and persistent/live divergence; fixture prerequisites fail
  visibly when the required lane cannot execute.

#### Negative Criteria

- No fallback firewall reset/reload, automatic UFW enablement, missing-chain
  recreation, forwarding change, or modification of HA ownership/fencing.
- No success from UFW exit status alone, established IPsec or ICMP reachability.
- No continuous HA firewall monitoring or new activation authority in this fix.

#### Validation Method

Run focused tests, the existing isolated systemd CI lane, make all, paired spec
validation and alignment. Qualify a source-matching wheel on an authorized test
HA gateway through supported apply, unchanged apply, failover and failback.

#### Test Method

Separate saved and live policy in unit fixtures. Use real UFW in a disposable Linux
namespace for first boot, independently missing INPUT/OUTPUT permits, saved rule order,
no-op repeat, disabled tunnels, failures, dependencies and unchanged safety controls.

#### Evaluation Method

Record local, CI and live evidence separately. Apply REQ-023's strictly less than
1% steady-state packet-loss criterion to each independently initiated direction.
The selected non-production operation trial retains a two-minute traffic baseline,
at most 300 seconds of continuous outage, independent 5 Hz probes each way, and
healthy HA redundancy within the fixed 30-minute post-operation deadline. Declare
the bounded post-operation measurement interval before running the trial; no fixed
ten-minute window or reset after each isolated missed reply is required. Report
transition outage and loss separately from steady-state acceptance without discarding
either. These are qualification limits, not universal customer outage guarantees.
Recovery or intervention does not satisfy the affected trial; replay from a proven
healthy checkpoint. Workload round trips do not prove both initiation directions.
Qualify authentic 0.6.0 ordinary agent and saved-state upgrades in BGP and static
modes on isolated canaries. Candidate-native workload-route preparation is fixture
setup; the BGP baseline may additionally install only missing tunnel host permits.
Verify unchanged historical agent bytes and saved state, then establish a healthy
checkpoint before the upgrade trial. Label this old-agent upgrade compatibility,
not untouched historical-CLI deployment or native healthy-baseline creation.
Fixture corrections do not qualify product-owned firewall or route restoration.
Also qualify automatic HA restoration after a generation change; existing HA
receives apply, repeat apply and planned transfers only after the isolated gates pass.
Preserve failed and intervened trials without retrying until green.

<!-- /REQUIREMENT: REQ-021 -->
<!-- REQUIREMENT: REQ-022 status=active priority=P1 type=bugfix -->
### REQ-022: Stable authenticated IPsec session recovery

#### User Story

Gateway operators need authenticated IPsec sessions to converge after overlapping
negotiations and recover after peer closure without repeated replacement disrupting
BGP or workload traffic, including during a one-sided ordinary gateway upgrade.

#### Acceptance Criteria

- Bounded overlapping authenticated negotiations converge without a self-sustaining
  IKE/CHILD replacement loop. Preserve legitimate reauthentication overlap.
- Health monitoring identifies the exact requested IKE connection and considers
  every matching session. An established session takes precedence over an
  overlapping negotiation; similarly named connections cannot supply its health.
- Active tunnels initiate at load and recover on traffic after peer closure.
  Inert rendering must neither initiate nor install demand-triggered recovery.
- Preserve PSK authentication, peer identity, proposals, XFRM binding, configured
  lifetimes, supported IKE versions, schema, CLI and persisted formats.
- Validate one updated endpoint against the prior release's session policy.
  BGP establishment, prefix exchange and workload traffic remain live gates.

#### Negative Criteria

- No unauthenticated admission, ignored INITIAL_CONTACT, new configuration mode,
version fallback, manual session reset as proof, or a loss claim outside the
measurement scope and strictly less than 1% criterion in REQ-023.

#### Validation Method

Use actual strongSwan daemons and ESP in the isolated Linux lane, renderer unit
checks, full local gates, REQ-021 operation bounds and REQ-023 packet-loss acceptance.

#### Test Method

Reproduce sustained replacement with the old policy after one duplicate negotiation;
verify stable SA identities, encrypted TCP/179 in both directions, peer closure and
bounded on-demand recovery with both updated and prior-policy peers. Cover IKEv1
startup and recovery separately from the IKEv2 duplicate-initiation reproducer.

#### Evaluation Method

Separate packet-localized evidence, policy experiments, source-built regressions
and live qualification. A corrected isolated test does not establish actual BGP
or customer upgrade compatibility. Retain failures and bind live proof to artifacts.

<!-- /REQUIREMENT: REQ-022 -->
<!-- REQUIREMENT: REQ-023 status=active priority=P1 type=reliability -->
### REQ-023: Measured product packet-loss acceptance

#### User Story

Operators need a consistent product acceptance criterion for measured workload
packet loss without a mandatory ten-minute observation period.

#### Acceptance Criteria

- Accept steady-state packet loss only when it is strictly less than 1% for each
  independently initiated direction and each declared test case. Exactly 1% fails.
  This is the normal product criterion approved on 2026-11-05; the earlier
  temporary qualification exception is superseded, not required for new trials.
- Calculate loss as 100 times missing unique packets or probe replies divided by
  the transmitted count, with a positive denominator and complete receiver evidence.
  Use the native receiver result when a client summary disagrees; disclose the discrepancy.
- Use the full declared observation interval and record its actual duration, packet
  count, protocol, packet size, rate, direction, artifact and topology. Declare a bounded,
  representative interval before new tests; there is no fixed ten-minute minimum.
- Apply the same loss threshold to operation baselines and steady-state recovery.
  Preserve separately specified outage limits, recovery deadlines, BGP/HA health,
  ownership/fencing and compatibility checks. Report transition loss separately.
- Apply the same strictly-below-1% measured-loss criterion to newly declared VM-HA
  passive-restoration windows. This supersedes the absolute zero-loss phase gate
  previously used for TI-REQ-011. Preserve the full conservatively bounded window,
  positive packet count, complete observations and each direction independently.
  Separately verify unchanged serving ownership, shared allocation, managed routes
  and enabled forwarding; a numerical loss pass cannot waive these checks or
  establish that restoration caused no packet loss. Missing evidence stays unverified.
  Keep independent native zero-loss checks with a different declared purpose.
- Existing complete measurements may be compared with this newly accepted criterion,
  with the original criteria and verdict preserved. Unrun, truncated or intervened
  operations remain unverified; a loss-only pass does not qualify them.

- The full release campaign declares 600 probes at 5 Hz in each direction,
  strictly less than 1% steady-state loss, separate transition interruption, and
  encrypted-path plus MTU-sensitive ICMP/TCP/UDP evidence. Normal-upgrade traffic
  interruption has a 120-second soft target. Report measured interruption, target
  overruns and total upgrade duration separately; an overrun alone does not fail
  qualification or cancel admitted work.
- Qualify all SingleVM/HA Static/BGP behavior in this campaign. Run the complete
  native lane with exact collected-case accounting, 20 historical package cases
  plus 20 saved-request repeats, the retained 27 HA and 15 SingleVM/migration live
  cases, both topologies' Static/BGP Security Group cases, and customer activation
  cases. Cover both migration directions and ordinary runtime-writer exclusion,
  restart, interrupted resume, route additions and stable withdrawals.
- Qualify Single-Single, both orientations of Single-HA, and HA-HA regional pairs
  in Static/BGP across every configured owner combination, with cold startup,
  recovery, pair resume and mutation-free repeat apply. Keep the original Static
  HA upgrade reproducer separate. Full release qualification remains open until
  all declared evidence passes against the intended artifact; a selected HA run
  cannot claim completion of the full native lane.

#### Negative Criteria

- No acceptance from an empty sample, rounded percentages, combined directions,
  cherry-picked subintervals, quiet control-plane counters or an incomplete capture.
- No universal network-loss guarantee, causal-fix claim or deployment proof inferred
  from accepting a measured loss rate. No automatic retry until a passing sample appears.

#### Validation Method

Check exact loss arithmetic against below, equal-to and above-threshold examples,
then reconcile requirements, design, README and changelog. Preserve the artifact and
scope of prior unit, integration, isolated Linux and live-operation evidence.

#### Test Method

Use complete sender/receiver records. Compare each test separately using exact
counts; for integer counts the strict boundary is 100 times lost less than sent.
Distinguish test infrastructure failures and missing evidence from measured packet loss.

#### Evaluation Method

Report a pass only for the exercised protocol, direction, interval and artifact.
Test duration is evidence, not a universal qualification gate. Broader release or
operation acceptance still requires its independently specified checks.

<!-- /REQUIREMENT: REQ-023 -->
<!-- REQUIREMENT: REQ-024 status=active priority=P0 type=security -->
### REQ-024: Customer-owned SSH filtering and configured VPN peer admission

#### User Story

Remove the unreleased guest SSH source allowlist to avoid source-address lockout.
Keep key-authenticated management and configured VPN-peer admission. Reconcile customer Security Group attachments from YAML across existing, new
and replacement gateway VMs.

#### Acceptance Criteria

- Remove gateway.ssh_allowed_cidrs, its wizard phase, lookup and CLI options.
  Removed inputs fail before effects; the unpublished feature has no migration reader.
- Product ingress policy admits only configured outer IKE/NAT-T/ESP peers and
  distinguishes decrypted payload. It does not filter TCP/22 by source.
- Preserve customer rules, fail2ban, host-key verification, fresh SSH/config/boot
  checks, atomic owned-table replacement, VPN boot ordering and HA fencing.
- gateway_group.security_group_ids is the authoritative, order-independent list
  of up to eight existing customer groups for every managed gateway NIC. Apply
  attaches added IDs and detaches removed IDs on existing VMs; omission and []
  remove all explicit references and restore the network default group. Reject
  duplicates, invalid IDs and the renamed initial_security_group_ids field before
  cloud effects, with a clear rename diagnostic and no compatibility alias.
- Creation, staged replacement and missing/failed standby recovery consume that
  same desired policy. Capture current explicit/effective memberships as approval
  and drift evidence; never substitute stale initial inputs or silently preserve
  attachments that conflict with current YAML. Independently verify every NIC.
- Read-only preview validates all desired groups and network identities before
  effects. Bind attachment changes to the normal disruption approval and durable
  apply journal, serialize writers, preserve all unrelated Compute fields using
  positive resource-version preconditions, and reconcile uncertain accepted
  operations before retry. Resume the same approved intent after interruption.
- Reconcile HA members non-owner-first under existing ownership inhibition;
  independently verify cloud membership and management access before continuing.
  No attachment-only change restarts VPN services or changes guest generation.
  Status distinguishes desired, observed explicit/effective, drift and unknown.
  Unchanged attachment policy performs no cloud mutation. The default group is
  permissive; preview must explicitly identify a return to that policy.
- The product never creates, modifies or deletes customer groups/rules or broadens
  them when SSH fails. Documentation explains that Nebius's default group allows all
  traffic and that customer cloud policy owns SSH source filtering.
- Document a complete source-scoped firewall policy: corporate public SSH TCP 22,
  peer public IKE UDP 500/NAT-T UDP 4500, private bidirectional HA TCP 9443,
  optional ICMP diagnostics, and required workload/egress traffic. Explain /32
  IPv4 sources, stateful echo-request/reply handling, public/private NIC filtering,
  NAT-T versus native ESP protocol 50, tunnel-only BGP TCP 179, and private-address
  routing prerequisites. Use coordinated apply for HA attachment changes.
- Qualify published live firewall claims with the deployed artifact and topology,
  separate unexercised transports/policies, preserve management access, and restore
  temporary configuration/attachments and remove test-owned rules/groups afterward.

#### Negative Criteria

- No guest SSH allowlist, public-IP detector, compatibility alias, automatic
  firewall opening, serial-console recovery or cloud-init mutation of an existing VM.

#### Validation Method

Test rejected removed fields/options, no SSH-owned nft rules, peer-only policy,
customer-deny preservation, fresh SSH checks, desired SG attachment and drift,
multiple IDs, omission, partial operations, replacements and standby recovery.
Run focused schema/wizard/transport/packet tests and project gates.

#### Test Method

Test rejected removed fields/options, no SSH-owned nft rules, peer-only policy,
customer-deny preservation, fresh SSH checks, desired SG attachment and drift,
multiple IDs, omission, partial operations, replacements and standby recovery.
Run focused schema/wizard/transport/packet tests and project gates.

#### Evaluation Method

Record source, local, native and authorized live evidence separately. Unexecuted
runtime checks are limitations, never passing qualification.

<!-- /REQUIREMENT: REQ-024 -->
<!-- REQUIREMENT: REQ-025 status=active priority=P0 type=reliability -->
### REQ-025: Shared connection tunnel selection and safe upgrades

#### User Story

Provide automatic and manual Static/BGP tunnel selection on SingleVM and the
authoritative HA owner without changing VM ownership, allocations or configured
roles. VM ownership failback remains separate from tunnel failback.

#### Acceptance Criteria

- One shared policy drives strongSwan, XFRM routes, status, route retirement,
  unchanged apply, restart recovery and manual commands. Ordinary authority binds
  configuration, boot identity and its operation lock; HA authority retains owner
  incarnation, allocation, generation and writer exclusion. Serialize all writers.
  Revalidate before effects and after restart; persist progress before effects.
- An unavailable cloud read during HA tunnel-authority observation defers that
  tunnel pass without selecting a repair, declaring ownership drift or discarding
  admitted intent. The VM controller must still acquire its own fresh snapshot;
  unavailable main-controller authority retains its existing fail-closed behavior.
  No cached snapshot may authorize an effect. Permanent identity/access failures
  and non-observation errors retain their blocking behavior.
- Switch whole connections only between same-owner alternatives covering every
  required destination. Preserve disjoint required paths; reject incomplete coverage,
  conflicting route ownership, ambiguous targets and unsafe shared IKE termination.
- Eligible Static connections start on the configured preferred tunnel and select
  alternatives in configuration order automatically. Keep unselected owner-side
  alternatives responder-ready with start_action=none and no selected workload
  routes. Standby members remain fenced. Suspend only the affected connection,
  activate, reconcile and verify within the existing bounded recovery episode.
- Initiate and probe the preferred encrypted path with bounded work while backup
  workload routes remain selected. Return automatically only after 60 seconds of
  continuous preferred health under the existing healthy-observation rules. Unknown
  observations or gaps reset stability. Manual overrides take precedence. Probe
  attempts and failed returns cannot renew the existing recovery budget.
- Observe exact IKE/CHILD SAs, XFRM policy/interface and destination routes, tolerate
  healthy rekey overlap, and distinguish down from unknown. Optional per-tunnel
  probes under gateway.tunnel_probes apply to SingleVM and HA and require source and target
  IPs, assigned source and selector coverage, and tunnel binding. Defaults are 5s
  interval, 1s timeout, three failures and two recovery successes. Preferred-path
  recovery uses the configured probe when present; otherwise it probes the inner
  peer address. Never require an additional synthetic-inner response from a peer
  with an explicit probe target. Keep backup workload routes selected.
- Retain admitted BGP destinations in plaintext-drop protection after withdrawal,
  but derive current path and readiness obligations from explicitly required
  destinations and complete current learned-route evidence. Historical protection
  alone cannot make a withdrawn optional prefix a permanent readiness obligation.
  Unknown observations cannot establish absence or authorize route withdrawal.
- Confirmed Static coverage loss gets one persisted episode of at most 30s with
  its last second reserved for local fencing. Admit confirmed loss through the
  tunnel controller before committing a competing generic VM repair action.
  Candidates, connections, retries,
  restarts and configuration changes cannot renew or stack repair windows. Reset
  eligibility only after 60s continuous health or a new authoritative owner
  incarnation. Peer grace requires fresh authenticated exact-owner bounded-episode
  evidence; missing heartbeats get no extra grace. Unready standby promotion remains
  forbidden and former Compute owner must be Stopped before allocation transfer.
- A former owner observed STOPPING leaves the backup fenced with its Stop action
  pending across controller passes. Stop acceptance and exact-operation polling
  are bounded single requests, with durable receipt reuse and no duplicate Stop
  submission while work is accepted. Expected progress does not restart the
  controller or drain heartbeat publication. A fresh authoritative STOPPED read
  and terminal successful accepted operation remain prerequisites for transfer.
  Fenced local Static cleanup uses exact non-owner attachment geometry without
  requiring the attached former owner to be Running. Healthy standby readiness
  and promotion keep their existing stronger proofs.
- An existing exact cloud-route receipt remains separate from confirmed temporary
  BGP path availability; readiness still requires actual usable selected routes.
  The existing persisted five-second owner repair may clear only a confirmed
  failed BGP path when an established, encrypted alternative has complete received
  destination coverage. Preserve healthy sessions and unrelated connections; no
  additional BGP recovery grace or promotion-readiness exception is introduced.
- BGP retains native automatic selection and all backup sessions/imports. Manual
  override prefers target imports and exports permitted local prefixes only there,
  preserving advertise_local_prefixes=false. Verify selected and advertised routes;
  target failure releases the override automatically. Exclusive failover requires
  a healthy target with complete received destination coverage. Manual BGP
  failback releases the override before waiting for preferred routes, even if the
  preferred peer is down or waiting for local advertisements. Verify installed
  policy, permitted exports and encrypted forwarding for all required destinations
  over available healthy paths. A backup may carry traffic until native BGP
  returns to the preferred path. Confirmed-down peers can lack live exports.
  Unknown observations cannot establish success.
- Recheck BGP failback even on a repeated request. Preserve established sessions,
  existing selection records, authority checks and deadlines across retries and
  restart. Require two consecutive fresh observations and report actual forwarding
  separately from configured preference. Timeout recovery cannot certify success.
- A named BGP failover can select the configured preferred or any eligible
  alternative tunnel on the forwarding gateway. Verify live encrypted health
  and received coverage before selection, including currently admitted dynamic
  destinations. Withdraw permitted exports from the other paths on that
  connection and preserve sessions, filters, member offsets and unrelated
  routes. An unnamed request still requires one eligible alternative.
- Repeating a named exclusive selection must prove the current target, installed
  policy, actual exports and encrypted forwarding twice without a reload or SA
  restart. Pending retries resolve against the paths at admission and preserve
  the deadline. A completed unnamed retry must not toggle the selection, even
  if the initial request named the target. Reject named BGP selection unless
  the installed package and running selector support it.
- Prefer one eligible BGP tunnel on Single-VM or the forwarding HA owner
  without deployment, service restart, VM transfer, session reset or route
  withdrawal. Preserve native fallback and return. Admit a named preference
  only with fresh encrypted health and complete current imports. Reset can
  use any proven path. Reject changes during an exclusive override. Release
  restores retained preference, including after automatic release. An unnamed
  failover excludes the current exclusive or effective preferred path.
- Preserve preference across same-authority restarts and unchanged apply,
  independently of v1 selection records. Invalidate after a confirmed boot,
  owner incarnation or semantic configuration change. Serialize requests,
  recover interrupted writes within the original deadline and require two
  fresh proofs before success. An HA preference may use an additional 30
  seconds only to verify the applied policy. Neither retry nor restart resets
  this limit. Block conflicting work until verified recovery.
  Report configured, runtime and exclusive intent separately from actual
  forwarding. Measure bidirectional packet loss and convergence during live
  changes. A peer may override MED with its own local policy.
- Existing failover tunnel/failback tunnel commands resolve the actual owner, reject
  standby targets and require names when ambiguous. Selection survives restart and
  unchanged apply/package refresh; authoritative owner or semantic config change
  resets selection. Idempotent retries and CLI timeouts expose outstanding operation.
  Tunnel status exposes configured/selected path, reason, health, override, recovery
  and result without changing the VM status contract.
- Ordinary selection uses the existing agent and ordinary lock without requiring
  HA capabilities. SingleVM in-place apply preserves BGP preference, tunnel identities,
  credentials and resources; retains the customer-owned SSH filtering boundary in REQ-024.
  Retain disruption approval, writer quiescence, startup exclusion, receipts and
  deadlines; unchanged healthy reapply remains non-disruptive. HA upgrade is
  non-owner-first; admit tunnel operations only after both members prove capability,
  with no mixed-version fallback.
- Managed HA reapply rejects changes to the authoritative route-target scope before
  mutation. An interrupted pre-host reapply may be superseded only by explicit
  digest-bound recovery after proving unchanged retained cloud and host identities;
  preserve the original route identity and failed transaction audit lineage.

#### Negative Criteria

- No whole-gateway suspension for local switching, interface-only health proof,
renewed recovery budget, plaintext fallback or VM recreation for upgrade.
One public VPN endpoint per member remains supported. A blocked sole path may
remain safely degraded; it does not promise independent same-owner redundancy.
Redundant alternatives belong to one connection and cover its complete destination
set. Reject ambiguous overlapping routes across separate connections before
mutation; preserve disjoint destinations and destination protection with no usable
path. Peer return routing remains an independent acceptance condition.

#### Validation Method

Exercise all four deployment/routing rows and mixed HA on both owners, including
manual/automatic/failback, failed targets, unavailable/unequal paths, rekeys, shared
SAs, races, every crash boundary, retries, config/owner changes, persisted deadlines
and missing heartbeats. Run real-observer integration and native Linux/systemd/
strongSwan/FRR lanes plus project gates. Qualify genuine supported 0.6.0-0.6.2
artifacts against one candidate wheel for SingleVM Static/BGP, saved state,
interrupted apply, reboot, unchanged reapply and older peer interoperability.

#### Test Method

Use deterministic fault-injection and independent postconditions, then isolated
live bidirectional traffic, peer return routing and HA promotion. Report measured
upgrade interruption and transition loss separately; require automatic recovery
and less than 1% steady-state loss in each direction over the declared window.
Run two complete VM and tunnel failover/failback cycles for each Static and BGP
live gateway. Repair failures at their causal owner and replay affected cycles
from a declared clean checkpoint.

The permanent strictly-below-1% policy in REQ-023 supersedes the temporary
Static/BGP qualification exception revised on 2026-11-03. Preserve original
measurements and their original 0.2% or exception-based verdicts; explicitly label
any reassessment under the new normal criterion. No additional loss-reduction
attempts are required solely to meet the retired 0.2% target. This changes only
loss acceptance; command correctness, automatic recovery, readiness, fencing,
upgrade, deadlines and all other gates remain required. Transition interruption
is measured separately, and historical trials are not relabelled as clean
final-build proof.

#### Evaluation Method

Keep source, offline, native and live evidence distinct; do not mark release
qualification complete until genuine upgrades and all declared live trials pass.

<!-- /REQUIREMENT: REQ-025 -->
<!-- REQUIREMENT: REQ-026 status=active priority=P1 type=reliability -->
### REQ-026: Keep VM-HA liveness independent of cloud latency

#### User Story

Healthy gateways must not be fenced solely because cloud observation or bounded
controller effects stall heartbeat publication. Exact cloud ownership and the
stopped-former-owner fence remain mandatory before promotion.

#### Acceptance Criteria

- Publish bounded heartbeats independently of cloud, route and local observations;
  distinguish transport liveness, independently aged local health and authority.
- Authenticate round-trip health age without assuming a cross-host clock bound.
  Unknown/expired samples never grant readiness; repeated sends cannot renew them.
- Refresh coherent peer evidence after waits and at automatic Stop admission.
  Durably cancel only a proven uncommitted automatic Stop; reconcile uncertainty.
- Bound regular observation cumulatively to 30 seconds including auth/read/retry;
  preserve 300-second journalled effects, ten-second silence, five-second suspicion
  and existing repair/recovery deadlines.
- Quiesce and guard both members before replacing either wire implementation;
  require reciprocal running current-protocol proof before ordered owner and standby release.
- Retry only typed transient individual cloud reads and pagination requests
  within that same absolute observation deadline, with paced bounded backoff.
  Do not replay a complete snapshot, multiply SDK retries, accept a late result,
  or reuse stale ownership after exhaustion. Mutation settlement retains its
  original durable operation identity and never enters this read retry path.
- An artifact advertising the current independent heartbeat capability must
  include its publisher and evidence modules, with exact package RECORD hashes
  and source identity matching the admitting CLI.
- Preserve sequence/replay/journal security state across restart and upgrades.
  Worker failure, late completion and shutdown cannot restore positive evidence.

#### Negative Criteria

- No second cloud writer, cached ownership authority, mixed-version fallback,
  public CLI/YAML change, dependency upgrade or SingleVM behavior change.
- Heartbeat success does not prove the separately reported Static route outcome.

#### Validation Method

Deterministic composed fault/crash tests, native Linux/systemd/FRR/strongSwan tests,
and both authorized two-member Static and BGP live gateways.

#### Test Method

Exercise 12/20-second successful impairment, exhausted observations, long effects,
nonce/sample replay, process restart, cancellation, true loss, interrupted upgrades
and two complete VM and tunnel failover/failback cycles per live gateway.

#### Evaluation Method

Require independent exact-artifact cloud/route/workload evidence and REQ-025 loss
criteria. Separate local/native/live proof; replay intervened trials. Full
qualification is mandatory before verified delivery.

Final-candidate qualification also includes one explicitly authorized missing-non-owner replacement and controlled client interruption/resume on each non-production Static/BGP pair. Keep one immutable wheel/source identity, independent authoritative verification, and the existing conditional loss criteria. Fixture deletion is separate from product recovery; preserve predecessor disks and retained allocations.

<!-- /REQUIREMENT: REQ-026 -->
<!-- REQUIREMENT: REQ-027 status=active priority=P1 type=reliability -->
### REQ-027: Recover an interrupted replacement with a reviewed repaired artifact

#### User Story

Recover an exact interrupted missing-standby replacement whose pinned runtime
cannot adopt a valid canonical policy or resolve its managed peer identity,
preserving every existing VM,
disk, allocation, route, credential and completed operation. The operator
explicitly approves the recovery artifact and potential traffic interruption.

#### Acceptance Criteria

- The public `apply` preview classifies one exact ACTIVATING replacement recovery
  and binds the lifecycle digest, original operation, exact resources and SSH
  identities, current owner, matching apply/mTLS authority, original policy and
  repaired artifact. Preview has no effects; execution revalidates under the
  existing lifecycle writer lock.
- Require completed exact disk/Compute creation, no accepted cloud operation or
  unrelated pending effect, an unreleased owner replacement inhibition, and the
  exact standby apply lock. Reject arbitrary phases, foreign records and drift.
  The exact standby activation may already be complete, but peer publication,
  unlock, policy reconciliation and inhibition release must not have started.
  Admit an already blocked owner only with independent current-boot blocked guard
  and kernel forwarding-off evidence plus exact quiescent inhibition; fresh cloud
  ownership and the stopped-writer install barrier remain mandatory.
- Preserve a matching, committed, reciprocally acknowledged enabled policy when
  the standby has already activated. Require the identical policy already bound
  in this replacement transaction and preserve that immutable binding when
  serializing recovery authority. Never reconstruct its lineage or use an
  incomplete policy decision as recovery authority.
- Persist a typed recovery authorization in the existing transaction before host
  effects. Retain the original transaction/idempotency identities and full policy
  lineage. Unsupported clients reject the extended record instead of ignoring it.
- Preserve the owner inhibition and standby lock. Stop all mutation services and
  prove current-boot blocked guards, forwarding zero, no PIDs and no systemd jobs
  on both members before either package install. A retained failed service label
  is admissible only after the current stop and guard succeed and all process,
  job and forwarding checks pass; never reset failure history to obtain admission.
  Install the exact approved wheel non-owner-first using separately journalled
  recovery effects.
- Supersede the canonical artifact pin only after both package effects complete,
  retaining the old artifact and prior record digest in immutable recovery audit.
  Ordinary artifact rebinding remains prohibited. Interrupted recovery accepts
  only the same reviewed authorization and artifact.
- Refresh the owner under its existing inhibition, verify unchanged cloud
  authority, then resume the canonical replacement. Do not repeat cloud creation,
  delete resources, change credentials, erase policy history, or bypass mTLS.
- Terminal proof requires exact source on both members, one forwarding cloud
  owner, fresh reciprocal heartbeat/mTLS, restored policy agreement and standby
  readiness, and cleared locks/inhibition. Recovery does not retroactively make
  failed or intervened qualification trials valid.

#### Negative Criteria

- No generic artifact override, journal editing, forged capability evidence,
manual runtime patching, extra VM deletion, new HA framework or compatibility shim.

#### Validation Method

Real-store unit and CLI regression tests, bounded native Linux/systemd tests,
exact-artifact supported recovery on the authorized non-production pair, and
independent cloud/resource/traffic verification.

#### Test Method

Replay canonical generation A to B to C policies and every prepare/commit and
recovery checkpoint; reject stale CAS, foreign locks, accepted operations,
conflicting artifacts/lineage, non-fresh replacement and reordered host barriers.

#### Evaluation Method

Separate local, native, live recovery and clean qualification results. Keep
failed trials and predecessor resources; report unresolved acceptance explicitly.

<!-- /REQUIREMENT: REQ-027 -->
<!-- REQUIREMENT: REQ-028 status=active priority=P0 type=reliability -->
### REQ-028: Fail-closed HA boot policy and diagnosable interrupted recovery

#### User Story

Boot or recover either HA member without enabling an unverified forwarder, and
understand a safely interrupted operation without losing its durable authority.

#### Acceptance Criteria

- Persistent HA IPv4 forwarding defaults to zero for both provisioning and
  existing-host apply/recovery; non-HA retains forwarding one. Reconcile only
  product-owned policy, reject conflicting unmanaged settings, and verify the
  effective configuration without changing live forwarding during inspection.
- Install the policy inside the existing fenced, quiescent host transition.
  Current-boot guard and verified cloud ownership remain necessary for activation;
  promotion still proves the former Compute owner Stopped and exact allocation.
- Preserve allowlisted failure phase/reason and same-observation readiness evidence
  across agent, SSH and CLI wrappers. Retain public flags, successful schemas,
  lifecycle formats and exit codes; use existing reasons/next_action for reporting.
  Package preparation retains its first guarded step and closed error category
  through CLI wrappers, JSON reports and the existing apply failure journal.
  Missing diagnostics never authorize progress. Never return raw exception output,
  secrets, addresses or resource identifiers.
- Keep accepted operations, immutable identities and completed effects through
  failures. No creation before owner inhibition acknowledgement; resume through
  the supported same-artifact workflow with independent uniqueness/postconditions.
- Qualify one final source/artifact on both confirmed test pairs: one fresh
  non-owner replacement/resume per pair, real fresh/former-owner boot scenarios,
  all six API impairment trials and sixteen transition steps, using REQ-023's
  normal strictly-below-1% criterion and complete independent measurements.
- Retain unknown historical causes when discarded evidence is unrecoverable.
  Current behavior needs specific diagnostics, reproduced boundary tests and
  clean replay; do not claim that this proves an old incident's cause.

#### Negative Criteria

- No timer inflation, blind retries, journal edits, ownership bypass, compatibility
shim, new HA framework or publication. No continuous early-boot kernel observation
claim from post-boot SSH, sampled ownership or external traffic alone.

#### Validation Method

Rendered/effective policy tests, native writer/guard/controller sequence tests,
real-store failure/resume regressions, installed-source checks and independent
cloud/traffic qualification with production boot ordering unchanged.

#### Test Method

Cover late bootstrap/reload, stale boot evidence, unavailable API, guard failure,
conflicting persistent writers, every readiness predicate and nested error path.
Check redaction, pending-operation reuse, threshold/completeness boundaries and
cleanup of exact task fixtures while retaining predecessor disks and allocations.

#### Evaluation Method

Separate policy/native causal proof, live service behavior and historical unknowns.
Use the currently user-approved execution window with thirty minutes reserved
for cleanup. Record extensions explicitly without rewriting frozen trials or
silently extending existing fixture lifetimes. A test starts only if its maximum
duration and cleanup reserve fit; incomplete gates remain incomplete. Local, native, deployment and live results stay distinct.

<!-- /REQUIREMENT: REQ-028 -->
<!-- REQUIREMENT: REQ-029 status=active priority=P0 type=reliability -->
### REQ-029: Safe customer apply upgrades and interrupted-pair artifact recovery

#### User Story

Upgrade an existing supported gateway using `apply`, preserving customer behavior
and resources with only a brief, measured traffic interruption; recover an exact
interrupted two-member upgrade using the same command and a reviewed repair.

#### Acceptance Criteria

- Preserve supported ordinary Static/BGP and VM-HA configurations, public command
  contracts, VM/disk/IP identities, credentials and unrelated routes. Healthy
  upgrades use normal in-place `apply`; no VM replacement is needed for upgrade.
- An interrupted retained-pair upgrade may accept a repaired artifact only after
  exact digest approval, independent cloud/host identity checks, no accepted or
  uncertain cloud operation, both exact apply locks, and current-boot fencing and
  writer/job/maintenance-trigger quiescence. Preserve predecessor artifact,
  operation and pending-effect history through the lifecycle owner.
- Use `apply --dry-run` and the existing `--approve-disruption` contract. No new
  customer recovery command, hidden journal edit, one-member downgrade or mixed
  artifact fallback. Resume the same approved recovery after interruption.
- Stage and verify dependencies before disrupting a healthy pair; install the
  approved artifact behind both guards and resume canonical passive-first
  activation, reciprocal heartbeat proof and independently verified owner release.
- Prove authentic supported prior-release ordinary upgrade behavior and retained
  HA upgrade behavior, before/after workload traffic, and unchanged resource and
  route identities. Measure traffic interruption independently of CLI duration.
  Use 120 seconds as a soft target for independently measured traffic interruption
  during normal customer `apply` upgrades. Report overruns explicitly; elapsed
  time alone neither fails qualification nor cancels admitted work.
  Already-failed recovery duration is reported separately. Do not claim zero downtime.

#### Negative Criteria

- Do not change supported customer defaults, credentials, topology or infrastructure
  merely to complete an upgrade. Do not bypass locks, cloud ownership or artifact
identity; no speculative legacy aliases or dual runtime paths.

#### Validation Method

Real-store recovery failure/resume and rejected-drift tests, public apply wiring,
prior-release native upgrade oracles, exact installed artifact verification and
independent bidirectional workload windows on the authorized test pairs.

#### Test Method

Reject active writers, stale guards, identity/artifact drift, unknown cloud effects
and incompatible recovery checkpoints before mutation. Interrupt each durable
recovery boundary and verify same-authority resume without duplicate effects.
Preserve existing ordinary/HA regressions and publication boundaries.

#### Evaluation Method

Separate normal upgrade compatibility and interruption, restoration of an already
failed pair, and the final complete qualification matrix. Failed or intervened
trials remain attached to their original artifacts; no release claim until the
required gates pass.

<!-- /REQUIREMENT: REQ-029 -->
<!-- REQUIREMENT: REQ-030 status=active priority=P0 type=security -->
### REQ-030: Automated authorized operator enrollment

#### User Story

Existing gateway operators can automatically authorize another distinct SSH
operator while retaining local-only private keys and replacement-safe public grants.

#### Acceptance Criteria

- access add-operator NAME accepts exactly one of --generate-ssh-key or
  --public-key PATH. Generation optionally accepts --key-output PATH and defaults
  beneath ~/.ssh/nebius-vpngw/operators/{project}/{gateway}/{name}/id_ed25519.
- Authenticate the existing operator with exact client identity and pinned host
  trust before effects; preflight every required member. Do not start stopped HA.
- Generate passphrase-encrypted Ed25519 locally with protected files/directories;
  obtain the passphrase securely, never through argv, YAML, logs or a remote file.
- Automatically install only the public key in the management account's effective
  authorization file. Preserve bootstrap/customer entries and their restrictions.
  Lock, compare the predecessor, atomically publish and verify exact permissions.
- For generated keys, verify fresh new-key and initiating-operator authentication
  on every required VM. Public-only enrollment proves installation, not possession.
- Print absolute private/public file locations, public fingerprint and per-member
  results, including partial failures; never print private bytes. Retry the exact
  saved pair without rotation or clobbering an unrelated existing file.
- Global --ssh-identity PATH selects an exact local private identity or public-file
  selector for ssh-agent across commands, outside shared deployment digests. Existing
  configuration remains the default when no override is supplied. Encrypted keys
  use an exact agent identity for later unattended operations.
  Network readiness, bootstrap health, and existing-member preflight must select
  that identity alone even when the configuration has no bootstrap public key.
- Persist public roster and effective-authorization projections on gateways.
  Replacement preserves all verified enrolled keys and customer entries; it never
  resurrects a removed YAML bootstrap key. Block conflicting managed revisions.
- Serialize enrollment with replacement. Partial enrollment is nonzero, reports
  installed versus verified members, preserves existing access and retries safely.
  SSH enrollment does not grant Nebius IAM roles. Distribution is out of scope.

#### Negative Criteria

- No unauthenticated enrollment, server-host-key reuse, private-key upload,
  implicit IAM expansion, silent partial success or automatic member start.

#### Validation Method

Test exact authority, generated/public-only modes, passphrases, local selectors,
atomic key projection, retry/drift/partial members, file-path output and replacement retention.

#### Test Method

Test exact authority, generated/public-only modes, passphrases, local selectors,
atomic key projection, retry/drift/partial members, file-path output and replacement retention.

#### Evaluation Method

Record source, local, native and authorized live evidence separately. Unexecuted
runtime checks are limitations, never passing qualification.

<!-- /REQUIREMENT: REQ-030 -->
<!-- REQUIREMENT: REQ-031 status=active priority=P0 type=security -->
### REQ-031: Prepared and verified gateway replacement

#### User Story

Safely change VM infrastructure with bounded maintenance while retaining network
identity, customer security attachments, operator access and recoverable progress.

#### Acceptance Criteria

- During HA replacement, prove the retained member's exact operation lock
  before installing packages. Separate package work for each member swap,
  sharing one command repair allowance across retries and portable recovery.
  Confirm runtime release on each guest before either unlock.
- Publish the promoted owner's final label under both locks and verify its
  new ownership epoch before unlocking. Never update a serving owner to
  recover a missing publication. Release a temporary management address
  only after proving its ownership and that it is unassigned.
- Preserve the actual primary group name and numeric identity for each
  management account. Revalidate ownership before reservation and cutover.
- Distinguish an unsent candidate intent from a lost response. Recover the
  latter only through unique successful Compute API evidence matching the
  exact approved creation, disk and allocations. Never adopt by name.
- Freeze route consumers and verify them before fencing, every route change
  or replay, and final verification. Stop on drift, preserving recovery state.

- apply --recreate-gw stages and verifies replacements before retiring old VMs.
  Platform, effective sizing, image, disk type/block size/size changes converge;
  same-family image aging alone does not force replacement. Freeze an exact image ID.
- Infrastructure and VPN-policy changes require separate applies. Bind exact old
  Compute IDs/revisions, attached owned boot disks, operator projections, SGs,
  public/shared allocations, routes, artifact/configuration and candidate specs.
- Plan one temporary candidate, disk and management public IP at a time. Create it
  with preserved groups and operator keys and a persistent passive boot guard;
  prepare without VPN initiation, forwarding, BGP export or route/election writers.
- Quiesce writers and independently prove the former Compute Stopped before moving
  exclusive public/shared addresses. Primary private IPs may change; update only
  exact approved product routes and disclose external consumers requiring attention.
- Verify fresh pinned SSH, operator access, effective SGs, exact configuration,
  routes and tunnel/HA behavior before deleting the captured old Compute and its
  proven owned attached boot disk. Preserve customer disks and cloud resources.
- HA replaces the observed nonowner first, commits explicit new membership,
  performs canonical fenced promotion, then replaces the former owner. Preserve
  new local mTLS identity, generation agreement and sole rearm-start ownership.
- One logical-to-physical member binding drives apply/status/routes/recovery/destroy.
  A private project/gateway journal and registry retain exact operation receipts,
  candidates and checkpoints. Cloud transaction markers expose pending replacement.
- apply --resume-replacement PATH accepts a matching recovery bundle after the
  former writer is quiescent. Any authorized operator may perform routine work;
  interruption recovery may require the bundle. No additional cloud state storage.
- One replacement at a time; do not claim distributed fencing. Preparation failure
  leaves the old VM serving. Cutover begins with writer fencing, including pair-wide
  apply locks for HA; from that point a failure can leave services fenced. Preserve
  evidence/resources and resume. Success requires verified completion; uncertain
  effects or cleanup return nonzero.

#### Negative Criteria

- No delete-first quota fallback, deletion by name, automatic cloud-store
  creation, unverified primary-address transfer or publication of credentials.

#### Validation Method

Fault-inject every operation/checkpoint boundary. Exercise ordinary and HA
create/prepare/cutover/verify/retire, identity/route/SG drift and portable recovery.

#### Test Method

Fault-inject every operation/checkpoint boundary. Exercise ordinary and HA
create/prepare/cutover/verify/retire, identity/route/SG drift and portable recovery.

#### Evaluation Method

Record source, local, native and authorized live evidence separately. Unexecuted
runtime checks are limitations, never passing qualification.

<!-- /REQUIREMENT: REQ-031 -->
<!-- REQUIREMENT: REQ-032 status=active priority=P0 type=security -->
### REQ-032: Resolve whole-source review correctness findings

#### User Story

Repair the twenty proven outstanding findings without undoing the prior twelve
repairs or weakening supported configuration, authentication and HA invariants.

#### Acceptance Criteria

- An accepted VM creation is never submitted again. Require terminal success
  for its exact operation and independent VM and dependency readback. When
  direct lookup is unsupported, only matching Instance operation history can
  establish completion. Incomplete evidence keeps recovery pending.

- cli_core-02/cli_apply-02: private no-follow conditional publication with
  cooperative locking and recoverable conflicts, mode 0600 before first byte.
- cli_apply-01: --dry-run --sa inspects only, never creates IAM or falls back identities.
- cli_operations-01/02: all requested targets count; incomplete restart or unconfirmed
  tunnel convergence returns nonzero.
- PROVISIONING-01/02/03: exact attached-disk deletion and real sizing/image convergence
  through REQ-031, with image-family metadata and no implicit latest-family refresh.
- routes_delete-01/02: fully verify copied routes before attachment; never prune
  working specifics before confirming the replacement summary route.
- SSH-ORDINARY-01/03: initialize trust storage for recovered pins and exhaust validated
  retained/private/provisioning authority before permitted network enrollment.
- deploy_ha-01: terminalize the exact accepted cloud receipt before advancing state;
  require terminal success and resource postconditions, never blind resubmission.
- guest_ordinary-02: every monitor mutation checks installed topology under lock;
  HA repair remains controller-owned.
- guest_ordinary-03: encode literal UTF-8 PSKs as strongSwan 0s Base64, preserving bytes.
- HA_STATE-01/02: pruning resumes after exact old-directory absence; an already
  published active identity prevents rollback and requires roll-forward.
- SCRIPTS-04/05: persist independent generated GCP credentials before mutation and
  reuse them on retry; protected files/descriptors, no argv/stdout/diagnostic leakage.
- CONFIG-02: preserve ordered source occurrences before credential/endpoint pairing;
  only overlapping matches of one occurrence are deduplicated, never repeated values.

#### Negative Criteria

- No swallowed incomplete work, speculative resource adoption, broad secret
  output, uncertain operation replay or weakened fencing.

#### Validation Method

Add focused causal regressions for all twenty findings, retain previous tests,
then run unit/integration/type/lint/native gates with separate evidence boundaries.

#### Test Method

Add focused causal regressions for all twenty findings, retain previous tests,
then run unit/integration/type/lint/native gates with separate evidence boundaries.

#### Evaluation Method

Record source, local, native and authorized live evidence separately. Unexecuted
runtime checks are limitations, never passing qualification.

<!-- /REQUIREMENT: REQ-032 -->
<!-- REQUIREMENT: REQ-033 status=active priority=P1 type=reliability -->
### REQ-033: Close the remaining health, restart and recovery review findings

#### User Story

Resolve CR-002 through CR-006 while retaining the repaired coordinator lock,
public commands, configuration schema, credential schema and strict HA fencing.
The approved one-time checkpoint conversion and REQ-043 apply-only SSH receipt
conversion are the bounded exceptions to the pre-adoption no-legacy-reader
policy; runtime accepts only the current schema.

#### Acceptance Criteria

- Validate both required GCP creation/rotation credentials before any deletion:
  nonempty printable ASCII, at most the existing product limit of 4096 bytes.
  Unknown retained credentials are allowed only for unchanged existing tunnels.
  Reject missing keys in pending operations without changing stored bytes or
  regenerating keys. Preserve private-file and descriptor delivery boundaries.
- Bind persisted HA suspicion time to the observing boot. Same-boot restarts
  preserve elapsed suspicion; a new boot clears only that timer and binding.
  Preserve pending effects, receipts, ownership, repair and stopped-owner gates.
- Apply converts losslessly supported predecessor checkpoints v1-v4 to v5 under
  exact operation, node, boot and approved-artifact authority, with forwarding
  disabled and writers quiescent. Record before/after hashes durably and atomically
  publish; resume accepts only those exact states. Reject lossy predecessors.
  Started hosts with missing checkpoints fail closed. After v5 publication,
  recovery rolls forward with the pinned v5 artifact; never run an older agent.
- Ordinary monitoring distinguishes healthy, unhealthy and unknown. Definitive
  failures dominate uncertainty. Failed BGP queries are unknown; successfully
  queried missing/down configured neighbors are unhealthy. Unknown-only samples
  preserve failure history and permit neither reactive nor proactive recovery.
- IPsec health and restart success require exact established IKE plus matching
  installed ESP CHILD and canonical inbound/outbound XFRM interface IDs from a
  complete observation. Healthy rekey overlap is valid; missing SAs are down,
  and malformed/unavailable observations are unknown. IKE alone is insufficient.
- Restart validates installed topology, config digest and all targets under one
  guest mutation lock covering IPsec and BGP reset. Confirm termination before one
  initiation submission per target, then observe boundedly without resubmission.
  The remote budget is 5 + 127*N + 31*P seconds for tunnel count N and distinct
  BGP-peer count P; SSH adds 30 seconds. Reserve BGP restoration time, clean up
  owned subprocess groups, and report timeout or lost transport as incomplete.
  Success requires all exact CHILDs ready and all requested BGP resets completed.

#### Negative Criteria

- No runtime compatibility adapters, new dependencies, secret logging, automatic
retry after uncertain completion, weakened fencing, or claims that native
readiness proves workload traffic. No live infrastructure mutation in this work.

#### Validation Method

Use causal regression tests, focused integration, lint/type/package checks and
changed-surface alignment, then full unit tests. Keep native Linux and authorized
live failover/workload qualification separate from local evidence.

#### Test Method

Cover pre-delete invalid credentials and lost responses; same/new boot and exact
conversion crash/replay boundaries; malformed, missing and rekeying SAs; BGP
unknown history; restart deadlines, signals, partial BGP resets and real locks.

#### Evaluation Method

Report implemented source behavior and observed checks separately. Unexecuted
Linux/cloud/workload qualification remains explicitly unverified.

<!-- /REQUIREMENT: REQ-033 -->
<!-- REQUIREMENT: REQ-034 status=active priority=P0 type=feature -->
### REQ-034: Coordinated native IPsec recovery and apply runtime modernization

#### User Story

Operators upgrade SingleVM Static/BGP and VM-HA Static/BGP through normal
`apply`, preserving customer YAML, CLI, credentials, VM/disk/IP identities,
active/passive topology and unrelated routes. Ubuntu 24.04 ordinary releases
0.6.0 through 0.6.3 and the retained HA predecessors supported by the existing
upgrade workflow remain supported. This accepted modernization replaces the
runtime, observation and recovery clauses of REQ-022, REQ-025, REQ-026 and
REQ-033 where they conflict; their remaining safety obligations remain active.

#### Acceptance Criteria

- AC-001: Ubuntu-supported `charon-systemd` and `strongswan.service` replace
  Starter. Keep swanctl/crypto plugins and independently hash-pin Python
  `vici==6.0.3`. Add no persistent service. Align packaged/generated units,
  installers, removal inventories, timers and recovery. Disable implicit start
  and reload configuration loading; product owners retain loader authority.
- AC-002: Shared typed bounded VICI inventories serve installed, streamed and
  frozen clients. Separate event/request sessions; incomplete frames, timeout,
  disconnect or ambiguous identity are unknown. Preserve rekey overlaps and
  exact IKE/ESP CHILD/XFRM matching. Timeout never proves mutation cancellation.
  Restrict the control socket to existing authorized service identities.
- AC-003: Only authorized persistent connections use `dpd_action=restart`,
  `keyingtries=0`, `start_action=trap|start`, `close_action=trap`, `unique=no`.
  Retransmission uses 1s timeout, base 1.5, five retransmissions, 10% jitter and
  no cap. Preserve DPD intervals, customer rekeying/native randomization and
  IKEv2 MOBIKE. Cold, suspended and unselected Static paths have no retries or
  traps. Switching removes authority before exact SA termination and teardown
  verification. Explicit proactive refresh runs after recovery.
- AC-004: Classify ownership/guard safety failures, proven local daemon/kernel
  defects, peer/path or required-coverage loss, and unknown evidence separately.
  Missing SAs, DPD, authentication rejection and BGP withdrawal alone cannot
  prove VM failure. HA monitoring remains observational; the controller owns
  repair and transfer. Preserve rearm as the sole standby Compute-start owner.
  A complete VICI inventory missing currently authorized connection or shared-key
  identifiers is a local daemon defect, including after automatic process
  restart. The existing recovery owner may reload only exact current policy
  under writer/ownership admission; unknown evidence and deliberate cold or
  suspended connections never admit loading. Preserve bounded durable attempts.
  Before HA reload, complete native absence of an authorized connection and its
  IKE sessions permits exact removal of that forgotten daemon's scoped kernel
  objects. Bind cleanup to fresh provider/peer admission; recheck local authority,
  policy and native absence before each deletion, then reobserve provider/peer
  authority before loading. Revoke lower-precedence traps before negotiated
  policies, then remove SAs; unknown priority or changed cleanup order blocks
  further effects. Share the original repair deadline and attempt.
  Preserve loaded paths, surviving sessions, rekey overlaps and unrelated state;
  credential loss alone never grants kernel teardown authority.
- AC-005: Confirmed required-coverage loss starts one persisted 30s episode,
  shared across connection failures/restarts/native retries. Static candidates
  retain 10s first, up to 5s subsequent, then restoration within the remainder.
  Preserve healthy forwarding, two healthy confirmations and 60s continuous
  health reset. Persist exhaustion/final selection and resume interrupted
  restoration without a new budget. Path expiry alone never fences an owner.
  Static route installation must not multiply full authority collection by the
  number of destination prefixes. Admit a bounded native route batch under the
  routing writer and recheck authority after it. Replaying already restored
  policy and routes retains native IKE recovery rather than suspending it again.
  For explicit VM-HA automatic Static selection, confirmed selected-path loss
  instead starts a per-connection 30-second monotonic observation delay. Require
  continuous current-authority DOWN evidence and two fresh usable alternate-path
  confirmations at least five seconds apart before selection. Default admission
  uses authenticated native SA/kernel identity plus assigned-source/interface-bound
  inner gateway reachability. This is a tunnel-path heuristic, not workload or
  remote-owner proof. No workload VM or configured workload probe is required.
  Existing explicit probes remain optional. UNKNOWN, health, clock rollback,
  process restart, or changed authority/selection reset the delay. Elapsed poll
  time alone does not reset the observed loss window. Backup proof freshness is
  independent: require two successful proofs at least five seconds apart and
  within thirty seconds at admission. Recheck selected-path DOWN health and
  active authority after synchronous probe work. A stale proof restarts only
  confirmation counting. Start the new operation's execution budget at admission,
  excluding time already spent observing and probing. The existing persisted exhausted episode
  is retained as evidence and never renewed. A late usable remote backup may
  admit a new bounded 29-second connection-only mutation operation after that
  episode, including after a 180-second remote outage. Automatic Static promotion
  preserves the proven backup SA instead of suspending the whole connection.
  Under the routing writer, recheck selected-path loss and fresh candidate native
  bindings and inside-peer reachability. Suspend and remove only paths with proven
  DOWN evidence, preserving healthy and unknown alternatives and unrelated
  connections. Recheck candidate health after cleanup and configuration loading
  before the guarded route batch. A recovered selected path cancels promotion.
  The subsequent two selected-path confirmations include fresh inner-peer probes
  and have one separately persisted, nonrenewable 29-second observation window,
  capped at admission plus 58 seconds. It grants no mutation extension. Preserve
  exact kernel scope, writer locks, ownership and route guards, durable effect
  resumption, bounded cleanup and healthy unrelated forwarding. After terminal proven rollback,
  require fresh restoration proof, a 30s/60s cooldown and two new path proofs for
  bounded re-admission, at most three attempts per candidate in a continuous
  observed loss window. Preserve terminal receipts and never replace pending
  cleanup. Retry a pre-mutation scope rejection within those same bounds, because
  a stalled native read must not disable recovery for the whole loss window; real
  ownership ambiguity still never mutates. Fresh read-only rollback-authority checks
  receive a bounded observation allowance independent of the failed operation's
  expired effect deadline. They still require exact configuration, loaded names,
  routes and current authority, and grant no new mutation authority. A backup may
  fail after a route write; subsequent observation must withhold success or enter
  existing restoration on confirmed DOWN, without fencing the serving gateway.
  Confirmation scheduling must support all
  supported path counts without topology-sized proof expiry.
  Ordinary gateways, manual tunnel requests and BGP retain the existing policy.
- AC-006: At path-episode expiry, transfer only with fresh candidate coverage
  for every required destination, rechecked before transfer. Cold Static
  readiness is insufficient. Without such proof keep the safe owner and native
  retries. Genuine gateway failure and existing authorized transfer conditions
  retain stopped-former-owner and confirmed shared-allocation gates.
- AC-007: One new strict heartbeat version independently represents local
  gateway health, authority and destination coverage. A fresh owner with bad
  paths remains present. Missing/stale authority retains safety gates; no mixed
  version runtime fallback. Initial systemd readiness means guard/bootstrap
  ready, never waiting on VICI ordered after the controller.
- AC-008: The HA dataplane owner persists nftables drop-only protection for
  configured VPN destination intent and admitted BGP prefixes. Protected
  destinations may leave only authorized XFRM interfaces. Preserve local/VPC
  destinations and host control traffic. Withdrawals/restarts retain protection;
  only authoritative configuration/route retirement removes it. Install before
  forwarding/routes; uncertain ownership/protection retains the global fence.
- AC-009: Apply hashes/stages wheel, pinned VICI and exact OS installation/removal
  closure on both HA members before disruption. Bind effective units, plugins,
  masks and startup policy. Persist inhibition of old/new daemons, package
  autostarts, writers and timers while preserving operator policies. Prove
  quiescence, replace only approved packages/assets, and journal partial dpkg
  work. Reboot/process failure remains inhibited; same apply rolls forward the
  same approved operation. No broad upgrade, autoremove, reboot or legacy rollback.
- AC-010: Activate ordinary hosts through their owner and HA passive first with
  reciprocal current-version heartbeat proof and independent owner release.
  Verify exact runtime/artifact/loader/eligible SAs/routes/guards before release.
  Native runtime properties participate in no-op detection. Preserve dry-run
  and approve-disruption contracts and mutation-free second apply.

- AC-011: Verify public `apply`, `status`, `apply`, and VM/tunnel
  `failover`/`failback` commands against the final candidate, including the
  authorized existing Static and BGP non-production fixtures. Diagnose and
  repair failures at their authoritative owner; separate command success from
  independent bidirectional workload delivery.

- AC-012: A failed release may accept a corrective artifact through normal
  `apply` only after both earlier package operations completed, exact member,
  credential and route authority is unchanged, and both hosts are independently
  fenced under the previous locks. Preserve the failed transaction and complete
  guest journals as immutable audit records. Create a new approved transaction
  and fresh locks; inhibit startup and quiesce writers before replacement.
  Interruptions resume the new approved operation without erasing the failed
  trial. Package completion is independent of activation completion: native
  `installed` or `activating` records may be superseded only with their matching
  completed package-owner journal, exact installed native postconditions and
  completed conversion. Preserve the original runtime phase in the archive;
  never fabricate activation completion. Read-only preview may propose a fresh
  package closure while the old transaction remains pending. Incomplete package
  work continues to require its original artifact.

#### Negative Criteria

- No plaintext escape for failed prefixes, unrelated-route deletion, whole-FRR
  restart for one tunnel, path-only fence fallthrough or renewed recovery budget.
- Thirty seconds describes recovery after confirmed loss, not a detection SLA;
  DPD timeout applies only to IKEv1. Calculated 20.8s retransmission maximum
  requires native timing qualification and is not a workload guarantee.

#### Validation Method

Run source checks, authentic historical package upgrades in isolated Ubuntu 24.04
containers, native Linux and final-artifact live qualification as distinct lanes.
For release 0.6.6 qualification, freeze the five authentic VPNGW releases
0.6.1 through 0.6.5 and their wheel hashes. Exercise supported ordinary/HA
package and saved-state paths in Static/BGP from those artifacts to one frozen
candidate. Verify exact installation, dependency consistency and partial-package
recovery. Repeat the real package preparation with the identical selected request;
require identical installed package payloads and service assets, dependency
closure, configuration and retained recovery authority and startup inhibition.
Reinstalling the same packages is permitted in this container convergence check;
execution metadata may change and must be reported separately. Mutation-free
full-apply checks remain mandatory on live VMs. Container trials do not establish
connectivity or VM reboot behavior.
Live upgrade qualification starts only from the latest published stable release
covering SingleVM Static/BGP and VM-HA Static/BGP. Retain fresh
installations in all four modes, migration, bounded repair, command, forwarding
and recovery trials. This accepted split supersedes earlier all-predecessor live
qualification clauses; supported upgrade behavior remains unchanged. Measure
bidirectional workload traffic throughout all four live modes. Use a 120-second
soft target for normal-upgrade interruption and report overruns separately.
Require unchanged identities and mutation-free reapply.
Already-failed recovery is reported separately; missing live evidence blocks
release qualification, not implementation work.

Mixed HA standby materialization must suspend only Static connections while
preserving healthy BGP IKE identities when the daemon already uses the exact
current runtime configuration. Reuse requires a private, process-bound startup
receipt; missing, changed or unsafe evidence retains the normal restart path.
Ordinary apply still restarts. Prove completed Static connection and SA absence
before cold readiness; unknown evidence never proves absence. Existing BGP SAs
cannot satisfy candidate Static establishment. Preserve exact kernel cleanup,
writer serialization, former-owner fencing and shared allocation verification.

#### Test Method

Cover DPD, initial failure, peer DELETE, rekey overlap, permanent rejection,
redundant/sole-path loss, shared outage, real daemon/VM failure; cold/suspended
paths, stale candidates and maintenance; partial VICI/disconnect/event races,
wrong IDs and bounded cancellation; reboot/restart/timers/rearm/package starts
and monitor modes; every durable interruption boundary, partial dpkg and resume;
withdrawal/default/overlapping prefixes, healthy forwarding and restoration.

#### Evaluation Method

Use independent traffic and authoritative identity/ownership/guard observations.
No local, mocked, native, container or historical result substitutes for a
different evidence lane. Release qualification requires the complete accepted
combined final-artifact matrix; older releases have package qualification only
unless separately measured live.

<!-- /REQUIREMENT: REQ-034 -->

<!-- REQUIREMENT: REQ-035 status=active priority=P0 type=reliability -->
### REQ-035: One reviewed and resumable apply workflow

#### User Story

Customers use apply to converge gateway configuration and supported infrastructure,
redeploy, upgrade, migrate and perform bounded repair within and between releases.
Repeated invocation is safe and understandable. This explicitly approved refactor
extends the existing owners rather than introducing another persistent service.
Preserve supported CLI syntax, customer credentials, maintenance controls and
resource identities except effects explicitly included in an approved plan.

#### Acceptance Criteria

- AC-001: Produce one typed outer plan and result across ordinary, HA, attachment,
  route, replacement and supported recovery paths. Each effect names its owner,
  exact scope, prerequisites, interruption impact, postconditions and resume identity.
  Preserve existing execution owners and their authoritative effect receipts.
- AC-002: Separate desired-state parity, local runtime readiness, ownership safety,
  remote connectivity and unknown evidence. Remote outage alone never selects
  reinstall, service restart or VM replacement. Report converged configuration
  with degraded or unknown connectivity honestly. Unknown required authority blocks
  effects; maintenance remains authoritative.
- AC-003: Bind approval to the complete effect scope and persist metadata-only
  command intent before effects. Resume only the original approved effects. A
  pending attachment approval cannot authorize newly discovered guest work. A new
  artifact requires an archived successor, automatically admitted only by the
  exact package-update policy in REQ-043; expanded effects require fresh review;
  supported original-artifact resume remains available after interruption.
- AC-004: Distinguish unsubmitted, uncertain, accepted, successful and conclusively
  rejected operations. Settle uncertain effects before retry or replan. A timeout
  is not cancellation. Fresh planning after a definitive no-effect rejection must
  preserve the old history and require approval for its new request identity.
- AC-005: Reboot changes evidence, not desired intent or authorization. Resume
  only after fresh exact cloud, host identity, configuration, binding, inhibition
  and quiescence proofs. Never reuse an old boot observation as current authority.
- AC-006: Include ordinary product-managed VPC routes in the reviewed apply flow.
  Plan exact subnet/table/allocation identities and preserve unrelated routes.
  Existing matching routes can satisfy coverage without becoming product-owned;
  names alone never authorize adoption, modification or deletion. New route
  ownership requires exact creation receipts and a durable ownership ledger.
  Retire only exact owned routes after authoritative intent retirement or three
  complete consistent BGP absence observations within the admitted runtime policy.
  Unknown observations retain routes and never authorize withdrawal. Retain add-routes-local as a consumer
  of the same canonical ordinary route implementation.
- AC-007: For BGP, approval binds configured peers, destination policy, exact
  infrastructure scope and route limits. Fresh post-activation evidence may select
  destinations only within that frozen policy. Configuration changes, ambiguous
  ownership or observations outside the approved policy require replanning.
  Default-table conversion and subnet reassignment are distinct reviewed effects.
- AC-008: Unchanged apply performs no package installation, config/route writes,
  restart, cloud mutation or journal revision. Verify artifact files, dependencies,
  native package/service/loader policy, attachments, owned routing and guards.
- AC-009: Render a consistent outcome with completed and pending effects, separate
  health dimensions, retained inhibition and one exact recovery command. Add an
  explicit structured result mode without silently changing existing exit semantics.
  Preserve dry-run purity and existing approval flags while composing their scope.
- AC-010: Qualify public apply in all four topology/routing modes, same-release
  reapply, authentic supported upgrades, migration, bounded repair, combinations
  of guest/cloud changes, reboot, lost replies and every durable interruption
  boundary. Retain REQ-034 final-artifact traffic and identity gates.

- AC-011: Extend the existing ordinary agent with bounded periodic BGP route
  reconciliation, preserving initial deployment publication. A generated binding
  pins project/network, workload targets, Compute/NIC/allocation identities,
  configuration generation and a protected credential reference. Extend existing
  enrollment/recovery ownership to this responsibility without exposing secrets.
- AC-012: Deployment publication durably hands off to the runtime writer. Apply
  and manual route commands coordinate with that writer under the ordinary
  operation boundary; workstation locks alone are insufficient. Reuse destination
  admission, ownership and independent cloud readback. Preserve foreign routes,
  prefix limits, local-network exclusions and destination protection.
- AC-013: Fresh provisioning propagates connectivity=unknown when evidence is
  incomplete. Deployment completion never implies verified workload connectivity.
- AC-014: Recoverable admission conditions must not become permanent customer
  blockers across Single VM and VM-HA, in Static and BGP modes. Wait for known
  transient manager work within the original deadline and a bounded observation
  window; refresh authority afterward. Missing capabilities, unknown evidence and
  active competing writers remain distinct from transient manager work.
- AC-015: A positively verified healthy VM-HA no-op succeeds when a previous
  approval token is supplied. Surplus approval never authorizes new effects.
  Interactive recovery and replacement offer one default-No confirmation for the
  exact displayed scope; automation still requires explicit matching approval.
- AC-016: Classify changed interrupted intent before presenting a resume plan or
  mutating credentials. Permit a fresh reviewed successor for unexecuted plans
  and conclusively settled partial deployments. Inspect every participating owner,
  prove previous writers stopped, and reconcile uncertain requests through their
  original operation identities. Archive predecessor evidence through its owners
  and plan from actual state and current desired configuration. Never execute
  obsolete unsubmitted steps to retire a checkpoint. Settlement mutations require
  their own approval before the fresh deployment plan is separately approved.
  Dry-run and declined approval never settle, archive or mutate state. Unknown
  settlement, foreign identity and concurrent writers remain explicit blockers.
  Completed replacement ownership history must remain intact and must not be
  mistaken for active replacement work during later host-only recovery. Admit
  only complete history matching current member identities; unresolved replacement
  operations and incomplete or changed ownership remain blockers.
- AC-017: Package verification binds the active transitive VPNGW dependency
  closure rather than unrelated installed software. Preserve conflict checks
  before changing shared dependencies and reject ambiguity in the owned closure.
  Normal apply and vm-ha use a 120-second soft interruption target. Explicit
  --repair has no overall outage limit; never abandon accepted work to meet a
  normal-operation target.

- AC-018: Transaction-preparation failures retain a typed, sanitized cause and
  actionable recovery. Explicitly regress the interrupted desired-state mismatch
  and the convergence wrapper that formerly reported only
  apply-convergence-interrupted, phase-prepare-transaction, cause-unclassified.
  Known recoverable causes select their canonical recovery or safe replan before
  effects; foreign identity and competing writers never inherit stale approval.

- AC-019: Managed HA apply and repair reconcile runtime service-account identity
  through the SDK without requesting an unused CLI impersonation token. Keep the
  selected operator authentication for discovery and infrastructure execution;
  independently authenticate the retained managed runtime source and preserve
  exact IAM, authorized-key and source-digest checks. Ordinary explicit --sa
  retains its requested impersonation boundary.

- AC-020: Apply, vm-ha and their installed and pair wrappers share one sanitized
  failure model: plain-language reason with technical code, immediate next action,
  shell-quoted same-context repair command and any repair prerequisite. Cover
  parsing, configuration, authentication, dependencies, DNS, preflight, deployment,
  verification, dry-run and unknown failures. Populate recovery before JSON and
  pair-child publication, preserve result fields and exit codes, and emit once.
  Use the authoritative generated HA configuration after conversion. Help,
  successful no-ops and declined approval are not deployment failures; pending
  operations retain truthful resume guidance. Unknown causes stay unknown.
  Ordinary-to-HA streamed admission classifies import and execution failures
  even before its guest modules finish loading. Missing responses retain an
  unknown operation outcome and any available bounded process exit status,
  never an operator-interruption claim or raw guest stderr.
- AC-021: Final-candidate qualification retains 28 core cells: four topology and
  routing combinations by fresh apply, authentic ordinary upgrade, unchanged
  reapply, configuration change, interrupted resume, dry-run and repair followed
  by normal no-op. Add changed-intent successors, all failure guidance, HA vm-ha,
  and one HA BGP destroy then same-configuration fresh apply. Preserve regional,
  repeated recovery, native suites and strict traffic obligations. Historical
  passes and repair cannot substitute for new-candidate ordinary upgrade proof.
  Fresh deployment requires working default DNS; fixture DNS overrides prove no
  product DNS fix. Measure interruption separately from steady-state traffic.
- AC-022: Guest package planning never plans over dpkg work the product does not
  own, such as an automatic agent or Ubuntu update. While `dpkg --audit` reports
  incomplete work, re-sample it read-only for at most 30 seconds inside the
  request's observation budget, without spending the 180-second metadata-refresh
  allowance, and plan only from a package view read after the audit clears.
  Persisting work refuses before any effect with the closed, retryable
  `package_work_in_progress` code. It crosses the streamed guest, handoff and
  worker boundaries and renders member-scoped advice to retry the same apply
  after the other package manager finishes. Confirmed repair reinstall keeps its
  existing audit contract. A failed guest reply whose closed code has no specific
  advice remains an unknown failure but names that shape-checked code in its
  reason; anything outside the closed code shape is omitted, never raw output.

#### Negative Criteria

- No automatic access widening, credential replacement, maintenance override,
legacy rollback, unrelated-route retirement or deletion/recreation disguised as
healing. Every HA transfer retains former-owner Compute Stopped plus independently
confirmed candidate allocation ownership. No new orchestration framework or daemon.

#### Validation Method

Use source-level counterexamples and public-command regression tests, then native
Linux and independently measured authorized live workload trials. Report evidence
separately and preserve failed or intervened trial history.

#### Test Method

Cover pending SG-only approval plus new guest drift, unstarted SG intent plus a
corrective artifact, reboot during attachment apply, definitive CAS rejection,
uncertain accepted mutations, remote-only loss, unknown authority, maintenance,
foreign routes, dynamic BGP selection and a mutation-free second invocation.

#### Evaluation Method

The command must converge or give a precise safe blocked result without extending
approved effects. A successful process exit alone never proves working VPN traffic.

<!-- /REQUIREMENT: REQ-035 -->

<!-- REQUIREMENT: REQ-036 status=active priority=P1 type=feature -->
### REQ-036: Resumable paired regional gateway deployment

#### User Story

Operators generate and deploy reciprocal regional VPNs through ordinary gateway
configurations and existing deployment owners, without a new runtime daemon.

#### Acceptance Criteria

- Support same-region pairs only with two explicit distinct VPC IDs; retain
  project/gateway writer identity, disjoint workload prefixes, distinct endpoints
  and ordinary regional owners. In one project and region, gateway subnet names
  must also differ because names are project-region scoped. A shared VPC cannot qualify VPN traffic tests.
- Add pair create-config, pair apply and observational pair status. Generate two
  ordinary deployment files plus a pair manifest for Single-Single, Single-HA,
  HA-Single and HA-HA. Validate reciprocal prefixes, distinct private regional ASNs, mirrored
  inside addresses, matching crypto and every configured owner combination.
- The normal journey is `pair create-config --name NAME`, then
  `pair apply NAME/pair.json`. Default output is the private `./NAME/` directory.
  No seeds in a terminal starts the shared offline wizard; explicit interactive
  mode forces it. Two seeds retain deterministic generation; one seed, seeds
  with interactive mode, or headless generation without seeds fails clearly.
- The `pair --help` examples show `create-config`, `apply` and `status`
  as a complete creation, deployment and inspection sequence. Help identifies
  `a.config.yaml` and `b.config.yaml` as ordinary regional configurations and
  `pair.json` as their JSON coordination manifest, all under the private output
  directory alongside required recovery files.
- After successful pair deployment, support ordinary apply, confirmed apply
  --repair and observational status against either saved regional YAML, with
  separately selected regional authentication and no dependency on pair metadata.
  Limit administrative effects to the selected region (both local members for
  VM-HA); preserve retained VM/disk identity, pair intent and peer configuration.
  A repair may interrupt traffic and peer runtime may react. Preserve truthful
  readiness when the peer is unavailable, repair recovery and later pair reapply.
  Use pair apply for initial deployment and interrupted pair recovery. Standalone
  commands do not select manifest profiles or update saved pair intent; edits to
  that intent remain unsupported by pair admission.
- Exclude overlapping pair network preparation/settlement and standalone regional
  apply/repair through the same local project/gateway writer lock. Bind reciprocal
  endpoints only while holding both regional locks in deterministic order, before
  either YAML write. Fail fast on contention with the affected region and retry
  guidance; preserve filesystem/security failures as distinct failures. Reload and
  validate reviewed inputs after acquisition. Keep status observational and release
  regional locks before launching deployment children. This is local writer
  exclusion within the same user/runtime directory, not distributed locking.
- Ask shared routing/deployment defaults once and collect each side's project,
  region, profile, network/subnet, prefixes and explicit Single-VM/VM-HA choice.
  Derive names, members, ASNs, tunnel identities, reciprocal values and inline
  PSKs automatically. Preserve the ordinary configuration wizard.
- Confirm a combined redacted review before persisting a complete validated
  generation record. Publish the manifest last; interrupted publication resumes
  without new secrets or questions. Directory mode is 0700, private files 0600;
  a generated .gitignore excludes all contents. Reject foreign or changed output.
- Plain pair apply validates both sides, reviews and prepares networking,
  binds endpoints, reviews both structured deployment plans, deploys concurrently
  and verifies forwarding, encrypted routes and workload route coverage.
  Separate default-No confirmations approve exact networking and deployment
  effects. Planner/type-tagged approvals dispatch through their native owners.
  Headless use never silently approves new effects; advanced preparation,
  dry-run and per-side approval controls remain available.
- Hold one writer lock across orchestration; bind durable phase/approval recovery
  to configurations, profiles, artifact and reviewed effects. Reconcile ambiguous
  outcomes and partial endpoint publication before retries. Changed effects get
  a new review; preserve successful regional resources after partial failure.
  Show A/B progress, topology, regions, paths, readiness and exact recovery action.
  Report workload traffic as "not tested". Local delivery is independent of
  deferred live deployment and workload qualification.
- Persist stable path/assignment identities and protected shared credentials;
  repeats reuse them without regeneration or exposing secrets. Preserve supplied
  configurations and unrelated infrastructure.
- Preview both child scopes together. Persist and resume exact child deployment
  phases; prepare both regions and release their authorized origination phases
  before either waits for remote convergence. Verify both through existing owners.
- Persist optional per-region operator CLI profile names with the pair intent.
  Use the selected regional profile for network preparation, preview, deployment,
  resume and status; an inherited access token cannot override explicit selection.
  Omitted profiles retain ordinary inherited authentication. Never broaden IAM
  grants or regenerate assignments to compensate for unavailable credentials.
- Keep FRR responsible for BGP. Explain LOCAL_PREF and MED by traffic direction
  and peer-provider behavior; do not promise universally symmetric routing.

#### Negative Criteria

- No sequential full-ready wait before the peer is prepared, implicit VM-HA,
  secret-bearing manifest, duplicated deployment owner or runtime daemon.

#### Validation Method

Use deterministic configuration, resume and fault regressions across all supported
pairings, then Single-Single, both Single-HA orientations and HA-HA Static/BGP
trials in every configured owner combination. All pairings and the migration
coverage in REQ-023 are required for this release campaign.

#### Test Method

Cover repeat generation, incomplete manifests, rejected overlaps, interrupted
prepare/unlock/verification, cold startup, opposite endpoint selections, failures,
restart, automatic/manual failback, BGP route changes and MTU-sensitive traffic.

#### Evaluation Method

Judge exact identity/ownership/fencing, encrypted routing and independent
bidirectional workload evidence, never process exit or Established sessions alone.

<!-- /REQUIREMENT: REQ-036 -->

<!-- REQUIREMENT: REQ-037 status=active priority=P0 type=reliability -->
### REQ-037: Safe automatic HA activation recovery

#### User Story

An explicit apply or vm-ha operation repairs proven local activation faults in
Static and BGP deployments and continues within its reviewed authority, including
prerequisite upgrades for rotation and standby-policy enablement.

#### Acceptance Criteria

- Allow at most three evidence-selected command repair attempts shared across
  both members. Treat 120 seconds as a soft progress and interruption target,
  never an installation cancellation deadline. Persist reservations, effects and
  outcomes; elapsed time, reconnect and restart cannot replenish the allowance.
- Use one canonical package predecessor projection in the CLI and streamed guest,
  including approved obsolete-asset retirement. Preserve closed failure reasons
  from settled workers without exception text. Worker restart counters alone are
  not new evidence for repeating an unchanged automatic repair.
- Admitted package work survives SSH loss and Ctrl-C under its existing guest
  owner. Finish the admitted package phase while retaining startup inhibition;
  a reconnected coordinator must reprove authority before admitting activation.
- Observe owned live work even without progress; never kill it solely because
  time elapsed or launch overlapping effects. Resume only after authoritative
  process, cgroup, native-job and package-lock settlement.
- Diagnose native package subphases and Python installation inventory. Use exact
  staged archives and protected prospective checkpoints for owned Python repair;
  unknown ownership, pre-existing missing metadata and foreign changes block
  automatic file restoration. Completed distributions are not reinstalled.
  An already checkpoint-owned Python cache may have a regenerated timestamp
  only when its source, compiled code, interpreter, size and permissions remain
  exact. Never refresh the saved before-image or relax target verification.
- Diagnose required failed/inactive services, incomplete approved configuration
  and package installation separately from remote outage, unknown evidence,
  maintenance and authority conflict. Only confirmed local faults select repair.
- Preserve exact artifact, configuration, policy, identities, current-boot fences,
  ownership and route proofs. Complete an approved package closure; never select
  an arbitrary newer artifact, replace credentials or override disabled policy.
- Resume a verified migration SSH prerequisite from its exact published receipt.
  Later approved Compute revisions must not regenerate predecessor provenance.
  Retain fresh Compute and lifecycle checks, exact pins and private identities,
  command/child receipt matching, and rejection of foreign or changed trust.
  SSH publication must not remove unfinished ordinary-to-HA package ownership;
  reattach the original reserved worker without changing its admitted request.
  Preserve its approval only when it matches the active lifecycle transaction;
  changing a fresh preview digest must not change the admitted worker identity.
- Preserve completed standby-restoration history during later activation when
  canonical promotion-receipt proof and the installed cluster, allocation and
  member pair match. Current configuration, exact apply lock and boot fence remain
  mandatory; active, blocked, unsafe, malformed or foreign restoration evidence
  grants no activation authority. Never delete history to admit activation.
- Recover classified transient authority reads within the same operation before
  SSH or guest effects. Waiting for fresh evidence consumes no corrective attempt;
  denied access, invalid credentials after bounded refresh, malformed evidence and
  confirmed identity drift grant no authority. Preserve the original operation,
  artifact, receipts and repair history when waiting ends or the caller detaches.
- Carry one cumulative observation deadline across dispatch, authentication,
  Compute, SSH and guest inspection. Bound read attempts with backoff and jitter,
  account for SDK retries, and reject late evidence. These bounds never cancel
  accepted package work or replenish the separate three-repair allowance.
- Resolve exact SSH client identities and approve both package plans before
  concurrent package workers start. Workers must not discover local keys, build
  artifacts or plan dependencies while the command owner services cloud reads;
  changed authentication inputs or incomplete plans block before worker effects.
- Preserve completion as complete, positively incomplete, unknown or blocked.
  Unknown observations cannot select a service, configuration or package repair.
  Keep the first failure distinct from the latest invocation failure and report
  pending authority without attributing a historical timeout to a later resume.
- Deferred work never creates a completed effect receipt. Bounded observation
  uses actual operation progress; repeated coarse status alone is not a stall.
- Complete prerequisite convergence before mTLS inhibition/prepare. A composite
  approval binds prerequisite and final intent; receipt-proven continuation
  preserves identities and rejects unrelated drift. Mid-rotation repair retains
  exact operation, epoch, trust and inhibition and never invokes generic apply.
- Keep command syntax, existing background repair budgets and mutation-free
  unchanged apply. Report first failure, attempted recovery and terminal proof;
  configuration convergence does not imply verified workload connectivity.
- Retain the normal-upgrade interruption target in REQ-029. Additional recovery
  windows are measured separately; exhausted or uncertain work remains safely
  fenced without claiming restored traffic.

- Controller observation distinguishes progressing, unavailable, contradictory
  and stalled evidence. Track meaningful operation and member progress even when
  aggregate status is unchanged. Continue within the existing operation deadline
  while progress is established; otherwise report pending with the exact resume
  command. The 120-second interruption target is not an observation timeout.

#### Negative Criteria

- No blind retries, repeated completion effects, lock deletion, inferred owner,
  autonomous background upgrade, permanent recovery daemon or recursive public
  CLI calls. Transient operation owners grant no independent activation authority.

#### Validation Method

Focused real-lock and journal fault tests, native Linux service checks, followed
by authorized two-member Static/BGP trials with independent workload measurement.

#### Test Method

Cover contention, slow/noisy SSH, lost replies, stopped services, stale policy
propagation, interrupted package work, three-attempt exhaustion, reboot, composite
rotation/policy continuation, unrelated drift, maintenance and remote-only loss.

#### Evaluation Method

Separate source/unit, native service and live workload evidence. Missing live
qualification remains explicit; historical failures are never erased by recovery.

<!-- /REQUIREMENT: REQ-037 -->

<!-- REQUIREMENT: REQ-038 status=active priority=P0 type=reliability -->
### REQ-038: Explicit disruptive reconstruction on retained gateway VMs

#### User Story

An operator can run apply --repair to reconstruct the complete VPNGW installation
on existing Ubuntu gateways without manually deleting checkpoints or replacing
VMs. Support ordinary and VM-HA deployments in Static and BGP modes, including
regional pairs. This explicit operation accepts a full VPN outage.

Recommend normal apply for convergence and upgrades, software repair on accessible
retained VMs, and a separately confirmed last-resort VM rebuild when retained guests
cannot be recovered. This recommendation imposes no command-order prerequisite:
operators may request repair directly, including for healthy or unchanged gateways,
and proceed within that invocation after the default-No outage confirmation. The last resort uses
canonical destroy followed by fresh apply from the same YAML through the SDK.
It is never an implicit VM-deletion mode of apply or apply --repair.
After verified destruction, fresh apply must not depend on the deleted guests'
private SSH host keys. Recheck absence before managed identity publication and
preserve explicit operator trust sources and exact publication recovery.

#### Acceptance Criteria

- Inspect exact targets, show the outage and reset scope, and ask a default-No
  confirmation before changes. No separate repair dry-run or user-supplied digest
  is required. Declined or missing confirmation makes no changes. Ordinary apply
  preview and confirmation contracts remain unchanged.
- Use a shared concise confirmation presentation for ordinary, VM-HA and regional
  repair. Lead with "Normal apply is recommended for routine convergence." Then
  describe software reconstruction and traffic interruption, list exact VM/disk
  targets, and state the rebuilt and retained scope and absence of an overall
  outage limit. Ask "Continue with software repair?" with No as the default;
  regional pairs group targets by region and ask once for both regions. Yes
  continues the current invocation; No or empty input cancels, and EOF or
  interruption grants no repair authority. A recommendation never creates an
  admission condition. Existing access, target and safety checks remain binding.
- Immediately after confirmation, show animated repair progress on interactive
  stderr with the current stage, member and elapsed time. Cover preparation,
  dependency resolution, staging, isolation, package installation, activation
  and final verification, including resumed work. Show bounded wait-state updates
  for SSH, existing writers and package workers. Noninteractive stderr retains
  useful stage transitions without terminal control sequences; JSON stdout stays
  one terminal result. Stop the display on success, failure and interruption;
  presentation failures never change repair authority, deadlines or outcomes.
- Per-deployment pre-confirmation failures identify the failed repair inspection
  stage and distinguish operator credential acquisition, provider authentication, provider
  permission denial, runtime credential verification and SSH authentication when
  typed evidence exists. Preserve the underlying diagnostic and nonzero outcome;
  unknown causes remain unknown. Expose no raw exceptions, keys or provider replies.
  Recovery output keeps the same repair retry command without presenting a required
  preceding normal apply or duplicating the same command as a numbered step.
- Admit repair before old deployment resume validation. Missing or malformed
  journals, changed desired digests, broken package imports, altered product
  assets, failed services and broken managed node identities select reconstruction
  rather than manual internal-state cleanup. Do not require old apply completion.
- Preserve Ubuntu, VM and disk identities, IP allocations, SSH access, external
  peer credentials and unrelated resources. Uninstall and freshly reinstall the
  complete managed VPNGW stack even when installed versions match: purge exactly
  the product-exclusive managed native packages behind a removal simulation that
  aborts on any removal outside the declared set, remove the product Python
  distribution and its metadata before wheel installation, and never remove
  shared third-party infrastructure packages; reconstruct generated assets,
  managed node mTLS, HA generations and operational state.
  Preserve canonical writer-lock inodes and reconstruct owner-private managed
  certificate storage, including ordinary repair before subsequent HA conversion.
  Before archiving ingress services, retire and archive only the exact obsolete
  product-owned SSH service/socket dependency. Preserve customer SSH configuration;
  modified or unsafe product dependency files require review before service changes.
- Independently exclude old writers and reconcile accepted cloud/package effects.
  Confirmed reconstruction may retire an exact idle handoff owner after all
  submitted phases have known outcomes. Preserve its evidence and exclude new
  work; never execute old unsubmitted steps or interrupt an active package phase.
  Use package-independent persistent boot inhibition outside reset directories.
  During confirmed repair, wait for ordinary service-manager shutdown within
  the existing guest request deadline. A normal stop timeout must not be cut
  short by an earlier quiescence poll limit. Continue only after independent
  process, job and descendant checks; unresolved writers remain blockers.
  A stopped member without proven inhibition requires verified external isolation
  before Start; isolate cloud mutation access as well as workload traffic.
- Keep exact resource identity, pinned SSH and former-owner Stopped/allocation
  proof before promotion. Recoverable product damage is handled automatically;
  inaccessible hosts, unavailable packages, exhausted storage and unresolvable
  provider effects remain explicit genuine blockers, never fake success.
  Unavailable signed package repositories report their DNS, outbound-access or
  repository prerequisites rather than a misleading checkpoint failure.
- APT metadata refresh uses a shared 180-second maximum, shortened by the
  remaining bounded inspection/staging request or phase deadline with ten seconds
  reserved for cleanup. Do not reset deadlines after input transfer or change
  durable installation-worker lifetimes. Keep other command limits unchanged.
- Report metadata timeout, enclosing-budget exhaustion and recognizable DNS,
  transport, TLS, signing/key, metadata-time and repository-configuration failures
  through allowlisted diagnostics. Mixed, truncated and unrecognized evidence
  remains unknown. Bound captured stderr to 64 KiB in memory and never expose
  raw output or repository identities. Preserve CLI/JSON shape and generic fallbacks.
- Bounded repair-control cancellation must stop owned observation subprocesses,
  reap their direct children and remove temporary APT metadata. Preserve staging
  before disruption, verified archive reuse, signatures and ownership. Do not
  add retries, mutate external network/trust settings or trigger VM replacement.
- Repair settlement reads each retained member's provider operation inventory
  once per pass and treats a listed operation that already carries terminal
  status as settled; only operations without terminal status wait individually
  under the existing per-operation bound. Settlement, retirement and power
  transitions report member-scoped progress with bounded waiting updates, the
  initial cold stop and the stopped-isolation verification use distinct phase
  labels, and cloud stops order the serving owner last.
- Archive old bytes securely without requiring them to parse. Bound repair
  archive, payload and native staging retention to the current and previous
  repair operations. Retain a minimal
  durable repair record outside the reset footprint. Resume interrupted repair;
  changed intent requires a freshly confirmed successor after effect settlement.
  A completed repair followed by confirmed --repair starts a new reconstruction.
- Reject combinations with dry-run, disruption-digest approval, replacement,
  migration, network preparation and independent credential-rotation modes.
  Pair repair confirms the complete scope once and propagates repair authority
  to its children; both prepare before release and originate before peer waits.
- Report reconstruction separately from workload connectivity. Remote-only loss
  never triggers repeated installation. Normal apply after repair is unchanged.
- For a genuine blocker to reconstructing the retained VMs, explain the cause
  and offer explicit destroy followed by ordinary apply with the same YAML.
  Never run teardown automatically. Settle prior cloud requests and exclude old
  writers before deletion; identity uncertainty, missing authorization and
  unavailable provider operations remain blockers to destructive fallback too.
  Explain that VM and disk contents are lost and full outage continues until
  fresh deployment and peer connectivity are verified.
  Successful destroy automatically retires obsolete repair authority so the
  unchanged YAML can be applied as a fresh deployment without manual cleanup.
  Normal apply after standby replacement must retain its exact historical
  Compute/disk ownership through later approved transactions and repair. This
  history never authorizes replay of an old effect or adoption by resource name.
- This opt-in contract explicitly supersedes old-state equality, node-identity
  preservation and normal recovery-only package restrictions for repair only.
  Ordinary apply, rotation and automatic recovery retain their existing contracts.

#### Negative Criteria

- No VM/disk deletion or recreation, broad OS purge, foreign route removal,
  TOFU, privilege expansion, unguarded boot, duplicate uncertain cloud effect,
  silent success, permanent repair daemon or manual checkpoint-edit instructions.

#### Validation Method

Qualify the exact candidate through source, native installation and authorized
live tests. HA-VM BGP is first priority; all remaining campaign scenarios remain
required. Explicit repair has no overall outage limit or two-minute acceptance
criterion. Measure and report its outage separately. Per-request bounds, exact
writer exclusion and accepted-effect settlement remain necessary. Qualify one
HA BGP destroy followed by ordinary apply using unchanged YAML, independently
proving old-resource absence, replacement identities, healthy HA and VPN traffic.

#### Test Method

Cover customer-shaped interrupted desired-state mismatch, malformed and absent
records, missing imports, corrupt same-version binaries, identities, both members
Stopped, either former owner, concurrent writers, package contention, lost replies,
reboot and interruption at each repair phase, regional cold pairs, confirmation
cancellation, repeated repair and mutation-free ordinary reapply. Preserve prior
failed trials and protected handoff authority.

#### Evaluation Method

Prove retained resource identity, byte-verified installation, safe owner/standby,
encrypted bidirectional traffic and complete coverage. Report repair outage
separately from steady-state loss and normal-upgrade targets. No release readiness
claim until final-artifact obligations pass independently.

<!-- /REQUIREMENT: REQ-038 -->

<!-- REQUIREMENT: REQ-039 status=active priority=P0 type=feature -->
### REQ-039: Consolidate HA lifecycle orchestration into apply

#### User Story

Use one public apply workflow for Single and HA deployment, verification and
reconciliation, with explicit conversion, identity rotation, healing-policy and
software-repair actions. Remove duplicated command orchestration without changing
existing effect ownership or weakening deployment safety.

#### Acceptance Criteria

- Remove public vm-ha without an alias. Preserve existing apply options, exits,
  result fields, pair-child reporting and ordinary deployment behavior.
- Plain apply reconciles the explicit YAML topology and checks configuration,
  artifact and infrastructure parity before a healthy no-op. Runtime controllers
  remain the sole continuous healing, rearm and failover owners.
- Explicit --convert-to-ha preserves Single YAML and publishes separate HA YAML.
  REQ-045 adds verified ordinary convergence before HA preparation.
  A protected source-to-candidate record makes repeats with either YAML and a
  custom output idempotent, including later legitimate HA edits. It selects
  configuration only; existing lifecycle/cloud checks still establish authority.
- Expose --rotate-mtls and --standby-auto-healing enabled|disabled through apply.
  Preserve specialized prerequisite composition and typed exact approvals. The
  new --approve accepts only the displayed HA domain and cannot combine with
  another approval flag. Conversion, rotation, policy and repair are exclusive.
- --output and --force are conversion-only. Force can repair the permissions of
  an exact candidate, never replace conflicting YAML or authorize cloud effects.
- Keep repair before normal HA metadata interpretation, one default-No repair
  confirmation, retained Ubuntu VMs/disks, no repair dry-run and no outage cap.
- One outer invocation owns the canonical lock, progress, diagnostics and final
  result. Preserve effective project/region and generated HA configuration in
  resume and conditional repair guidance; help, no-op and declined approval are
  not failures. Dry-run has no file, allocation, settlement or archive effects.
- Preserve predecessor settlement, exact provider operation identity, fresh
  approval, stopped-former-owner fencing and verified candidate allocation.
- Current delivery acceptance needs one final-build HA BGP live pass for apply,
  repair, conversion with both-input repeats, rotation and healing-policy flags.
  Defer the full matrix and repeat campaigns; report that reduced coverage
  explicitly and never promote historical passes to the final build.

#### Negative Criteria

- No public-command recursion, duplicate locks/results, implicit conversion,
  implicit full repair, automatic resource adoption or automatic policy enable.
- No new migration shim, runtime ownership framework or relaxed traffic criterion.

#### Validation Method

Run focused, full local and installed regression lanes; freeze artifacts before
isolated live apply/repair/action/conversion checks and independent health and
traffic verification. Preserve failures and all remaining full qualification IDs.

#### Test Method

Cover repeat conversion, edited HA candidate, conflicting source/selectors/files,
crash publication, concurrent writers, exact approval domains, malformed repair
metadata, interruption/resume, dry-run, JSON, installed entrypoints and pair cleanup.

#### Evaluation Method

Separate implemented, locally verified, focused-live verified and fully qualified
claims. An unresolved runtime reproducer prevents a tested release-candidate claim.

<!-- /REQUIREMENT: REQ-039 -->

<!-- REQUIREMENT: REQ-040 status=active priority=P1 type=reliability -->
### REQ-040: Reuse exact-commit release qualification

#### User Story

Maintainers need shorter delivery with complete, identity-bound validation and
recoverable publication rather than repeated or unrelated work.

#### Acceptance Criteria

- AC-001: Require the VPNGW CI and shared publisher contract producers for the frozen
  merged commit before tagging. Bind native, historical-upgrade, lint, unit/safety
  and build results to trusted run/attempt and artifact identities. Move offline
  dependency-install coverage into CI before removing duplicate release suites.
  Publication retains tagged runtime version, final wheel build, installation and
  CLI smoke checks plus independent remote byte verification. Optional cloud UAT
  is not a new release prerequisite. Existing HA and non-HA contracts are unchanged.
- AC-002: Preserve user checkout state, original release identities and required
  protection, review, failure and cleanup gates.

#### Negative Criteria

- NC-001: Never treat missing evidence, skipped required jobs, uncertain effects,
  expired artifacts or unrelated successful runs as qualification.
- NC-002: Do not activate the disabled AI controller or overwrite published data.

#### Validation Method

Focused source regressions and workflow contract tests, followed by independent
installation and deployed workflow evidence at their respective boundaries.

#### Test Method

Cover exact identity, failure and skip rejection, stale attempts, concurrent
observation, interruption, duplicate notifications and retained evidence expiry.

#### Evaluation Method

Compare selected test inventories and repeated work; report observed timings and
separate local checks from deployed qualification without claiming unrun tests.

<!-- /REQUIREMENT: REQ-040 -->

<!-- REQUIREMENT: REQ-041 status=active priority=P1 type=feature -->
### REQ-041: Collect bounded private support evidence without deployment effects

#### User Story

Operators need one automated diagnostic ZIP for a private support ticket, including
an interrupted HA deployment, without upgrading gateways or disturbing recovery.

#### Acceptance Criteria

- Include the exact operator YAML as `operator/customer-config.redacted.yaml`,
  replacing only secret values and public addresses. Preserve source bytes outside
  sensitive spans: comments, formatting, duplicate keys, unknown fields, aliases,
  extensions and configuration mistakes. Never reconstruct it with a field allowlist.
- Locate sensitive source spans with the existing YAML tokenizer/composer; resolve
  secret-bearing anchors and every duplicate occurrence without expanding secret
  references. Mask configured tunnel PSK literals throughout diagnostic evidence.
- Use consistent per-bundle aliases for public IPv4/IPv6 addresses and prefixes in
  every artifact, including dictionary keys. Retain non-public addresses, default
  routes, names, IDs, paths and other non-secret evidence. Keep the reverse map only
  in memory; generate reports and checksums from sanitized retained bytes.
- Record source changes, omission outcomes and redaction counts in the manifest.
  Never persist raw config, raw-config hashes, secrets or reverse mappings. Unsafe
  source spans omit the YAML with partial evidence, never an unredacted fallback.
  Existing invalid-scope failure, CLI options, limits and exit codes remain.

- Preserve an owner-defined diagnostic checkpoint projection: operation kind,
  initial/upgrade classification, safe pending/completed effect identifiers,
  selected/pinned digests, settlement and explicit omissions. Never widen arbitrary
  maps or export raw journals to recover omitted metadata.
- Distinguish operator-to-gateway SSH TCP22 evidence from inter-gateway mTLS TCP9443
  evidence, with source/time and unknown outcomes. No peer SSH requirement or new
  active connectivity probe; listener/rule presence is not reachability proof.
- Confirm successful archive creation separately from evidence coverage. Routine
  journal and fixed log-tail history limits stay in archive metadata and the summary,
  without terminal warnings. Warn for other gaps, including unavailable or invalid
  evidence, timeouts and current-state truncation. Preserve truthful manifest
  completeness and exit codes; bounded history is not a gateway-health verdict.
  State that known credential patterns were automatically redacted, that redaction
  is not exhaustive and that sharing requires private support handling.
- Decode journal text and byte-array messages before credential redaction. Preserve
  malformed-record accounting. Project firewall objects independently within the
  existing per-probe byte and object bounds so ordinary rule counts do not exhaust
  an unrelated shared traversal budget.

- Provide support-bundle as the only public diagnostic command; replace collect-logs
  without an alias. Require local config; accept optional project, region, output
  ZIP and RFC3339 since selectors. Support ordinary and HA groups, existing 0.6.5
  nodes and damaged agent installations through a standalone read-only probe.
- Collect workstation artifact provenance and lifecycle checkpoints; per-member
  HA, heartbeat, mTLS, fence, service, host, network, IPsec and BGP evidence;
  scoped cloud ownership, allocation, routes, security groups and operation state;
  and redacted diagnostic journal messages and command output. Distinguish unavailable, partial,
  changed and not-applicable evidence from healthy observations.
- Retain operational identifiers other than public IPs for private support. Export typed fields plus broader redacted
  log messages and command stdout/stderr by default; exclude credentials, keys,
  unredacted config, user data, environment and unrestricted process arguments,
  packet captures and XFRM cryptographic material. Report omissions and scan the
  final safe export. Never write raw source material into staging files.
- Bound collection to five minutes, two member workers, thirty seconds per guest
  probe, two MiB per probe, sixty-four MiB uncompressed and twenty-five MiB compressed.
  Aggregate public status may use at most ninety seconds of the remaining total
  budget while reserving twenty seconds for archive finalization.
  Default journals to twenty-four hours; explicit since is at most seven days.
  Preserve current state before oldest-log trimming. Capture paired observations.
- Publish a private non-overwriting atomic ZIP, summary and versioned manifest.
  Exit zero means complete, one a valid partial bundle and two no valid bundle.
  Never upload automatically or mutate deployment state, trust or cloud resources.
- HA activation reports the exact failed readiness predicate and member, preserving
  first versus latest failure and distinguishing expected apply fencing. Preserve
  the existing predicate, ownership, timeout, lock and deployment persisted-format contracts.
- Explain artifact-changed through selected versus pending wheel digests; installed
  CLI version alone is not the selected deployment artifact. No automatic recovery.

- Export schema v4 with coverage outside event arrays, exact/lower-bound counts,
  acquisition intervals, stable evidence references and explicit unknown retention.
  Collection completeness never promises diagnostic sufficiency or gateway health.
- Include recognized error context, boot/invocation and monotonic chronology,
  cloud-init stages, five one-second resource intervals, PSI and scoped OOM facts,
  normalized clocks, component versions and managed-service listeners.
- Produce an offline evidence index, timeline, summary and analysis guide from the
  final retained records. Historical failures are not explained by non-overlapping
  current samples. All generated text follows the same privacy policy.
- Keep the existing fixed stack and gateway-independent probe. No model calls,
  automatic analysis services, active connectivity tests or gateway upgrades.

- Reuse established deployment SSH credentials and exact host trust, including
  public-key-file configuration and operator overrides. No separate collector
  setup is required when that existing access is usable.
- Display live per-member progress and stage-specific failures with connection
  attempt state and actionable guidance. Distinguish cloud-only from guest evidence.
- Capture actual public status output, native HA status, service status, journals,
  fixed product/bootstrap log tails and host resource commands. Preserve unknown
  ordinary messages after targeted credential redaction; report omissions and
  residual disclosure risk rather than claiming an absolute secret-free archive.

#### Negative Criteria

- No unredacted logs or raw config/API dumps, automatic trust enrollment, remote installation,
  secrets discovery, credential changes, writer locks, restarts or cloud mutations.
- No claim that diagnostic delivery proves an unresolved customer HA cause fixed.

#### Validation Method

Run synthetic privacy and read-only invariants, bounded failure and installed-wheel
smokes, existing HA regression tests and the required exact-commit release lanes.

#### Test Method

Exercise unreachable members, authentication failure, corrupt and changing state,
old or broken agents, injected secrets, limits, output races, all activation
predicates and owner-replacement behavior without live customer access.

#### Evaluation Method

Separate local, installed, CI and published artifact proof. Operational identifiers
remain private support information. Declare partial evidence and unrun live recovery.

<!-- /REQUIREMENT: REQ-041 -->

<!-- REQUIREMENT: REQ-042 status=active priority=P1 type=reliability -->
### REQ-042: Diagnose the VM-HA peer heartbeat channel instead of failing opaquely

#### User Story

Operators whose network path blocks the VM-to-VM heartbeat endpoint need status
and apply to name the blocked channel and its owning fix, instead of a generic
activation verification timeout that leaves locks behind without a cause.

#### Acceptance Criteria

- The node agent classifies every failed peer heartbeat send over the managed
  mTLS channel (TCP 9443 between member addresses) as exactly one of timeout,
  refused, unreachable, tls, or protocol, and publishes peer send health
  additively in the status document heartbeat section while schema version
  stays 6: last-success age, last-error age, error kind and consecutive
  failures. The wire heartbeat format is unchanged.
- `status` renders a degraded member reason `peer-heartbeat-endpoint-unreachable`
  with an Action naming TCP 9443 and the customer-owned security-group rules
  when sends persistently fail as timeout, unreachable or refused while the
  peer heartbeat is not fresh; a persistent tls kind renders
  `peer-heartbeat-tls-failure` with managed-mTLS recovery guidance. Both codes
  pass the CLI and support-bundle safe-reason allowlists.
- `apply` proves the peer channel inside the fenced verification step through a
  bounded per-node `verify-peer-channel-node-N` gate before the long per-node
  fenced waits. At gate expiry a latest classified failure aborts through the
  existing first/latest activation diagnostics. A resume whose transition
  already started skips the gate exactly like the fenced step.
- Failure persistence means at least ten consecutive failed send attempts,
  including retries within a publication; it does not mean ten elapsed seconds.
  A successful send resets the counter. Status and apply share this classifier.
- The 30-second peer gate distinguishes healthy, failed and unknown evidence.
  Healthy uses the existing accepted peer-channel success predicate. At expiry,
  only the latest classified connection/TLS failure aborts. Missing, late or
  otherwise inconclusive evidence remains unknown and continues into the
  existing full fenced verification. Retain earlier classified observations as
  historical diagnostics, never as proof of current failure or recovery.
- Activation verification progress names the member index, current check and
  unmet condition, current-window elapsed/remaining seconds, and total elapsed
  verification time. Remaining time comes from the actual monotonic deadline;
  presentation never extends it or changes verification authority. Interactive
  progress uses the existing bounded cadence; noninteractive output retains one
  terminal row per phase with timing and historical unknown-evidence warnings.
  JSON stdout and existing result/status schemas remain unchanged.
- Preserve sequential per-member 30-second peer gates and 300-second fenced
  waits: two members can consume 660 seconds excluding other work. There is no
  shared command deadline or completion estimate. No new configuration, probes,
  runtime timers, ownership changes or dependencies are introduced.
- VM-to-VM TCP 9443 is documented as a customer-owned security-group
  prerequisite beside the existing `security_group_ids` documentation.
- Support bundles retain the new typed heartbeat send fields and the existing
  peer freshness fields under the established allowlist policy.
- Every automatic failover decision durably records one specific trigger:
  suspicion start and automatic stop admission name exactly one of
  peer-transport-stale, owner-authority-stale, owner-health-sample-stale,
  owner-identity-mismatch, cloud-attachment-drift, owner-path-transfer or
  owner-appears-fresh (a planned transfer), with the failing predicate
  evidence, including fallback readiness, as boolean and age values only. The trigger is recorded as a dedicated controller journal
  decision event at suspicion start and at automatic stop admission, passes
  the existing redaction allowlists, and changes no failover timing,
  suspicion window or decision rule. The strictly validated persisted
  checkpoint and transfer lineage are unchanged; the decision observer
  additionally persists the latest decision event to a durable
  failover-trigger file (vm-ha-failover-trigger-v1) in the agent state
  directory, and support bundles collect it under the existing allowlist
  policy.
- Heartbeat and failover timing is unchanged: the 1 s send cadence with 5 s
  suspicion and 10 s staleness remains as validated conservative against
  RFC 9568 VRRP defaults, corosync token defaults and etcd tuning guidance.

#### Negative Criteria

- No separate prober daemon, no additional periodic traffic, and no probing of
  anything beyond the configured peer endpoint. No cloud security-group
  mutation. Raw socket or TLS error text never reaches status documents or
  bundles; the existing redacted transport messages are preserved.
- No heartbeat schema version bump and no wire format change. Readers access
  the new fields optionally, so older agent status documents keep rendering
  with existing behavior.

#### Validation Method

Run the full unit suite with type and lint gates, plus the focused transport,
publisher, runtime-status, status-view and projection tests for this feature.

#### Test Method

Inject each classified failure kind through the fake transport; prove publisher
recording with the fake clock; assert the written agent status fields; render
the new status reasons and Action including healthy and foreign negative cases;
prove that a latest classified failure aborts at peer-gate expiry while unknown
evidence continues into full verification with historical diagnostics. Check
remaining budgets, terminal progress and JSON stdout isolation, and prove
projection retains the typed heartbeat fields.

#### Evaluation Method

On the live test pair: normal apply safely upgrades an interrupted 0.6.5
operation to the selected candidate and status confirms healthy operation.
Unchanged apply converges without unnecessary installation or restart. Explicit
apply --repair is a separate reconstruction test, followed by healthy status.
Peer-channel fault injection remains separately scoped qualification.

<!-- /REQUIREMENT: REQ-042 -->

<!-- REQUIREMENT: REQ-043 status=active priority=P1 type=reliability -->
### REQ-043: Converge supported releases with ordinary apply

#### User Story

Installing a new CLI release and invoking apply upgrades existing gateways in
place. Same-artifact apply reconciles configuration and supported drift or succeeds
without unnecessary installation/restart when already converged. Release changes
alone never require explicit full repair, and a release-only upgrade on a healthy
pair interrupts traffic only during one coordinated failover. Preserve existing
resources, credentials,
maintenance policy, strict host identity and independently verified ownership.

#### Acceptance Criteria

- Bind all first-party agents, scripts and managed service assets to one immutable
  wheel version and digest; derive their file identities from that wheel. Retain
  compatible third-party dependencies and freeze their exact resolved versions and
  hashes per operation, without introducing independent component release numbers.
- Before gateway mutations, every apply owner, including ordinary, HA, replacement
  and explicit repair, rejects a verified installed VPNGW release newer than the
  selected CLI-compatible release. Added components are normal upgrade work.
  Existing confirmed repair may perform its guarded boot of a stopped VM to
  observe identity, but must gate reconstruction before package/state effects.
  Distinguish proven absence, unknown identity, same-version drift and a valid
  distinct editable artifact; never infer parity from version text alone.
- Retire obsolete managed scripts, units and drop-ins only from an exact verified
  predecessor manifest bound into the successor before preparation replaces it.
  Revalidate contents, ownership and paths under locks; preserve boot fencing,
  journal stop/disable/remove/reload effects and verify absence. Unknown ownership
  blocks required retirement, not an independently safe additive upgrade. Never
  remove shared third-party packages merely because a dependency is retired.
- Fresh ordinary provisioning must distinguish installed release evidence from
  its own transaction journal during quiescence. Unknown or partial pre-existing
  installations remain blocked without exact operation-owned resume authority.
- A subsequent ordinary apply must admit its exact product-owned underlay service
  dependency, retain its hash in environment identity, and reject altered or
  unrelated management dependency drop-ins.
- Cover interrupted initial activation as well as retained upgrades through the
  existing settlement and successor owners. Keep unknown writers pending, preserve
  predecessor pins/history and require fresh review for expanded effects.
- Report concise per-member release alignment separately from runtime health
  and unknown running-process identity. Status additionally reports the release
  loaded by the running services when the agent provides it and warns when
  running services predate the installed release; older agents without that
  evidence render as not observed. Keep role, maintenance and inhibition rules
  authoritative; do not start services merely because they are inactive.

- Package preparation, staging and installation failures preserve their guest
  cause. The guest worker persists a root-only failure log inside its durable
  worker directory, returns a typed failure code with the exception class and
  a bounded sanitized detail, and the CLI maps typed package failures to
  specific causes and next actions instead of an unknown-cause fallback.
  The worker's journaled output reaches support bundles under existing
  redaction; the failure log stays in the member's worker directory.
- Apply, repair and package messages identify gateway members by node
  identifier plus zero-based member index; no surface renumbers the same
  member differently.
- Before approval, the apply plan reports each retained member's verified
  installed release from the durable per-member release record beside the
  selected CLI release and states the upgrade's traffic impact: a rolling
  transition interrupts VPN traffic only during the coordinated failover,
  while the stopped-pair upgrade interrupts both members until activation
  completes.
- When the only change on a healthy retained pair is a supported release
  upgrade — unchanged configuration generation, matching heartbeat wire
  capability between the installed agents and the selected artifact, healthy
  cross-pinned managed mTLS with no pending mTLS operation, enabled two-member
  auto-healing and no pending operation, lock or transfer lineage — ordinary
  apply performs a rolling transition: upgrade and verify the standby while
  the owner forwards, perform one planned coordinated failover with full
  fencing as the only traffic interruption, wait for automatic restoration of
  the former owner and upgrade it in place, and leave ownership on the newly
  upgraded member without automatic fail-back. Ineligible changes keep the
  coordinated stopped-pair upgrade and the plan states why. Post-install
  digest divergence completes through a disclosed coordinated tail. Every
  rolling failure class reports a specific typed cause with corrective
  actions.
- Each member's verified installed release is recorded durably in the
  lifecycle immediately after that member's installation verifies, by the
  rolling, coordinated and repair paths alike, so interrupted or failed
  upgrades leave a truthful per-member record.
- Ordinary apply plans a workload-subnet set change against the retained
  managed route targets as an explicit adoption and retirement effect naming
  the added and removed subnets and route tables, admitted only through
  interactive approval, updating the persisted route targets and runtime
  binding so the owner reconciles routes in adopted tables and retires
  ledger-owned routes from removed tables. Resume, corrective and recovery
  paths keep reporting the specific managed-route-scope-changed cause with
  its corrective actions.
- Resolve the exact CLI-compatible deployable wheel automatically for release,
  editable and standalone installs. Verify content and provenance, retain referenced
  artifacts by digest and never select arbitrary newest local wheels.
- Resume original-artifact work with its original identity. A new artifact uses a
  separately recorded successor after owner-specific settlement. Automatically
  admit only a proven same-scope package update; expanded resource, credential,
  trust or interruption effects require fresh approval. Revalidate under owning
  locks and preserve each predecessor, artifact pin and settlement receipt.
- Cover preparation, completed preparation, continuation, partial activation,
  interrupted settlement and successive interrupted upgrades. Unknown writers
  and uncertain cloud effects remain classified pending/blocking conditions.
- Actual apply may convert an exact legacy v1 SSH receipt to canonical v2 only
  after strict SSH and current Compute/lifecycle identity verification. Changed
  keys require a separate independently authenticated reconciliation, never TOFU,
  blind pin replacement or disabled verification. Publish atomically with CAS.
- Report specific SSH, artifact, ownership and remote-status causes in human and
  structured output. Recovery commands retain explicit overrides but omit selectors
  already supplied by YAML. Status remains read-only and truthfully reports health.
- Qualify authentic 0.6.1 through 0.6.5 upgrades for ordinary/HA static/BGP paths.
  The authorized live pair must pass normal apply, healthy status, unchanged apply,
  healthy status, explicit repair and healthy status with retained VM/disk identity.

#### Negative Criteria

- No implicit full repair, automatic downgrade, trust bypass, silent adoption,
credential rotation, stale approval reuse, or cosmetic health success.

#### Validation Method

Focused state-machine, trust, provenance, CLI and status tests, required project
checks, installed and historical-release lanes, then frozen-candidate live trials.

#### Test Method

Exercise all supported interruption frontiers, a second interrupted successor,
negative expanded effects and races, invalid provenance and trust conflicts;
prove no-op behavior and independent health after normal apply and repair.

#### Evaluation Method

Keep implemented, locally verified, historical-release and focused-live evidence
separate. Preserve failed and intervened trials. Missing identity evidence is a
specific prerequisite, not proof of successful automatic recovery.

<!-- /REQUIREMENT: REQ-043 -->

<!-- REQUIREMENT: REQ-044 status=active priority=P1 type=feature -->
### REQ-044: Preserve physical local and control routes across VPN aggregates

#### User Story

Ordinary and VM-HA IPv4 gateways retain local workload and control reachability
when a VPN advertises a less-specific aggregate. Existing normal apply upgrades
this behavior without new public flags, configuration fields or opt-in workflows.

#### Acceptance Criteria

- One shared reconciler validates the primary physical NIC and DHCP router, owns
  persistent workload, HA peer and outer endpoint routes, and independently
  verifies their kernel paths before protocol/forwarding readiness.
- Networkd persistence follows DHCP renewal. Boot preparation precedes protocol
  services through an acyclic startup and shutdown dependency graph. Wait directly
  for physical networkd readiness; do not order preparation after an aggregate
  network target that itself depends on FRR. Passive maintenance may restore owned routes without forwarding,
  export, cloud-write or promotion authority. Existing fencing remains mandatory.
- Preserve connected and foreign routes; exact conflicting ownership fails with
  a diagnostic. Never perform prefix-wide route deletion or global foreign-route
  management changes. Network reconfiguration requires fencing and proof that
  unrelated unmanaged routes will not be removed.
- Preserve more-specific VPN routing and withdrawal no-leak protection. Reject
  exact contradictory roles. Keep existing default-route behavior and IPv4,
  single-primary-interface scope; no VRF or IPv6 expansion. REQ-046 separately
  adds explicit source-selected enforced routing, including external IPv4 /0.
- Ordinary cloud routing admits RFC1918 strict supernets of local exclusions;
  retain equal/contained/special/default exclusions, foreign conflicts and HA
  route selection. Do not split aggregates into synthetic cloud prefixes.
- Admit revised semantics only through exact fenced normal-apply preparation
  after independent underlay/no-leak verification. Admission is distinct from
  completed deployment and promotion. Runtime mutations require exact admission;
  pending predecessor plans recover through fenced deployment before activation.
- Report unknown or failed route proof as not ready. Preserve actionable first
  failures, sanitized support evidence and existing public status interfaces.
- Full software repair reconstructs managed networking before routing admission.
  Preserve exact persistent-route ownership through reset; never interpret a stale
  networkd filename or an archived readiness receipt as current network readiness.
  Include every underlay writer in repair guarding and quiescence.

#### Negative Criteria

- No customer access, manual route injection as product proof, automatic foreign
route adoption, blind downgrade, or claim that every possible topology works.

#### Validation Method

Focused unit/integration checks, native Linux networkd and namespace tests, then
frozen-artifact isolated Nebius ordinary/HA static/BGP qualification with real
bidirectional traffic, DHCP renewal, reboot, failover and clean v0.6.7 upgrades.

#### Test Method

Cover broad/narrow/equal prefix relations, /32 physical addresses, off-subnet
DHCP routers, route collisions, interrupted writes, stale proofs, unchanged
apply, timer convergence, no-leak withdrawal and current default-route behavior.

#### Evaluation Method

Keep source, native runtime and live provider qualification separate. A release
recommendation requires independent lab acceptance; customer changes stay with
the customer and use specific on-premises advertisements where possible.
For v0.6.8 only, the operator explicitly waives live validation at every release
step. Required local and CI validation still applies. This release exception
does not establish unperformed live acceptance or resolve observed packet loss.
For v0.6.9, the operator selects focused local regression checks and live HA/BGP
full software repair with the final candidate, followed by unchanged reapply,
on one retained pair with independent health and encrypted traffic checks.
Clean upgrade is blocked by the unfinished predecessor repair baseline and must
not be claimed from recovery. No
container, interrupted-recovery, additional topology, or destroy/recreate campaign
is required for this scoped delivery. Other modes remain supported by the shared
implementation but are not live-qualified by this campaign. For the v0.6.9
publication follow-up, the operator explicitly waives further live testing at
every step and delegates repository commit, review, PR, protected merge and
release publication. Full local `make all` and required CI must pass. Preserve
the historical traffic-loss finding and blocked clean-upgrade qualification;
the waiver does not establish unperformed acceptance.

<!-- /REQUIREMENT: REQ-044 -->

<!-- REQUIREMENT: REQ-045 status=active priority=P0 type=feature -->
### REQ-045: Prepare ordinary gateways before HA conversion

#### User Story

A single `apply --convert-to-ha` invocation upgrades and verifies its retained
ordinary gateway before beginning HA conversion, in both BGP and Static modes.
The operator need not discover the required ordinary-upgrade ordering manually.

#### Acceptance Criteria

- Before candidate publication, passive-address reservation or HA effects, invoke
  the existing ordinary apply owner against the preserved ordinary source. Older
  releases upgrade normally; matching releases verify exact artifact, dependencies,
  managed assets, runtime, tunnel configuration and owned routes. Version text alone
  is insufficient. Keep the same selected immutable release through both phases.
- A diagnosed local software failure may enter the existing explicitly confirmed
  repair workflow only when its admission is satisfied. Never infer repair need
  from generic recovery advice. Preserve default-No confirmation, retained resource
  identity and fresh ordinary verification after repair. Unknown identity, newer
  guest releases, unavailable observations and uncertain operations remain blocked
  or pending; they must not trigger speculative reconstruction.
- Continue to HA only after verified ordinary convergence. Cancellation, required
  approval, pending work, unknown evidence and failed verification stop before HA
  effects. Ordinary approval never authorizes HA resources or interruption effects.
- Reuse the existing command lock, diagnostics, effect owners and single terminal
  report. Preserve exact interrupted-operation authority. Candidate or locator
  existence alone never proves conversion has started; validated HA ownership
  routes retries to HA recovery without ordinary apply against a converted host.
- Explicit HA input continues through its owning HA workflow. An ordinary retained
  guest that still needs a release upgrade cannot bypass prerequisite convergence
  by supplying an HA candidate directly; return actionable source-upgrade guidance.
- Keep dry-run non-mutating and preserve effective selectors, protected source and
  candidate provenance, exact artifact identity and distinct approval domains.
- The CLI verifies its product-owned package, runtime, tunnel and route evidence.
  Workload traffic probes and private workload VMs are test fixtures only: do not
  create them from conversion or report end-to-end traffic as verified without a
  separate actual probe.

#### Negative Criteria

- No public-command recursion, duplicate transaction owner, implicit full repair,
  forced downgrade, version-only readiness, speculative success or legacy shim.
- No ordinary apply after HA effects have started and no stale HA approval reuse
  after source convergence changes the observed deployment.

#### Validation Method

Negative-control orchestration tests, focused owner regressions, full local checks,
and frozen-candidate live conversion from authentic older ordinary BGP and Static
installations through the single conversion entry point.

#### Test Method

Cover older, matched, drifted, newer and unknown release states; pending/resumed
upgrades; cancellation and approval separation; eligible and ineligible repair;
existing candidate versus started HA ownership; dry-run and single-result JSON.
Independently verify retained VM/disks, exact artifacts, routes, exclusive shared
ownership and private workload traffic before and after conversion, then clean up.

#### Evaluation Method

Report source, local, installed and live proof separately. Historical candidate
passes are not evidence for the new orchestration. Preserve failed trials and
classify any recovery intervention before replay.

<!-- /REQUIREMENT: REQ-045 -->

<!-- REQUIREMENT: REQ-046 status=active priority=P0 type=feature -->
### REQ-046: Declarative source-selected enforced VPN routing

#### User Story

Operators select workload subnets and IPv4 destinations, including Internet
traffic, that must use one VPN connection or drop. Normal apply owns the full
configuration lifecycle; the customer peer owns onward routing, NAT and return
routes. Existing configurations without enforcement keep their behavior.

#### Acceptance Criteria

- Optional connections[].enforced_routing requires nonempty source_subnets and
  destinations CIDR lists. Every source applies to every destination. Sources
  resolve to exact whole workload subnets covered by gateway.local_prefixes;
  reject ambiguity, partial subnet selection and gateway subnet selection.
- The block accepts an optional enabled flag defaulting to true. A disabled
  block keeps full structural validation, while active-policy checks such as
  cross-connection destination ownership and the BGP import filter apply only
  while enabled. It compiles to no enforcement intent, and normal apply retires installed enforcement through
  the same proven-predecessor restoration as block removal while the block
  stays in the YAML. Re-enabling performs a fresh cutover under the same
  approvals. The wizard asks whether to enable enforcement now, default Yes,
  emits enabled: false when activation is declined, and the flag is
  documented beside the feature.
- Multiple destinations and 0.0.0.0/0 are supported. Same-VPC traffic retains the
  provider's immutable internal routing. IPv6, domains, ports and user priorities
  are outside this feature. Preserve local_prefixes and existing BGP filters.
- Static enforcement destinations supply route intent. BGP requires each exact
  destination to be advertised and accepted from the named connection; no
  synthetic defaults, widened import filters or cross-connection fallback.
  A withdrawn finite destination cannot borrow a broader enforced route from
  the same connection.
- Source/destination/ingress-qualified guest policy routes and persistent guards
  prevent fallback to direct egress. Gateway-originated control and outer IPsec
  retain the physical Internet path. Cloud intent persists through path loss.
- Apply resolves source identities, verifies guest protection, prepares complete
  private route tables and switches only selected subnet attachments. Default
  egress displacement is explicit and journaled; preserve unrelated routes and
  reject conflicting foreign routes. Interrupted operations resume idempotently.
- Explicit YAML removal restores only a proven unchanged predecessor. Retain old
  and new enforcement obligations until cloud transition commits. Repair,
  replacement, HA, conversion and destroy preserve/retire exact ownership.
- A finite prefix explicitly listed in both remote_prefixes and enforced
  destinations retains ordinary VPN forwarding for unselected workload sources.
  Selected sources still use the named connection or drop; never extend an
  enforced-only default to unselected sources. Preserve ordinary more-specific
  routes, withdrawal behavior and Internet reply forwarding.
- Full controller snapshots sample local readiness after cloud route-proof
  collection, retaining strict rejection of unsafe or unknown native state.
- VM-HA preserves stopped-former-owner fencing and shared-allocation confirmation.
  Existing public command contracts and unconfigured behavior remain supported.
- create-config asks per connection with default No. No omits the block; Yes
  collects both lists, validates locally and summarizes policy. Preserve offline
  authoring, cancellation/back/help, hidden secrets and atomic publication.
- Qualify BGP-HA and Static-HA using wizard-generated configurations in two
  isolated Nebius projects, multiple sources/destinations, unselected controls,
  Internet egress, route/path loss, VM failover, normal upgrades and retirement.
  Automated external firewall fixtures supply customer-side NAT/default routes.
  Preserve failed evidence, distinguish fixture setup from product transitions,
  independently verify final artifacts, and delete only campaign-owned resources.

#### Negative Criteria

- Never replace the gateway's physical default with a VPN default, restore direct
  workload egress on tunnel failure, or permit forwarded workload bypass merely
  because a public destination is a VPN/control endpoint.
- No new runtime daemon, hidden manual route step, compatibility shim, or claim
  of live success from mocked/unit checks. Preserve unrelated user changes.

#### Validation Method

Focused schema/wizard/compiler and lifecycle checks, native Linux/FRR/strongSwan
packet and restart tests, make check, relevant integration tests, align and code
review, followed by independently observed BGP-HA and Static-HA live campaigns.

#### Test Method

Cross-product source/destination cases, default-No round trip, exact BGP import,
static route placement, unsafe foreign state, route withdrawal, interruption,
configuration retirement, completed destroy followed by ordinary recreation,
enforced-only BGP readiness, tunnel loss, HA fencing and unchanged-command regression.

#### Evaluation Method

Compare declared intent with cloud attachment/route readback, native rules/routes,
IPsec/BGP state and independently observed workload egress. Report local, native
and live coverage separately; retain unmet criteria rather than claiming success.

<!-- /REQUIREMENT: REQ-046 -->

<!-- REQUIREMENT: REQ-047 status=satisfied priority=P0 type=feature -->
### REQ-047: Recover standby safely across owner revision changes and release upgrades

#### User Story

Either surviving gateway restores its stopped peer under enabled auto-healing,
independent of preferred role. Normal apply upgrades retained gateways to the
installed CLI release and handles approved one-time restoration-state conversion.

#### Acceptance Criteria

- Preserve promotion receipts; issue separate controller-owned revalidation proof
  only with the original ownership-incarnation baseline, exact current attachment,
  stopped alias-free peer, current route authority and matching committed policy.
- Ownership loss, missing history, foreign identity or competing writers cannot
  gain automatic recovery authority. Missing legacy history requires fresh
  operator authority through normal apply, never fabricated continuity.
- Retry eligible transient Start failures for 300 elapsed seconds with five-second
  spacing, durable accounting and no nested submission retries. Accepted operations
  are observed without duplicate Start even when ownership proof subsequently drifts.
- Keep a separate 300-second readiness deadline after Compute Running. Preserve
  budgets across restarts and revalidation; only new operator recovery renews them.
- Apply converts v0.6.9/v0.7.0 state once under writer quiescence, settles accepted
  operations and restores eligible stopped members using the exact CLI artifact.
  Interrupted apply resumes its existing operation without refilling retry budgets.
- Status and sanitized support bundles distinguish authority, policy, retry,
  operation and readiness failures, retaining the first failure and coverage gaps.
- Requirements, design, README, changelog, capabilities and tests remain aligned.

#### Negative Criteria

- No promotion-receipt rewriting, manual state edits, automatic traffic failback,
new public command, legacy runtime reader, non-HA regression or customer fixture data.

#### Validation Method

Deterministic unit and composed integration tests, local historical-package upgrade
checks for authentic v0.6.9/v0.7.0 artifacts, make check and wheel provenance checks.
The original implementation task excludes live testing. A separately authorized
follow-up validates both unplanned owner-shutdown directions on the retained test
pair, with product-only automatic recovery, exact artifact evidence and independent
traffic, ownership, route and readiness checks. This focused follow-up does not
replace the complete release qualification matrix.

#### Test Method

Exercise both roles, revision drift, ownership ABA, policy/identity changes,
accepted operations (including blocked legacy journals without result files),
crashes before retry scheduling, malformed optional diagnostics and revalidation
evidence, deadline/clock boundaries and interrupted conversion.

#### Evaluation Method

Require passing local checks and exact candidate artifact evidence; report runtime
and customer deployment outcomes separately from implementation evidence.

<!-- /REQUIREMENT: REQ-047 -->

<!-- REQUIREMENT: REQ-048 status=active priority=P1 type=feature -->
### REQ-048: Support workload subnets in a different project from the VPC

#### User Story

In some tenant hierarchies, such as a single-region landing zone, a network team
keeps the VPC in a network project and workload teams create their subnets and
resources in separate workload projects, so the VPC is not duplicated. vpngw
assumed that the VPC, subnets and gateway share one project. Operators must be
able to keep the VPC, route tables and gateway in the network project and route
workload subnets of other projects within the same tenant in every gateway mode.
Cross-project selection is explicit opt-in. Single-project deployments retain
their existing safe route plans and configuration fingerprints.

#### Acceptance Criteria

- Before placing retained rollback route receipts under an installed BGP
  writer, prove it supports detached tables. Require an approved in-place
  upgrade when missing. Never withdraw or rebind routes on behalf of a new,
  unselected consumer.

- `gateway_group.additional_workload_project_ids` is the only new configuration
  key. It is an optional list of distinct project IDs excluding `project_id`.
  Omitted and empty lists select gateway-project workloads only and serialize
  identically to existing configurations. Nonempty lists require explicit
  `gateway_group.network_id`. Existing top-level fields retain their meaning.
- Before mutations, validate every configured additional project against the
  configured tenant and region through exact IAM reads. Prove the selected VPC
  and foreign workload subnets belong to that region using default-region
  name lookups correlated to their exact IDs; matching project defaults alone
  do not prove resource region in multi-regional projects. This release supports
  the configured common default region only. Unreadable, missing or mismatched
  identity fails closed. No region is inferred from an ID prefix.
- `validate-config` performs these read-only cloud checks for opt-in configs;
  existing project-only configs retain offline validation. Apply repeats
  admission with fresh evidence, including before network preparation.
- A workload subnet must be attached to the gateway VPC and belong to a project
  in the gateway project's tenant. The CLI uses the operator's credentials to
  verify a cross-project candidate before admitting it as a route target or
  enforced-routing source. It must be able to discover the subnet on the VPC
  and read the owning project's tenant through IAM.
  The subnet's `metadata.parent_id` identifies its project. The IAM v2 project's
  `metadata.parent_id` identifies its tenant. A subnet in the gateway project
  already shares its tenant.
- If a candidate belongs to a different tenant or its ownership cannot be
  verified, refuse it before making any route, attachment or runtime binding
  change for it. The same eligibility rule applies to ordinary discovery on the
  workstation and the agent, VM-HA target selection, enforced routing,
  `list-routes-local`, destroy and the support bundle. VPC-wide inventory must
  still account for all attached subnets when checking who shares a route table.
  Destroy verifies the current consumers of a managed route's table at preflight
  and before deleting the route, including when resuming.
- At runtime the gateway may act only on cross-project subnet IDs the CLI has
  verified and bound. Ordinary mode still lists subnets on the gateway VPC.
  Tenant verification must require no IAM project lookup by the gateway service
  account and no new grant in a workload project. Upgrades from published releases
  retain their gateway-project bindings. Deployments of the unreleased build
  that admitted cross-project subnets by VPC attachment alone must be redeployed.
- Every other managed object stays in `project_id`, including every route table
  vpngw reads routes from or writes to: a selected subnet on another project's
  route table is refused before any effect (`foreign-route-table`). Only subnet
  attachment updates may run in a workload subnet's project. A route owner
  re-observing a frozen binding or intent selects only the subnets of other
  projects it names, so state frozen before this change keeps matching. Enforced
  routing may use a selected subnet of another project as a source, in every mode.
- Cross-project opt-in requires private non-default route tables per selected
  subnet, reusing existing reviewed copy/attachment transactions. Without opt-in,
  ordinary mode retains its prior conversion rule and does not require work for
  a conversion-only no-route-delta plan. Plain VM-HA may retain a default table
  with exactly one selected consumer; shared tables remain unsafe for its
  independently bound route owners and require reviewed isolation. Enforced
  routing retains its safety isolation. Full VPC consumer inventory always
  includes unselected projects; no opt-out authorizes steering their traffic.
  Quota and permission failures retain typed causes and resumable journals.
  A denied VM-HA attachment can leave the pair stopped until permission is
  restored and apply resumes; do not claim nondisruptive recovery.
- Once a target passes the tenant check at admission, VM-HA verifies it before
  every route write by reading only the gateway-owned route table. The table
  must be on the VPC and list exactly the verified subnet in
  `status.assignment.subnets`. Any additional consumer stops the write. For a
  default table, also verify it is the network's default. The gateway's identity
  needs no access in workload projects.
- `project_id` keeps its meaning (gateway and network owner). Journal paths,
  runtime bindings, `route_runtime_id` and route labels are unchanged for
  single-project deployments. Workload-subnet projects are never persisted.
- In ordinary mode a release-capability gate refuses route commands on a VPC
  that has subnets of other projects (`cross-project-agent-required`), before any
  route or runtime binding effect, while any gateway runs an older agent. `apply`
  upgrades the gateways before its route step, so it passes. VM-HA installs a
  changed route target set only with the selected release on both members, so it
  needs no separate gate.

#### Negative Criteria

- No new command, persisted journal/runtime format, Terraform dependency, legacy
  reader, alias or migration shim. The sole YAML addition is the opt-in list.
- No partial inventory may authorize an effect, and no route table or route that
  vpngw does not own is deleted or modified.

#### Validation Method

Run focused unit tests, make check, relevant integration tests, alignment and
code review. Simulate different IAM tenant parents and denied project reads
with the same attached subnet and local prefix. Use the landing-zone lab for
same-tenant routing. Report simulated and live results separately.

#### Test Method

Shared, inherited and isolated route-table fixtures in each mode, workload subnets
of other projects, pre-change journals and bindings, and mixed-version refusal.
With the VPC and local prefix held constant, cover a second project in the same
tenant, a project in another tenant, and missing or unreadable project metadata.
Verify that only the same-tenant candidate can be admitted, including when
the CLI resumes an operation. Exercise CLI admission with and without access to the
workload project's IAM metadata, then reconcile an admitted target with a
gateway identity restricted to the gateway project.

#### Evaluation Method

Compare plans, routes and persisted state before and after on single-project
fixtures, and observe workload-project traffic through the gateway in each mode,
including VM-HA failover. Report local and live evidence separately.

<!-- /REQUIREMENT: REQ-048 -->

<!-- REQUIREMENT: REQ-049 status=active priority=P1 type=feature -->
### REQ-049: Consolidate Nebius API access in one package

#### User Story

Maintainers must be able to tell where vpngw calls Nebius. VPC reads were spread
over many modules in three client styles, with four gateway-network resolvers and
two subnet-scoping rules. The VPC topology reads, one resolver and caller-owned
request options introduced with REQ-048 belong in `src/nebius_vpngw/nebius/`
alongside all other reads, write submissions, SDK construction and operation
settling.

#### Acceptance Criteria

- All Nebius API calls (SDK construction, reads, write submission and operation
  settling) live in `src/nebius_vpngw/nebius/`. Source-audit tests enforce this
  for every feature. For REQ-041 the package returns a single route evidence
  page with its continuation token. Operational route inventory follows every
  page. Plans, journals and receipts stay with their features and
  call into the package. The package imports no deploy, agent or CLI module.
- One gateway-network resolver serves every caller and keeps REQ-009's order:
  explicit `network_id`, then `default-network`, then the only VPC, otherwise an
  ambiguous error. It fails closed when an existing gateway subnet is on a
  different VPC and warns when `default-network` is chosen while other VPCs exist.
- Exact-name lookups validate id, name and parent. Reads stay uncached and never
  return a partial inventory.
- One credential-aware factory, `NebiusClient.open(credentials)`, replaces the
  workstation, credentials-file, read and agent SDK constructions. The credential
  source is a `CliProfile`, a `BearerToken` or a `CredentialsFile`. A `CredentialsFile` can bind an expected service account,
  project and optional account name, and the client proves them before it is
  returned. One client owns one SDK for one lifecycle and is a context manager.
  It closes exactly once, also after a failed construction, and rejects later use
  with `NebiusClientClosedError`.
- Features reach the provider only through `client.compute`, `client.vpc`,
  `client.iam` and `client.operations`. Read policies are keyword-only
  where supported. `nebius/services.py` defines the signatures. No `client.sdk`, `client.cloud`,
  `ClientServices` or `CloudServices.over` remains. One submit, wait and settle
  implementation replaces the separate operation helpers.
- Services return only VPNGW-owned immutable values. These are frozen
  dataclasses with tuples and frozensets that hold the fields a real workflow
  consumes. Generated messages, enums, request classes, serialization and SDK
  exceptions stay in the adapter. A mutation is built inside the adapter as a
  `PreparedRequest`. It holds the request type, the exact serialized payload, its
  SHA-256 digest and the few immutable facts a workflow reviews. The workflow
  supplies the idempotency key when it submits. Features refuse an unprepared
  request before any receipt or RPC.
- The adapter translates provider failures to typed errors with safe context
  and retains the original cause. `NebiusError` exposes a `FailureKind`.
  Diagnostics exclude tokens, keys, PSKs, cloud-init and request bodies.
  Preserve the catch semantics of `NebiusIdentityError`, `NebiusReadUnavailable`,
  `NebiusClientClosedError` and `WorkloadProjectError`. Invalid local credential
  files can raise `ValueError`. Local deadlines can raise `TimeoutError`.
  Only a verified absence inside the caller's budget permits an optional miss.
- The caller owns the time budget. The package obtains fresh request options
  for each request and page or invokes the caller's runner. A bounded runner
  such as `read_vm_ha_cloud` derives each timeout from the time left and retries
  only within that deadline.
- Journal replay reproduces the recorded request bytes, digest and idempotency key
  unchanged. The accepted service and operation ID are persisted before waiting.
  A cold reopen binds to that service and ID without a live registry or a second
  submission. Replacement recovery verifies the approved request type
  independently of the payload digest, including when two operations encode
  identical bytes. A local timeout implies neither cancellation nor permission
  to resubmit.
- Preserve journal and receipt formats, recorded request bytes, idempotency
  keys, operation timeouts and poll intervals, and provider error classification.
  REQ-009, REQ-017, REQ-026 and REQ-041 semantics are preserved. Mutation
  settlement never enters the read-retry path.

#### Negative Criteria

- Consolidation adds no command, journal or runtime format, Terraform dependency,
  legacy reader, alias or migration shim. The sole YAML addition is the opt-in
  list. REQ-050 separately governs recovery evidence and rollback artifacts.
- Preserve approved retries and recovery of accepted operations. An ambiguous
  submission without proof of its transmitted key requires reconciliation.

#### Validation Method

Source-audit and focused unit tests per service family (including aliased and
indirect registry access, raw SDK dispatch and SDK-free guest imports), the
runnable `examples/nebius_client_daemon.py` against a fake provider, make check, integration
tests including the systemd lane, and code review, then live runs.

#### Test Method

Resolver order matrix, exact-name and typed-error cases, call-count and budget
assertions, an equivalence table per replaced operation helper (timeouts, poll
interval, retries, success and error mapping), and recovery tests that replay
in-flight journals.

#### Evaluation Method

Compare plans, journals and recorded requests before and after on fixtures, then
run ordinary apply and destroy, VM-HA planned failover and failback, and an
interrupted-apply recovery in a scratch project. Report local and live evidence
separately.

<!-- /REQUIREMENT: REQ-049 -->

<!-- REQUIREMENT: REQ-050 status=active priority=P1 type=feature -->
### REQ-050: Recover interrupted writes and restore a swapped route table

#### User Story

Operators need to recover a lost cloud reply across an upgrade and restore a
previous route-table attachment without risking a second unapproved change.

#### Acceptance Criteria

- Bind accepted HA deletes and attachments to the exact operation and target.
  Require terminal success and independent readback before clearing the receipt.
- For a submitted intent without an operation ID, retain the original request
  and key. Permit automatic replay only with durable evidence that the sender
  used that key. Recover a lost route creation from unique exact provider
  evidence even when the sender predates this guarantee.
- Support `add-routes-local --export-rollback`, `--rollback-file` and `--gateway`
  for an approved ordinary swap. Bind the private export and separate restore
  journal to the completed swap, gateway, subnet revision and exact request.

#### Negative Criteria

- No automatic key rotation, guess based on resource name, upgrade rewrite of
  old receipts or bypass of the gateway lock, HA fencing or drift checks.

#### Validation Method

Test interrupted submissions, unavailable lookups, wrong resource IDs and
successful cold recovery. Exercise export, restore and stale-file refusal.

#### Test Method

Compare submit counts, exact requests, journal contents and observed resource
identities before and after restart. Verify that unrelated changes survive.

#### Evaluation Method

Check route ownership and bidirectional traffic after recovery. Report simulated
failure cases separately from live changes.

<!-- /REQUIREMENT: REQ-050 -->

<!-- maintain-project-specs:requirements:end -->
<!-- markdownlint-enable MD001 MD013 MD024 MD041 -->
