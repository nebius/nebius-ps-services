// Package caseworker implements the bounded initial-create activity. It does not
// poll, start workflows, enroll workers, issue credentials, or mount authority.
package caseworker

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"unicode/utf8"

	"github.com/nebius/nebius-ps-services/agents/agent-execution-platform/deploy/temporal/internal/wirejson"
	"go.temporal.io/sdk/activity"
	"go.temporal.io/sdk/temporal"
)

const ActivityName = "commit_initial_create"
const bodyLimit = 4096

var digestPattern = regexp.MustCompile(`^[a-f0-9]{64}$`)
var casePattern = regexp.MustCompile(`^[A-Za-z0-9._~-]{1,512}$`)
var invalid = errors.New("initial_create_invalid")

// InitialCreateInput contains coordinates only, never private command payloads
// or credentials. Its decoder rejects additional fields and duplicate members.
type InitialCreateInput struct {
	SchemaVersion        int    `json:"schema_version"`
	TenantID             string `json:"tenant_id"`
	ApplicationProjectID string `json:"application_project_id"`
	CaseID               string `json:"case_id"`
	WorkflowBindingID    string `json:"workflow_binding_id"`
	CommandID            string `json:"command_id"`
	InputDigest          string `json:"input_digest"`
	Generation           int    `json:"generation"`
	TransitionSequence   int    `json:"transition_sequence"`
	TemporalNamespace    string `json:"temporal_namespace"`
	WorkflowID           string `json:"workflow_id"`
}

func (in *InitialCreateInput) UnmarshalJSON(raw []byte) error {
	m, err := object(raw, 16384)
	if err != nil || !fields(m, "schema_version tenant_id application_project_id case_id workflow_binding_id command_id input_digest generation transition_sequence temporal_namespace workflow_id") {
		return invalid
	}
	for _, k := range []string{"schema_version", "generation", "transition_sequence"} {
		if !one(m[k]) {
			return invalid
		}
	}
	type plain InitialCreateInput
	var p plain
	if json.Unmarshal(raw, &p) != nil {
		return invalid
	}
	candidate := InitialCreateInput(p)
	if !candidate.valid() {
		return invalid
	}
	*in = candidate
	return nil
}
func (in InitialCreateInput) valid() bool {
	if in.SchemaVersion != 1 || in.Generation != 1 || in.TransitionSequence != 1 || !digestPattern.MatchString(in.InputDigest) || !casePattern.MatchString(in.CaseID) {
		return false
	}
	for _, s := range []string{in.TenantID, in.ApplicationProjectID, in.WorkflowBindingID, in.CommandID, in.TemporalNamespace, in.WorkflowID} {
		if !textValue(s) {
			return false
		}
	}
	return true
}
func textValue(s string) bool {
	return utf8.ValidString(s) && !strings.ContainsRune(s, 0) && utf8.RuneCountInString(s) >= 1 && utf8.RuneCountInString(s) <= 512
}
func sha(raw []byte) string { sum := sha256.Sum256(raw); return hex.EncodeToString(sum[:]) }

func (in InitialCreateInput) request() ([]byte, error) {
	if !in.valid() {
		return nil, invalid
	}
	decision := map[string]any{"schema_version": 1, "operation": ActivityName, "tenant_id": in.TenantID, "application_project_id": in.ApplicationProjectID, "case_id": in.CaseID, "command_id": in.CommandID, "workflow_binding_id": in.WorkflowBindingID, "generation": 1, "input_digest": in.InputDigest, "transition_sequence": 1}
	raw := canonical(map[string]any{"schema_version": 1, "command_id": in.CommandID, "workflow_binding_id": in.WorkflowBindingID, "transition_sequence": 1, "decision_digest": sha(canonical(decision))})
	if len(raw) > bodyLimit {
		return nil, invalid
	}
	return raw, nil
}

// CommandReceipt is the exact initial writer result. No HTTP status is converted
// into this type. Negative receipts retain their original reason code.
type CommandReceipt struct {
	SchemaVersion     int     `json:"schema_version"`
	CommandID         string  `json:"command_id"`
	CaseID            string  `json:"case_id"`
	Generation        int     `json:"generation"`
	RunID             *string `json:"run_id"`
	WorkflowBindingID string  `json:"workflow_binding_id"`
	Sequence          int     `json:"sequence"`
	Status            string  `json:"status"`
	ProjectionVersion int     `json:"projection_version"`
	ReasonCode        string  `json:"reason_code,omitempty"`
}

func receipt(raw []byte, in InitialCreateInput) (CommandReceipt, error) {
	var r CommandReceipt
	m, e := object(raw, bodyLimit)
	if e != nil {
		return r, invalid
	}
	keys := "schema_version command_id case_id generation run_id workflow_binding_id sequence status projection_version"
	status, _ := m["status"].(string)
	if status == "rejected" || status == "expired" {
		keys += " reason_code"
		s, ok := m["reason_code"].(string)
		if !ok || !textValue(s) {
			return r, invalid
		}
	} else if status != "applied" {
		return r, invalid
	}
	if !fields(m, keys) || !one(m["schema_version"]) || !one(m["generation"]) || !one(m["sequence"]) || m["run_id"] != nil || m["command_id"] != in.CommandID || m["case_id"] != in.CaseID || m["workflow_binding_id"] != in.WorkflowBindingID {
		return r, invalid
	}
	projection := "0"
	if status == "applied" {
		projection = "1"
	}
	if m["projection_version"] != json.Number(projection) || !bytes.Equal(raw, canonical(m)) || json.Unmarshal(raw, &r) != nil {
		return CommandReceipt{}, invalid
	}
	return r, nil
}

