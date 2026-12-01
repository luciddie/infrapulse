{{- define "infrapulse.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "infrapulse.labels" -}}
app.kubernetes.io/name: {{ include "infrapulse.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: infrapulse
{{- end -}}

{{- define "infrapulse.appImage" -}}
{{- if .Values.app.image.digest -}}
{{- printf "%s@%s" .Values.app.image.repository .Values.app.image.digest -}}
{{- else if .Values.app.image.tag -}}
{{- printf "%s:%s" .Values.app.image.repository .Values.app.image.tag -}}
{{- else -}}
{{- fail "Either app.image.digest or app.image.tag must be set" -}}
{{- end -}}
{{- end -}}

{{- define "infrapulse.postgresImage" -}}
{{- if .Values.postgres.image.digest -}}
{{- printf "%s@%s" .Values.postgres.image.repository .Values.postgres.image.digest -}}
{{- else if .Values.postgres.image.tag -}}
{{- printf "%s:%s" .Values.postgres.image.repository .Values.postgres.image.tag -}}
{{- else -}}
{{- fail "Either postgres.image.digest or postgres.image.tag must be set" -}}
{{- end -}}
{{- end -}}
