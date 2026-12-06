package access

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func hash(data []byte) string { sum := sha256.Sum256(data); return hex.EncodeToString(sum[:]) }
func policyDocument(role, pin string) map[string]any {
	b := map[string]any{"workload_id": "fixture", "role": role, "namespace": "fixture-namespace", "san": map[string]any{"kind": "dns", "value": "fixture.example"}, "certificate_sha256": pin}
	if role == "worker" {
		b["worker_deployment_name"] = "fixture-deployment"
		b["worker_build_id"] = "fixture-build"
		b["release_digest"] = strings.Repeat("b", 64)
	}
	return map[string]any{"schema_version": 1, "policy_id": "fixture-policy", "deployment_id": "fixture-deployment", "environment_id": "test", "bindings": []any{b}}
}
func documentBytes(t *testing.T, d map[string]any) []byte {
	t.Helper()
	data, e := json.Marshal(d)
	if e != nil {
		t.Fatal(e)
	}
	return data
}
func first(d map[string]any) map[string]any { return d["bindings"].([]any)[0].(map[string]any) }

func TestPolicyClosedShape(t *testing.T) {
	changes := map[string]func(map[string]any){
		"version_bool":           func(d map[string]any) { d["schema_version"] = true },
		"version_float":          func(d map[string]any) { d["schema_version"] = json.Number("1.0") },
		"version_future":         func(d map[string]any) { d["schema_version"] = 2 },
		"unknown_top":            func(d map[string]any) { d["fallback"] = "admin" },
		"wrong_case":             func(d map[string]any) { d["Policy_id"] = d["policy_id"]; delete(d, "policy_id") },
		"null_id":                func(d map[string]any) { d["policy_id"] = nil },
		"empty_bindings":         func(d map[string]any) { d["bindings"] = []any{} },
		"null_bindings":          func(d map[string]any) { d["bindings"] = nil },
		"unknown_role":           func(d map[string]any) { first(d)["role"] = "admin" },
		"unknown_binding":        func(d map[string]any) { first(d)["methods"] = []any{"*"} },
		"missing_binding":        func(d map[string]any) { delete(first(d), "namespace") },
		"system_namespace":       func(d map[string]any) { first(d)["namespace"] = "temporal-system" },
		"empty_namespace":        func(d map[string]any) { first(d)["namespace"] = "" },
		"namespace_array":        func(d map[string]any) { first(d)["namespace"] = []any{"a", "b"} },
		"worker_fields_on_relay": func(d map[string]any) { first(d)["worker_build_id"] = "b" },
		"worker_fields_missing":  func(d map[string]any) { first(d)["role"] = "worker" },
		"bad_leaf_pin":           func(d map[string]any) { first(d)["certificate_sha256"] = strings.Repeat("A", 64) },
		"null_san":               func(d map[string]any) { first(d)["san"] = nil },
		"cn_fallback":            func(d map[string]any) { first(d)["san"] = map[string]any{"kind": "cn", "value": "fixture.example"} },
		"wildcard":               func(d map[string]any) { first(d)["san"] = map[string]any{"kind": "dns", "value": "*.example"} },
		"relative_uri":           func(d map[string]any) { first(d)["san"] = map[string]any{"kind": "uri", "value": "relative"} },
		"uri_fragment": func(d map[string]any) {
			first(d)["san"] = map[string]any{"kind": "uri", "value": "spiffe://fixture/a#b"}
		},
		"duplicate": func(d map[string]any) { d["bindings"] = append(d["bindings"].([]any), first(d)) },
		"ambiguous_san": func(d map[string]any) {
			b := map[string]any{}
			for k, v := range first(d) {
				b[k] = v
			}
			b["workload_id"] = "second"
			b["certificate_sha256"] = strings.Repeat("c", 64)
			d["bindings"] = append(d["bindings"].([]any), b)
		},
		"overlong_id": func(d map[string]any) { d["policy_id"] = strings.Repeat("a", 257) },
	}
	for name, change := range changes {
		t.Run(name, func(t *testing.T) {
			d := policyDocument("relay", strings.Repeat("a", 64))
			change(d)
			data := documentBytes(t, d)
			if _, e := Parse(data, hash(data)); e == nil {
				t.Fatal("accepted invalid policy")
			}
		})
	}
	for role := range roleMethods {
		t.Run(role, func(t *testing.T) {
			data := documentBytes(t, policyDocument(role, strings.Repeat("a", 64)))
			if _, e := Parse(data, hash(data)); e != nil {
				t.Fatal(e)
			}
		})
	}
}

