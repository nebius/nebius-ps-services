# Agent Execution Platform documentation

Edition **1.41**, active design revision **2026-11-25**. This package is ready
for implementation planning: requirements, interfaces, authority boundaries and
qualification plans are specified. The repository now includes the first local
authenticated foundation, described in the [development guide](development/foundation.md).
Its HTTP, PostgreSQL and web-client checks qualify the bounded pending-request
flow. Full W-01, Kubernetes deployment, live provider activation and production
qualification remain incomplete. The complete design-document
alignment reconciles active behavior, schemas, provider applicability and the
current implementation handoff; see the closure and validation reports below.

- [Requirements](requirements.md): accepted product behavior and constraints.
- [Design](design.md): architecture and 46 mapped feature records.
- [Implementation plan](implementation-plan.md): ordered packages and evidence
  gates.
- [Design and delivery map](development/delivery-map.md): complete document
  inventory, recovered 190-slice graph, current ownership and explicit gaps.
- [Local foundation](development/foundation.md): implemented behavior, checks and
  limits.
- [Active contracts](contracts/README.md): one normative machine/behavior contract
  tree.
- [Design closure report](reports/design-closure-2026-11-25/closure.md): resolved
  findings and remaining qualification inputs.
- [Research](contracts/research/design-closure-2026-11-25.md):
  primary evidence and alternatives.
- [Reproducible validator](../tools/design-validation/README.md): locked offline
  checks and negative controls.
- [Validation](reports/design-closure-2026-11-25/validation.md): static checks and
  their limits.

The product is open source and vendor neutral. Standard Kubernetes/Helm and OSS
self-hosted capabilities form the baseline; Nebius is an optional customer profile.
The [frozen Edition 1.41 extraction](contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/README.md)
and [extraction reports](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/gaps.md)
are historical provenance. Do not implement from superseded archive contracts.
