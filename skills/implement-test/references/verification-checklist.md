# Verification checklist

## Standalone source profile

- Explicit-only metadata and exact session actions match Implement instructions.
- Only the explicitly declared physical source closure supplies inputs; missing or
  changed files fail without an ambient host fallback.
- Instruction tests are collected and executed; empty, skipped, missing or
  failed required checks cannot produce PASS.
- Optional installed parity binds an explicitly selected installation and is
  rechecked after tests. Without it, installed parity is NOT_RUN.
- Compare the heartbeat state module without importing it. Keep CLI and file
  lock scenarios with the protected storage fixtures, outside the isolated
  queue suite. Run those tests separately when changing heartbeat behavior.
- Check local links and section anchors against the declared Implement
  documents. The repository tests check both directions of the Commit link.
  Standalone verification must work without a Commit installation.
- Optional report creation is private and exclusive; existing paths are refused.
- No SDLC, Worktree, SQLite, runner, native agent, live application or container
  is loaded, started or required.
- Source reports and historical native catalogs have distinct schemas. Ordinary
  source success cannot authorize a native trial or satisfy old preflight.
- Native behavior remains NOT_RUN until separately observed.

## Installed hooks and project support

Installer regression tests independently cover Codex and Claude closures,
optional hook-owner removal, mandatory generic safety and ordinary specification
publication. These tests do not turn installation into a required coding stage.
An active or unknown historical workflow remains protected by its owner; never
remove its authority merely to obtain a passing source check.

## Historical cleanup only

- Existing generation, host, catalog and resource ownership remain exact.
- Unknown native process or resource state blocks cleanup, not ordinary coding.
- Existing owner cleanup preserves sanitized reports and archived evidence.
- No new trial is created through retired `--create` or `--keep` forms.
- Historical fixture tests remain evidence for their own code, not current
  Implement acceptance or live AEP proof.
