"""Read-only checks of workload identity configuration; never live auth proof."""

from copy import deepcopy

from jsonschema import FormatChecker

from ..schemas import validator as Draft202012Validator


def binding_errors(binding, namespaces, cluster_binding, sites=()):
    """Check nonsecret configuration relationships after structural validation."""
    errors = set()
    source = binding["source"]
    if source["kind"] == "kubernetes":
        k8s = source["kubernetes"]
        expected = f"system:serviceaccount:{k8s['namespace']}:{k8s['service_account']}"
        if source["subject"] != expected:
            errors.add("WI_SUBJECT")
        expected_cluster = cluster_binding
        expected_namespace = None
        if binding["workload_id"] == "site-connector":
            site = next(
                (s for s in sites if s["site_binding_id"] == k8s.get("site_binding_id")), None
            )
            if site is None:
                errors.add("WI_SITE")
                expected_cluster = None
            else:
                expected_cluster = site["cluster_binding"]
                expected_namespace = site["namespace"]
        if k8s["cluster_binding"] != expected_cluster:
            errors.add("WI_CLUSTER")
        namespace_key = {
            "mcp-adapters": "integrations",
            "site-gateway": "integrations",
            "effect-services": "integrations",
            "lifecycle": "control",
            "installer": "control",
        }.get(binding["workload_id"])
        if namespace_key:
            expected_namespace = namespaces[namespace_key]
        if expected_namespace and k8s["namespace"] != expected_namespace:
            errors.add("WI_NAMESPACE")
        if source["verification_mode"] == "mk8s_discovery":
            expected_issuer = "https://oidc.mk8s.api.nebius.cloud/" + k8s["nebius_cluster_id"]
            if source["issuer_url"] != expected_issuer:
                errors.add("WI_ISSUER")
    return sorted(errors)


def inventory_errors(bindings, services, namespaces, cluster_binding, sites=()):
    """Validate referential closure and prevent cross-purpose principal reuse."""
    errors = set()
    ids = [b["binding_id"] for b in bindings]
    if len(set(ids)) != len(ids):
        errors.add("WI_DUPLICATE_BINDING")
    identities = {}
    sources = {}
    for binding in bindings:
        errors.update(binding_errors(binding, namespaces, cluster_binding, sites))
        key = binding["nebius_service_account_id"]
        purpose = (
            binding["environment_id"],
            binding["scope"],
            binding["workload_id"],
            binding["purpose"],
        )
        if key in identities and identities[key] != purpose:
            errors.add("WI_SHARED_PRINCIPAL")
        identities[key] = purpose
        source = binding["source"]
        source_key = (
            (source["issuer_url"], source["subject"])
            if binding["mode"] == "nebius_federated_oidc"
            else ("nebius_compute_metadata", source["vm_binding_id"])
        )
        if source_key in sources and sources[source_key] != purpose:
            errors.add("WI_SHARED_SOURCE")
        sources[source_key] = purpose
    for service in services:
        ref = service.get("workload_identity_binding_id")
        if ref is None:
            if service["capability_profile_id"] == "nebius-iam-v1":
                errors.add("WI_MISSING_BINDING")
            continue
        binding = next((b for b in bindings if b["binding_id"] == ref), None)
        if binding is None:
            errors.add("WI_UNKNOWN_BINDING")
            continue
        if service["capability_profile_id"] != "nebius-iam-v1":
            errors.add("WI_ENDPOINT_PROFILE")
        if service["secret_refs"] or service["kind"] != "site":
            errors.add("WI_MIXED_AUTH")
        if binding["purpose"] != "read":
            errors.add("WI_PURPOSE")
    return sorted(errors)


def connection_errors(connection, binding, validator):
    """Check active Nebius connection metadata against its approved binding."""
    errors = set()
    if (
        connection["state"] == "disconnected"
        and connection["approved_configuration_digest"] is None
    ):
        return ["WI_DISCONNECTED_METADATA"] if list(validator.iter_errors(connection)) else []
    if connection["state"] == "reserved":
        return [] if connection["workload_identity_binding_id"] is None else ["WI_RESERVED_BINDING"]
    expected_profile = {
        "nebius_federated_oidc": "nebius-federated-oidc-v1",
        "nebius_compute_metadata": "nebius-compute-metadata-v1",
    }[binding["mode"]]
    if (
        connection["authentication_profile_id"] != expected_profile
        or connection["workload_identity_binding_id"] != binding["binding_id"]
    ):
        errors.add("WI_CONNECTION_BINDING")
    scope = binding["scope"]
    if (
        scope["kind"] != "application_project"
        or connection["tenant_id"] != scope.get("tenant_id")
        or connection["application_project_id"] != scope.get("application_project_id")
        or connection["environment_id"] != binding["environment_id"]
    ):
        errors.add("WI_CONNECTION_SCOPE")
    if connection["state"] in {"active", "renewing"} and (
        connection["verified_subject"] != binding["nebius_service_account_id"]
        or connection["verified_provider_tenant"] != binding["nebius_tenant_id"]
    ):
        errors.add("WI_CONNECTION_SUBJECT")
    return sorted(errors)