func TestPolicyEncodingAndBounds(t *testing.T) {
	data := documentBytes(t, policyDocument("relay", strings.Repeat("a", 64)))
	for name, bad := range map[string][]byte{
		"duplicate_key":     []byte(strings.Replace(string(data), `"schema_version":1`, `"schema_version":1,"schema_version":1`, 1)),
		"escaped_duplicate": []byte(strings.Replace(string(data), `"schema_version":1`, `"schema_version":1,"schema_\u0076ersion":1`, 1)),
		"trailing":          append(append([]byte{}, data...), []byte(" {}")...),
		"invalid_utf8":      append([]byte{0xff}, data...),
		"oversize":          []byte(strings.Repeat(" ", MaxPolicyBytes+1)),
		"depth":             []byte(strings.Repeat("[", 10) + "1" + strings.Repeat("]", 10)),
		"surrogate":         []byte(strings.Replace(string(data), `"fixture-policy"`, `"\ud800"`, 1)),
	} {
		t.Run(name, func(t *testing.T) {
			if _, e := Parse(bad, hash(bad)); e == nil {
				t.Fatal("accepted invalid encoding")
			}
		})
	}
	if _, e := Parse(data, strings.Repeat("0", 64)); e == nil {
		t.Fatal("pin substitution")
	}
	d := policyDocument("relay", strings.Repeat("a", 64))
	rows := []any{}
	for range MaxBindings + 1 {
		rows = append(rows, first(d))
	}
	d["bindings"] = rows
	bad := documentBytes(t, d)
	if _, e := Parse(bad, hash(bad)); e == nil {
		t.Fatal("binding bound")
	}
}

func TestProtectedInputs(t *testing.T) {
	root, e := filepath.EvalSymlinks(t.TempDir())
	if e != nil {
		t.Fatal(e)
	}
	data := documentBytes(t, policyDocument("relay", strings.Repeat("a", 64)))
	policy, pin := filepath.Join(root, "policy"), filepath.Join(root, "pin")
	if e = os.WriteFile(policy, data, 0600); e != nil {
		t.Fatal(e)
	}
	if e = os.WriteFile(pin, []byte(hash(data)+"\n"), 0400); e != nil {
		t.Fatal(e)
	}
	if _, e = Load(policy, pin); e != nil {
		t.Fatal(e)
	}
	if e = os.Chmod(policy, 0644); e != nil {
		t.Fatal(e)
	}
	if _, e = Load(policy, pin); e == nil {
		t.Fatal("public mode accepted")
	}
	os.Chmod(policy, 0600)
	link := filepath.Join(root, "link")
	if e = os.Symlink(policy, link); e != nil {
		t.Fatal(e)
	}
	if _, e = Load(link, pin); e == nil {
		t.Fatal("symlink accepted")
	}
	hard := filepath.Join(root, "hard")
	if e = os.Link(policy, hard); e != nil {
		t.Fatal(e)
	}
	if _, e = Load(policy, pin); e == nil {
		t.Fatal("hardlink accepted")
	}
	os.Remove(hard)
	if _, e = Load(root, pin); e == nil {
		t.Fatal("directory accepted")
	}
	if _, e = Load("relative", pin); e == nil {
		t.Fatal("relative accepted")
	}
	parent := filepath.Join(root, "parent")
	if e = os.Symlink(root, parent); e != nil {
		t.Fatal(e)
	}
	if _, e = Load(filepath.Join(parent, "policy"), pin); e == nil {
		t.Fatal("parent link accepted")
	}
	if e = os.Chmod(pin, 0600); e != nil {
		t.Fatal(e)
	}
	if e = os.WriteFile(pin, []byte(strings.Repeat("0", 64)), 0600); e != nil {
		t.Fatal(e)
	}
	if _, e = Load(policy, pin); e == nil {
		t.Fatal("changed pin accepted")
	}
}
