# User storage and platform boundaries

Inspect only observed, relevant user-owned locations. Cache placement conventions
are not proof of safe removal. Current owner, exact effect set, recoverability,
offline requirements, dependencies and maintained quiescence decide eligibility.
Closing an application or finding old files alone is insufficient. Never stop an
application or service to make cleanup eligible.

## Configuration, data, state and caches

Discover selected paths instead of assuming defaults. XDG configuration, data,
state and runtime are distinct from cache. Preserve default locations too: an
override does not prove old credentials or data were retired. Relative XDG values
are invalid; empty values use the specified defaults. Report ambiguous settings
without changing them. Runtime sockets and synchronization files are protected.

The helper's operation-specific guards are described in [platforms](platforms.md).
Protect credentials, keychains, SSH/GnuPG/cloud/Kubernetes configuration, browser
profiles, installed applications/dependencies, documents and application databases.
The finite built-in map supplements, rather than replaces, effective configured
and running-tool discovery. Never execute credential helpers or configuration to
discover their storage, and never print token-bearing values.

Agent and persistent-state roots are protected containers, not blanket bans on
their disposable children. Keep the existing [completed-artifact](agent-artifacts.md)
workflow; preserve summaries, histories, memory, installed runtimes and live/paused
work. A cache override overlapping those roots is held and cannot relabel them.

