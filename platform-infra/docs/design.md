<!-- markdownlint-disable MD001 MD024 -->
<!-- maintain-project-specs:design:start schema=maintain-project-specs/design-v2 -->
# Project Design

<!-- FEATURE: FEAT-001 reqs=REQ-001 status=ready delivery=implemented priority=P1 version=1 -->
### FEAT-001: Authenticated NAT fixture mirror selection

#### Requirements Covered

- REQ-001: Reliable isolated NAT SSH qualification.

#### Context Evidence

The module fixture README documents isolated Ubuntu systemd, real rendered
cloud-init, temporary keys and complete SSH/fail2ban checks. Hosted cxcli run
46656797171 failed during image dependency installation before these tests.
Its quiet Docker build omitted the underlying APT diagnostics. The unchanged
pinned amd64 Dockerfile also failed locally: archive and security HTTP
connections timed out, APT continued with empty indexes, then installation
reported missing packages. The exact hosted endpoint failure remains unknown.

#### Design Details

Use APT's native mirror+file transport. Main suites prefer the official Azure
mirror with archive fallback; security suites prefer security with Azure
fallback. Preserve suites, components and signing keys. Configure ten-second
HTTP waits, zero repeated attempts per endpoint and strict index-update errors.
Keep the package list, image pin, build/test limits, container isolation and
cleanup unchanged. Use plain Docker build progress to retain failure detail.

#### Selected Option

Reuse the bounded signed-mirror fixture configuration already exercised by the
VPN tests. Keep each Docker build context self-contained.

#### Alternatives Considered

An unchanged rerun cannot repair the locally reproduced single-endpoint
failure. Longer timeouts retain that dependency. Unauthenticated archives,
partial-index acceptance and skipped security tests violate the contract.

#### Implementation Boundaries

Own only NAT fixture Docker configuration and build diagnostics, fixture and
library documentation, and this scoped specification pair. Production Terraform,
cloud-init, SSH/fail2ban programs and live resources remain outside the change.

#### Test-First Success Criteria

- TDD-001: Retain the original failed build and its connection-error evidence.
- TDD-002: The repaired complete image builds with normal APT authentication.
- TDD-003: Existing cleanup contracts and hosted security checks remain required.

#### Validation Plan

Run Ruff, Markdown lint, paired-spec validation and diff checks. Review
configuration parity with the previously validated official mirror setup.

#### Test Plan

Build the exact amd64 fixture under local emulation, run existing runner tests,
and require the complete hosted cxcli and NAT qualification path.

#### Evaluation Plan

A local image build establishes dependency setup only. Hosted Ubuntu execution
must independently establish the real SSH and fail2ban checks. No live Nebius
provisioning or routing qualification is claimed.

#### Rollout And Rollback

Publish through the reviewed protected PR. Revert only the fixture change if
it regresses acquisition, preserving failure evidence and all test gates.

#### Done Definition

Focused source checks and the complete image build pass, then the ordinary
hosted CI verifies the existing security behavior on the final revision.

#### Implementation Evidence

The Dockerfile configures native mirror selection and strict bounded transport.
The runner emits plain build output. Relevant READMEs and Unreleased notes align.

#### Verification Evidence

Original pinned-image build failed locally before tests, with HTTP connection
errors and missing indexes. The repaired complete image passed locally with normal APT authentication on
the same amd64 base under emulation; its owned image was removed. Three existing
runner cleanup contracts passed in a restricted environment. Ruff, Markdown and
diff checks passed. Hosted verification of this change remains pending.

<!-- /FEATURE: FEAT-001 -->
<!-- maintain-project-specs:design:end -->
<!-- markdownlint-enable MD001 MD024 -->
