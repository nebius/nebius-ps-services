# Report formatting

Use a ranked table with **Storage**, **Allocated size**, **Folder path** and
**Disposition** columns. Keep the item's purpose, classification and reason
visible. Retain partial-coverage markers, units and the distinction between
allocated storage and estimated reclaimability.

## Paths and measurement scope

Show concrete owner, action/result and hold reason in the disposition. A held
item is not an invitation to request routine approval. Distinguish unsupported
native scope, missing evidence and protected data; ask only for a safety-critical
ambiguity needed to fulfill an explicit request. Keep native tool reclamation
separate from same-filesystem before/after observations and other filesystems.

- Show the observed directory for every filesystem row. For an individual file,
  label it as a file and show its full file path rather than implying that its
  size covers the enclosing folder.
- Display the absolute path, or replace only the observed user's exact home
  directory prefix with `~`. Define `~` once using that observed home. Match a
  directory boundary: `/home/example-archive` is not inside `/home/example`.
  Keep paths outside that home absolute.
- Preserve the entire path suffix, including spaces and Unicode; never use
  ellipses or a friendly label as the only locator. Use copyable inline code or
  a local Markdown link whose visible label is the path and whose destination
  is the absolute location, when the host supports it. Escape Markdown syntax
  without changing the visible path. Displaying a link does not open it.
- A grouped row lists every contributing path. Show a shared parent alone only
  if the reported measurement covers that entire parent; do not label the sum
  of selected children as the whole parent. Separate rows are also acceptable.
- For native managed objects, show the observed image, volume, builder or cache
  name/ID separately from filesystem locations. If observed, label the host
  backing-store path as shared storage, never as that object's own folder or a
  raw deletion target. Keep native object size separate from host allocation;
  do not add the backing store and its contents into a reclamation total.
- If a location was not observed, write **Not observed**. Do not infer a default
  path from the tool name or turn a Docker ID into a host path. A supplied-only
  report does not authorize additional inspection to fill the gap.

## Synthetic example

Here `~` means `/home/example`. These example paths and sizes are illustrative;
real reports use the current inventory. All rows below remain
PROTECTED_OR_UNKNOWN because the listed safety checks are incomplete.

<!-- markdownlint-disable MD013 -->

| Storage | Allocated size | Folder path | Disposition |
| --- | ---: | --- | --- |
| Python package cache | 2.50 GB | `~/.cache/uv` | Hold: configured consumers not fully checked |
| Selected npm entries | 3.00 GB | `~/.npm/_cacache`; `~/.npm/_npx` | Hold: MCP dependencies unresolved; excludes other npm children |
| Test artifacts | ≥1.20 GB | `~/work/Test outputs` | Hold: partial inventory and unresolved owner |
| Docker cache `cache-example-01` | 0.40 GB (native estimate) | Not observed | Hold: current dependencies unresolved; host allocation unknown |

<!-- markdownlint-enable MD013 -->

Use synthetic paths in reusable skill examples and evaluations. Actual observed
local paths belong only in the user's requested private report; do not copy them
into public source, documentation, evaluation fixtures or learning notes. Preserve
secret-handling rules if a path itself contains sensitive information: explicitly
mark the withheld portion and do not hide it in a link destination.