def patched(value, patches):
    candidate = deepcopy(value)
    for patch in patches:
        target = candidate
        for key in patch[:-2]:
            target = target[key]
        target[patch[-2]] = patch[-1]
    return candidate


def validate_workload_identity(load, domain, check):
    """Validate synthetic shapes and cross-field constraints with negative cases."""
    fixtures = load("fixtures/workload-identity.json")

    def validator(definition):
        return Draft202012Validator(
            {"$defs": domain["$defs"], "$ref": "#/$defs/" + definition},
            format_checker=FormatChecker(),
        )

    binding_validator = validator("NebiusWorkloadIdentityBinding")
    for case in fixtures["shape_cases"]:
        value = patched(fixtures["binding"], case["patches"])
        valid = not list(binding_validator.iter_errors(value))
        check(valid == case["expected_valid"], "Workload identity shape: " + case["name"])
    namespaces = {"integrations": "integrations", "control": "control"}
    for case in fixtures["semantic_cases"]:
        value = patched(fixtures["binding"], case["patches"])
        actual = binding_errors(value, namespaces, "cluster-a")
        check(actual == case["expected_errors"], "Workload identity relations: " + case["name"])
    base = fixtures["binding"]
    service = fixtures["service"]
    unbound = {
        key: value for key, value in service.items() if key != "workload_identity_binding_id"
    }
    other_profile = dict(unbound, capability_profile_id="external-site-v1")
    service_validator = validator("ServiceBinding")
    service_cases = [
        ("valid", service, True),
        ("unbound-iam-profile", unbound, True),
        ("unbound-other-profile", other_profile, True),
        ("wrong-profile", dict(service, capability_profile_id="token-factory"), True),
        ("wrong-kind", dict(service, kind="model"), True),
        (
            "mixed-secret",
            dict(
                service,
                secret_refs=[
                    {
                        "namespace_ref": "integrations",
                        "secret_name": "synthetic-secret",
                        "key": "credential",
                        "consumer_id": "site-gateway",
                    }
                ],
            ),
            False,
        ),
    ]
    for name, value, expected_valid in service_cases:
        valid = not list(service_validator.iter_errors(value))
        check(valid == expected_valid, "Workload service shape: " + name)
    cases = [
        ("valid", [base], [service], []),
        ("unbound-iam-profile", [], [unbound], ["WI_MISSING_BINDING"]),
        ("unbound-other-profile", [], [other_profile], []),
        ("missing", [], [service], ["WI_UNKNOWN_BINDING"]),
        ("duplicate", [base, base], [service], ["WI_DUPLICATE_BINDING"]),
        (
            "model-profile",
            [base],
            [dict(service, capability_profile_id="token-factory")],
            ["WI_ENDPOINT_PROFILE"],
        ),
        (
            "mixed-secret",
            [base],
            [dict(service, secret_refs=[{"synthetic": True}])],
            ["WI_MIXED_AUTH"],
        ),
        ("effect-substitution", [dict(base, purpose="effects")], [service], ["WI_PURPOSE"]),
        (
            "shared-project-principal",
            [
                base,
                dict(
                    base,
                    binding_id="other",
                    scope=dict(base["scope"], application_project_id="project-b"),
                ),
            ],
            [],
            ["WI_SHARED_PRINCIPAL", "WI_SHARED_SOURCE"],
        ),
        (
            "shared-source-privilege",
            [
                base,
                dict(
                    base,
                    binding_id="privileged",
                    nebius_service_account_id="privileged-sa",
                    purpose="iam_bootstrap",
                ),
            ],
            [],
            ["WI_SHARED_SOURCE"],
        ),
    ]
    for name, bindings, services, expected in cases:
        actual = inventory_errors(bindings, services, namespaces, "cluster-a")
        check(actual == expected, "Workload identity inventory: " + name)
    site = {
        "site_binding_id": "remote-site",
        "cluster_binding": "remote-cluster-ref",
        "namespace": "remote-system",
    }
    remote = patched(
        base,
        [
            ["workload_id", "site-connector"],
            ["source", "subject", "system:serviceaccount:remote-system:cloud-reader"],
            ["source", "issuer_url", "https://oidc.mk8s.api.nebius.cloud/provider-cluster-b"],
            ["source", "kubernetes", "cluster_binding", "remote-cluster-ref"],
            ["source", "kubernetes", "nebius_cluster_id", "provider-cluster-b"],
            ["source", "kubernetes", "site_binding_id", "remote-site"],
            ["source", "kubernetes", "namespace", "remote-system"],
        ],
    )
    check(not list(binding_validator.iter_errors(remote)), "Remote workload shape")
    check(
        not inventory_errors([remote], [], namespaces, "cluster-a", [site]),
        "Remote workload resolves site instead of central cluster",
    )
    check(
        inventory_errors([remote], [], namespaces, "cluster-a") == ["WI_CLUSTER", "WI_SITE"],
        "Remote workload rejects undeclared site",
    )
    connection = fixtures["connection"]
    connection_validator = validator("CredentialConnection")
    check(not list(connection_validator.iter_errors(connection)), "Workload connection shape")
    check(
        not connection_errors(connection, base, connection_validator),
        "Workload connection identity",
    )
    for field, value, code in [
        ("application_project_id", "other", "WI_CONNECTION_SCOPE"),
        ("verified_subject", "other", "WI_CONNECTION_SUBJECT"),
        ("verified_provider_tenant", "other", "WI_CONNECTION_SUBJECT"),
        ("workload_identity_binding_id", "other", "WI_CONNECTION_BINDING"),
    ]:
        check(
            connection_errors(dict(connection, **{field: value}), base, connection_validator)
            == [code],
            "Workload connection mismatch: " + field,
        )
    for field, value in [
        ("credential_ref", {"invalid": True}),
        ("credential_generation", 1),
        ("verified_subject", None),
    ]:
        check(
            bool(list(connection_validator.iter_errors(dict(connection, **{field: value})))),
            "Workload connection rejects invalid credential: " + field,
        )
    reserved = dict(
        connection,
        state="reserved",
        workload_identity_binding_id=None,
        approved_configuration_digest=None,
        last_verified_at=None,
        verified_subject=None,
        verified_provider_tenant=None,
        refresh_supported=False,
        granted_scopes=[],
    )
    check(not list(connection_validator.iter_errors(reserved)), "Unbound Nebius reservation")
    check(
        not connection_errors(reserved, base, connection_validator),
        "Reservation holds no workload authority",
    )
    check(
        bool(
            list(
                connection_validator.iter_errors(
                    dict(reserved, workload_identity_binding_id=base["binding_id"])
                )
            )
        ),
        "Reservation cannot attach workload identity before enrollment",
    )
    disconnected = dict(
        reserved,
        state="disconnected",
        generation=1,
        authorization_generation=2,
        blocking_codes=["connection_disconnected"],
        expires_at=None,
    )
    check(
        not list(connection_validator.iter_errors(disconnected)),
        "Disconnected never-enrolled workload reservation",
    )
    check(
        not connection_errors(disconnected, base, connection_validator),
        "Disconnected reservation holds no workload authority",
    )
    for field, value in (
        ("authorization_generation", 1),
        ("workload_identity_binding_id", base["binding_id"]),
        ("verified_subject", "previous-subject"),
    ):
        check(
            connection_errors(dict(disconnected, **{field: value}), base, connection_validator)
            == ["WI_DISCONNECTED_METADATA"],
            "Disconnected reservation refuses evidence: " + field,
        )
    for fixture in load("fixtures/domain.json")["fixtures"]:
        if fixture["definition"] == "DeploymentProfile" and fixture["expected_valid"]:
            spec = fixture["value"]["spec"]
            issues = generic_inventory_errors(spec["workload_identity_bindings"], spec["services"])
            check(not issues, "Deployment workload identity: " + fixture["name"])


def generic_inventory_errors(bindings, services):
    """Check generic references; adapter payload/evidence qualification is Q-WI runtime work."""
    errors = set()
    ids = [binding["binding_id"] for binding in bindings]
    if len(ids) != len(set(ids)):
        errors.add("WI_DUPLICATE_BINDING")
    for service in services:
        ref = service.get("workload_identity_binding_id")
        if ref is None:
            if service["capability_profile_id"] == "nebius-iam-v1":
                errors.add("WI_MISSING_BINDING")
            continue
        binding = next((b for b in bindings if b["binding_id"] == ref), None)
        if binding is None:
            errors.add("WI_UNKNOWN_BINDING")
        if service["secret_refs"]:
            errors.add("WI_MIXED_AUTH")
        if (
            binding
            and service["capability_profile_id"] == "nebius-iam-v1"
            and (service["kind"] != "site" or binding["purpose"] != "read")
        ):
            errors.add("WI_PURPOSE")
    return sorted(errors)
