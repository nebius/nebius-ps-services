package caseworker

import (
	"bytes"
	"encoding/json"
	"fmt"
	"strings"
	"testing"
)

func messageInput() MessageInput {
	return MessageInput{1, "tenant", "project", "case-1", "binding", "command", strings.Repeat("a", 64), 1, 2, "default-test-namespace", "case-workflow", 1}
}

// These expected bytes/digests were produced independently by the Python
// message_application_records owner, including the maximum safe integer and
// non-ASCII/control escaping. No float conversion participates in either path.
func TestMessagePythonWireParity(t *testing.T) {
	for _, v := range []struct {
		command, binding   string
		sequence, revision int
		digest, wire       string
	}{
		{"command", "binding", 2, 1, "e86191a3b316f1f9838eb1df6a82428c9f349577f6056b40b2c01651739888d9", `{"command_id":"command","decision_digest":"e86191a3b316f1f9838eb1df6a82428c9f349577f6056b40b2c01651739888d9","schema_version":1,"transition_sequence":2,"workflow_binding_id":"binding"}`},
		{"café😀\u2028\n\"\\", "绑定", maxSafeInteger, maxSafeInteger, "fe963ecf8c522f528505042c93e5fa30f7009612b15b7efe84497ab837a1abbe", "{\"command_id\":\"café😀\u2028\\n\\\"\\\\\",\"decision_digest\":\"fe963ecf8c522f528505042c93e5fa30f7009612b15b7efe84497ab837a1abbe\",\"schema_version\":1,\"transition_sequence\":9007199254740991,\"workflow_binding_id\":\"绑定\"}"},
		{"command", "binding", 100, 19, "2a1e4fd1112e803a9fd1196ea6dc22d6d140bccf04a8efefb8316c874aa21c40", `{"command_id":"command","decision_digest":"2a1e4fd1112e803a9fd1196ea6dc22d6d140bccf04a8efefb8316c874aa21c40","schema_version":1,"transition_sequence":100,"workflow_binding_id":"binding"}`},
	} {
		in := messageInput()
		in.CommandID, in.WorkflowBindingID, in.TransitionSequence, in.ExpectedObjectiveRevision = v.command, v.binding, v.sequence, v.revision
		raw, e := in.request()
		if e != nil || string(raw) != v.wire {
			t.Fatalf("Python wire differs: %s %v", raw, e)
		}
		m, e := object(raw, bodyLimit)
		if e != nil || m["decision_digest"] != v.digest {
			t.Fatal("digest differs")
		}
		encoded, _ := json.Marshal(in)
		var decoded MessageInput
		if json.Unmarshal(encoded, &decoded) != nil || decoded != in {
			t.Fatal("closed input roundtrip differs")
		}
	}
}

func TestMessageInputClosedBounds(t *testing.T) {
	raw, _ := json.Marshal(messageInput())
	base, _ := object(raw, 16384)
	for key, values := range map[string][]any{
		"schema_version":              {0, 2, json.Number("1.0"), true, nil},
		"generation":                  {0, 2, "1"},
		"transition_sequence":         {-1, 0, 1, json.Number("9007199254740992"), json.Number("2.0"), json.Number("2e0"), true, nil},
		"expected_objective_revision": {0, -1, json.Number("9007199254740992"), json.Number("1.0"), json.Number("1e0"), "1"},
		"case_id":                     {"a/b", "%2e", "", strings.Repeat("a", 513)},
		"command_id":                  {"", "\x00", strings.Repeat("a", 513), nil},
		"input_digest":                {strings.Repeat("A", 64), "", strings.Repeat("a", 65)},
	} {
		for i, value := range values {
			t.Run(fmt.Sprintf("%s-%d", key, i), func(t *testing.T) {
				m := map[string]any{}
				for k, v := range base {
					m[k] = v
				}
				m[key] = value
				b, _ := json.Marshal(m)
				in := messageInput()
				before := in
				if json.Unmarshal(b, &in) == nil || in != before {
					t.Fatal("invalid input accepted or receiver changed")
				}
			})
		}
	}
	for _, key := range []string{"tenant_id", "application_project_id", "temporal_namespace", "workflow_id", "workflow_binding_id", "expected_objective_revision"} {
		m := map[string]any{}
		for k, v := range base {
			m[k] = v
		}
		delete(m, key)
		b, _ := json.Marshal(m)
		var in MessageInput
		if json.Unmarshal(b, &in) == nil {
			t.Fatal("missing coordinate accepted", key)
		}
	}
	for _, extra := range []string{"message", "session", "status", "credential", "message_id"} {
		b := append([]byte(`{"`+extra+`":"forbidden",`), raw[1:]...)
		var in MessageInput
		if json.Unmarshal(b, &in) == nil {
			t.Fatal("extra accepted", extra)
		}
	}
	for _, b := range [][]byte{
		append([]byte(`{"command_id":"other",`), raw[1:]...),
		bytes.Replace(raw, []byte(`"command"`), []byte(`"\ud800"`), 1),
		bytes.Replace(raw, []byte(`"command"`), []byte{'"', 0xff, '"'}, 1),
		append(raw, []byte(`{}`)...),
	} {
		var in MessageInput
		if json.Unmarshal(b, &in) == nil {
			t.Fatal("ambiguous input accepted")
		}
	}
	for _, field := range []string{"sequence", "revision", "size"} {
		in := messageInput()
		switch field {
		case "sequence":
			in.TransitionSequence = maxSafeInteger + 1
		case "revision":
			in.ExpectedObjectiveRevision = 0
		case "size":
			in.CommandID = strings.Repeat("😀", 512)
			in.WorkflowBindingID = in.CommandID
		}
		if _, e := in.request(); e == nil {
			t.Fatal("typed input escaped limits", field)
		}
	}
}

