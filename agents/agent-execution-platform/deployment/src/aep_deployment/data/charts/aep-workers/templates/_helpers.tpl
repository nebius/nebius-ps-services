{{- define "aep-workers.validate" -}}
{{- if or (ne .Release.Name .Values.release_name) (ne .Release.Namespace .Values.release_namespace) -}}
{{- fail "worker release coordinates do not match values" -}}
{{- end -}}
{{- range $key := list "cpu" "memory" "ephemeral-storage" -}}
{{- $request := trimSuffix "m" (index $.Values.resources.requests $key) | int64 -}}
{{- $limit := trimSuffix "m" (index $.Values.resources.limits $key) | int64 -}}
{{- if or (le $request 0) (gt $request 9007199254740991) (le $limit 0) (gt $limit 9007199254740991) (gt $request $limit) -}}
{{- fail "worker resource quantities require positive safe requests within limits" -}}
{{- end -}}
{{- if and (eq $key "memory") (or (ne $request $limit) (lt $limit 1048576)) -}}
{{- fail "worker memory must be fixed and contain the identity volume" -}}
{{- end -}}
{{- end -}}
{{- if not (hasSuffix (printf "@sha256:%s" .Values.inputs.image_digest) .Values.image) -}}
{{- fail "worker image digest does not match its input binding" -}}
{{- end -}}
{{- end -}}

{{- define "aep-workers.labels" -}}
{{- dict "helm.sh/chart" (printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_")
"app.kubernetes.io/name" "aep-workers" "app.kubernetes.io/instance" .Release.Name
"app.kubernetes.io/version" .Chart.AppVersion "app.kubernetes.io/managed-by" .Release.Service | toJson -}}
{{- end -}}

{{- define "aep-workers.annotations" -}}
{{- dict "aep.nebius.com/deployment-id" .Values.deployment_id
"aep.nebius.com/environment-id" .Values.environment_id
"aep.nebius.com/owner-id" .Values.owner_id
"aep.nebius.com/cluster-binding" .Values.cluster_binding
"aep.nebius.com/instance-id" .Values.instance_id
"aep.nebius.com/release-manifest-digest" (printf "sha256:%s" .Values.inputs.release_manifest_sha256)
"aep.nebius.com/configuration-digest" (printf "sha256:%s" .Values.inputs.configuration_digest)
"aep.nebius.com/build-id" .Values.build_id | toJson -}}
{{- end -}}
