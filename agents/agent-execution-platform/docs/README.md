# Agent Execution Platform documentation

Edition **1.41**, active design revision **2026-11-25**. This package is ready
for implementation planning: requirements, interfaces, authority boundaries and
qualification plans are specified. No application code or deployment is included;
all runtime qualification remains **not-run**. The complete design-document
alignment reconciles active behavior, schemas, provider applicability and the
current implementation handoff; see the closure and validation reports below.

- [Requirements](requirements.md): accepted product behavior and constraints.
- [Design](design.md): architecture and 46 mapped feature records.
- [Implementation plan](implementation-plan.md): ordered packages and evidence gates.
- [Active contracts](contracts/README.md): one normative machine/behavior contract tree.
- [Design closure report](reports/design-closure-2026-11-25/closure.md): resolved findings and remaining qualification inputs.
- [Research](contracts/research/design-closure-2026-11-25.md): primary evidence and alternatives.
- [Reproducible validator](../tools/design-validation/README.md): locked offline checks and negative controls.
- [Validation](reports/design-closure-2026-11-25/validation.md): static checks and their limits.

The product is open source and vendor neutral. Standard Kubernetes/Helm and OSS
self-hosted capabilities form the baseline; Nebius is an optional customer profile.
The [frozen Edition 1.41 extraction](contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/README.md)
and [extraction reports](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/gaps.md)
are historical provenance. Do not implement from superseded archive contracts.
