# Package and Docker storage

Read only branches relevant to discovered tools. Record installed versions and
verify supported syntax using local help plus official documentation. Never
install a dependency, start a daemon or invoke an MCP launcher for discovery.

## uv and npm

Apply the [native cache-path preflight](platforms.md#native-cache-path-preflight)
to the actual affected subtree. A passing path check is not semantic eligibility.
These checks also apply to pip and other package managers below. Report-only may
use read-only discovery, but never cache mutation. Help remains tool-free;
skill-authoring and installation tests use synthetic storage only.

Resolve cache locations through supported inspection (`uv cache dir`, npm cache
configuration), including environment/project overrides. Parse only relevant
configuration fields. Do not print full environment variables or config files.

Check both running and configured-but-stopped MCP tools in effective Codex and
Claude configuration, plugin configuration and project configuration. Trace
executable/interpreter paths, virtual environments, symlinks and `.pth` links
without executing arbitrary config. A repository `.venv` existing does not prove
that every actual launcher uses it. Package presence alone does not prove runtime
independence; inspect installed metadata and paths, and use only non-mutating
health evidence. Unsupported config forms or visibility gaps hold cleanup.

Prefer `uv cache prune` for eligible unused data. It can also remove centralized
project environments: protect any such environment used by configured tools or
current projects. If the operation cannot exclude protected entries, skip the
whole operation. Do not manually delete uv entries or use `--force` to bypass
contention. A lock file's age does not establish that its lock is stale.

For npm, `npm cache verify` itself garbage-collects unused data: it is a mutation
and is forbidden in report-only mode. Use it only after the cache dependency
checks. Exact npx entry removal is version-dependent and requires the same
configured/runtime dependency protection. Broader `npm cache clean` is a separate
disposition decision; its documented force requirement does not justify bypassing
this skill's no-force boundary. Leave that purge outside this workflow.

Observe lock waits with bounded yielding calls and progress updates. After
60 seconds of contention, cancel only this run's waiting command using its
supported cancellation, verify settlement, report the holder and continue
independent work. Do not stop the holder. A user-requested service stop/restart
belongs to its native owner and requires a precise restart/health plan.

Sources: [uv cache safety and pruning](https://docs.astral.sh/uv/concepts/cache/),
[npm cache](https://docs.npmjs.com/cli/npm-cache).

## pip: selected wheels only

Resolve the intended installed Python/pip interpreter and effective cache location
using supported `python -m pip cache dir`, `info` and `list --format=abspath`
inspection. Account for PIP_CACHE_DIR and configuration/command overrides without
printing credentials. Run discovery from a neutral directory without importing
project code, installing packages or launching an environment. Missing tools or
unsupported inspection hold the provider; never install pip to clean its cache.

`pip cache list` lists wheels, not the complete HTTP cache. `pip cache remove`
selects wheel entries by package/pattern; it does not remove HTTP cache entries.
Freeze the complete native match set, including all versions/platforms selected.
Every entry needs concrete unused and reproducibility evidence, no configured
or dormant consumer, no required offline copy and maintained owner quiescence.
Locally built wheels without independently available source/build inputs stay
held. Age, absence from one virtual environment or an empty open-file search
does not establish unused status. Re-list and revalidate the exact set before
effects; new matches, identity changes or writers stop the operation.

Only then use the installed version's native selector with a separate argument,
never an interpolated shell glob. Verify removed and preserved matches afterward.
If exact scope/quiescence cannot be maintained, report the hold and continue
independent cleanup. Do not substitute raw deletion or broaden the selector.
`pip cache purge` removes all wheel and HTTP cache entries and is not automatic.
An exact separately requested purge still requires complete safety checks; no
routine question should propose it merely to recover more bytes.

Source: [pip caching and cache management](https://pip.pypa.io/en/stable/topics/caching/).

## Go and Homebrew: inspect without broad automatic cleanup

Go's `clean -cache` removes its entire build cache; there is no supported selective
age-based removal in that command. Report the actual GOCACHE location and hold a
whole-cache purge unless separately requested with a proven safe full effect set.
Protect cache-backed executables, including tools launched through `go run`,
required offline material and custom GOCACHEPROG owners. Never add `-modcache`,
`-fuzzcache`, `-i`, `-r` or package arguments to obtain more reclamation. Do not
rewrite Go settings. Use an already installed local toolchain from a neutral
directory, suppressing implicit toolchain downloads for inspection.

Homebrew's `cleanup` can remove outdated installed formula versions, stale locks
and downloads. A cache label or `--prune` option does not restrict it to downloads.
Normal cleanup may inspect the resolved cache and use a verified non-mutating
`brew cleanup --dry-run` preview with auto-update disabled for that invocation.
Do not turn that preview into execution, parse it into raw deletion commands,
remove Cellar/Caskroom data, uninstall/autoremove packages, or clear locks.
Report these as excluded effects; do not routinely request broader authority.

Sources: [Go clean and build cache](https://pkg.go.dev/cmd/go),
[Homebrew cleanup](https://docs.brew.sh/Manpage#cleanup-options-formulacask-).

## Docker

Inspect the effective context, environment overrides, local endpoint and daemon
identity before any Docker operation. Verify the target is local development,
not an unconfirmed service host. Keep the endpoint fixed across observation and
execution and recheck daemon identity. Context changes invalidate the batch.

Use native read-only inventory such as `docker system df -v`, all containers,
images, volumes and builders. Metadata inspection may contain secrets; retain
only necessary IDs, references, sizes, mounts and lifecycle facts. Do not change
the selected context or builder to simplify inspection.

Build a protected set from all existing containers (including stopped), Compose
and current project references, user keep-lists (for example `ubuntu:24.04`),
configured MCP images, Desktop support images and recent use. Resolve tags to
immutable IDs/digests and preserve every alias of protected content.

Protect images used within the last 10 days and recently created/imported images.
Creation time, an old tag and absent recent Docker events cannot prove last use.
If retained evidence cannot establish the requested window, first complete all
current ownership, dependency, keep-list and immutable-identity checks. If those
pass, classify NEEDS_DISPOSITION_DECISION: the user may approve those exact
inactive images using current references and age as a revised retention criterion.
Explain the lost certainty; do not claim the ten-day history was verified. If
current safety evidence is incomplete, classify PROTECTED_OR_UNKNOWN instead.

Remove only frozen, rechecked eligible image IDs through non-forced native
removal. No `docker system prune`, bulk container pruning, `--volumes`, or blanket
image pruning. Scope build-cache cleanup to a verified idle builder and a proven
safe affected set; required cache mounts remain protected. Builder removal uses
the exact retired builder's owner operation only after checking its containers,
exclusive cache volume, absence of active builds and all current project users.
Other containers and persistent volumes need exact separate disposition approval.

Do not delete or shrink Docker Desktop's disk image or its container directory.
Measure allocated host bytes separately from the sparse image's maximum size.
Host reclamation can lag Docker's reported removal; observe bounded rechecks
without promising the sum of image sizes. Privileged reclamation containers and
Desktop reset operations are outside this workflow.

Sources: [Docker pruning](https://docs.docker.com/engine/manage-resources/pruning/),
[image age filters](https://docs.docker.com/reference/cli/docker/image/prune/),
[builder removal](https://docs.docker.com/reference/cli/docker/buildx/rm/),
[Desktop disk usage](https://docs.docker.com/desktop/troubleshoot-and-support/faqs/macfaqs/).
