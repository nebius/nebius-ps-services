# Kubernetes diagnostic focus

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Trace workload desired state through admission, scheduling, image retrieval, container startup, probes and service connectivity. Use immutable object UIDs, generations, conditions and time-bounded events. Distinguish application failure from scheduler, quota, storage, node or network causes. Never equate a Running pod with a healthy application. Exec, port forwarding, debug/privileged pods, restarts, scaling and manifest application are not passive reads and must use the owned execution path.
