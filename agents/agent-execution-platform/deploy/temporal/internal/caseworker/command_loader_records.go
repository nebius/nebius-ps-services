package caseworker

import (
	"bytes"
	"encoding/json"
	"regexp"
	"strings"
	"time"
)

const loaderOperation = "load_case_commands"
const loaderResponseLimit = 65536

// encoding/json may expand each '<', '>' or '&' byte to six ASCII bytes.
// SDK representation has its own ceiling; decoded canonical content retains
// the HTTP ceiling and the same node budget.
const loaderSDKResponseLimit = 6 * loaderResponseLimit

// LoaderInput contains coordinates and a caller-owned cursor, never authority
// or command payloads. A successful load does not advance that cursor.
type LoaderInput struct {
	SchemaVersion        int    `json:"schema_version"`
	TenantID             string `json:"tenant_id"`
	ApplicationProjectID string `json:"application_project_id"`
	CaseID               string `json:"case_id"`
	WorkflowBindingID    string `json:"workflow_binding_id"`
	Generation           int    `json:"generation"`
	TemporalNamespace    string `json:"temporal_namespace"`
	WorkflowID           string `json:"workflow_id"`
	AfterSequence        int    `json:"after_sequence"`
	Limit                int    `json:"limit"`
}

func (in LoaderInput) valid() bool {
	if in.SchemaVersion != 1 || in.Generation != 1 || !casePattern.MatchString(in.CaseID) || in.AfterSequence < 0 || in.AfterSequence > maxSafeInteger || in.Limit < 1 || in.Limit > 100 {
		return false
	}
	for _, s := range []string{in.TenantID, in.ApplicationProjectID, in.WorkflowBindingID, in.TemporalNamespace, in.WorkflowID} {
		if !textValue(s) {
			return false
		}
	}
	return true
}
func (in *LoaderInput) UnmarshalJSON(raw []byte) error {
	m, e := object(raw, 16384)
	if e != nil || !fields(m, "schema_version tenant_id application_project_id case_id workflow_binding_id generation temporal_namespace workflow_id after_sequence limit") || !one(m["schema_version"]) || !one(m["generation"]) || !exactInteger(m["after_sequence"], 0) || !exactInteger(m["limit"], 1) {
		return invalid
	}
	type plain LoaderInput
	var p plain
	if json.Unmarshal(raw, &p) != nil || !LoaderInput(p).valid() {
		return invalid
	}
	*in = LoaderInput(p)
	return nil
}
func (in LoaderInput) request() ([]byte, error) {
	if !in.valid() {
		return nil, invalid
	}
	raw := canonical(map[string]any{"schema_version": 1, "workflow_binding_id": in.WorkflowBindingID, "after_sequence": in.AfterSequence, "limit": in.Limit})
	if len(raw) > bodyLimit {
		return nil, invalid
	}
	return raw, nil
}

// CommandReference preserves the original deadline string, including expired
// deadlines. Expiration and execution belong to subsequent command processing.
type CommandReference struct {
	CommandID                 string `json:"command_id"`
	Sequence                  int    `json:"sequence"`
	Kind                      string `json:"kind"`
	PayloadDigest             string `json:"payload_digest"`
	ExpectedObjectiveRevision int    `json:"expected_objective_revision"`
	Deadline                  string `json:"deadline"`
}
type CommandBatch struct {
	SchemaVersion         int                `json:"schema_version"`
	DeploymentID          string             `json:"deployment_id"`
	EnvironmentID         string             `json:"environment_id"`
	TenantID              string             `json:"tenant_id"`
	ApplicationProjectID  string             `json:"application_project_id"`
	CaseID                string             `json:"case_id"`
	WorkflowBindingID     string             `json:"workflow_binding_id"`
	Generation            int                `json:"generation"`
	TemporalNamespace     string             `json:"temporal_namespace"`
	WorkflowID            string             `json:"workflow_id"`
	WorkerDeploymentName  string             `json:"worker_deployment_name"`
	WorkerBuildID         string             `json:"worker_build_id"`
	ReleaseManifestDigest string             `json:"release_manifest_digest"`
	ConfigurationDigest   string             `json:"configuration_digest"`
	RecoveryGeneration    string             `json:"recovery_generation"`
	AfterSequence         int                `json:"after_sequence"`
	ThroughSequence       int                `json:"through_sequence"`
	HighWatermark         int                `json:"high_watermark"`
	HasMore               bool               `json:"has_more"`
	Commands              []CommandReference `json:"commands"`
}

