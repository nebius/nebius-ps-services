# C-21 runtime-content templates

The deployment package compiles a fixed, single-container C-21 PodTemplateSpec
into canonical JSON. This is local structure and input binding, with
`qualified_for_runtime: false`; it neither authenticates the release nor
creates an admitted Pod.

From the deployment directory, with its locked environment installed:

```bash
uv run --locked python -m aep_deployment.foundation profile.json \
  --release-manifest release-manifest.json \
  --resource-profile-id runtime-profile-id \
  --runtime-content-output runtime-content.json
```

The three options are required together. Profile-only compilation is unchanged.
Rendering reads regular UTF-8 JSON files of at most 1 MiB each, rejects duplicate
members and malformed Unicode, and binds the profile's release-manifest digest
to the exact supplied manifest bytes. Whitespace changes in that file therefore
change its identity. There is no network fetch or image execution. Errors leave
an existing output intact; input and output paths cannot contain symbolic links
or parent-directory traversal. Successful publication atomically replaces the output with
canonical bytes in a mode-0600 file. Parent directories must already exist.
An existing output that aliases either input by filesystem identity is refused,
including case-folded names and hardlinks. Input/output directories are owned by
the invoking operator; this local compiler does not coordinate concurrent file writers.

The selected resource profile must uniquely identify a runtime profile. Artifact
IDs are unique; exactly one `image:aep-agent-runner` catalog record must identify
a first-party OCI image with an OCI-manifest digest and Linux/amd64 platform.
The image reference uses its explicit registry/repository and SHA-256 digest.
Tags, URL forms, credentials, implicit registries and caller command overrides
are refused. The initial renderer accepts lowercase DNS registry names with an
optional numeric port and standard lowercase repository path components.

The immutable compiler result contains canonical bytes, their SHA-256 digest and
the unqualified status. The document binds the canonical full profile, selected
resource profile, resource policy, raw release manifest and resulting template.
Changing an unrendered policy field still changes the bound input identity.

The sole container receives the selected CPU, memory and ephemeral-storage
requests and limits as exact quantities. Those consumed quantities must be
positive safe integers; requests cannot exceed limits and memory request equals
limit. A disk-backed `/tmp` emptyDir receives the positive difference between
the ephemeral limit and `storage_reserve_bytes`. The remainder is reserved in
this allocation for logs and writable-layer growth; rendering does not measure
or enforce it. The compiler does not duplicate application admission's global
resource-policy arithmetic.

The template uses the core-pool/Linux/amd64 selectors, no token automount,
non-root execution, a read-only root filesystem, no privilege escalation,
dropped capabilities and RuntimeDefault seccomp. It inherits image USER,
ENTRYPOINT and CMD; no executable or numeric UID/GID is fabricated. There are
no init/sidecar containers, repository mounts, host namespaces, injected secrets,
sandbox RuntimeClass or arbitrary template patches.

The result is a PodTemplateSpec inside a private runtime-content document, not
a standalone Kubernetes resource. It intentionally supplies no namespace, Pod
name or service-account name. **C-20 must bind the exact ready project execution
binding and dedicated coordinator service account before creating a Pod; omission
must never select Kubernetes' default service account.** Current task, epoch,
lease and capabilities also remain controller obligations. The separate
[placement check](../../src/ai_support/project_execution.py) compares the
current owner records, service identity, network policy and quota evidence
before returning coordinates. A matching name cannot replace the original
namespace UID. Before binding, supply the unchanged canonical document,
its independently approved digest and the original release manifest bytes
to the application [content check](../../src/ai_support/coordinator_content.py).
It checks placement, the launch image, the deployed runtime profile and the
full template. The controller must preserve the reviewed content through
binding, enforce admission and verify credential and metadata isolation
on the running workload.

No shipped C-21 image currently implements the declared agent-coordinator
entrypoint. Authenticated provenance, image command/non-root USER/group and
volume compatibility, seccomp, default runtime, core-node placement, namespace
Pod Security, node capacity and measured response-reserve/PID/inode/storage
controls remain separate prerequisites. No quota, C-33 template, runtime
qualification, SLICE014 completion or complete W-01 is established here.

Focused unit tests exercise exact bindings, deterministic canonical output,
input immutability, integer and scratch boundaries, unsafe references, file and
CLI failure behavior. The installed-wheel smoke builds an sdist and wheel,
compares compiler module bytes, imports outside the checkout, and executes both
successful rendering and digest-mismatch refusal through the installed CLI.
Its synthetic manifest is a local compiler fixture, not signed release evidence.
