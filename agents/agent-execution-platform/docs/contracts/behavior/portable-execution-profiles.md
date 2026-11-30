# Portable execution, storage and publication profiles

Active design revision 2026-11-25, based on Edition 1.41. Design-only; all runtime qualification is not-run.

## Two distinct sandbox profiles

Ordinary C-33 execution stays non-root, drops all capabilities and forbids
privilege escalation. Native BuildKit uses a separate `BuildExecutionProfile`:
root inside a qualified gVisor sandbox, explicit sandbox-local capabilities and
the necessary sandbox-local privilege escalation. Neither profile may use host
privilege, host namespaces, mounts, sockets, provider credentials or projected
service-account tokens. RuntimeClass name alone is insufficient: bind the
attested handler, node image, CRI, kernel, admission policy and runsc revision.
Reject unknown handler or ordinary-container fallback before mounting inputs.

Candidate pins are BuildKit v0.35.1 (a8968b7a0ed010b1db5a65e09f1b1990c205cbe3)
and gVisor release-20261123.0 (6abe42f82cb9fadf431d622741ac8bd9f3e75ab1).
They are research candidates, not a tested compatibility tuple. Use the OCI
worker, native snapshotter, rootless=false and noProcessSandbox=false;
containerd worker, Docker Engine, RootlessKit and FUSE are not selected.

The candidate capability allowlist is CHOWN, DAC_OVERRIDE, FOWNER, FSETID, KILL,
MKNOD, SETFCAP, SETGID, SETPCAP, SETUID, SYS_CHROOT and SYS_ADMIN; never ALL,
NET_ADMIN, NET_RAW or SYS_PTRACE. Qualification removes capabilities not needed
by the measured tuple. With SYS_ADMIN, Kubernetes allowPrivilegeEscalation=false
is not a valid claim: this dedicated builder profile explicitly allows escalation
inside gVisor. Scope admission exceptions to signed builder workloads and their
qualified execution pool; do not weaken ordinary Pod policy.

## Staging, offline build and export

Trusted acquisition resolves every source, dependency, base image and frontend
by immutable digest before execution. Offline build denies DNS/network, remote
ADD/frontends, unstaged dependencies, secrets, registry push, remote cache,
CDI and insecure entitlements. Use a local Unix buildctl socket, at most one
parallel vertex and bounded task-local OCI layouts. `buildctl --oci-layout`
can write metadata in local store paths; use bounded materialized copies while
keeping canonical staged inputs immutable.

The outer cgroup and independent termination observer retain reserved capacity.
BuildKit writes OCI output into bounded task-local storage during the admitted solve. Trusted export transfers artifacts out of that domain only after the controller independently proves all build processes and daemons quiescent. OOM/forced termination
may lose uncommitted work; there is no guarantee of a graceful checkpoint.
Unknown termination keeps reservations and blocks conflicting successors.
Trusted export verifies output digest/type/size/provenance independently before
an external publication proposal; the builder has no publication credentials.

## Real filesystem boundaries

`WorkspaceStorageProfile` records exact CSI/StorageClass/filesystem/format
identity and measured device/usable bytes/inodes, reserves and reclaim policy.
PVC requested size alone is not an upper bound. Disable auto-expansion and prove
the actual geometry, inode limits, tmpfs/log/output quotas, deleted-open-file and
sparse-file behavior. Core database storage is excluded from task hosts.

Rook/Ceph RBD is the operator-provided OSS reference; RWO does not guarantee one
Pod writer. The controller binds volume handle, attachment generation, node/Pod
UID and task epoch. Fence the old writer/node and prove quiescence before
reattachment. Unknown node state quarantines volume rather than force-attaching
and claiming safe recovery. Separate task/core pools and credentials do not
erase a shared Ceph cluster failure domain.

## Publication boundary