const loaderTextFields = "deployment_id environment_id tenant_id application_project_id case_id workflow_binding_id temporal_namespace workflow_id worker_deployment_name worker_build_id recovery_generation"
const loaderDigestFields = "release_manifest_digest configuration_digest"

var commandDeadlinePattern = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|\+00:00)$`)

func decodeCommandBatch(raw []byte, requireCanonical bool) (CommandBatch, map[string]any, error) {
	var empty CommandBatch
	limit := loaderResponseLimit
	if !requireCanonical {
		limit = loaderSDKResponseLimit
	}
	m, e := objectNodes(raw, limit, 2048)
	if e != nil || !fields(m, loaderTextFields+" "+loaderDigestFields+" schema_version generation after_sequence through_sequence high_watermark has_more commands") || !one(m["schema_version"]) || !one(m["generation"]) {
		return empty, nil, invalid
	}
	for _, k := range strings.Fields(loaderTextFields) {
		if !textValue(scalar(m, k)) {
			return empty, nil, invalid
		}
	}
	for _, k := range strings.Fields(loaderDigestFields) {
		if !digestPattern.MatchString(scalar(m, k)) {
			return empty, nil, invalid
		}
	}
	for _, k := range []string{"after_sequence", "through_sequence", "high_watermark"} {
		if !exactInteger(m[k], 0) {
			return empty, nil, invalid
		}
	}
	if _, ok := m["has_more"].(bool); !ok {
		return empty, nil, invalid
	}
	commands, ok := m["commands"].([]any)
	if !ok || len(commands) > 100 {
		return empty, nil, invalid
	}
	for _, item := range commands {
		c, ok := item.(map[string]any)
		if !ok || !fields(c, "command_id sequence kind payload_digest expected_objective_revision deadline") || !textValue(scalar(c, "command_id")) || !exactInteger(c["sequence"], 1) || !exactInteger(c["expected_objective_revision"], 1) || !digestPattern.MatchString(scalar(c, "payload_digest")) {
			return empty, nil, invalid
		}
		deadline := scalar(c, "deadline")
		if !commandDeadlinePattern.MatchString(deadline) || strings.HasPrefix(deadline, "0000-") {
			return empty, nil, invalid
		}
		if _, e := time.Parse(time.RFC3339Nano, deadline); e != nil {
			return empty, nil, invalid
		}
	}
	encoded := canonical(m)
	if len(encoded) > loaderResponseLimit || requireCanonical && !bytes.Equal(raw, encoded) {
		return empty, nil, invalid
	}
	type plain CommandBatch
	var p plain
	if json.Unmarshal(raw, &p) != nil {
		return empty, nil, invalid
	}
	b := CommandBatch(p)
	if b.AfterSequence > b.ThroughSequence || b.ThroughSequence > b.HighWatermark || b.ThroughSequence-b.AfterSequence != len(b.Commands) || b.HasMore != (b.ThroughSequence < b.HighWatermark) || len(b.Commands) == 0 && b.HasMore {
		return empty, nil, invalid
	}
	seen := map[string]bool{}
	for i, c := range b.Commands {
		kind := "message"
		if c.Sequence == 1 {
			kind = "create"
		}
		if c.Sequence != b.AfterSequence+i+1 || c.Kind != kind || seen[c.CommandID] {
			return empty, nil, invalid
		}
		seen[c.CommandID] = true
	}
	return b, m, nil
}

// SDK JSON may escape Unicode or order members differently; HTTP responses must
// additionally have the exact canonical bytes emitted by the Python owner.
func (b *CommandBatch) UnmarshalJSON(raw []byte) error {
	candidate, _, e := decodeCommandBatch(raw, false)
	if e != nil {
		return e
	}
	*b = candidate
	return nil
}
func commandBatch(raw []byte, in LoaderInput, enrolled map[string]any) (CommandBatch, error) {
	b, m, e := decodeCommandBatch(raw, true)
	if e != nil || !in.valid() || b.CaseID != in.CaseID || b.WorkflowBindingID != in.WorkflowBindingID || b.Generation != in.Generation || b.AfterSequence != in.AfterSequence || len(b.Commands) > in.Limit || b.TenantID != in.TenantID || b.ApplicationProjectID != in.ApplicationProjectID || b.TemporalNamespace != in.TemporalNamespace || b.WorkflowID != in.WorkflowID {
		return CommandBatch{}, invalid
	}
	for _, k := range strings.Fields("deployment_id environment_id tenant_id application_project_id temporal_namespace worker_deployment_name worker_build_id release_manifest_digest configuration_digest recovery_generation") {
		if m[k] != enrolled[k] {
			return CommandBatch{}, invalid
		}
	}
	return b, nil
}
