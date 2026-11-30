"""Local observability contract checks; no credentials, network, or runtime claims."""

from string import Formatter
from urllib.parse import urlsplit


def template_fields_valid(template, expected):
    """Require explicit scope fields, without attribute lookup or formatting tricks."""
    if not isinstance(template, str):
        return False
    try:
        fields = [
            (field, spec, conversion)
            for _, field, spec, conversion in Formatter().parse(template)
            if field is not None
        ]
    except ValueError:
        return False
    return {field for field, _, _ in fields} == expected and all(
        not spec and conversion is None for _, spec, conversion in fields
    )


def catalog_errors(catalog, components, acceptance_ids):
    """Resolve the closed catalog's references after JSON Schema validation."""
    errors = []

    def require(ok, message):
        if not ok:
            errors.append(message)

    def index(records, key, label):
        values = [record[key] for record in records]
        require(len(values) == len(set(values)), f"Duplicate {label}")
        return {record[key]: record for record in records}

    signals = index(catalog["signals"], "id", "signal")
    profiles = index(catalog["backend_profiles"], "id", "backend profile")
    diagnostic_profiles = index(catalog["diagnostic_profiles"], "id", "diagnostic profile")
    exporters = index(catalog["exporter_profiles"], "id", "exporter profile")
    providers = index(catalog["provider_profiles"], "id", "provider profile")
    for exporter in exporters.values():
        provider_id = exporter["provider_profile_id"]
        require(provider_id is None or provider_id in providers, "Unregistered exporter provider")
        require(
            exporter["signal"] == "metrics" or exporter["protocol"] != "prometheus_remote_write",
            "Remote-write exporter is metrics-only",
        )
    for profile in [*profiles.values(), *diagnostic_profiles.values()]:
        require(
            "provider_profile_id" not in profile or profile["provider_profile_id"] in providers,
            "Unregistered query provider",
        )
    for provider_id, provider in providers.items():
        writes = [exporters.get(key) for key in provider["exporter_profile_ids"]]
        reads = [profiles.get(key) for key in provider["product_query_profile_ids"]]
        require(all(writes) and all(reads), "Unresolved provider export/query profile")
        require(
            {p["signal"] for p in writes if p} == {"metrics", "logs", "traces"}
            and len(writes) == 3,
            "Provider export signal coverage mismatch",
        )
        require(
            {p["signal"] for p in reads if p} == {"metrics", "logs", "traces"} and len(reads) == 3,
            "Provider product query coverage mismatch",
        )
        require(
            all(p.get("provider_profile_id") == provider_id for p in writes + reads if p),
            "Provider profile ownership mismatch",
        )
        require(set(provider["acceptance_ids"]) <= acceptance_ids, "Unresolved provider acceptance")
        diagnostic = diagnostic_profiles.get(provider["diagnostic_profile_id"])
        require(
            diagnostic is not None and diagnostic.get("provider_profile_id") == provider_id,
            "Unresolved provider diagnostic profile",
        )
        if diagnostic and diagnostic.get("provider_profile_id") == provider_id:
            backends = [profiles.get(key) for key in diagnostic["backend_profile_ids"]]
            require(
                all(backends)
                and all(p.get("provider_profile_id") == provider_id for p in backends if p),
                "Diagnostic backend provider mismatch",
            )
            require(
                {p["signal"] for p in backends if p} == set(diagnostic["signals"]),
                "Diagnostic backend signal mismatch",
            )
        if provider["provider"] == "nebius":
            required_gates = {
                "three-signal-delivery",
                "read-only-custom-metrics",
                "project-isolation",
                "restricted-query-semantics",
                "query-budget-enforcement",
                "trace-retention",
                "grafana-credential-custody",
                "production-support",
            }
            require(
                set(provider["required_qualification_gates"]) == required_gates,
                "Missing Nebius qualification gate",
            )
            require(
                {"OBS-01", "OBS-02", "OBS-10", "OBS-11", "OBS-12", "OBS-15", "OBS-16"}
                <= set(provider["acceptance_ids"]),
                "Missing Nebius acceptance linkage",
            )
            for exporter in (p for p in writes if p):
                signal = exporter["signal"]
                protocol = "prometheus_remote_write" if signal == "metrics" else "otlp_grpc"
                auth = "raw-static-key" if signal == "logs" else "bearer"
                header = {"metrics": None, "logs": "project-id", "traces": "iam-container"}[signal]
                require(
                    exporter["protocol"] == protocol
                    and exporter["authorization_scheme"] == auth
                    and exporter["project_header"] == header,
                    "Nebius exporter protocol/authentication mismatch",
                )
                fields = {"project_id", "region_id"} if signal == "metrics" else {"region_id"}
                require(
                    template_fields_valid(exporter["endpoint_template"], fields),
                    "Nebius writer template must preserve destination scope",
                )
            for backend in profiles.values():
                if backend.get("provider_profile_id") != provider_id:
                    continue
                signal = backend["signal"]
                require(
                    template_fields_valid(backend.get("endpoint_template"), {"project_id"}),
                    "Nebius reader template must preserve project scope",
                )
                require(
                    backend.get("authorization_scheme")
                    == ("bearer" if signal == "traces" else "raw-static-key"),
                    "Nebius reader authentication mismatch",
                )
                require(
                    backend["grafana_plugin_id"]
                    == {"metrics": "prometheus", "logs": "loki", "traces": "tempo"}[signal]
                    and backend["query_dialect"]
                    == ("promql" if signal == "metrics" else "registered"),
                    "Nebius reader plugin/dialect mismatch",
                )
                constraints = backend.get("query_constraints", {})
                supported = set(constraints.get("supported_features", []))
                unsupported = set(constraints.get("unsupported_features", []))
                require(not supported & unsupported, "Conflicting query feature policy")
                require(
                    constraints.get("scope_qualification_required") is True,
                    "Missing query scope qualification",
                )
                if backend["signal"] == "logs":
                    require(
                        backend["query_dialect"] == "registered"
                        and constraints.get("required_bucket_label") == "__bucket__",
                        "Nebius logs require registered bucket-aware queries",
                    )
                    require(
                        {
                            "absent_over_time",
                            "bytes_rate",
                            "bytes_over_time",
                            "sort",
                            "sort_desc",
                            "without",
                            "vector",
                            "approx_topk",
                        }
                        <= unsupported,
                        "Unsupported Nebius LogQL features enabled",
                    )
                if backend["signal"] == "traces":
                    require(
                        backend["query_dialect"] == "registered"
                        and {
                            "pseudo-filters",
                            "pipeline-functions",
                            "structural-operators",
                            "trace-derived-metrics",
                        }
                        <= unsupported,
                        "Unsupported Nebius TraceQL features enabled",
                    )
            require(
                not any("/service-provider/" in p.get("endpoint_template", "") for p in reads if p),
                "Product metrics select provider dataset",
            )
    dashboards = index(catalog["dashboards"], "uid", "dashboard UID")
    coverage = index(catalog["coverage"], "component_id", "component coverage")
    expected = {component["id"]: component["key"] for component in components}
    owners = set(expected.values())
    require(set(coverage) == set(expected), "Component coverage is incomplete or unknown")
    all_alerts = []
    for signal in signals.values():
        if signal["kind"] in {"counter", "histogram", "gauge"}:
            require(
                not {"case_id", "task_id", "trace_id", "tenant_id", "query", "user_id"}
                & set(signal["labels"]),
                f"Unbounded metric label {signal['id']}",
            )
    for dashboard in dashboards.values():
        require(dashboard["owner"] in owners, "Unknown dashboard owner")
        require(
            set(dashboard["variables"]) == {"installation", "environment", "service"},
            "Dashboard variable scope mismatch",
        )
        index(dashboard["panels"], "id", "panel ID")
        for panel in dashboard["panels"]:
            require(set(panel["signal_ids"]) <= signals.keys(), "Unknown panel signal")
            profile = profiles.get(panel["query_profile"])
            require(
                profile is not None and profile["signal"] == panel["signal"],
                "Panel query profile/signal mismatch",
            )
            for signal_id in panel["signal_ids"]:
                signal = signals.get(signal_id)
                if signal:
                    kind = signal["kind"]
                    expected_signal = (
                        "logs" if kind == "log" else "traces" if kind == "trace" else "metrics"
                    )
                    require(expected_signal == panel["signal"], "Signal type mismatch")
                    if kind in {"counter", "histogram", "gauge"}:
                        unit = signal["unit"] + ("/second" if kind == "counter" else "")
                        require(panel["unit"] == unit, f"Panel unit mismatch {panel['id']}")
        for alert in dashboard["alerts"]:
            all_alerts.append(alert["id"])
            require(set(alert["signal_ids"]) <= signals.keys(), "Unknown alert signal")
            if "for_parameter" in alert:
                require(
                    alert["for_parameter"] in alert["threshold_parameters"],
                    "Unbound alert duration parameter",
                )
            else:
                require(alert.get("fixed_for_seconds") == 0, "Invalid fixed alert duration")
            if alert["id"] == "aep-capability-fence-failure":
                require(
                    alert.get("fixed_for_seconds") == 0,
                    "Capability fence failure alert must have zero hold",
                )
    require(len(all_alerts) == len(set(all_alerts)), "Duplicate alert identity")
    panels = {
        panel["id"]: panel
        for dashboard in dashboards.values()
        for panel in dashboard["panels"]
        if panel["signal"] == "metrics"
    }
    for name in ["dependency_available", "restore_trial_success", "certificate_expiry_seconds"]:
        require(
            name in panels and panels[name]["query"].startswith("min by"),
            f"Positive health must expose worst required entity: {name}",
        )
    alerts = {
        alert["id"]: alert for dashboard in dashboards.values() for alert in dashboard["alerts"]
    }
    runtime_signals = {
        "aep_context_preparations_total",
        "aep_model_steps_total",
        "aep_local_execution_outcomes_total",
        "aep_local_execution_unsettled_seconds",
    }
    require(runtime_signals <= signals.keys(), "Missing SDK-runtime signals")
    for component in ["C-20", "C-21"]:
        require(
            runtime_signals <= set(coverage.get(component, {}).get("signal_ids", [])),
            "Missing SDK-runtime component coverage",
        )
    runtime_panels = {
        sid
        for panel in dashboards.get("aep-agents", {}).get("panels", [])
        for sid in panel["signal_ids"]
    }
    require(runtime_signals <= runtime_panels, "Missing SDK-runtime panels")
    for component, signal in [
        ("C-20", "aep_coordinator_sessions"),
        ("C-21", "aep_coordinator_sessions"),
        ("C-20", "aep_workspace_occupancy"),
        ("C-33", "aep_workspace_occupancy"),
    ]:
        require(
            signal in signals
            and signal in runtime_panels
            and signal in coverage.get(component, {}).get("signal_ids", []),
            "Missing independent coordinator/workspace occupancy coverage",
        )
    require(
        alerts.get("aep-runtime-unsettled", {}).get("signal_ids")
        == ["aep_local_execution_unsettled_seconds"],
        "Missing owned-runtime cleanup alert",
    )
    burn = alerts.get("aep-overview-burn", {}).get("expression", "")
    require(
        'operation="$journey"' in burn and 'outcome=~"success|failure"' in burn,
        "Burn alert mixes journeys or ineligible outcomes",
    )
    for signal in ["metrics", "logs", "traces"]:
        expression = alerts.get(f"aep-telemetry-{signal}-freshness", {}).get("expression", "")
        require(
            f'signal="{signal}"' in expression and "absent_over_time(" in expression,
            f"Missing expected canary detection for {signal}",
        )
    for row in coverage.values():
        require(expected.get(row["component_id"]) == row["component_key"], "Component key mismatch")
        require(row["owner"] in owners, "Unknown coverage owner")
        require(set(row["signal_ids"]) <= signals.keys(), "Unknown coverage signal")
        require(set(row["dashboard_uids"]) <= dashboards.keys(), "Unknown coverage dashboard")
        require(set(row["alert_ids"]) <= set(all_alerts), "Unknown coverage alert")
        require(set(row["acceptance_ids"]) <= acceptance_ids, "Unknown coverage acceptance")
    return errors


