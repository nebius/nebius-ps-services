<!-- markdownlint-disable MD001 MD024 -->
<!-- maintain-project-specs:requirements:start schema=maintain-project-specs/requirements-v2 -->
# Project Requirements

<!-- REQUIREMENT: REQ-001 status=active priority=P1 type=feature -->
### REQ-001: Reliable isolated NAT SSH qualification

#### User Story

Maintainers need the existing disposable NAT SSH fixture to acquire authenticated
Ubuntu dependencies and exercise the real rendered bootstrap. A repository
connection failure must remain visible rather than become a missing-package
error or a false test pass. This pair covers the fixture boundary; existing
module interfaces remain documented in the module READMEs.

#### Acceptance Criteria

- AC-001: Build the pinned Ubuntu fixture with official Ubuntu mirror fallback,
  bounded transport waits and strict failures for unavailable signed indexes.
- AC-002: Preserve archive signing, dependency selection, the complete SSH and
  fail2ban suite, existing test deadlines and scoped resource cleanup.
- AC-003: Retain plain image-build diagnostics in CI so acquisition failures can
  be distinguished from security-test failures.

#### Negative Criteria

- NC-001: Never skip tests, disable signature verification or treat partial
  indexes as successful dependency setup.
- NC-002: Do not change deployed gateway behavior, credentials, infrastructure,
  module interfaces, host networking or publication exposure.

#### Validation Method

Inspect fixture configuration, source mounts, failure propagation and the
existing runner cleanup contract. Lint the affected source and documentation.

#### Test Method

Compare original and repaired builds on the same pinned Linux amd64 base. Run
existing runner contracts and the full hosted NAT SSH verification.

#### Evaluation Method

Distinguish local image construction, hosted runtime qualification and live
Nebius behavior. Only the first two are in this repair scope.

<!-- /REQUIREMENT: REQ-001 -->
<!-- maintain-project-specs:requirements:end -->
<!-- markdownlint-enable MD001 MD024 -->
