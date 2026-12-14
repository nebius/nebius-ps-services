# Combined product chart

`aep_deployment.product_chart.compile_product_values` consumes a validated profile,
original manifest and catalogs, the current ProductInstallationPlan, one selected
release and explicit image runtime handoffs. It returns detached canonical JSON,
its digest and `qualified_for_runtime=False`. Digest equality establishes identity,
not signature verification, authorization or readiness.

The wheel and sdist contain eight files under `aep_deployment/data/charts/aep`.
The single first-party chart has three closed profiles:

- Central: selected first-party service Deployments and every active worker build,
  plus five ResourceQuotas and five default-deny NetworkPolicies.
- Connector: exactly one selected site's connector Deployment.
- Lifecycle: the selected finite operation Job, identified by operation and attempt.

Upstream releases stay independently owned. The chart creates no Namespace,
ServiceAccount, RBAC, CRD, hook or dynamic project Pod. Existing dedicated service
accounts are explicit prerequisites. Declared ports may produce ClusterIP Services;
Jobs and the pending worker expose none. Retained Namespace, Lease and receipt
custody belongs to the installation lifecycle outside ordinary chart cleanup.

Runtime inputs specify command, arguments, identity, working directory, probes,
ports, mounts, image-pull references and resource profile. No default command or
probe claims an unimplemented service. Operator custom-resource assembly remains
unavailable until its typed runtime contract is implemented. Empty values fail
closed, and direct Helm rendering checks the selected profile and workload kinds.

The pending-worker handoff fixes the implemented `case-worker` process, UID/GID
65532, loopback exec probes, Pod UID, 1 MiB private identity tmpfs and readonly
public-issuer ConfigMap key with literal file subPath. Its environment identifier
is explicit unqualified intent. No fsGroup, init-container, sidecar or enrollment
success is inferred. Its selected control resource profile must provide equal
memory request/limit and enough room for the identity tmpfs.

`bind_candidate_release` parses bounded duplicate-safe first-party values, validates
the same closed schema and reconstructs the complete expected values against
independent release/step/build inputs. `compile_candidate_graph` also verifies
exact value inventory, expanded prerequisites and retained manifest identities.
Neither accepts a caller's qualification boolean. Rendered-resource normalization
separately requires selected-step attribution, permitted namespace/GVK placement
and one release or retained owner per Kubernetes identity.

Run deployment tests with the locked environment:

```bash
python -m pytest tests/unit/test_product_chart.py tests/unit/test_instance_bindings.py tests/unit/test_instance_graph.py
```

Set `AEP_TEST_HELM` to an explicit absolute local executable for native unit render
checks. The installed wheel smoke uses `AEP_HELM_EXECUTABLE` and compares source,
sdist, wheel and installed chart bytes; it packages, renders and lints the actual
installed chart for central, connector and two finite operation fixtures. Test
service handoffs are explicitly synthetic. These checks do not establish image
execution, Kubernetes custody, installation, CNI enforcement or recovery.

The standalone foundation and worker charts and their adapters were retired.
Their earlier fifteen/fourteen-object and worker results remain predecessor
results; they do not qualify this combined chart. Development version
`0.1.0-dev.1` carries no release-trust claim.
