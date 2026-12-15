package caseworker

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"reflect"
	"strings"
	"testing"

	"go.temporal.io/sdk/converter"
	"google.golang.org/protobuf/proto"
)

func escapedLoaderPage() map[string]any {
	m := loaderResult(loaderInput(), 100, 100)
	for i, item := range m["commands"].([]any) {
		item.(map[string]any)["command_id"] = fmt.Sprint(i) + strings.Repeat("<>&", 110)
	}
	return m
}

func TestLoaderSDKEscapingDoesNotRejectCanonicalHTTPPage(t *testing.T) {
	m := escapedLoaderPage()
	raw := canonical(m)
	if len(raw) > loaderResponseLimit || len(raw) < bodyLimit {
		t.Fatal("wrong page boundary")
	}
	b, e := commandBatch(raw, loaderInput(), m)
	if e != nil {
		t.Fatal("valid HTTP page", e)
	}
	dc := converter.GetDefaultDataConverter()
	payload, e := dc.ToPayload(b)
	if e != nil || len(payload.Data) <= loaderResponseLimit {
		t.Fatal("SDK escaping not exercised", e)
	}
	var decoded CommandBatch
	if e := dc.FromPayload(payload, &decoded); e != nil || !reflect.DeepEqual(decoded, b) {
		t.Fatal("SDK rejected valid canonical HTTP page", e)
	}
}

func TestLoaderSDKAllowanceKeepsCanonicalAndWireBounds(t *testing.T) {
	m := escapedLoaderPage()
	dc := converter.GetDefaultDataConverter()
	b, e := commandBatch(canonical(m), loaderInput(), m)
	if e != nil {
		t.Fatal(e)
	}
	payload, e := dc.ToPayload(b)
	if e != nil {
		t.Fatal(e)
	}
	// SDK escaping is not accepted on the canonical HTTP boundary.
	if _, e := commandBatch(payload.Data, loaderInput(), m); e == nil {
		t.Fatal("SDK bytes broadened HTTP")
	}
	var decoded CommandBatch
	oversizedSDK := proto.CloneOf(payload)
	oversizedSDK.Data = append(append([]byte("{"), bytes.Repeat([]byte(" "), loaderSDKResponseLimit)...), payload.Data[1:]...)
	if dc.FromPayload(oversizedSDK, &decoded) == nil {
		t.Fatal("unbounded SDK encoding")
	}
	for i, item := range m["commands"].([]any) {
		item.(map[string]any)["command_id"] = fmt.Sprint(i) + strings.Repeat("x", 500)
	}
	encoded := canonical(m)
	if len(encoded) <= loaderResponseLimit || len(encoded) > loaderSDKResponseLimit {
		t.Fatal("canonical size counterexample")
	}
	tooLarge := proto.CloneOf(payload)
	tooLarge.Data = encoded
	if dc.FromPayload(tooLarge, &decoded) == nil {
		t.Fatal("decoded canonical ceiling expanded")
	}
	if _, _, e := decodeCommandBatch(encoded, true); e == nil {
		t.Fatal("HTTP canonical ceiling expanded")
	}
}

// Opt-in pure crossover: the Python owner supplies bytes and compares outcomes.
// Enrolled is a codec join fixture here, never an authorization/transport seam.
func TestLoaderPythonCodecComponent(t *testing.T) {
	path := os.Getenv("AEP_CASE_LOADER_CODEC_FIXTURE")
	if path == "" {
		t.Skip("requires declared Python codec fixture")
	}
	raw, e := os.ReadFile(path)
	if e != nil {
		t.Fatal(e)
	}
	var setup struct {
		Cases []struct {
			Input    LoaderInput
			Enrolled map[string]any
			Raw      string
		}
		Output string
	}
	if json.Unmarshal(raw, &setup) != nil || len(setup.Cases) == 0 {
		t.Fatal("codec fixture")
	}
	type outcome struct {
		Accepted bool
		Batch    CommandBatch
	}
	results := make([]outcome, 0, len(setup.Cases))
	for _, c := range setup.Cases {
		b, e := commandBatch([]byte(c.Raw), c.Input, c.Enrolled)
		results = append(results, outcome{e == nil, b})
	}
	encoded, e := json.Marshal(results)
	if e != nil {
		t.Fatal(e)
	}
	if e = os.WriteFile(setup.Output, encoded, 0600); e != nil {
		t.Fatal(e)
	}
}

