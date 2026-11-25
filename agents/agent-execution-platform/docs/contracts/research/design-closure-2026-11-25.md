# Design closure research — 25 November 2026

Primary documentation and pinned source were reviewed during this design pass. These are source-backed design decisions, not deployed-system observations. Existing dated research remains historical evidence; current decisions are in the linked active behavior owners.

## Decisive evidence

| Topic | Primary source | Design consequence and proof limit |
| --- | --- | --- |
| SDK public adapter | [SDK public adapter](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/models/interface.py) | SDK v0.24.0 public Model seam; exact wire/stream translation remains qualified per adapter. |
| SDK license | [SDK license](https://github.com/openai/openai-agents-python/blob/v0.24.0/LICENSE) | MIT SDK dependency does not mandate a hosted inference vendor. |
| Messages API | [Messages API](https://platform.claude.com/docs/en/api/messages) | Native content/tool/usage/stop semantics require explicit adapter mapping; no compatibility endpoint assumption. |
| Token Factory Responses | [Token Factory Responses](https://docs.tokenfactory.nebius.com/api-reference/inference/create-a-response) | prompt_cache_key is now documented; cache isolation/billing/benefit still require exact-profile trials. |
| Temporal schedules | [Temporal schedules](https://docs.temporal.io/schedule) | Durable scheduling is a clock/control facility; AEP owns current authority, occurrence deduplication and budgets. |
| Temporal Python Activities | [Temporal Python Activities](https://docs.temporal.io/develop/python/python-sdk-sync-vs-async) | Blocking SMTP belongs in bounded synchronous Activity/executor, not workflow or event-loop thread. |
| SMTP submission TLS | [SMTP submission TLS](https://www.rfc-editor.org/rfc/rfc8314) | Select implicit TLS465 or required STARTTLS587; protect submissions with certificate validation. |
| SMTP STARTTLS | [SMTP STARTTLS](https://www.rfc-editor.org/rfc/rfc3207) | Reset SMTP knowledge and EHLO after TLS; no authentication before secure channel. |
| SMTP transaction | [SMTP transaction](https://www.rfc-editor.org/rfc/rfc5321) | MAIL/RCPT/DATA and final reply distinguish server acceptance from inbox delivery; ambiguity cannot be solved by Message-ID. |
| SMTP OAuth SASL | [SMTP OAuth SASL](https://www.rfc-editor.org/rfc/rfc7628) | OAUTHBEARER mechanism semantics; XOAUTH2 is a separate provider mechanism. |
| Python SMTP | [Python SMTP](https://docs.python.org/3/library/smtplib.html) | Use explicit transaction calls to reject any recipient refusal before DATA; bound blocking socket/worker behavior. |
| Google SMTP OAuth | [Google SMTP OAuth](https://developers.google.com/workspace/gmail/imap/xoauth2-protocol) | SMTP XOAUTH2 scope and SASL details; broad mail scope must be explicit. |
| Microsoft SMTP OAuth | [Microsoft SMTP OAuth](https://learn.microsoft.com/en-us/exchange/client-developer/legacy-protocols/how-to-authenticate-an-imap-pop-smtp-application-by-using-oauth) | SMTP-specific scopes and supported delegated/application identity; Graph sendMail permission is not SMTP authority. |
| Kubernetes RuntimeClass | [Kubernetes RuntimeClass](https://kubernetes.io/docs/concepts/containers/runtime-class/) | Name selects a configured handler; it does not prove sandbox isolation or node/runtime qualification. |
| Kubernetes security context | [Kubernetes security context](https://kubernetes.io/docs/tasks/configure-pod-container/security-context/) | SYS_ADMIN and allowPrivilegeEscalation implications require explicit builder exception; ordinary sandbox unchanged. |
| Kubernetes access modes | [Kubernetes access modes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/#access-modes) | RWO is node access semantics, not one-Pod fencing; controller/CSI proof remains necessary. |
| Kubernetes Secrets | [Kubernetes Secrets](https://kubernetes.io/docs/concepts/configuration/secret/) | Portable baseline requires at-rest protection and least-privilege access; SecretRef alone is not proof. |
| BuildKit configuration | [BuildKit configuration](https://github.com/moby/buildkit/blob/v0.35.1/docs/buildkitd.toml.md) | OCI worker/native snapshotter and explicit entitlements/process sandbox controls; candidate tuple requires tests. |
| BuildKit OCI layout | [BuildKit OCI layout](https://github.com/moby/buildkit/blob/v0.35.1/cmd/buildctl/build/ocilayout.go) | Local OCI store handling requires writable bounded materialization, preserving canonical staged inputs. |
| gVisor nested workloads | [gVisor nested workloads](https://gvisor.dev/docs/tutorials/docker-in-gke-sandbox/) | Sandbox-local workload privilege is distinct from host privilege; no claim that arbitrary BuildKit tuple is already compatible. |
| gVisor compatibility | [gVisor compatibility](https://gvisor.dev/docs/user_guide/compatibility/) | Measure exact syscall/runtime behavior, not just RuntimeClass presence. |
| Rook external cluster | [Rook external cluster](https://rook.io/docs/rook/latest-release/CRDs/Cluster/external-cluster/) | Operator-provided Ceph integration; AEP does not provision the storage cluster. |
| Rook node loss | [Rook node loss](https://rook.io/docs/rook/v1.20/Storage-Configuration/Block-Storage-RBD/block-storage/) | Node fencing is required before safe RBD recovery; uncertain predecessor is not safe reattachment. |
| Ceph S3 compatibility | [Ceph S3 compatibility](https://docs.ceph.com/en/tentacle/radosgw/s3/) | S3 compatibility is a capability surface requiring exact version/object semantics and recovery qualification. |
| Harbor immutability | [Harbor immutability](https://goharbor.io/docs/2.16.0/working-with-projects/working-with-images/create-tag-immutability-rules/) | Server immutability is selected publication conflict-control candidate, separately verified under races. |
| Harbor projects | [Harbor projects](https://goharbor.io/docs/2.16.0/working-with-projects/create-projects/) | Public/private access is explicit and must be verified anonymously as well as authenticated. |
| Grafana auth proxy | [Grafana auth proxy](https://grafana.com/docs/grafana/latest/setup-grafana/configure-access/configure-authentication/auth-proxy/) | Restricted trusted proxy, header stripping and login-token policy; actual persistence remains a test obligation. |
| Grafana provisioning | [Grafana provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/) | Provisioning credentials may enter Grafana custody; mediator design keeps backend credentials outside that database. |
| Redis licensing | [Redis licensing](https://redis.io/legal/licenses/) | Redis8+ has an AGPLv3 OSS choice; earlier RSAL/SSPL-only series must not be called the OSS baseline. |
| OAuth security | [OAuth security](https://www.rfc-editor.org/rfc/rfc9700.html) | Bind authorization transactions and current generations; stale callback must not replace newer authority. |

## Provider evidence

The [Nebius observability contract](../behavior/observability-nebius.md)
and [provider contract](../behavior/observability-nebius.md) preserve original
source locators. The current decision limits these to the optional Nebius
profile. Custom logs/custom metrics documented14day limits differ from
monitoring-agent metrics full-one-month/reduced-one-year history; trace history,
read-role scope, query limits and production support remain exact-profile gates.
No unverified service claim is promoted into the portable baseline.

## Alternatives and stop conditions

Retain the existing PostgreSQL/Temporal/React/FastAPI/SDK architecture because
the identified gaps were contract and qualification gaps, not evidence that
those layers fail their requirements. Select a generic Kubernetes/Helm platform,
operator-provided Rook/Ceph storage reference and optional Harbor destination.
Reject mandatory Nebius/Entra/Token Factory, production single-host, hidden
provider fallback and unconditional publication. Reject rootless-builder
assumptions that cannot express the required native syscalls; use the separate
qualified sandbox-local builder profile without host authority. Reject forced
Gmail/Graph APIs and select SMTP with explicit effect ambiguity. Keep native
Messages and typed scoring optional and independently qualified.

No further public documentation can establish this system's runtime compatibility,
quality, containment, least privilege, retention or delivery. Those claims require
the exact acceptance campaigns, frozen deployment inputs and independent oracles.
Missing empirical thresholds or customer infrastructure values remain required
qualification inputs; they are not fabricated defaults or unresolved product
architecture choices.