// InitialCreate has no public callback or HTTP-client injection seam. Original
// files must be supplied by the installation owner, not a workflow input.
type InitialCreate struct{ client *PrivateClient }

func NewInitialCreate(client *PrivateClient) (*InitialCreate, error) {
	if client == nil {
		return nil, invalid
	}
	return &InitialCreate{client: client}, nil
}

// Register binds the actual SDK Activity name; it does not start a worker.
func (a *InitialCreate) Register(registry interface {
	RegisterActivityWithOptions(interface{}, activity.RegisterOptions)
}) {
	registry.RegisterActivityWithOptions(a.Commit, activity.RegisterOptions{Name: ActivityName})
}
func (a *InitialCreate) Commit(ctx context.Context, in InitialCreateInput) (CommandReceipt, error) {
	reject := func() (CommandReceipt, error) {
		return CommandReceipt{}, temporal.NewNonRetryableApplicationError("Initial Case activity context rejected", "InitialCreateInvalid", nil)
	}
	if a == nil || a.client == nil || !in.valid() || !activity.IsActivity(ctx) {
		return reject()
	}
	info := activity.GetInfo(ctx)
	if info.IsLocalActivity || info.WorkflowType == nil || info.WorkflowType.Name != "CaseWorkflow" || info.TaskQueue != "support-control" || info.Namespace != in.TemporalNamespace || info.WorkflowExecution.ID != in.WorkflowID || info.WorkflowExecution.RunID == "" || info.ActivityRunID != "" || info.ActivityType.Name != ActivityName {
		return reject()
	}
	raw, err := in.request()
	if err != nil {
		return reject()
	}
	result, err := a.client.commit(ctx, in, raw)
	if err != nil {
		return CommandReceipt{}, temporal.NewApplicationError("Initial Case delivery unknown", "InitialCreateDeliveryUnknown")
	}
	return result, nil
}

// canonical matches Python canonical_json: UTF-8, sorted object keys, compact,
// no HTML or U+2028/U+2029 escaping. Only closed schema leaves reach this writer.
func canonical(v any) []byte {
	var b strings.Builder
	var emit func(any)
	quote := func(s string) {
		b.WriteByte('"')
		for _, r := range s {
			switch r {
			case '"', '\\':
				b.WriteByte('\\')
				b.WriteRune(r)
			case '\b':
				b.WriteString(`\b`)
			case '\f':
				b.WriteString(`\f`)
			case '\n':
				b.WriteString(`\n`)
			case '\r':
				b.WriteString(`\r`)
			case '\t':
				b.WriteString(`\t`)
			default:
				if r < 32 {
					b.WriteString(`\u00`)
					b.WriteByte("0123456789abcdef"[r>>4])
					b.WriteByte("0123456789abcdef"[r&15])
				} else {
					b.WriteRune(r)
				}
			}
		}
		b.WriteByte('"')
	}
	emit = func(v any) {
		switch v := v.(type) {
		case nil:
			b.WriteString("null")
		case string:
			quote(v)
		case int:
			b.WriteString(strconv.Itoa(v))
		case bool:
			b.WriteString(strconv.FormatBool(v))
		case json.Number:
			b.WriteString(string(v))
		case []any:
			b.WriteByte('[')
			for i, x := range v {
				if i > 0 {
					b.WriteByte(',')
				}
				emit(x)
			}
			b.WriteByte(']')
		case map[string]any:
			keys := make([]string, 0, len(v))
			for k := range v {
				keys = append(keys, k)
			}
			sort.Strings(keys)
			b.WriteByte('{')
			for i, k := range keys {
				if i > 0 {
					b.WriteByte(',')
				}
				quote(k)
				b.WriteByte(':')
				emit(v[k])
			}
			b.WriteByte('}')
		default:
			panic("unsupported closed canonical value")
		}
	}
	emit(v)
	return []byte(b.String())
}
func fields(m map[string]any, names string) bool {
	ks := strings.Fields(names)
	if len(m) != len(ks) {
		return false
	}
	for _, k := range ks {
		if _, ok := m[k]; !ok {
			return false
		}
	}
	return true
}
func one(v any) bool { return v == json.Number("1") }

func object(raw []byte, limit int) (map[string]any, error) {
	return objectNodes(raw, limit, 256)
}
func objectNodes(raw []byte, limit, nodeLimit int) (map[string]any, error) {
	m, err := wirejson.Object(raw, limit, nodeLimit)
	if err != nil {
		return nil, invalid
	}
	return m, nil
}
