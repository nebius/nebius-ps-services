# Implement Test

`implement-test` checks the standalone Implement instructions without a workflow
engine. Invoke `$implement-test` (or the native Claude form) for source checks;
use `$implement-test --destroy` only to clean an existing historical fixture.

The default verifier uses an exact local twelve-file closure and Python's
standard library. It checks explicit-only metadata, the exact `--continue`
session interface, presence of the completion gate and instruction tests.
These static checks do not prove that an agent follows the continuation loop.
It neither discovers a host installation nor imports
SDLC, Worktree, SQLite or a runner. Missing local inputs fail even when an
ambient installation exists.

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
