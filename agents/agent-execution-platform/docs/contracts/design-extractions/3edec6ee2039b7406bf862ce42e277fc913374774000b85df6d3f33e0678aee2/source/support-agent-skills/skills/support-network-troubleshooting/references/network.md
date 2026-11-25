# Network investigation

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Use for network paths and networked code. Record endpoints, namespaces, direction, transport/fabric/rails, topology, packet/message sizes, concurrency and time window. Separate actual observation from user attribution.

| Question | Evidence to distinguish it |
| --- | --- |
| Client or server wait? | DNS, pool acquisition, connect/TLS, request/response, serialization, retry and event-loop/CPU timing; use critical-path spans, not sums of overlap. |
| Transport limitation? | Matched-path RTT, throughput/goodput, windows/BDP, reset-aware retransmits and failures with denominators; ICMP is a limited probe. |
| Host/NIC limitation? | Per-direction bytes/packets, negotiated link rate/state, queue drops/errors, CPU/softirq, affinity and PCIe/NUMA locality. |
| Fabric contention? | Per-port/queue utilization, drops, ECN marks, PFC pause duration/rate and path imbalance where exposed; these require vendor-specific semantics. |
| RDMA/collective issue? | Actual transport/rail, rank arrival, message size, topology, retries/completions and correctly defined algorithm/bus bandwidth. |

Do not confuse NIC throughput with useful application payload, average percentiles, infer one-way timing without clock bounds or interpret missing switch access as a clean fabric. Counters need deltas/rates with reset handling. Offloads and virtualization affect observations. ECN/PFC activity alone does not establish a fault.

Start with matched application throughput/latency, path RTT, interface throughput, errors/retransmissions and link state/rate. Collect deeper metrics only when relevant/available. For code, inspect authorized snapshot and application timing before tuning transport. For infrastructure, compare a healthy peer/path under comparable load. A client pool limit belongs to the client owner.

Capture, synthetic load, debug changes and throughput tests are active proposals. No raw commands, MTU/buffer changes or stress tests under passive authority. [RFC 6349](https://datatracker.ietf.org/doc/html/rfc6349), [RFC 6815](https://datatracker.ietf.org/doc/html/rfc6815) and [NCCL network troubleshooting](https://docs.nvidia.com/deeplearning/nccl/user-guide/docs/troubleshooting/networking_troubleshooting.html) are source references; consult installed-version documentation before specific recommendations.
