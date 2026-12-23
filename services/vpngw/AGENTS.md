<!-- markdownlint-disable-next-line MD041 -->
## VPNGW Nebius API access (REQ-049)

Follow the [Nebius client patterns](src/nebius_vpngw/nebius/README.md) when changing cloud behavior.

- Use `nebius_vpngw.nebius` for all Nebius API access. Keep vendor SDK imports, generated messages, gRPC and provider error handling inside that package.
- Borrow an existing service protocol such as `VpcAccess` or `CloudServices`. Only lifecycle owners open and close a `NebiusClient`. Explain any new owner in `PINNED_SDK_OWNERS`.
- Extend the typed services for missing operations. Return immutable observations, prepare writes as `PreparedRequest` values and handle typed errors. Preserve caller deadlines, journal bytes, idempotency keys and recovery through the originating service.
- Run the [boundary checks](src/nebius_vpngw/nebius/README.md#boundary-checks). Fix violations at the caller or adapter. Do not weaken the audits to admit a new call site.

<!-- project-agent-instructions:managed-v3 manifest-sha256=8d74cd21bc42e6d384493eadf93f02f34807df4aa08b197996dffad07a9d2e9b decision-sha256=42903038b3f75f2e19442b6b9297173929ee2984575e0f36758634c8789db0c8 body-sha256=451c0ce58ba66be456f83a0705d7222e14db648634a44ed4ffb23f849028f12e -->

# Project Agent Instructions

## Scope

These instructions apply to this directory and all descendants.

Project root: `services/vpngw`

Closer nested instruction files may refine these defaults for their subtree.

## Context authority

- Requirements: `docs/requirements.md`
- Design: `docs/design.md`
- Read only the sections relevant to the boundary being changed.

## Change requirements

- Breaking supported APIs, CLI contracts, configuration or persisted formats, or upgrade paths requires explicit approval and regression coverage. REQ-008 and REQ-015 are approved pre-adoption VM-HA exceptions; keep one canonical implementation.
- Preserve supported non-HA behavior and public interfaces except REQ-015's approved region-only rename. VM-HA is pre-adoption: add no legacy readers, aliases, dual modes, mixed-version fallbacks, or migration shims unless explicitly requested.

## Security and operations

- For VM-HA promotion, require the former Compute owner to be Stopped and confirm the shared allocation on the candidate before forwarding or route reconciliation.