Use `PublicationDestinationProfile` with server immutability or atomic
conditional creation. Before upload, compare existing canonical digest; same
digest is a converged retry, different digest conflicts. Verify returned digest,
signature and visibility independently. A failed local precheck is not protection
against a concurrent remote overwrite. Mutable aliases and anonymous push are
forbidden; public/private anonymous-pull policies are tested separately.

## Contract and qualification mapping

The [domain schema](../schemas/domain.schema.json), [OpenAPI](../openapi.json), [protocols](../protocols.json), [data ownership](../data-model.json) and [permissions](../human-access.json) define the machine-readable boundary.

### Native builder and storage

First implementation owner: `W-04`; authoritative component: `platform`.

- **NBUILD-01 — Separate runtime admission:** Ordinary C-33 is non-root/drop-all/no-escalation. Builder uses exact signed gVisor handler/node/CRI/kernel tuple with sandbox-local root and explicit caps only; unknown handler and ordinary-runtime fallback reject before inputs. Host privileged/namespaces/mounts/sockets and credentials remain forbidden.
- **NBUILD-02 — Native BuildKit compatibility:** Freeze BuildKit v0.35.1 commit a8968b7a0ed010b1db5a65e09f1b1990c205cbe3 and runsc release-20261123.0 commit 6abe42f82cb9fadf431d622741ac8bd9f3e75ab1 as candidates. OCI worker/native snapshotter/rootless=false/noProcessSandbox=false executes representative builds; exact syscall/capability set is measured, never assumed.
- **NBUILD-03 — Sandbox-local SYS_ADMIN semantics:** If SYS_ADMIN is selected, sandbox-local allowPrivilegeEscalation is true, with attested gVisor boundary and no host authority; incompatible Kubernetes restricted-policy settings are rejected. Admission exception is scoped to signed builder profile and dedicated node pool only.
- **NBUILD-04 — Offline staged build inputs:** After trusted acquisition, deny DNS/network/remote ADD/frontend/dependency fetches, registry push, secrets, remote cache and CDI. Local buildctl uses staged OCI layout bounded materialization; canonical input remains immutable; max one vertex and no insecure entitlements.
- **NBUILD-05 — Filesystem geometry and inode exhaustion:** CSI profile proves real device/usable byte/inode ceilings, no expansion, log/tmpfs/output quotas and controller ownership. Fill bytes/inodes, sparse/copy-on-write files and deleted-open files; task stops/queues without exhausting host or database storage.
- **NBUILD-06 — Node loss and exclusive writer:** RWO is not exclusivity. Fence old node/writer and independently prove quiescence before reattachment; uncertain node quarantines volume. Two pods, CSI delays and stale controller epochs cannot write concurrently.
- **NBUILD-07 — Pressure and termination:** Reserved independent observer sees CPU/PID/memory/storage pressure and whole-sandbox exit, including children and daemon. OOM/forced termination may lose uncommitted work; never guarantee a checkpoint. No export/publication until quiescence.
- **NBUILD-08 — OCI publication conflict:** Frozen destination uses server immutability or atomic conditional creation, exact digest/signature and no mutable aliases. Concurrent different-digest same-version publish cannot overwrite. Public profile allows anonymous pull only; private profile proves anonymous denial. ChartMuseum precheck alone is insufficient.

All cases are specified in [acceptance](../acceptance.json), assigned exactly once in [implementation](../implementation.json), and remain **not-run**. Current primary-source evidence and alternatives are in the [research register](../research/design-closure-2026-11-25.md).

## Admission wiring

Resolve build_execution_profile by request.artifact_kind: oci_image uses DeploymentProfile.spec.profile_registry.build_execution; helm_chart, oci_chart and release_asset use profile_registry.sandbox_execution. Require request.builder_profile_id equal the frozen profile_id and exact revision/digest. Ordinary packaging remains non-root/drop-all/no-escalation. A dependency requiring an image build needs its own explicitly admitted oci_image operation; no privilege upgrade or registry fallback.