func messageResult(in MessageInput, status string, version int) map[string]any {
	m := map[string]any{"schema_version": 1, "command_id": in.CommandID, "case_id": in.CaseID, "generation": 1, "run_id": nil, "workflow_binding_id": in.WorkflowBindingID, "sequence": in.TransitionSequence, "status": status, "projection_version": version}
	if status != "applied" {
		m["reason_code"] = "original_authority_denied"
	}
	return m
}

func TestMessageHistoricalReceipts(t *testing.T) {
	in := messageInput()
	in.TransitionSequence = 9
	for _, status := range []string{"applied", "rejected", "expired"} {
		for _, version := range []int{0, 2, 4, maxSafeInteger} {
			m := messageResult(in, status, version)
			r, e := messageReceipt(canonical(m), in)
			if e != nil || r.Status != status || r.Sequence != 9 || r.ProjectionVersion != version {
				t.Fatal("historical projection changed", e)
			}
		}
	}
}

func TestMessageReceiptRefusals(t *testing.T) {
	in := messageInput()
	for key, values := range map[string][]any{
		"schema_version": {2, json.Number("1.0")}, "generation": {2}, "run_id": {"run"},
		"command_id": {"other"}, "case_id": {"other"}, "workflow_binding_id": {"other"},
		"sequence": {1, 3, json.Number("2.0"), json.Number("2e0")},
		"status":   {"received", "unknown", ""}, "projection_version": {-1, json.Number("9007199254740992"), json.Number("2.0")},
		"reason_code": {"unexpected"}, "message": {"secret"},
	} {
		for _, value := range values {
			m := messageResult(in, "applied", 2)
			m[key] = value
			b, _ := json.Marshal(m)
			if r, e := messageReceipt(b, in); e == nil || r.Status != "" {
				t.Fatal("invalid receipt accepted", key)
			}
		}
	}
	for _, reason := range []any{nil, "", strings.Repeat("x", 513), "\x00", 1} {
		m := messageResult(in, "expired", 0)
		m["reason_code"] = reason
		b, _ := json.Marshal(m)
		if _, e := messageReceipt(b, in); e == nil {
			t.Fatal("bad negative reason")
		}
	}
	m := messageResult(in, "rejected", 0)
	delete(m, "reason_code")
	b, _ := json.Marshal(m)
	if _, e := messageReceipt(b, in); e == nil {
		t.Fatal("missing negative reason")
	}
	raw := canonical(messageResult(in, "applied", 2))
	for _, b := range [][]byte{append([]byte(" "), raw...), append([]byte(`{"status":"applied",`), raw[1:]...), bytes.Replace(raw, []byte(`"command"`), []byte(`"\u0063ommand"`), 1)} {
		if _, e := messageReceipt(b, in); e == nil {
			t.Fatal("noncanonical receipt accepted")
		}
	}
}
