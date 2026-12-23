package caseworker

import (
	"bytes"
	"encoding/json"
	"strconv"
)

const messageOperation = "commit_case_message"
const maxSafeInteger = 9007199254740991

// MessageInput is a closed set of authenticated command coordinates. Message
// content, credentials, outcomes and generated identifiers never enter it.
type MessageInput struct {
	SchemaVersion             int    `json:"schema_version"`
	TenantID                  string `json:"tenant_id"`
	ApplicationProjectID      string `json:"application_project_id"`
	CaseID                    string `json:"case_id"`
	WorkflowBindingID         string `json:"workflow_binding_id"`
	CommandID                 string `json:"command_id"`
	InputDigest               string `json:"input_digest"`
	Generation                int    `json:"generation"`
	TransitionSequence        int    `json:"transition_sequence"`
	TemporalNamespace         string `json:"temporal_namespace"`
	WorkflowID                string `json:"workflow_id"`
	ExpectedObjectiveRevision int    `json:"expected_objective_revision"`
}

func exactInteger(v any, minimum int) bool {
	n, ok := v.(json.Number)
	if !ok {
		return false
	}
	i, e := strconv.ParseInt(string(n), 10, 64)
	return e == nil && i >= int64(minimum) && i <= maxSafeInteger && strconv.FormatInt(i, 10) == string(n)
}

func (in *MessageInput) UnmarshalJSON(raw []byte) error {
	m, e := object(raw, 16384)
	if e != nil || !fields(m, "schema_version tenant_id application_project_id case_id workflow_binding_id command_id input_digest generation transition_sequence temporal_namespace workflow_id expected_objective_revision") || !one(m["schema_version"]) || !one(m["generation"]) || !exactInteger(m["transition_sequence"], 2) || !exactInteger(m["expected_objective_revision"], 1) {
		return invalid
	}
	type plain MessageInput
	var p plain
	if json.Unmarshal(raw, &p) != nil || !MessageInput(p).valid() {
		return invalid
	}
	*in = MessageInput(p)
	return nil
}

func (in MessageInput) valid() bool {
	if in.SchemaVersion != 1 || in.Generation != 1 || in.TransitionSequence < 2 || in.TransitionSequence > maxSafeInteger || in.ExpectedObjectiveRevision < 1 || in.ExpectedObjectiveRevision > maxSafeInteger || !digestPattern.MatchString(in.InputDigest) || !casePattern.MatchString(in.CaseID) {
		return false
	}
	for _, s := range []string{in.TenantID, in.ApplicationProjectID, in.WorkflowBindingID, in.CommandID, in.TemporalNamespace, in.WorkflowID} {
		if !textValue(s) {
			return false
		}
	}
	return true
}

func (in MessageInput) request() ([]byte, error) {
	if !in.valid() {
		return nil, invalid
	}
	decision := map[string]any{"schema_version": 1, "operation": messageOperation, "tenant_id": in.TenantID, "application_project_id": in.ApplicationProjectID, "case_id": in.CaseID, "command_id": in.CommandID, "workflow_binding_id": in.WorkflowBindingID, "generation": 1, "input_digest": in.InputDigest, "expected_objective_revision": in.ExpectedObjectiveRevision, "transition_sequence": in.TransitionSequence}
	raw := canonical(map[string]any{"schema_version": 1, "command_id": in.CommandID, "workflow_binding_id": in.WorkflowBindingID, "transition_sequence": in.TransitionSequence, "decision_digest": sha(canonical(decision))})
	if len(raw) > bodyLimit {
		return nil, invalid
	}
	return raw, nil
}

// MessageReceipt retains the writer's historical projection version. It is not
// computed from the transition, current projection or HTTP status.
type MessageReceipt CommandReceipt

func messageReceipt(raw []byte, in MessageInput) (MessageReceipt, error) {
	var empty MessageReceipt
	m, e := object(raw, bodyLimit)
	if e != nil || !in.valid() {
		return empty, invalid
	}
	keys := "schema_version command_id case_id generation run_id workflow_binding_id sequence status projection_version"
	switch m["status"] {
	case "rejected", "expired":
		keys += " reason_code"
		if !textValue(scalar(m, "reason_code")) {
			return empty, invalid
		}
	case "applied":
	default:
		return empty, invalid
	}
	if !fields(m, keys) || !one(m["schema_version"]) || !one(m["generation"]) || !exactInteger(m["sequence"], 2) || m["sequence"] != json.Number(strconv.Itoa(in.TransitionSequence)) || !exactInteger(m["projection_version"], 0) || m["run_id"] != nil || m["command_id"] != in.CommandID || m["case_id"] != in.CaseID || m["workflow_binding_id"] != in.WorkflowBindingID || !bytes.Equal(raw, canonical(m)) {
		return empty, invalid
	}
	var result MessageReceipt
	if json.Unmarshal(raw, &result) != nil {
		return empty, invalid
	}
	return result, nil
}
