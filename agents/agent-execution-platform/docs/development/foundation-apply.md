# Installation admission boundary

`ai_support.deployment_control.installation.apply_installation` is the single
current private admission boundary. It raises `InstallationUnavailable` before
inspecting supplied inputs or performing filesystem, credential, coordination,
process or cluster effects. It introduces no route, CLI or approval bypass.

The previous `foundation_apply` writer depended on the retired standalone chart,
its fixed fourteen-object inventory and revision-one Helm receipt. That writer
and its specialized coordination terminal methods have been removed. Repointing
it to the combined chart would not implement the selected installation lifecycle.
Its previous source, signed synthetic and offline Helm results remain historical
proof of the predecessor component only.

Shared safety primitives remain at their owners:

- `installation_inputs`: immutable original-input carriers and bounded regular-file
  capture with descriptor identity checks.
- `installation_parsing`: bounded duplicate-safe, alias-free YAML and exact quantity
  parsing, without cluster or Helm effects.
- `chart_preview`: closed-environment, bounded read-only Helm metadata/render
  commands with exact child/process-group cleanup and cancellation joining.
- Generic deployment coordination, configuration/release verification and protected
  credential custody retain their existing separate interfaces.

These primitives are not an installed operation and cannot turn caller-generated
values, a successful preview or an old receipt into authority. The future owner
must compose original verification, exclusive Helm/Flux release ownership,
bootstrap/reservation ordering, source-bound rendering, complete placement,
operation receipts, current authority, observed postconditions and recovery.
Full W-01-C2 and runtime qualification remain open.

Focused current checks are `test_installation_admission.py`,
`test_installation_inputs.py`, `test_installation_parsing.py` and
`test_chart_preview.py`. They cover refusal before effects, capture/parser bounds,
closed commands, process cleanup and cancellation. They do not replace native
installation, Kubernetes ownership or business-readiness evidence.
