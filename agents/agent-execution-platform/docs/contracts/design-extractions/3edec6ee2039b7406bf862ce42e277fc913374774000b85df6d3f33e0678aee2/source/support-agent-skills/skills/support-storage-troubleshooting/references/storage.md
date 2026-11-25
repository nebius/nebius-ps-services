# Storage investigation

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Use for block/filesystem/object-service and application I/O. Record target, operation, request size, read/write mix, sequential/random distribution, durability/consistency, dataset/working set, cache state and concurrency/achieved queue depth.

Split application queue, client/filesystem, network, service/backend and device time. Compare IOPS, bytes/s, latency distribution, errors/retries, throttles and pressure for equivalent workload conditions. Synchronous serialized I/O or metadata requests can dominate without saturating the device. Cache hits and buffered writes must not masquerade as durable device performance.

For code, inspect access patterns, batching, sync calls, buffering and data layout. Refer a network or compute boundary when supported. An alternative with weaker durability/consistency is not an equivalent benchmark. Read-only load can warm cache or create contention; write benchmarks, cache drops and repair operations are not passive diagnosis.

Require registered scratch-data experiments with explicit targets, size/duration/load, cleanup and abort conditions. [fio documentation](https://fio.readthedocs.io/en/latest/fio_doc.html) informs workload controls and achieved-depth interpretation; never turn a free-form job description into an executable command.
