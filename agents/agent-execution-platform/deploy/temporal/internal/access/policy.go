// Package access implements the initial, closed Temporal frontend policy.
package access

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net/url"
	"regexp"
	"unicode/utf8"
)

const MaxPolicyBytes = 1 << 20
const MaxBindings = 1024

var identifier = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,255}$`)
var digest = regexp.MustCompile(`^[0-9a-f]{64}$`)
var dnsName = regexp.MustCompile(`^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$`)

type san struct {
	Kind  string `json:"kind"`
	Value string `json:"value"`
}

type binding struct {
	WorkloadID           string `json:"workload_id"`
	Role                 string `json:"role"`
	Namespace            string `json:"namespace"`
	SAN                  san    `json:"san"`
	CertificateSHA256    string `json:"certificate_sha256"`
	WorkerDeploymentName string `json:"worker_deployment_name,omitempty"`
	WorkerBuildID        string `json:"worker_build_id,omitempty"`
	ReleaseDigest        string `json:"release_digest,omitempty"`
}

// Policy is immutable after construction; no caller receives its backing data.
type Policy struct{ bindings []binding }

func invalid() error { return errors.New("policy_invalid") }

// Parse verifies the installation pin before decoding the closed policy.
func Parse(data []byte, expectedSHA256 string) (*Policy, error) {
	if len(data) == 0 || len(data) > MaxPolicyBytes || !utf8.Valid(data) || !digest.MatchString(expectedSHA256) {
		return nil, invalid()
	}
	sum := sha256.Sum256(data)
	if hex.EncodeToString(sum[:]) != expectedSHA256 {
		return nil, errors.New("policy_pin_mismatch")
	}
	d := json.NewDecoder(bytes.NewReader(data))
	d.UseNumber()
	if err := uniqueJSON(d, 0); err != nil {
		return nil, invalid()
	}
	if _, err := d.Token(); err != io.EOF {
		return nil, invalid()
	}
	var top map[string]json.RawMessage
	if json.Unmarshal(data, &top) != nil || !keys(top, "schema_version", "policy_id", "deployment_id", "environment_id", "bindings") {
		return nil, invalid()
	}
	if string(bytes.TrimSpace(top["schema_version"])) != "1" {
		return nil, invalid()
	}
	for _, k := range []string{"policy_id", "deployment_id", "environment_id"} {
		var s string
		if json.Unmarshal(top[k], &s) != nil || !identifier.MatchString(s) {
			return nil, invalid()
		}
	}
	var rows []json.RawMessage
	if json.Unmarshal(top["bindings"], &rows) != nil || len(rows) == 0 || len(rows) > MaxBindings {
		return nil, invalid()
	}
	p := &Policy{}
	workloads, sans, leaves := map[string]bool{}, map[string]bool{}, map[string]bool{}
	for _, row := range rows {
		var b binding
		var fields map[string]json.RawMessage
		if json.Unmarshal(row, &fields) != nil || json.Unmarshal(row, &b) != nil {
			return nil, invalid()
		}
		names := []string{"workload_id", "role", "namespace", "san", "certificate_sha256"}
		if b.Role == "worker" {
			names = append(names, "worker_deployment_name", "worker_build_id", "release_digest")
		}
		if !keys(fields, names...) || !identifier.MatchString(b.WorkloadID) || !identifier.MatchString(b.Namespace) || b.Namespace == "temporal-system" || !digest.MatchString(b.CertificateSHA256) {
			return nil, invalid()
		}
		if _, ok := roleMethods[b.Role]; !ok {
			return nil, invalid()
		}
		if b.Role == "worker" && (!identifier.MatchString(b.WorkerDeploymentName) || !identifier.MatchString(b.WorkerBuildID) || !digest.MatchString(b.ReleaseDigest)) {
			return nil, invalid()
		}
		var s map[string]json.RawMessage
		if json.Unmarshal(fields["san"], &s) != nil || !keys(s, "kind", "value") || !validSAN(b.SAN) {
			return nil, invalid()
		}
		sanKey := b.SAN.Kind + ":" + b.SAN.Value
		if workloads[b.WorkloadID] || sans[sanKey] || leaves[b.CertificateSHA256] {
			return nil, invalid()
		}
		workloads[b.WorkloadID], sans[sanKey], leaves[b.CertificateSHA256] = true, true, true
		p.bindings = append(p.bindings, b)
	}
	return p, nil
}

func keys(m map[string]json.RawMessage, names ...string) bool {
	if len(m) != len(names) {
		return false
	}
	for _, k := range names {
		v, ok := m[k]
		if !ok || bytes.Equal(bytes.TrimSpace(v), []byte("null")) {
			return false
		}
	}
	return true
}

func validSAN(s san) bool {
	if len(s.Value) == 0 || len(s.Value) > 2048 {
		return false
	}
	for _, r := range s.Value {
		if r <= 32 || r >= 127 || r == '*' || r == '\\' {
			return false
		}
	}
	if s.Kind == "dns" {
		return dnsName.MatchString(s.Value)
	}
	if s.Kind != "uri" {
		return false
	}
	u, err := url.Parse(s.Value)
	return err == nil && u.IsAbs() && u.Fragment == "" && u.User == nil
}

// Token walking rejects duplicate decoded keys and bounds nesting before any
// policy struct is built. It does not normalize policy strings or identifiers.
func uniqueJSON(d *json.Decoder, depth int) error {
	if depth > 8 {
		return invalid()
	}
	t, err := d.Token()
	if err != nil {
		return err
	}
	if s, ok := t.(string); ok && len(s) > 2048 {
		return invalid()
	}
	delim, ok := t.(json.Delim)
	if !ok {
		return nil
	}
	switch delim {
	case '{':
		seen := map[string]bool{}
		for d.More() {
			t, err = d.Token()
			if err != nil {
				return err
			}
			k, ok := t.(string)
			if !ok || len(k) > 64 || seen[k] {
				return invalid()
			}
			seen[k] = true
			if err = uniqueJSON(d, depth+1); err != nil {
				return err
			}
		}
	case '[':
		n := 0
		for d.More() {
			n++
			if n > MaxBindings {
				return invalid()
			}
			if err = uniqueJSON(d, depth+1); err != nil {
				return err
			}
		}
	default:
		return invalid()
	}
	_, err = d.Token()
	return err
}
