package caseworker

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

func input() InitialCreateInput {
	return InitialCreateInput{1, "tenant", "project", "case-1", "binding", "command", strings.Repeat("a", 64), 1, 1, "default-test-namespace", "case-workflow"}
}
func applied() map[string]any {
	return map[string]any{"schema_version": 1, "command_id": "command", "case_id": "case-1", "generation": 1, "run_id": nil, "workflow_binding_id": "binding", "sequence": 1, "status": "applied", "projection_version": 1}
}
func respond(w http.ResponseWriter, m map[string]any) {
	raw := canonical(m)
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Content-Length", fmt.Sprint(len(raw)))
	w.WriteHeader(200)
	_, _ = w.Write(raw)
}
func call(t *testing.T, c *PrivateClient) (CommandReceipt, error) {
	t.Helper()
	in := input()
	raw, e := in.request()
	if e != nil {
		t.Fatal(e)
	}
	return c.commit(context.Background(), in, raw)
}
func TestPrivateMTLSExactRequest(t *testing.T) {
	var got []byte
	f := newFixture(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || r.URL.Path != "/internal/v1/cases/case-1/initial-create/commit" || r.URL.RawQuery != "" || r.Proto != "HTTP/1.1" || r.TLS == nil || len(r.TLS.VerifiedChains) == 0 || len(r.TLS.PeerCertificates) != 1 {
			t.Error("wrong private route or TLS")
		}
		if r.Header.Get("Authorization") != "" || r.Header.Get("Cookie") != "" || r.Header.Get("X-Forwarded-For") != "" || r.Header.Get("Accept-Encoding") != "" || len(r.TransferEncoding) != 0 {
			t.Error("ambient header or transfer encoding")
		}
		got, _ = io.ReadAll(r.Body)
		want, _ := input().request()
		if !bytes.Equal(got, want) || r.ContentLength != int64(len(want)) {
			t.Error("request differs")
		}
		respond(w, applied())
	})
	t.Setenv("HTTPS_PROXY", "http://127.0.0.1:1")
	t.Setenv("HTTP_PROXY", "http://127.0.0.1:1")
	t.Setenv("ALL_PROXY", "http://127.0.0.1:1")
	r, e := call(t, f.client(t))
	if e != nil || r.Status != "applied" || f.calls.Load() != 1 {
		t.Fatal("private request failed", e)
	}
}
func TestTransportNeverInventsReceipt(t *testing.T) {
	tests := map[string]http.HandlerFunc{}
	for _, status := range []int{301, 302, 307, 308, 400, 401, 403, 404, 409, 422, 500, 503} {
		status := status
		tests[fmt.Sprint(status)] = func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Location", "https://127.0.0.1:1/redirect")
			w.WriteHeader(status)
		}
	}
	tests["malformed"] = func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{`))
	}
	tests["oversize-body"] = func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write(bytes.Repeat([]byte("x"), 4097))
	}
	tests["oversize-header"] = func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("X-Fixture", strings.Repeat("x", 4096))
		respond(w, applied())
	}
	tests["chunked"] = func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.(http.Flusher).Flush()
		_, _ = w.Write(canonical(applied()))
	}
	tests["wrong-content-type"] = func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/plain")
		_, _ = w.Write(canonical(applied()))
	}
	tests["encoding"] = func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Encoding", "gzip")
		respond(w, applied())
	}
	tests["cross-case"] = func(w http.ResponseWriter, r *http.Request) { m := applied(); m["case_id"] = "other"; respond(w, m) }
	tests["cross-command"] = func(w http.ResponseWriter, r *http.Request) { m := applied(); m["command_id"] = "other"; respond(w, m) }
	tests["cross-binding"] = func(w http.ResponseWriter, r *http.Request) {
		m := applied()
		m["workflow_binding_id"] = "other"
		respond(w, m)
	}
	tests["received"] = func(w http.ResponseWriter, r *http.Request) { m := applied(); m["status"] = "received"; respond(w, m) }
	tests["duplicate"] = func(w http.ResponseWriter, r *http.Request) {
		raw := append([]byte(`{"status":"applied",`), canonical(applied())[1:]...)
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write(raw)
	}
	for name, handler := range tests {
		t.Run(name, func(t *testing.T) {
			f := newFixture(t, handler)
			r, e := call(t, f.client(t))
			if e == nil || r.Status != "" || f.calls.Load() != 1 {
				t.Fatal("response accepted or request retried", e, f.calls.Load())
			}
		})
	}
}
func TestSavedNegativeReceipts(t *testing.T) {
	for _, status := range []string{"rejected", "expired"} {
		t.Run(status, func(t *testing.T) {
			f := newFixture(t, func(w http.ResponseWriter, r *http.Request) {
				m := applied()
				m["status"] = status
				m["projection_version"] = 0
				m["reason_code"] = "original_reason"
				respond(w, m)
			})
			r, e := call(t, f.client(t))
			if e != nil || r.Status != status || r.ReasonCode != "original_reason" {
				t.Fatal(e)
			}
		})
	}
}
func TestLostResponseExplicitReplay(t *testing.T) {
	var seen [][]byte
	var mu sync.Mutex
	f := newFixture(t, func(w http.ResponseWriter, r *http.Request) {
		raw, _ := io.ReadAll(r.Body)
		mu.Lock()
		seen = append(seen, raw)
		first := len(seen) == 1
		mu.Unlock()
		if first {
			c, _, e := w.(http.Hijacker).Hijack()
			if e == nil {
				_ = c.Close()
			}
			return
		}
		respond(w, applied())
	})
	c := f.client(t)
	r, e := call(t, c)
	if e == nil || r.Status != "" || f.calls.Load() != 1 {
		t.Fatal("lost response converted or retried")
	}
	r, e = call(t, c)
	if e != nil || r.Status != "applied" || f.calls.Load() != 2 || !bytes.Equal(seen[0], seen[1]) {
		t.Fatal("semantic replay changed", e)
	}
}
func TestCancellationJoinsConnection(t *testing.T) {
	started, ended := make(chan struct{}), make(chan struct{})
	f := newFixture(t, func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		close(started)
		<-r.Context().Done()
		close(ended)
	})
	c := f.client(t)
	ctx, cancel := context.WithCancel(context.Background())
	in := input()
	raw, _ := in.request()
	done := make(chan error, 1)
	go func() { _, e := c.commit(ctx, in, raw); done <- e }()
	<-started
	cancel()
	select {
	case e := <-done:
		if e == nil {
			t.Fatal("cancel returned receipt")
		}
	case <-time.After(2 * time.Second):
		t.Fatal("client did not join")
	}
	select {
	case <-ended:
	case <-time.After(2 * time.Second):
		t.Fatal("server connection remains")
	}
}
func TestCredentialChangesBeforeReceipt(t *testing.T) {
	var f *fixture
	f = newFixture(t, func(w http.ResponseWriter, r *http.Request) {
		path := filepath.Join(f.original.CredentialDirectory, "installed/response.json")
		raw, _ := os.ReadFile(path)
		_ = os.WriteFile(path+".new", raw, 0600)
		_ = os.Rename(path+".new", path)
		respond(w, applied())
	})
	if r, e := call(t, f.client(t)); e == nil || r.Status != "" {
		t.Fatal("credential replacement accepted")
	}
}
func TestPrivateOriginalScopeAndOrigin(t *testing.T) {
	f := newFixture(t, nil)
	c := f.client(t)
	for _, field := range []string{"tenant", "project", "namespace"} {
		in := input()
		switch field {
		case "tenant":
			in.TenantID = "other"
		case "project":
			in.ApplicationProjectID = "other"
		case "namespace":
			in.TemporalNamespace = "other"
		}
		raw, _ := in.request()
		if _, e := c.commit(context.Background(), in, raw); e == nil {
			t.Fatal("cross-scope accepted")
		}
	}
	if f.calls.Load() != 0 {
		t.Fatal("scope refusal sent traffic")
	}
	for _, origin := range []string{"http://localhost", "https://user@localhost", "https://localhost/path", "https://localhost?x", "https://localhost#x", "https://localhost:", "https://localhost?"} {
		raw := canonical(map[string]any{"schema_version": 1, "origin": origin, "server_name": "localhost"})
		if _, _, e := endpoint(raw); e == nil {
			t.Fatal("origin accepted", origin)
		}
	}
	in := input()
	raw, _ := in.request()
	raw[0] = ' '
	if _, e := c.commit(context.Background(), in, raw); e == nil {
		t.Fatal("modified request accepted")
	}
}

// The external harness uses the accepted Python mandatory-mTLS ASGI handler and
// real SQL owner. It supplies disposable pinned fixture files, never production
// authority. It is deliberately not claimed by ordinary Go unit execution.
func TestPythonHandlerComponent(t *testing.T) {
	manifest := os.Getenv("AEP_CASE_ACTIVITY_FIXTURE")
	if manifest == "" {
		t.Skip("requires declared Python handler fixture")
	}
	raw, e := os.ReadFile(manifest)
	if e != nil {
		t.Fatal(e)
	}
	var f struct {
		Original       OriginalFiles
		Input          InitialCreateInput
		ExpectedStatus string
	}
	if e = json.Unmarshal(raw, &f); e != nil {
		t.Fatal(e)
	}
	c, e := newPrivateClient(f.Original, uint32(os.Geteuid()), uint32(os.Getegid()))
	if e != nil {
		t.Fatal(e)
	}
	request, e := f.Input.request()
	if e != nil {
		t.Fatal(e)
	}
	result, e := c.commit(context.Background(), f.Input, request)
	if e != nil || result.Status != f.ExpectedStatus {
		t.Fatal("Python private component rejected", e)
	}
	// Original semantic retry must return precisely the saved receipt.
	replay, e := c.commit(context.Background(), f.Input, request)
	if e != nil || replay != result {
		t.Fatal("Python saved replay differs", e)
	}
	for _, kind := range []string{"digest", "case", "command", "binding"} {
		t.Run(kind, func(t *testing.T) {
			bad := f.Input
			switch kind {
			case "digest":
				bad.InputDigest = strings.Repeat("f", 64)
			case "case":
				bad.CaseID = "absent-case"
			case "command":
				bad.CommandID = "absent-command"
			case "binding":
				bad.WorkflowBindingID = "other-binding"
			}
			body, e := bad.request()
			if e != nil {
				t.Fatal(e)
			}
			r, e := c.commit(context.Background(), bad, body)
			if e == nil || r.Status != "" {
				t.Fatal("Python handler accepted mismatched original")
			}
		})
	}
}

func TestServerTrustAndDeadline(t *testing.T) {
	for _, kind := range []string{"untrusted", "wrong-name", "deadline"} {
		t.Run(kind, func(t *testing.T) {
			var ended chan struct{}
			handler := http.HandlerFunc(nil)
			if kind == "deadline" {
				ended = make(chan struct{})
				handler = func(w http.ResponseWriter, r *http.Request) {
					_, _ = io.Copy(io.Discard, r.Body)
					<-r.Context().Done()
					close(ended)
				}
			}
			f := newFixture(t, handler)
			if kind == "untrusted" {
				other := newFixture(t, nil)
				raw, _ := os.ReadFile(other.original.BackendCA.Path)
				f.original.BackendCA = pin(t, f.original.BackendCA.Path, raw)
			}
			if kind == "wrong-name" {
				mutateJSON(t, f.original.Endpoint.Path, func(m map[string]any) { m["server_name"] = "other.invalid" })
				raw, _ := os.ReadFile(f.original.Endpoint.Path)
				f.original.Endpoint.SHA256 = sha(raw)
			}
			c := f.client(t)
			ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
			defer cancel()
			in := input()
			raw, _ := in.request()
			if r, e := c.commit(ctx, in, raw); e == nil || r.Status != "" {
				t.Fatal("invalid transport accepted")
			}
			if kind == "deadline" {
				select {
				case <-ended:
				case <-time.After(time.Second):
					t.Fatal("deadline left connection")
				}
			} else if f.calls.Load() != 0 {
				t.Fatal("untrusted TLS sent HTTP")
			}
		})
	}
}
func TestRequestByteLimit(t *testing.T) {
	in := input()
	in.CommandID = strings.Repeat("😀", 512)
	in.WorkflowBindingID = in.CommandID
	if !in.valid() {
		t.Fatal("fixture not valid Unicode")
	}
	if _, e := in.request(); e == nil {
		t.Fatal("oversize request accepted")
	}
}

func TestCredentialExpiryClosesInFlight(t *testing.T) {
	ended := make(chan struct{})
	f := newFixture(t, func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		<-r.Context().Done()
		close(ended)
	})
	setExpiry(t, f, time.Now().Add(2*time.Second))
	c := f.client(t)
	started := time.Now()
	if r, e := call(t, c); e == nil || r.Status != "" {
		t.Fatal("expired request accepted")
	}
	if time.Since(started) > 3*time.Second {
		t.Fatal("expiry not used as deadline")
	}
	select {
	case <-ended:
	case <-time.After(time.Second):
		t.Fatal("expiry left a connection")
	}
}
