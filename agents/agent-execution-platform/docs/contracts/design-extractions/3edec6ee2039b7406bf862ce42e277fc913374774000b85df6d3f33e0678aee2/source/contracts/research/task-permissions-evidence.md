# Task permissions and sandbox evidence

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Reviewed October 26, 2026 using official project GitHub sources/documentation,
Nebius Docs MCP and published API schemas. These are documented capabilities,
not measured deployment results. No tenant inventory or IAM change was performed.
Exact releases, security advisories and target compatibility must be frozen and
qualified before activation. Internal messaging searches were unnecessary because
the accepted product policy and local design supplied the relevant requirements.

## Execution projects

| Primary source | Finding and design use |
| --- | --- |
| [gVisor architecture](https://gvisor.dev/docs/architecture_guide/intro/) and [compatibility](https://gvisor.dev/docs/user_guide/compatibility/) | Userspace kernel reduces host syscall exposure; allowed files/network/API rights remain separate. First qualification candidate, with actual Codex workload tests. |
| [Kata threat model](https://github.com/kata-containers/kata-containers/blob/main/docs/threat-model/threat-model.md) | VM boundary with deliberate filesystem/device sharing interfaces. Conditional alternative; qualify hardware support and operations. |
| [Firecracker production setup](https://github.com/firecracker-microvm/firecracker/blob/main/docs/prod-host-setup.md) | Minimal VMM/jailer; host owns guest network filtering. Deferred platform building block. |
| [Kubernetes Agent Sandbox](https://github.com/kubernetes-sigs/agent-sandbox) | Lifecycle orchestrator delegates isolation through RuntimeClass. Borrow lifecycle patterns without adding a second controller now. |
| [OpenSandbox secure-container guide](https://github.com/opensandbox-group/OpenSandbox/blob/main/docs/guides/secure-container.md) and [Credential Vault](https://github.com/opensandbox-group/OpenSandbox/blob/main/docs/guides/credential-vault.md) | Separate credential mediation and egress. Current vault/egress integration has gVisor restrictions and volatile in-memory custody; qualify the complete composition before adoption. |
| [E2B runtime](https://github.com/e2b-dev/runtime) and [Embed](https://github.com/e2b-dev/runtime/blob/main/embed/README.md) | Per-sandbox microVM lifecycle; self-hosted deployment still needs production TLS/identity/security qualification. Deferred additional platform. |
| [Daytona public repository](https://github.com/daytonaio/daytona) | Repository reports core moved private and public archive on October 3, 2026. Historical reference, excluded as maintained open-source baseline. |

## Authority and credentials

| Primary source | Finding and design use |
| --- | --- |
| [Codex security](https://learn.chatgpt.com/docs/agent-approvals-security) | Sandbox restrictions and approval policy are separate; command networking does not govern every app/MCP capability. Preserve external deterministic authorization. |
| [Anthropic sandbox-runtime](https://github.com/anthropics/sandbox-runtime) | Filesystem/network enforcement constrains processes; allowed destinations do not express operation-level cloud authorization. |
| [OpenHands confirmation policy](https://github.com/OpenHands/software-agent-sdk/blob/d0d9d81324210414462fb676b377e0563a08a0cb/openhands-sdk/openhands/sdk/security/confirmation_policy.py) | Inspected implementation separates confirmation strategy and risk. Model risk classification cannot be the production authority. |
| [OPA](https://www.openpolicyagent.org/docs/latest/) and [Cedar authorization](https://docs.cedarpolicy.com/auth/authorization.html) | External deterministic policy evaluation; adopt default-deny and explicit-deny precedence. Cedar's documented skip-on-error semantics require explicit validation/error handling if adopted. No new policy engine selected. |
| [SPIRE](https://spiffe.io/docs/latest/spire-about/spire-concepts/) | Node/workload attestation supplies identity evidence, not task authorization. Deferred additional identity platform. |
| [OpenBao leases](https://openbao.org/docs/concepts/lease/) | Explicit dynamic-secret lease/renew/revoke lifecycle; does not establish a Nebius integration or provider-token revocation guarantee. Retain current credential backend. |
| [Kubernetes RBAC security](https://kubernetes.io/docs/concepts/security/rbac-good-practices/) and [multi-tenancy](https://kubernetes.io/docs/concepts/security/multi-tenancy/) | Secret list/watch reveals contents; workload creation can use mounted Secrets and other service accounts. Namespaces require additional admission/network/runtime controls. |

## Nebius constraints

- [Groups](https://docs.nebius.com/iam/authorization/groups) and
  [IAM overview](https://docs.nebius.com/iam/overview): membership and permits are
  separate effects; tenant/project grants inherit. A service account's creation
  project does not confine all later memberships. Individual-resource permit
  support is limited to documented resource families.
- [Roles](https://docs.nebius.com/iam/authorization/roles): viewer includes data;
  security-auditor serves narrower configuration inspection where sufficient.
  compute.instance-power-operator includes start and stop, so a start-only task
  still needs a narrower trusted executor decision.
- [Membership lookup](https://docs.nebius.com/rest-api/iam/v1/group-memberships/list-member-of)
  and [permit listing](https://docs.nebius.com/rest-api/iam/v1/access-permits/list):
  available evidence for assessment. No general effective-permission simulation
  endpoint was found in the inspected OpenAPI; absence from this survey is not
  proof that such a capability cannot exist. Partial visibility remains unknown.
- [Access-permit schema](https://docs.nebius.com/rest-api/iam/v1/access-permits/create):
  inspected AccessPermitSpec contains resourceId/role and GroupMembershipSpec
  contains memberId, without a documented native grant expiry/condition field.
  Task expiry therefore needs internal denial plus verified provider cleanup.
- [Service authentication](https://docs.nebius.com/iam/service-accounts/authentication),
  [authorized keys](https://docs.nebius.com/iam/service-accounts/authorized-keys)
  and [access tokens](https://docs.nebius.com/iam/authorization/access-tokens):
  authorized keys and AWS-compatible access keys are different mechanisms;
  authorized-key expiry does not prove revocation of issued 12-hour tokens.
- [WIF](https://docs.nebius.com/iam/wif) documents Nebius-to-external federation.
  [Federated credentials](https://docs.nebius.com/rest-api/iam/v1/federated-credentials/create)
  also expose an inbound external-subject/issuer binding to a service account.
  Do not claim inbound federation unsupported, or infer complete exchange,
  audience, TTL and revocation guarantees from that schema alone.
- [Kubernetes OIDC](https://docs.nebius.com/kubernetes/networking/oidc-public-endpoint)
  and [cluster connection](https://docs.nebius.com/kubernetes/connect) do not close
  the exact IAM-to-RBAC/external-workload exchange qualification gaps. A targeted
  official-domain Tavily fallback did not resolve that mapping.

The selected [behavior](../behavior/task-permissions-and-sandboxing.md) is a
project design synthesis from these sources and the user's confirmed scope.
Automatic IAM provisioning, real token/grant removal, gVisor compatibility and
host-storage isolation remain explicit qualification obligations.
