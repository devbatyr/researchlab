{{/*
Expand the name of the chart.
*/}}
{{- define "researchlab.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
*/}}
{{- define "researchlab.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Create chart name and version as used by the chart label.
*/}}
{{- define "researchlab.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "researchlab.labels" -}}
helm.sh/chart: {{ include "researchlab.chart" . }}
{{ include "researchlab.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels
*/}}
{{- define "researchlab.selectorLabels" -}}
app.kubernetes.io/name: {{ include "researchlab.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Postgres fullname
*/}}
{{- define "researchlab.postgresFullname" -}}
{{- printf "%s-postgres" (include "researchlab.fullname" .) | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Database Secret Name
*/}}
{{- define "researchlab.databaseSecretName" -}}
{{- if and .Values.postgres .Values.postgres.enabled }}
{{- printf "%s-postgres-secret" (include "researchlab.fullname" .) }}
{{- else }}
{{- default (printf "%s-postgres-secret" (include "researchlab.fullname" .)) (and .Values.postgres .Values.postgres.external .Values.postgres.external.secretName) }}
{{- end }}
{{- end }}
