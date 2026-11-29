# SDLC TDD

`sdlc-tdd` is an Agentic SDLC skill. It is authored in this repository and is
installed into a Codex runtime only when `install-skills.sh` is run.

## What It Does

Define success before implementation by creating tests that prove the current
feature behavior and any planned end-to-end slice in the registered integration
worktree. The project checkout remains unchanged, and implementation seals the
TDD base before creating workers.

The root checkpoint records `current_phase: tests_red` or `tests_ready` with
`status: running`. The matching immutable checkpoint uses the same fields.
Expected-red and already-green evidence describe the test outcome; phase output
labels do not replace the run status or authorize sealing.

A counted `candidate_test_repair` may correct a proven defect in changed or new
tests already inside a blocked worker's claims. The classifier and Worktree
freeze exact stopped candidate eligibility and recheck it before normal fresh
recovery. Preserve the original acceptance-first order, pending repairs and all
failed evidence. Frozen harnesses, specifications, configuration, instructions
and shared fixtures remain excluded. Integration-baseline test revisions retain
their separate guarded preparation and sealing route.

After a sealed TEST revision, use ordinary future replanning for a fresh
replacement graph. Preserve started and superseded tasks, historical candidates
and evidence; retain exact original checks under fresh task and criterion IDs.
Ordinary replacements may leave `Diagnosis` and `Regression oracle` as `none`;
the counted TEST repair and pending parent obligations remain with their
continuation owner. Reacquire preparation/TDD observations and fresh acceptance,
rerun invalidated gates, and keep the initial TDD seal immutable. Post-evaluation
corrective tasks still require the exact diagnosis and original oracle.

## Main Boundaries

- Implement production code except minimal test-only fixtures.
- Delete or weaken tests to pass.
- Skip test execution unless environment is blocked.

## Primary Inputs

- Locked feature plan.
- Feature design.
- Requirement acceptance criteria.
- Existing test conventions.

## Output

- Tests exist and map to acceptance criteria.
- Planned slice contracts and cross-layer validation targets are covered or a
  blocker is classified.
- Test run evidence exists.
- Expected red or already-green state is recorded.