func loaderInput() LoaderInput {
	return LoaderInput{1, "tenant", "project", "case-1", "binding", 1, "default-test-namespace", "workflow", 0, 100}
}
func loaderResult(in LoaderInput, count, high int) map[string]any {
	commands := []any{}
	for i := 1; i <= count; i++ {
		seq, kind := in.AfterSequence+i, "message"
		if seq == 1 {
			kind = "create"
		}
		commands = append(commands, map[string]any{"command_id": fmt.Sprintf("command-%d", seq), "sequence": seq, "kind": kind, "payload_digest": strings.Repeat("a", 64), "expected_objective_revision": 1, "deadline": "2000-02-29T12:00:00.123400+00:00"})
	}
	return map[string]any{"schema_version": 1, "deployment_id": "fixture-deployment", "environment_id": "fixture-environment", "tenant_id": in.TenantID, "application_project_id": in.ApplicationProjectID, "case_id": in.CaseID, "workflow_binding_id": in.WorkflowBindingID, "generation": 1, "temporal_namespace": in.TemporalNamespace, "workflow_id": in.WorkflowID, "worker_deployment_name": "case-workers", "worker_build_id": "build", "release_manifest_digest": strings.Repeat("1", 64), "configuration_digest": strings.Repeat("2", 64), "recovery_generation": "recovery", "after_sequence": in.AfterSequence, "through_sequence": in.AfterSequence + count, "high_watermark": high, "has_more": in.AfterSequence+count < high, "commands": commands}
}
func TestLoaderInputClosed(t *testing.T) {
	raw, _ := json.Marshal(loaderInput())
	var in LoaderInput
	if json.Unmarshal(raw, &in) != nil || in != loaderInput() {
		t.Fatal("valid input")
	}
	request, e := in.request()
	if e != nil || string(request) != `{"after_sequence":0,"limit":100,"schema_version":1,"workflow_binding_id":"binding"}` {
		t.Fatal("request contract")
	}
	for _, key := range []string{"schema_version", "tenant_id", "application_project_id", "case_id", "workflow_binding_id", "generation", "temporal_namespace", "workflow_id", "after_sequence", "limit"} {
		t.Run("missing/"+key, func(t *testing.T) {
			m, _ := object(raw, 16384)
			delete(m, key)
			if json.Unmarshal(canonical(m), &in) == nil {
				t.Fatal("missing field")
			}
		})
	}
	for _, bad := range []string{`"extra":1,`, `"limit":1,`} {
		if json.Unmarshal(append([]byte("{"+bad), raw[1:]...), &in) == nil {
			t.Fatal("unknown/duplicate")
		}
	}
	for _, change := range []struct {
		key   string
		value any
	}{{"generation", 2}, {"schema_version", true}, {"after_sequence", -1}, {"after_sequence", json.Number("9007199254740992")}, {"after_sequence", json.Number("0.0")}, {"after_sequence", json.Number("-0")}, {"limit", 0}, {"limit", 101}, {"limit", true}, {"case_id", "../x"}, {"workflow_id", ""}, {"tenant_id", strings.Repeat("x", 513)}} {
		t.Run(fmt.Sprint(change.key, change.value), func(t *testing.T) {
			m, _ := object(raw, 16384)
			m[change.key] = change.value
			if json.Unmarshal(canonical(m), &in) == nil {
				t.Fatal("invalid input")
			}
		})
	}
	if json.Unmarshal(append(append([]byte("{"), bytes.Repeat([]byte(" "), 16384)...), raw[1:]...), &in) == nil {
		t.Fatal("SDK byte limit")
	}
}
func TestLoaderBatchFullPageAndSDKDecode(t *testing.T) {
	in := loaderInput()
	m := loaderResult(in, 100, 101)
	raw := canonical(m)
	if len(raw) <= bodyLimit {
		t.Fatal("page did not exceed old limit")
	}
	b, e := commandBatch(raw, in, m)
	if e != nil || len(b.Commands) != 100 || !b.HasMore || b.ThroughSequence != 100 || b.Commands[0].Deadline != "2000-02-29T12:00:00.123400+00:00" {
		t.Fatal("full expired reference page", e)
	}
	if _, e := object(raw, loaderResponseLimit); e == nil {
		t.Fatal("other caller node cap expanded")
	}
	if _, e := objectNodes(raw, bodyLimit, 2048); e == nil {
		t.Fatal("other caller byte cap expanded")
	}
	m["commands"].([]any)[0].(map[string]any)["command_id"] = "ref<>&\u2028é😀"
	pretty, _ := json.MarshalIndent(m, "", "  ")
	var sdk CommandBatch
	if json.Unmarshal(pretty, &sdk) != nil || sdk.Commands[0].CommandID != "ref<>&\u2028é😀" {
		t.Fatal("SDK closed decode rejected JSON escaping")
	}
	if _, e := commandBatch(pretty, in, m); e == nil {
		t.Fatal("HTTP noncanonical admitted")
	}
	for _, count := range []int{0, 1, 100} {
		value := loaderResult(in, count, count)
		if _, e := commandBatch(canonical(value), in, value); e != nil {
			t.Fatal("valid boundary", count)
		}
	}
}
func TestLoaderBatchRefusesBrokenRecords(t *testing.T) {
	mutations := map[string]func(map[string]any){
		"unknown": func(m map[string]any) { m["payload"] = "secret" }, "missing": func(m map[string]any) { delete(m, "recovery_generation") },
		"boolean-version": func(m map[string]any) { m["schema_version"] = true }, "generation": func(m map[string]any) { m["generation"] = 2 },
		"float": func(m map[string]any) { m["after_sequence"] = json.Number("0.0") }, "unsafe": func(m map[string]any) { m["high_watermark"] = json.Number("9007199254740992") },
		"null-commands": func(m map[string]any) { m["commands"] = nil }, "string-more": func(m map[string]any) { m["has_more"] = "false" }, "false-more": func(m map[string]any) { m["has_more"] = true },
		"through": func(m map[string]any) { m["through_sequence"] = 1 }, "watermark": func(m map[string]any) { m["high_watermark"] = 1 }, "empty-more": func(m map[string]any) { m["commands"] = []any{}; m["through_sequence"] = 0; m["has_more"] = true },
	}
	for name, mutate := range mutations {
		t.Run(name, func(t *testing.T) {
			m := loaderResult(loaderInput(), 2, 2)
			mutate(m)
			if b, _, e := decodeCommandBatch(canonical(m), true); e == nil || !reflect.DeepEqual(b, CommandBatch{}) {
				t.Fatal("invalid batch")
			}
		})
	}
	for _, field := range strings.Fields(loaderTextFields + " " + loaderDigestFields) {
		t.Run("join/"+field, func(t *testing.T) {
			in := loaderInput()
			m := loaderResult(in, 2, 2)
			original := loaderResult(in, 2, 2)
			m[field] = "other"
			if strings.Contains(loaderDigestFields, field) {
				m[field] = strings.Repeat("b", 64)
			}
			if _, e := commandBatch(canonical(m), in, original); e == nil {
				t.Fatal("substitution")
			}
		})
	}
	for _, change := range []struct {
		key   string
		value any
	}{{"command_id", ""}, {"command_id", "command-2"}, {"sequence", 2}, {"kind", "message"}, {"payload_digest", strings.Repeat("A", 64)}, {"expected_objective_revision", 0}, {"deadline", "0000-01-01T00:00:00Z"}, {"deadline", "2025-02-29T00:00:00Z"}, {"deadline", "2024-01-01T00:00:00.1234567Z"}, {"deadline", "2024-01-01T00:00:00+01:00"}, {"deadline", "2024-01-01T24:00:00Z"}, {"deadline", "2024-01-01T00:00:60Z"}, {"extra", 1}} {
		t.Run("command/"+fmt.Sprint(change.key, change.value), func(t *testing.T) {
			m := loaderResult(loaderInput(), 2, 2)
			m["commands"].([]any)[0].(map[string]any)[change.key] = change.value
			if _, _, e := decodeCommandBatch(canonical(m), true); e == nil {
				t.Fatal("invalid reference")
			}
		})
	}
	for _, deadline := range []string{"2024-02-29T01:02:03Z", "9999-12-31T23:59:59.999999+00:00", "0001-01-01T00:00:00Z"} {
		m := loaderResult(loaderInput(), 1, 1)
		m["commands"].([]any)[0].(map[string]any)["deadline"] = deadline
		if _, _, e := decodeCommandBatch(canonical(m), true); e != nil {
			t.Fatal("calendar", deadline)
		}
	}
	raw := canonical(loaderResult(loaderInput(), 2, 2))
	for _, bad := range [][]byte{append([]byte(`{"schema_version":1,`), raw[1:]...), bytes.Replace(raw, []byte(`"command-1"`), []byte(`"\ud800"`), 1), append(raw, ' '), append(raw, bytes.Repeat([]byte(" "), loaderResponseLimit)...)} {
		if _, _, e := decodeCommandBatch(bad, true); e == nil {
			t.Fatal("wire accepted")
		}
	}
}
