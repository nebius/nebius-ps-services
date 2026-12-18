# Implement Test

## Using this skill

From the Implement development checkout, run `$implement-test` to check the
source contract. Read each reported stage. Installed parity and observations
from an actual native session each have their own evidence.

`implement-test` checks the standalone Implement instructions without a workflow
engine. Invoke `$implement-test` (or the native Claude form) for source checks;
use `$implement-test --destroy` only to clean an existing historical fixture.

The default verifier uses an explicit local source closure and Python's
standard library. It checks explicit-only metadata, public session actions,
instructions, checkpoints and deterministic queue behavior. The public contract
also checks that `--test-in-container` occurs only on start and continuation
forms. This static check never starts a container. It checks local
section links against the declared Implement documents. Repository tests
check links between Implement and Commit in both directions. The source profile
also checks local milestone commands, the delivery reference, independent
draft recovery and selective revalidation of changed inputs. Real Git
recovery tests live in `commit/scripts/test_implement_milestone.py`. Source
checks alone do not establish native delivery or hook activation.

The verifier compares heartbeat state module bytes without importing the
module. Protected storage and concurrent observers run separately in the
heartbeat fixture suite. The verifier
neither discovers a host installation nor imports SDLC, Worktree, SQLite or a
runner. Missing local inputs fail even when an ambient installation exists.

```bash
python3 -B implement-test/scripts/verify_implement.py
# Optional: compare the selected installation and create a fresh private report.
python3 -B implement-test/scripts/verify_implement.py \
  --installed-root /path/to/skills/implement \
  --report /path/to/private/new-report.json
```

Installed parity is explicit and separate from source checks. The report refuses
to overwrite an existing file. Native/application behavior remains `NOT_RUN`.
Source reports cannot mint or satisfy retained native-preflight authority.

The old multi-tier native trial depended on a runner that ordinary Implement no
longer uses. `--create` and `--keep` are unsupported for the redesigned skill;
no new trial is launched. Historical helper code and evidence remain available
for diagnosis and exact owner-checked `--destroy` cleanup. Their original
catalog may be needed to clean their resources, but is never required for
ordinary implementation or source verification.

See [SKILL.md](SKILL.md) and the
[verification checklist](references/verification-checklist.md). Existing
[live trial documentation](references/live-app-test.md) describes historical
fixtures, not the current Implement execution model.

The ordinary source closure includes Implement checkpoint/continue instructions,
the private heartbeat reference, the ready-queue reference, the pure queue module
and the atomic handoff helper. Queue tests exercise admission and recovery rules
without loading native hook state or dispatching workers. Its focused tests use
disposable Git repositories and private homes; they never stop jobs or resume an
implementation.

The ordinary source profile includes the typed orchestration-cycle regressions
in its isolated declared closure. It does not certify the separate three-hour
native planning and dispatch qualification.