Sources: [XDG base directories](https://specifications.freedesktop.org/basedir/latest),
[Apple application directories](https://developer.apple.com/library/archive/documentation/General/Conceptual/MOSXAppProgrammingGuide/AppRuntime/AppRuntime.html),
[AWS file overrides](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-envvars.html),
[Azure configuration](https://learn.microsoft.com/en-us/cli/azure/azure-cli-configuration),
[gcloud configuration](https://cloud.google.com/sdk/docs/configurations),
[Kubernetes configuration lists](https://kubernetes.io/docs/concepts/configuration/organize-cluster-access-kubeconfig/),
[Docker configuration](https://docs.docker.com/reference/cli/docker/),
[GnuPG configuration](https://www.gnupg.org/documentation/manuals/gnupg/GPG-Configuration-Options.html).

## macOS applications and developer storage

`~/Library/Caches`, sandboxed `Data/Library/Caches`, and Xcode DerivedData are
inventory candidates, never generic allowlists. An established owner-specific
operation and complete effect-set evidence are required; otherwise hold them.
Keep the raw helper's exclusion of all `~/Library`; do not carve out raw-deletion
exceptions for caches, application containers, indexes or logs.

Preserve Application Support, Preferences, Keychains, Containers, Group Containers,
Safari, Cookies and WebKit data. Xcode archives, SDKs, simulator runtimes, downloaded
dependencies, source and diagnostic evidence are not ordinary build cache. Use
installed-version native owner guidance for DerivedData; no generic recursive
deletion or automatic IDE shutdown.

Leave `/Library/Caches`, system storage and `$TMPDIR` under `/private/var` to their
owners. Apple's Safe Mode guidance is a user-operated recovery option, not an
automatic reboot or cleanup action. It clears certain caches, not every cache.

Sources: [Apple storage guidance](https://support.apple.com/en-us/102624),
[Xcode derived-data guidance](https://developer.apple.com/videos/play/wwdc2026/8013).

## Browser cache guidance

Do not delete browser directories or profiles. Offer native cache-only instructions
when useful, verifying the installed UI and exact data selection. Chrome and Edge
separate cached images/files from cookies and other website data; Firefox exposes
temporary cached files/pages. Keep all other data types unselected. Do not automate
browser clearing, alter sync/retention settings, install extensions or close tabs.

Preserve passwords, cookies, authenticated sessions, autofill, preferences,
extensions, Local/Session Storage, IndexedDB and Service Worker/offline data.
Do not generalize GPU/code-cache directory names into removal permission. Safari's
Manage Website Data removal can sign users out and affect other applications;
it is not a cache-only substitute. If no verified cache-only action is available,
report that limitation and preserve the data.

Sources: [Chrome data categories](https://support.google.com/chrome/answer/2392709?hl=en&co=GENIE.Platform%3DDesktop),
[Edge data categories](https://support.microsoft.com/en-us/edge/view-and-delete-browser-history-in-microsoft-edge),
[Firefox cache-only selection](https://support.mozilla.org/en-US/kb/how-clear-firefox-cache),
[Safari website-data effects](https://support.apple.com/guide/safari/sfri11471/mac).

## Ubuntu 24.04 and later

User caches and thumbnails require the same owner checks; do not recursively clear
`~/.cache`. Preserve configuration, persistent data/state, keyrings, Firefox/Snap/
Flatpak application data, installed software and container runtime stores.

System maintenance is inspection and administrator guidance only. Never run sudo,
APT cleanup, systemd-tmpfiles cleanup, journal rotation/vacuum, service stops or
timer/retention configuration from this workflow. Do not bypass the boundary with
`systemd-tmpfiles --user --clean`. Read-only observations such as journal disk usage
must respect existing access; inaccessible data is unknown, not zero.

- APT `clean` removes downloaded package archives, not installed packages. The
  archive location is configurable; offline recovery may depend on its contents.
  `autoclean` can discard versions no longer downloadable, so it is not universal
  offline-safe advice. Do not recommend autoremove, autopurge or lock removal.
- `systemd-tmpfiles --clean` applies configured rules across their scope, not only
  `/tmp`. Timestamp rules and cooperative locks do not prove application safety.
  Ubuntu 24.04's initial systemd 255 lacks `--dry-run`, added in 256. Inspect actual
  version/help; configuration display is not deletion preview. Never emulate a
  missing preview by executing cleanup or inventing an age-based delete command.
- Journal vacuum removes archived journal files; `--disk-usage` includes active
  files too. Rotation changes lifecycle and expands subsequent vacuum effects.
  Do not claim all reported journal usage is reclaimable.
- Preserve system temporary roots and Trash. No timer, automatic emptying or
  root-wide expiration is added. Exact completed task artifacts under canonical
  `/tmp` retain the guarded owner-verified route; names and age never suffice.

Sources: [Ubuntu Noble APT](https://manpages.ubuntu.com/manpages/noble/en/man8/apt-get.8.html),
[systemd 255 tmpfiles](https://www.freedesktop.org/software/systemd/man/255/systemd-tmpfiles.html),
[tmpfiles aging and locks](https://www.freedesktop.org/software/systemd/man/255/tmpfiles.d.html),
[systemd 256 release](https://lists.freedesktop.org/archives/systemd-devel/2024-June/050407.html),
[Ubuntu journalctl](https://manpages.ubuntu.com/manpages/noble/en/man1/journalctl.1.html).

## Logs, models and retention

Crash reports, archived logs, profiling outputs and recovery bundles can be unique
evidence. Hold them unless their exact disposition and inactive ownership are
already established. A suggested 30-day log window or 14-day cache window is only
a review hint, not vendor policy or deletion authority. Retain the existing Docker
ten-day use boundary and existing agent-history rules; do not replace them with
a global age sweep. Report held items without routine requests to broaden cleanup.

Protect Hugging Face/PyTorch caches, model weights, snapshots, shared blobs,
development environments and offline datasets by default. A downloaded model is
not equivalent to an unused package archive. CUDA JIT caches have native eviction;
do not manually clear them or change cache-size settings as routine cleanup.

Report actual per-filesystem allocation and available-space changes. A tmpfs or
another mounted filesystem does not imply reclaimed bytes on the home filesystem.
Sparse images, hardlinks and shared extents are not reclaimability guarantees.

Sources: [Apple diagnostic reports](https://support.apple.com/guide/console/cnsl664be99a/mac),
[Hugging Face cache ownership](https://huggingface.co/docs/huggingface_hub/guides/manage-cache),
[PyTorch model storage](https://docs.pytorch.org/docs/stable/hub.html),
[CUDA cache controls](https://docs.nvidia.com/cuda/archive/13.2.0/cuda-programming-guide/05-appendices/environment-variables.html).
