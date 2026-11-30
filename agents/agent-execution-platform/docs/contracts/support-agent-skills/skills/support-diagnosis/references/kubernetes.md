# Kubernetes diagnostic focus

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Trace workload desired state through admission, scheduling, image retrieval, container startup, probes and service connectivity. Use immutable object UIDs, generations, conditions and time-bounded events. Distinguish application failure from scheduler, quota, storage, node or network causes. Never equate a Running pod with a healthy application. Exec, port forwarding, debug/privileged pods, restarts, scaling and manifest application are not passive reads and must use the owned execution path.