def deployment_errors(deployment, catalog):
    """Check resolvable deployment references; remote scope/identity still needs proof."""
    errors = []
    spec = deployment["spec"]
    obs = spec["observability"]

    def require(ok, message):
        if not ok:
            errors.append(message)

    def index(records, key, label):
        values = [record[key] for record in records]
        require(len(values) == len(set(values)), f"Duplicate {label}")
        return {record[key]: record for record in records}

    services = index(spec["services"], "binding_id", "service binding")
    queries = index(obs["query_bindings"], "query_binding_id", "query binding")
    storages = index(obs["queue_storages"], "storage_binding_id", "queue storage")
    profiles = {profile["id"]: profile for profile in catalog["backend_profiles"]}
    exporters = {profile["id"]: profile for profile in catalog["exporter_profiles"]}
    providers = {profile["id"]: profile for profile in catalog["provider_profiles"]}
    provider_binding = obs.get("provider_binding")
    selected_provider = (
        providers.get(provider_binding.get("profile_id")) if provider_binding else None
    )
    if provider_binding:
        require(selected_provider is not None, "Unregistered selected provider")
        if selected_provider:
            require(
                obs.get("mode", "external") == selected_provider["mode"],
                "Selected provider requires external storage",
            )
    dashboards = {dashboard["uid"] for dashboard in catalog["dashboards"]}
    identities = {}
    credentials = {}

    def provider_endpoint(profile, service):
        if not profile or not profile.get("provider_profile_id"):
            return
        require(
            provider_binding is not None and selected_provider is not None,
            "Provider profile needs explicit destination scope",
        )
        if not provider_binding or not selected_provider:
            return
        require(
            profile["provider_profile_id"] == provider_binding["profile_id"],
            "Mixed provider identities",
        )
        try:
            expected_endpoint = profile["endpoint_template"].format(
                **{**provider_binding, "project_id": provider_binding["scope_id"]}
            )
        except (KeyError, ValueError, AttributeError):
            require(False, "Invalid provider endpoint template")
            return
        require(
            service is not None and service["endpoint"] == expected_endpoint,
            "Provider endpoint/project/region mismatch",
        )

    def identity(secret, binding_id, role):
        key = (secret["namespace_ref"], secret["secret_name"], secret["key"])
        previous = credentials.setdefault(key, role)
        require(previous == role, f"Credential reused across {previous}/{role}")
        require(secret["consumer_id"] == binding_id, f"Wrong credential consumer for {role}")

    def binding(binding_id, role, kind="telemetry", alternative_identity=False):
        service = services.get(binding_id)
        require(service is not None, f"Unresolved {role} binding {binding_id}")
        if service is None:
            return None
        require(service["kind"] == kind, f"Wrong service kind for {role}")
        try:
            parsed = urlsplit(service["endpoint"])
            valid_port = parsed.port is None or 0 < parsed.port <= 65535
        except ValueError:
            require(False, f"Malformed endpoint for {role}")
            return service
        require(
            valid_port
            and not any(c.isspace() for c in service["endpoint"])
            and "\\" not in service["endpoint"]
            and parsed.scheme == "https"
            and bool(parsed.hostname)
            and not parsed.username
            and not parsed.password
            and not parsed.query
            and not parsed.fragment,
            f"Unsafe endpoint for {role}",
        )
        prior = identities.setdefault(binding_id, role)
        require(prior == role, f"Binding reused across {prior}/{role}")
        require(
            bool(service["secret_refs"]) or alternative_identity,
            f"Missing identity reference for {role}",
        )
        for secret in service["secret_refs"]:
            identity(secret, binding_id, role)
        return service

    used_storage = []
    for signal, export in obs["exports"].items():
        client = export["tls"]["client_identity_secret_ref"]
        service = binding(export["service_binding_id"], "export", alternative_identity=bool(client))
        exporter = exporters.get(export["exporter_profile_id"])
        require(exporter is not None, "Unregistered exporter profile")
        if exporter:
            require(
                exporter["signal"] == signal
                and exporter["protocol"] == export.get("protocol", "otlp_http_protobuf"),
                "Exporter signal/protocol mismatch",
            )
            if exporter["authorization_scheme"] in {"bearer", "raw-static-key"}:
                require(
                    service is not None and bool(service["secret_refs"]),
                    "Exporter requires an application credential; mTLS alone is insufficient",
                )
            provider_endpoint(exporter, service)
        if client:
            identity(client, export["service_binding_id"], "export")
        ca = export["tls"]["ca_secret_ref"]
        if ca:
            require(
                ca["consumer_id"] == export["service_binding_id"],
                "Wrong CA trust reference consumer",
            )
        if export.get("protocol", "otlp_http_protobuf") == "otlp_grpc":
            endpoint = services.get(export["service_binding_id"], {}).get("endpoint", "")
            try:
                require(
                    urlsplit(endpoint).path in {"", "/"}, "gRPC endpoint contains HTTP signal path"
                )
            except ValueError:
                require(False, "Malformed gRPC endpoint")
        queue = export["queue"]
        used_storage.append(queue["storage_binding_id"])
        require(queue["storage_binding_id"] in storages, "Unresolved queue storage")
        require(
            queue["retry_horizon_seconds"] <= queue["max_age_seconds"],
            "Retry exceeds queue lifetime",
        )
        require(
            queue["request_timeout_ms"] <= queue["retry_horizon_seconds"] * 1000,
            "Request timeout exceeds retry lifetime",
        )
        require(
            signal == "metrics"
            or export.get("protocol", "otlp_http_protobuf") != "prometheus_remote_write",
            "Remote write is metrics-only",
        )
    require(len(used_storage) == len(set(used_storage)), "Shared queue storage")
    physical = [
        (s["owner_workload_id"], s["volume_claim_template"], s["queue_directory"])
        for s in storages.values()
    ]
    require(len(physical) == len(set(physical)), "Aliased queue volume/directory")
    require(
        {query["signal"] for query in queries.values()} == {"metrics", "logs", "traces"},
        "Missing query signal",
    )
    uids = [query["datasource_uid"] for query in queries.values()]
    require(len(uids) == len(set(uids)), "Duplicate data-source UID")
    for query in queries.values():
        service = binding(query["service_binding_id"], "query")
        profile = profiles.get(query["backend_profile_id"])
        require(profile is not None, "Unregistered backend query profile")
        if profile:
            require(
                all(
                    query[field] == profile[field]
                    for field in [
                        "signal",
                        "query_dialect",
                        "grafana_plugin_id",
                        "mapping_profile_id",
                    ]
                ),
                "Backend dialect/plugin/mapping mismatch",
            )
            provider_endpoint(profile, service)
            if selected_provider and profile.get("provider_profile_id"):
                retention = selected_provider["documented_retention_days"][query["signal"]]
                require(
                    query["declared_retention_days"] >= selected_provider["initial_history_days"],
                    "Declared retention is shorter than required history",
                )
                require(
                    retention is None or query["declared_retention_days"] == retention,
                    "Provider retention declaration mismatch",
                )
    if selected_provider:
        require(
            {e["exporter_profile_id"] for e in obs["exports"].values()}
            == set(selected_provider["exporter_profile_ids"]),
            "Selected provider export set mismatch",
        )
        require(
            set(selected_provider["product_query_profile_ids"])
            <= {q["backend_profile_id"] for q in queries.values()},
            "Selected provider product dataset missing",
        )
        require(
            all(
                profiles.get(q["backend_profile_id"], {}).get("provider_profile_id")
                == selected_provider["id"]
                for q in queries.values()
            ),
            "Mixed product query provider",
        )
    index(obs["grafana_bindings"], "binding_id", "Grafana binding")
    for grafana in obs["grafana_bindings"]:
        require(set(grafana["dashboard_uids"]) <= dashboards, "Unknown managed dashboard")
        require(set(grafana["query_binding_ids"]) <= queries.keys(), "Unresolved Grafana query")
        selected = [queries[key] for key in grafana["query_binding_ids"] if key in queries]
        require(
            {q["signal"] for q in selected} == {"metrics", "logs", "traces"},
            "Grafana signal coverage mismatch",
        )
        if grafana.get("mode", "export_only") == "managed":
            binding(grafana["provisioning_service_binding_id"], "provisioning")
    binding(obs["watchdog_binding_id"], "watchdog")
    require(
        obs.get("mode", "external") != "self_hosted" or "self_hosted_bundle" in obs,
        "Missing self-hosted bundle",
    )
    if obs.get("mode", "external") == "self_hosted" and "self_hosted_bundle" in obs:
        bundle = obs["self_hosted_bundle"]
        require(
            bundle["target_cluster_binding_id"] == spec["cluster_binding"],
            "Unresolved bundle target; use a separately qualified deployment for a separate cluster",
        )
        binding(bundle["object_storage_binding_id"], "bundle-storage", "object_storage")
        require(
            any(g.get("mode", "export_only") == "managed" for g in obs["grafana_bindings"]),
            "Bundled Grafana requires managed provisioning",
        )
        require(
            bundle["kafka_retention_hours"] * 3600 > bundle["rto_seconds"],
            "Kafka retention cannot cover recovery",
        )
    for integration in spec["integration_profiles"]:
        policy = integration.get("telemetry_query_policy")
        if policy is None:
            continue
        diagnostic_service = binding(integration["binding_id"], "diagnostic")
        product_scope_ids = {
            services[e["service_binding_id"]]["scope_profile_id"]
            for e in obs["exports"].values()
            if e["service_binding_id"] in services
        }
        product_scope_ids.update(
            services[q["service_binding_id"]]["scope_profile_id"]
            for q in queries.values()
            if q["service_binding_id"] in services
        )
        require(
            diagnostic_service is None
            or diagnostic_service["scope_profile_id"] not in product_scope_ids,
            "Diagnostic/product authority namespace collision",
        )
        registered = {profile["id"]: profile for profile in catalog["diagnostic_profiles"]}
        profile = registered.get(policy["query_profile_id"])
        require(profile is not None, "Unregistered diagnostic query profile")
        if profile:
            require(
                set(integration["allowed_read_tools"]) <= set(profile["allowed_read_tools"]),
                "Diagnostic tools escape qualified read profile",
            )
            require(
                set(policy["signals"]) <= set(profile["signals"]),
                "Diagnostic signals escape qualified profile",
            )
            if profile.get("provider_profile_id"):
                backend_ids = set(policy.get("backend_profile_ids", []))
                require(
                    bool(backend_ids) and backend_ids <= set(profile["backend_profile_ids"]),
                    "Diagnostic backend profiles escape provider",
                )
                require(
                    {profiles[key]["signal"] for key in backend_ids if key in profiles}
                    == set(policy["signals"]),
                    "Diagnostic backend signal coverage mismatch",
                )
                history_days = providers[profile["provider_profile_id"]]["initial_history_days"]
                require(
                    policy["max_window_seconds"] <= history_days * 86400,
                    "Diagnostic window exceeds selected history",
                )
        require(
            set(policy["source_ids"]) <= set(integration["source_allowlist"]),
            "Diagnostic policy escapes source allowlist",
        )
        require(
            policy["max_concurrency"] <= integration["max_concurrency"]
            and policy["deadline_seconds"] <= integration["deadline_seconds"],
            "Diagnostic policy exceeds integration limits",
        )
        require(
            policy["min_step_seconds"] <= policy["max_window_seconds"],
            "Diagnostic resolution exceeds window",
        )
        require(
            not (set(policy["datasource_uids"]) & set(uids)),
            "Diagnostic/product data-source namespace collision",
        )
    return errors
