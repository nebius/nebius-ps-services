{{- define "aep-foundation.validate" -}}
{{- if or (ne .Release.Name .Values.release_name) (ne .Release.Namespace .Values.release_namespace) -}}
{{- fail "foundation release coordinates do not match values" -}}
{{- end -}}
{{- if ne .Values.release_namespace .Values.namespaces.control.name -}}
{{- fail "foundation release namespace must be control" -}}
{{- end -}}
{{- $seen := dict -}}
{{- range $role := list "control" "integrations" "data" "temporal" "observability" -}}
{{- $namespace := (index $.Values.namespaces $role).name -}}
{{- if or (hasKey $seen $namespace) (eq $namespace $.Values.project_namespace_prefix) (hasPrefix (printf "%s-" $.Values.project_namespace_prefix) $namespace) -}}
{{- fail "foundation namespaces overlap or use the reserved project prefix" -}}
{{- end -}}
{{- $_ := set $seen $namespace true -}}
{{- end -}}
{{- end -}}

{{- define "aep-foundation.labels" -}}
{{- dict
  "helm.sh/chart" (printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_")
  "app.kubernetes.io/name" "aep-foundation"
  "app.kubernetes.io/instance" .Release.Name
  "app.kubernetes.io/version" .Chart.AppVersion
  "app.kubernetes.io/managed-by" .Release.Service | toJson -}}
{{- end -}}

{{- define "aep-foundation.annotations" -}}
{{- dict
  "helm.sh/resource-policy" "keep"
  "aep.nebius.com/deployment-id" .Values.deployment_id
  "aep.nebius.com/owner-id" .Values.owner_id
  "aep.nebius.com/cluster-binding" .Values.cluster_binding
  "aep.nebius.com/instance-id" .Values.instance_id | toJson -}}
{{- end -}}
