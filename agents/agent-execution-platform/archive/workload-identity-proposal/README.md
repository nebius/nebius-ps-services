# Workload identity proposal — unfinished

These five original design artifacts preserve useful interface and authority
decisions for a possible workload-identity implementation. No runtime code,
qualification, canonical design approval or active task ownership is supplied.

- `DESIGN.md`: pure compiler, transactional binding authority, authenticated
  evidence consumption and composition boundaries.
- `interfaces.json`: proposed callable and record contracts.
- `authority-protocol.md`: proposed dispatch, denial and uncertain-effect rules.
- `traceability.json`: historical requirement mappings and proposed oracle groups.
- `path-claims.json`: proposed module layout, not current file ownership.

References to slices, packet revisions, admission and private proposals describe
the historical planning context. Those packets are not required to run AEP and
these documents grant no execution authority. Resolve their assumptions against
the current canonical contracts before adopting any proposal. In particular,
release verification, containment, provider qualification and real token
exchange remain separate implementation and validation obligations.

An associated scheduling idea placed complete containment ahead of workload
identity integration. It was never admitted or executed; reassess the actual
dependencies instead of treating that ordering as a current plan.
