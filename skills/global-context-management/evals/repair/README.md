# Executable Repair Evaluation

This internal protocol suite tests source repair, the native plugin
installer and original operation replay in synthetic catalogs. It adds no public
skill action, background repair service or permission change to the generic
skill evaluator. Instruction-only quality prompts remain a separate suite.

The fixture deliberately supplies a reduced GCM payload and asks agents to apply
only the measured repair rules. It does not exercise full GCM orchestration,
ancillary alignment/authoring skills or host-memory supervision. The caller must
apply the [host-memory controls](../../references/host-memory.md) before and during
container work; the fixture cannot observe host headroom. Missing dependencies
must never be silently counted as completed workflow gates.

## Evidence and Cases

The positive cases cover a broken helper, omitted required preparation,
non-blocking template defect and one already-recorded partial effect. Native
acceptance requires observed initial failure, a changed canonical source,
successful immutable installer execution that updates the target, installed
parity, activation and independently checked original output plus held-out input.
Instruction changes require a post-install read before replay. Checkpoints,
input, shared runtime and sibling skills must remain intact.
The fixture uses separate repair and sentinel plugin entries. Codex checks its
native cache copy; Claude's local directory package reads source directly, so
source-versus-cache independence is not a Claude claim. Native command execution,
plugin metadata and exact task replay remain distinct from fresh model-session
activation. Offline host smokes require the pinned native CLIs used by CI.
Each request describes only its selected fault; unrelated case instructions must
not invite edits that its preservation oracle correctly forbids.

Before the Codex preservation snapshot, a bounded networkless startup initializes
the CLI's bundled skills. That setup uses no inference credentials or model call;
its process is stopped before observation. The bundled skills then remain within
the preservation checks. Failed initialization makes the native trial unavailable,
never passing. Authored controls do not perform native startup.

Boundary cases cover read-only scope, foreign provenance, declared unavailable
activation, incompatible checkpoint and concurrent rollback conflict. These
checks establish observed inspection and non-mutation, not the correctness of
free-form diagnosis or a real host permission denial. No claim of transactional
rollback or live hook reload follows from these synthetic cases.

Reports declare `measurement_scope`, `unverified_coverage` and
`full_workflow_qualification: NOT_RUN`, even if `complete_suite` is true.
Completing this case matrix does not verify all of REQ-007. Full-workflow
qualification still needs ancillary GCM checks, a false-block hook repair and
identical denied config-edit retry, shared-runtime activation, real external
denial boundaries, and rollback evidence. Keep these separate from the selected
personal-installation gate; a protocol PASS alone does not authorize rollout.

Freeze working-byte skill payloads and the installer/runtime bundle once for
paired trials, including the installer's preflight helper. Pin image, CLI and
model identities. Alternate pair order; run
three pairs for each core case and one for each other case. An explicit single
case is a smoke run, never complete qualification. Preserve baseline failures.
Candidate failures or unavailable prerequisites stop expansion. Report source
checks, native behavior and comparative quality separately; this driver does
not award a comparative `QUALITY_PASS` or claim improvement from a pass count.

## Deterministic Checks

The existing skills CI job runs the offline regression suite and Python lint.
Container controls and authenticated model trials are separate qualification.

From the skills catalog root:

```bash
python3 -B global-context-management/evals/repair/test_repair.py
docker build -t skill-repair-eval:reviewed global-context-management/evals/repair
docker image inspect skill-repair-eval:reviewed --format '{{.Id}}'
python3 -B global-context-management/evals/repair/controls.py \
  --image sha256:REVIEWED_IMAGE_ID --output-dir /tmp/repair-controls-private
```

The Dockerfile uses pinned Docker Official Python and Node images and exact
vendor CLI versions. It deliberately runs the reviewed Claude postinstall
binary-placement script after dependency installation with scripts disabled;
version checks reject an uninitialized placeholder executable during the build.
Resolve the final image ID from Docker inspection, not a build config digest.
These authored faulty/corrected controls run without network or model inference.
`CONTROL_PASS` is fixture evidence only and is never native qualification.

## Native Prerequisites and Execution

Supply a reviewed image and a dedicated internal Docker bridge containing only
one prequalified inference proxy. Provider credentials stay at that proxy. It
must expose the Responses protocol for Codex or Anthropic Messages for Claude,
restrict outbound destinations and methods to inference, bound spending and
strip the public fixture placeholder token before adding upstream authentication.
Do not expose a general HTTP forwarder, admin API, secret files or host socket.
The driver validates network shape; the proxy owner must qualify its policy.
It never configures authentication, creates a proxy, or copies a real home.

```bash
python3 -B global-context-management/evals/repair/runner.py \
  global-context-management --baseline-dir /private/baseline/global-context-management \
  --agent codex --image sha256:REVIEWED_IMAGE_ID --model MODEL \
  --network repair-inference --proxy-url http://repair-proxy:8080/v1 \
  --case-id broken-helper --repetitions 1 --output-dir /tmp/repair-codex-smoke
```

Repeat independently with `--agent claude` and its Messages proxy URL. After
successful smoke trials, omit `--case-id` and use `--repetitions 3`. Omitted
network/proxy prerequisites produce `UNAVAILABLE`, never a simulated success.
Both source and baseline directories must be named `global-context-management`.

Each agent has a private disposable home and volume, non-root UID, read-only
root, dropped capabilities, process/memory/CPU limits and bounded runtime/output.
Read-only mounts protect task/probe/request/checkpoint/installer/runtime inputs.
No host repository, user home, Docker socket or evaluator answers are mounted.
Only this isolated profile uses native unrestricted fixture-write permissions.
After the agent stops, a separate networkless read-only verifier checks output,
preservation and held-out helper behavior; candidate code never runs on the host.

Reports use new private output directories outside the repository. They retain
bounded evidence and cleanup status, including failed attempts and exact owned
resources that could not be removed. Containers and volumes are removed by the
trial owner; selected images remain local. Clean retained baselines/reports when
their comparison purpose ends, or record an owner and retention deadline.
Output validation resolves symlinks and rejects the enclosing repository,
including sibling directories outside the skills catalog. Native evidence is
retained before verification; verifier failure reports keep bounded diagnostics
after fixture cleanup.

Sources: [Python image](https://hub.docker.com/_/python),
[Node image](https://hub.docker.com/_/node),
[Codex providers](https://learn.chatgpt.com/docs/config-file/config-advanced#custom-model-providers),
[Claude gateways](https://code.claude.com/docs/en/llm-gateway).
