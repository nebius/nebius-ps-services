# VPNGW Nebius client

Use `nebius_vpngw.nebius` for Nebius API access in VPNGW. This package owns
the vendor SDK, its generated types, wire encoding, error translation and
operation lookup. The calling workflow owns approval, deadlines, durable
state and verification of the resulting cloud resources.

## Borrow a service in feature code

Pass the narrowest existing protocol that supplies the required calls.
A feature that only reads subnets can borrow `VpcAccess` from its caller.
It leaves client shutdown to that caller.

```python
from nebius_vpngw.nebius.observations import ObservedSubnet
from nebius_vpngw.nebius.policy import ReadPolicy
from nebius_vpngw.nebius.services import VpcAccess


def read_subnet(cloud: VpcAccess, subnet_id: str, policy: ReadPolicy) -> ObservedSubnet:
    return cloud.vpc.get_subnet(subnet_id=subnet_id, policy=policy)
```

Use [the service protocols](services.py) to find existing methods on
`compute`, `vpc`, `iam` and `operations`. Use `CloudServices` when a workflow
requires several groups. Keep SDK clients, protobuf objects and transport
helpers private to the adapter.

## Open a client at the lifecycle boundary

A command, worker or daemon owns one client for its lifetime. Reuse it
within that owner and close it on exit. A new owner needs a corresponding
entry and rationale in [the ownership audit](../../../tests/unit/test_nebius_source_audit.py).
Do not share clients across threads or processes.

```python
from nebius_vpngw.nebius.client import CliProfile, NebiusClient


def operator_subnet(subnet_id: str) -> ObservedSubnet:
    with NebiusClient.open(CliProfile()) as client:
        return read_subnet(client, subnet_id, ReadPolicy())
```

`CliProfile()` uses the operator's selected CLI profile. `BearerToken()`
reads a fixed token from `NEBIUS_IAM_TOKEN`. For gateway services, bind
`CredentialsFile` to the expected service account and project. The
[runnable daemon example](../../../examples/nebius_client_daemon.py) shows
identity verification, a deadline that spans multiple attempts and typed
error handling.

## Extend the adapter

1. **Reads.** Add the method to the relevant protocol and implementation in
   [services.py](services.py). Place provider-specific calls in the relevant
   module, such as [compute.py](compute.py) or [vpc.py](vpc.py). Return a
   frozen [observation](observations.py) with only the required fields. Check
   identity and scope. Operational inventories must read all pages or fail.
   The bounded support-bundle probe explicitly marks truncated route evidence.
2. **Budgets and errors.** Supply a [ReadPolicy](policy.py) that obtains fresh
   request options per attempt and page, or a caller-owned retry runner.
   Use [typed errors](errors.py) to distinguish identity failures, unavailable
   reads and confirmed absence. A timeout or permission error cannot prove
   that a resource is missing.
3. **Writes.** Build a [PreparedRequest](prepared.py) inside the adapter.
   For a read-modify-write operation, request `retain_source=True` and use a
   builder such as [attach_table](network_requests.py) to preserve unknown
   fields. Register new request types in [mutations.py](mutations.py).
   Keep approval and the idempotency key in the workflow. Submit the approved
   request through `client.operations.submit(prepared, idempotency_key=key)`.
4. **Recovery.** Persist the accepted operation ID and originating binding
   before waiting. On restart, verify request type and digest, then use
   `client.operations.ref(request_type, operation_id).poll_once(policy)` for
   one observation. Use [operation helpers](operations.py) for terminal
   checks. A lost reply or local timeout does not authorize a new submission.
   Verify the resulting resource before clearing the receipt.

Add regression cases for new calls and failure paths. Keep imports pointing
from features into this package. The adapter must remain independent of the
CLI, deploy and agent layers.

## Choosing an idempotency key

A key identifies **one logical write**. A route can be created, withdrawn and
created again with identical request bytes. The second creation needs a new
key or the service can return the first creation's receipt for a deleted route.

For a resumable write, persist the execution identity and exact request before
dispatch. Derive a separate key for each effect in that execution. Reuse it
for an authorized retry of the same request, including after a cold restart.
If acceptance is known, resume the recorded operation on its original service.
An uncertain outcome needs reconciliation before another write. Never rotate
a key just to bypass a pending or inconsistent receipt.

| Workflow | What distinguishes successive writes |
| --- | --- |
| Ordinary BGP routes | The agent adds a fresh nonce to each new route approval and journals the approval before submission. |
| Ordinary apply and provisioning routes | The command binds a fresh preview to the preceding execution and journal revision. Pending commands keep the approved observation and exact intent. |
| HA controller and routes | A checkpointed action includes boot, sequence, action kind and target. Route keys also identify the mutation and action, including compensation. |
| Provisioning, credential enrollment, attachments and repair | The execution or repair ID scopes individual effects. An approved successor gets its own scope. |
| Replacement and destroy | The plan binds the source resource identities. Keys also distinguish members, effects and applicable retry attempts. |
| Enforced table conversion and subnet rollback | The frozen plan or request binds the subnet revision. A new authorized rollback attempt has a separate key. |

The SDK can generate a key when retries stay inside a single SDK request and
a later invocation can independently reconcile cloud state. Examples include
standalone network preparation and IAM setup calls. A new SDK request cannot
recover a prior generated key. Reads need no workflow key.

Test both directions with a provider fake that caches receipts by key. Interrupt
one request and resume it, then complete a full create/delete/create cycle and
check the new resource identity as well as the key.

## Boundary checks

From `services/vpngw` in the development environment, run the same focused
tests that the [VPNGW CI unit job](../../../../../.github/workflows/vpngw-ci.yml)
collects as part of `tests/unit`.

```sh
python -m pytest -q tests/unit/test_nebius_source_audit.py \
  tests/unit/test_nebius_package_boundary.py tests/unit/test_prepared_only_boundary.py
```

- [Source audit](../../../tests/unit/test_nebius_source_audit.py) parses feature
  source files recursively. It reports forbidden SDK imports, raw dispatch,
  transport helper access and unexpected client owners.
- [Package boundary](../../../tests/unit/test_nebius_package_boundary.py) checks
  import direction and scans nested adapter modules. Only the root
  [sdk.py](sdk.py) imports the SDK factory and [client.py](client.py) owns its
  lifetime. A nested file with the same name has no exemption.
- [Prepared requests](../../../tests/unit/test_prepared_only_boundary.py) verifies
  rejection of unprepared writes before dispatch and checks that guest
  bootstrap code imports without the SDK, protobuf or gRPC.

These static checks cover recognized Python syntax. They cannot resolve every
runtime import or prove a workflow's recovery behavior. Exercise those
contracts with focused service and workflow tests.

See [REQ-049](../../../docs/requirements.md#req-049-consolidate-nebius-api-access-in-one-package)
and [FEAT-050](../../../docs/design.md#feat-050-cross-project-workload-subnets-on-one-nebius-vpc-read-layer)
for the complete contract.
