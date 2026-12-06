{{- define "aep-foundation.validate" -}}
{{- if ne .Release.Name .Values.release_name -}}
{{- fail "foundation_release_name_mismatch" -}}
{{- end -}}
{{- if ne .Release.Namespace .Values.namespace_bindings.control -}}
{{- fail "foundation_release_namespace_mismatch" -}}
{{- end -}}
{{- $seen := dict -}}
{{- range $role := list "control" "data" "integrations" "observability" "temporal" -}}
{{- $name := index $.Values.namespace_bindings $role -}}
{{- if hasKey $seen $name -}}
{{- fail "foundation_namespace_alias" -}}
{{- end -}}
{{- $_ := set $seen $name true -}}
{{- if or (eq $name $.Values.bootstrap_namespace) (has $name $.Values.operator_namespaces) -}}
{{- fail "foundation_protected_namespace" -}}
{{- end -}}
{{- if or (eq $name $.Values.project_namespace_prefix) (hasPrefix (printf "%s-" $.Values.project_namespace_prefix) $name) -}}
{{- fail "foundation_project_namespace" -}}
{{- end -}}
{{- $quota := index $.Values.quotas $role -}}
{{- if or (gt $quota.requests_cpu_millis $quota.limits_cpu_millis) (gt $quota.requests_memory_mib $quota.limits_memory_mib) -}}
{{- fail "foundation_quota_request_exceeds_limit" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "aep-foundation.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | quote }}
app.kubernetes.io/name: "aep-foundation"
app.kubernetes.io/instance: {{ .Release.Name | quote }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service | quote }}
app.kubernetes.io/part-of: "agent-execution-platform"
{{- end -}}

{{- define "aep-foundation.ownership" -}}
helm.sh/resource-policy: keep
aep/deployment-id: {{ .Values.deployment_id | quote }}
aep/owner-id: {{ .Values.owner_id | quote }}
aep/instance-id: {{ .Values.instance_id | quote }}
aep/cluster-binding: {{ .Values.cluster_binding | quote }}
aep/release-manifest-digest: {{ .Values.release_manifest_digest | quote }}
aep/configuration-digest: {{ .Values.configuration_digest | quote }}
{{- end -}}
