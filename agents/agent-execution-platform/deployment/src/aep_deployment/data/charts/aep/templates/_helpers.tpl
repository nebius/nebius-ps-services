{{- define "aep.validate" -}}
{{- if or (ne .Release.Name .Values.release_name) (ne .Release.Namespace .Values.release_namespace) -}}
{{- fail "release coordinates do not match compiled values" -}}
{{- end -}}
{{- if and (ne .Values.profile "connector") (ne .Values.release_namespace .Values.namespaces.control.name) -}}
{{- fail "central and lifecycle releases require the control namespace" -}}
{{- end -}}
{{- $seen := dict -}}
{{- range $role := list "control" "integrations" "data" "temporal" "observability" -}}
{{- $namespace := (index $.Values.namespaces $role).name -}}
{{- if or (hasKey $seen $namespace) (eq $namespace $.Values.project_namespace_prefix) (hasPrefix (printf "%s-" $.Values.project_namespace_prefix) $namespace) -}}
{{- fail "static trust zones overlap or use the project execution prefix" -}}
{{- end -}}
{{- $_ := set $seen $namespace true -}}
{{- end -}}
{{- $objects := dict -}}
{{- $identities := dict -}}
{{- range .Values.workloads -}}
{{- $row := . -}}
{{- if eq .workload_id "protected-control" -}}
{{- $expected := printf "aep-protected-control-%s" (printf "%s/%s/protected-control" $.Values.release_instance_id .step_id | sha256sum | trunc 12) -}}
{{- if or (ne .object_name $expected) (ne .namespace $.Values.namespaces.control.name) (ne (index .runtime.volumes 1).source_name (printf "%s-launch" $expected)) -}}{{- fail "protected-control launch coordinates differ" -}}{{- end -}}
{{- if or (ne (toJson .runtime.command) (toJson (list "/opt/aep/venv/bin/python" "-I" "-B" "-m" "ai_support.deployment_control.control_supervisor" "serve"))) (ne (toJson .runtime.ports) (toJson (list (dict "name" "control-mtls" "port" 8443 "protocol" "TCP" "service" true)))) -}}{{- fail "protected-control command or listener differs" -}}{{- end -}}
{{- end -}}
{{- $key := printf "%s/%s" .namespace .object_name -}}
{{- if hasKey $objects $key -}}{{- fail "duplicate workload object" -}}{{- end -}}
{{- $_ := set $objects $key true -}}
{{- $identity := printf "%s/%s" .namespace .runtime.service_account_name -}}
{{- if hasKey $identities $identity -}}{{- fail "workload service accounts must be distinct" -}}{{- end -}}
{{- $_ := set $identities $identity true -}}
{{- range $key := list "cpu" "memory" "ephemeral-storage" -}}
{{- $request := trimSuffix "m" (index $row.resources.requests $key) | int64 -}}
{{- $limit := trimSuffix "m" (index $row.resources.limits $key) | int64 -}}
{{- if or (le $request 0) (gt $request 9007199254740991) (le $limit 0) (gt $limit 9007199254740991) (gt $request $limit) -}}
{{- fail "resource quantities require positive safe requests within limits" -}}
{{- end -}}
{{- if and (eq $row.workload_id "workers") (eq $key "memory") (or (ne $request $limit) (lt $limit 1048576)) -}}
{{- fail "worker memory must be fixed and contain its identity volume" -}}
{{- end -}}
{{- end -}}
{{- if eq $.Values.profile "connector" -}}
{{- if ne .namespace $.Values.release_namespace -}}{{- fail "connector namespace mismatch" -}}{{- end -}}
{{- else if not (hasKey $seen .namespace) -}}{{- fail "workload namespace outside static zones" -}}
{{- end -}}
{{- if eq .kind "Deployment" -}}
{{- if or (empty .runtime.replicas) (not (empty .runtime.active_deadline_seconds)) (empty .runtime.readiness) (empty .runtime.liveness) -}}{{- fail "deployment runtime contract is incomplete" -}}{{- end -}}
{{- else -}}
{{- if or (not (empty .runtime.replicas)) (empty .runtime.active_deadline_seconds) (not (empty .runtime.readiness)) (not (empty .runtime.liveness)) (not (empty .runtime.startup)) (and (ne .workload_id "protected-control") (not (empty .runtime.ports))) -}}{{- fail "finite job runtime contract is invalid" -}}{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "aep.labels" -}}
{{- $root := index . 0 -}}{{- $name := index . 1 -}}
{{- dict "helm.sh/chart" (printf "%s-%s" $root.Chart.Name $root.Chart.Version | replace "+" "_")
"app.kubernetes.io/name" $name "app.kubernetes.io/instance" $root.Release.Name
"app.kubernetes.io/version" $root.Chart.AppVersion "app.kubernetes.io/managed-by" $root.Release.Service
"app.kubernetes.io/part-of" "aep" | toJson -}}
{{- end -}}

{{- define "aep.annotations" -}}
{{- $root := index . 0 -}}{{- $step := index . 1 -}}
{{- dict "aep.nebius.com/deployment-id" $root.Values.deployment_id
"aep.nebius.com/owner-id" $root.Values.owner_id "aep.nebius.com/cluster-binding" $root.Values.cluster_binding
"aep.nebius.com/release-instance-id" $root.Values.release_instance_id
"aep.nebius.com/placement-step-id" $step "aep.nebius.com/delivery-owner" $root.Values.delivery_owner
"aep.nebius.com/delivery-owner-ref" $root.Values.delivery_owner_ref | toJson -}}
{{- end -}}
