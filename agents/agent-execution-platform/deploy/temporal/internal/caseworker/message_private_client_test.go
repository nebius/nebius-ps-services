package caseworker

import (
	"bytes"
	"context"
	"crypto/x509"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"sync"
	"testing"
	"time"

	"golang.org/x/sys/unix"
)

func newMessageFixture(t *testing.T, handler http.HandlerFunc) *fixture {
	t.Helper()
	if handler == nil {
		handler = func(w http.ResponseWriter, r *http.Request) { respond(w, messageResult(messageInput(), "applied", 2)) }
	}
	return newPurposeFixture(t, handler, messagePurpose)
}
func (f *fixture) messageClient(t *testing.T) *MessagePrivateClient {
	t.Helper()
	c, e := openMessagePrivateClient(f.original, f.uid, f.gid, f.uid, f.gid)
	if e != nil {
		t.Fatal("message fixture rejected", e)
	}
	return c
}
func messageCall(t *testing.T, c *MessagePrivateClient, in MessageInput) (MessageReceipt, error) {
	t.Helper()
	body, e := in.request()
	if e != nil {
		t.Fatal(e)
	}
	return c.commit(context.Background(), in, body)
}
func assertMessageReleased(t *testing.T, f *fixture) {
	t.Helper()
	if got := ownedCustodyDescriptors(t, f.original.CredentialDirectory); len(got) != 0 {
		t.Errorf("owned descriptors remain: %v", got)
	}
	lock, e := os.OpenFile(filepath.Join(f.original.CredentialDirectory, ".lock"), os.O_RDWR, 0)
	if e != nil {
		t.Fatal(e)
	}
	defer lock.Close()
	if e = unix.Flock(int(lock.Fd()), unix.LOCK_EX|unix.LOCK_NB); e != nil {
		t.Error("custody not released", e)
	} else {
		if e = unix.Flock(int(lock.Fd()), unix.LOCK_UN); e != nil {
			t.Error(e)
		}
	}
	deadline := time.Now().Add(time.Second)
	for f.active.Load() != 0 && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	if f.active.Load() != 0 {
		t.Error("connection still active")
	}
}

func TestMessageMTLSExactRequest(t *testing.T) {
	f := newMessageFixture(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || r.URL.Path != "/internal/v1/cases/case-1/messages/commit" || r.URL.RawQuery != "" || r.Proto != "HTTP/1.1" || r.TLS == nil || len(r.TLS.VerifiedChains) == 0 || len(r.TLS.PeerCertificates) != 1 {
			t.Error("wrong message route or TLS")
		}
		if len(r.TransferEncoding) != 0 || !r.Close || r.Header.Get("User-Agent") != "aep-case-message/1" {
			t.Error("wire policy differs")
		}
		for _, key := range []string{"Authorization", "Cookie", "X-Forwarded-For", "Accept-Encoding"} {
			if r.Header.Get(key) != "" {
				t.Error("ambient header", key)
			}
		}
		raw, _ := io.ReadAll(r.Body)
		want, _ := messageInput().request()
		if !bytes.Equal(raw, want) || r.ContentLength != int64(len(want)) {
			t.Error("request changed")
		}
		respond(w, messageResult(messageInput(), "applied", 2))
	})
	for _, key := range []string{"HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY"} {
		t.Setenv(key, "http://127.0.0.1:1")
	}
	r, e := messageCall(t, f.messageClient(t), messageInput())
	if e != nil || r.Status != "applied" || f.calls.Load() != 1 {
		t.Fatal("message failed", e)
	}
	assertMessageReleased(t, f)
}

func TestMessagePurposeIsBoundEverywhere(t *testing.T) {
	for _, path := range []string{"prepared/request.json", "prepared/response.json", "installed/request.json", "installed/response.json"} {
		for _, variant := range []string{"absent", "initial", "loader", "other"} {
			t.Run(path+"/"+variant, func(t *testing.T) {
				f := newMessageFixture(t, nil)
				c := f.messageClient(t)
				mutateJSON(t, filepath.Join(f.original.CredentialDirectory, path), func(m map[string]any) {
					switch variant {
					case "absent":
						delete(m, "credential_purpose")
					case "initial":
						m["credential_purpose"] = ActivityName
					case "loader":
						m["credential_purpose"] = "load_case_commands"
					default:
						m["credential_purpose"] = "other"
					}
				})
				if r, e := messageCall(t, c, messageInput()); e == nil || r.Status != "" {
					t.Fatal("cross-purpose record accepted")
				}
				if f.connections.Load() != 0 || f.calls.Load() != 0 {
					t.Fatal("invalid original sent traffic")
				}
				assertMessageReleased(t, f)
			})
		}
	}
	t.Run("constructors", func(t *testing.T) {
		initial, message := newFixture(t, nil), newMessageFixture(t, nil)
		if _, e := openMessagePrivateClient(initial.original, initial.uid, initial.gid, initial.uid, initial.gid); e == nil {
			t.Fatal("initial custody admitted for message")
		}
		if _, e := newPrivateClient(message.original, message.uid, message.gid); e == nil {
			t.Fatal("message custody admitted for initial")
		}
		if _, e := NewMessagePrivateClient(message.original); os.Geteuid() != 65532 && e == nil {
			t.Fatal("wrong production owner")
		}
		assertMessageReleased(t, initial)
		assertMessageReleased(t, message)
	})
	t.Run("custody-name", func(t *testing.T) {
		f := newMessageFixture(t, nil)
		old := f.original.CredentialDirectory
		f.original.CredentialDirectory = filepath.Join(f.dir, "private")
		if e := os.Rename(old, f.original.CredentialDirectory); e != nil {
			t.Fatal(e)
		}
		if _, e := openMessagePrivateClient(f.original, f.uid, f.gid, f.uid, f.gid); e == nil {
			t.Fatal("wrong custody directory")
		}
		assertMessageReleased(t, f)
	})
	t.Run("initial-remains-undiscriminated", func(t *testing.T) {
		f := newFixture(t, nil)
		c := f.client(t)
		mutateJSON(t, filepath.Join(f.original.CredentialDirectory, "prepared/request.json"), func(m map[string]any) { m["credential_purpose"] = ActivityName })
		if r, e := call(t, c); e == nil || r.Status != "" {
			t.Fatal("initial bytes silently broadened")
		}
		assertMessageReleased(t, f)
	})
}

func TestMessageOriginalRefusals(t *testing.T) {
	for _, kind := range []string{"tenant", "project", "namespace", "body", "pod", "pin", "permissions", "hardlink", "symlink", "empty-chain", "key", "role", "audience", "enrollment-purpose", "lock-held", "expired"} {
		t.Run(kind, func(t *testing.T) {
			f := newMessageFixture(t, nil)
			c := f.messageClient(t)
			in := messageInput()
			body, _ := in.request()
			switch kind {
			case "tenant":
				in.TenantID = "other"
			case "project":
				in.ApplicationProjectID = "other"
			case "namespace":
				in.TemporalNamespace = "other"
			case "body":
				body = append(body, ' ')
			case "pod":
				c.client.original.PodUID = "other"
			case "pin":
				c.client.original.Enrollment.SHA256 = strings.Repeat("0", 64)
			case "permissions":
				if e := os.Chmod(filepath.Join(f.original.CredentialDirectory, "prepared/key.pem"), 0640); e != nil {
					t.Fatal(e)
				}
			case "hardlink":
				if e := os.Link(filepath.Join(f.original.CredentialDirectory, "prepared/key.pem"), filepath.Join(f.dir, "alias")); e != nil {
					t.Fatal(e)
				}
			case "symlink":
				if e := os.Symlink(f.original.CredentialDirectory, filepath.Join(f.dir, "alias")); e != nil {
					t.Fatal(e)
				}
				c.client.original.CredentialDirectory = filepath.Join(f.dir, "alias", "private-commit-case-message")
			case "empty-chain":
				put(t, filepath.Join(f.original.CredentialDirectory, "installed/chain.pem"), []byte(" \n"))
				mutateJSON(t, filepath.Join(f.original.CredentialDirectory, "installed/request.json"), func(m map[string]any) { m["certificate_chain_pem"] = " \n" })
			case "key":
				put(t, filepath.Join(f.original.CredentialDirectory, "prepared/key.pem"), keyPEM(t, privateKey(t)))
			case "role", "audience", "enrollment-purpose":
				key := map[string]string{"role": "service_role", "audience": "audience", "enrollment-purpose": "operation"}[kind]
				mutateJSON(t, f.original.Enrollment.Path, func(m map[string]any) { m[key] = "other" })
				raw, _ := os.ReadFile(f.original.Enrollment.Path)
				c.client.original.Enrollment.SHA256 = sha(raw)
			case "expired":
				setExpiry(t, f, time.Now().Add(-time.Second))
				c.client.original = f.original
			case "lock-held":
				lock, e := os.OpenFile(filepath.Join(f.original.CredentialDirectory, ".lock"), os.O_RDWR, 0)
				if e != nil {
					t.Fatal(e)
				}
				defer lock.Close()
				if e = unix.Flock(int(lock.Fd()), unix.LOCK_EX|unix.LOCK_NB); e != nil {
					t.Fatal(e)
				}
				r, e := c.commit(context.Background(), in, body)
				if e == nil || r.Status != "" {
					t.Fatal("writer lock bypass")
				}
				_ = unix.Flock(int(lock.Fd()), unix.LOCK_UN)
				_ = lock.Close()
				if f.connections.Load() != 0 {
					t.Fatal("traffic under writer lock")
				}
				assertMessageReleased(t, f)
				return
			}
			if kind == "tenant" || kind == "project" || kind == "namespace" {
				body, _ = in.request()
			}
			if r, e := c.commit(context.Background(), in, body); e == nil || r.Status != "" {
				t.Fatal("invalid original accepted", kind)
			}
			if f.connections.Load() != 0 {
				t.Fatal("refusal sent traffic")
			}
			assertMessageReleased(t, f)
		})
	}
}

func TestMessageTransportRefusals(t *testing.T) {
	tests := map[string]http.HandlerFunc{}
	for _, status := range []int{301, 302, 307, 308, 400, 401, 403, 404, 409, 422, 500, 503} {
		tests[fmt.Sprint(status)] = func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Location", "https://127.0.0.1:1/redirect")
			w.WriteHeader(status)
		}
	}
	tests["malformed"] = func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{`))
	}
	tests["large-body"] = func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write(bytes.Repeat([]byte("x"), 4097))
	}
	tests["large-header"] = func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("X-Large", strings.Repeat("x", 4096))
		respond(w, messageResult(messageInput(), "applied", 2))
	}
	tests["chunked"] = func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.(http.Flusher).Flush()
		_, _ = w.Write(canonical(messageResult(messageInput(), "applied", 2)))
	}
	tests["encoding"] = func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Encoding", "gzip")
		respond(w, messageResult(messageInput(), "applied", 2))
	}
	tests["wrong-type"] = func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/plain")
		_, _ = w.Write(canonical(messageResult(messageInput(), "applied", 2)))
	}
	tests["short-body"] = func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Content-Length", "1024")
		_, _ = w.Write(canonical(messageResult(messageInput(), "applied", 2)))
	}
	tests["received"] = func(w http.ResponseWriter, r *http.Request) { respond(w, messageResult(messageInput(), "received", 0)) }
	tests["cross-case"] = func(w http.ResponseWriter, r *http.Request) {
		m := messageResult(messageInput(), "applied", 2)
		m["case_id"] = "other"
		respond(w, m)
	}
	for name, handler := range tests {
		t.Run(name, func(t *testing.T) {
			f := newMessageFixture(t, handler)
			if r, e := messageCall(t, f.messageClient(t), messageInput()); e == nil || r.Status != "" {
				t.Fatal("invented receipt")
			}
			if f.calls.Load() != 1 {
				t.Fatal("application retried")
			}
			assertMessageReleased(t, f)
		})
	}
}

// The server below is an explicitly synthetic saved-receipt oracle. It proves
// transport replay/decoding only; SQL application and authority are not claimed.
func TestMessageSavedHistoryAndLostReply(t *testing.T) {
	var mu sync.Mutex
	seen := map[string][]byte{}
	saved := map[string]map[string]any{}
	projection := 1
	effects := 0
	lost := false
	f := newMessageFixture(t, func(w http.ResponseWriter, r *http.Request) {
		raw, _ := io.ReadAll(r.Body)
		m, e := object(raw, bodyLimit)
		if e != nil {
			t.Error(e)
			w.WriteHeader(400)
			return
		}
		id := scalar(m, "command_id")
		in := messageInput()
		in.CommandID = id
		mu.Lock()
		defer mu.Unlock()
		if previous, ok := seen[id]; ok && !bytes.Equal(previous, raw) {
			t.Error("changed replay")
		}
		seen[id] = append([]byte(nil), raw...)
		if saved[id] == nil {
			switch id {
			case "first":
				in.TransitionSequence = 2
				projection++
				effects++
				saved[id] = messageResult(in, "applied", projection)
			case "negative":
				in.TransitionSequence = 3
				saved[id] = messageResult(in, "rejected", projection)
			case "last":
				in.TransitionSequence = 4
				projection++
				effects++
				saved[id] = messageResult(in, "applied", projection)
			default:
				t.Error("unexpected fixture command")
				w.WriteHeader(400)
				return
			}
		}
		if id == "first" && !lost {
			lost = true
			conn, _, e := w.(http.Hijacker).Hijack()
			if e != nil {
				t.Error(e)
			} else {
				_ = conn.Close()
			}
			return
		}
		respond(w, saved[id])
	})
	c := f.messageClient(t)
	first := messageInput()
	first.CommandID = "first"
	if r, e := messageCall(t, c, first); e == nil || r.Status != "" || f.calls.Load() != 1 {
		t.Fatal("lost reply fabricated/retried")
	}
	assertMessageReleased(t, f)
	r1, e := messageCall(t, c, first)
	if e != nil || r1.ProjectionVersion != 2 {
		t.Fatal("saved first", e)
	}
	negative := first
	negative.CommandID = "negative"
	negative.TransitionSequence = 3
	r2, e := messageCall(t, c, negative)
	if e != nil || r2.Status != "rejected" || r2.ProjectionVersion != 2 {
		t.Fatal("saved negative", e)
	}
	last := first
	last.CommandID = "last"
	last.TransitionSequence = 4
	r3, e := messageCall(t, c, last)
	if e != nil || r3.ProjectionVersion != 3 {
		t.Fatal("next projection", e)
	}
	for _, v := range []struct {
		in   MessageInput
		want MessageReceipt
	}{{first, r1}, {negative, r2}, {last, r3}} {
		r, e := messageCall(t, c, v.in)
		if e != nil || !reflect.DeepEqual(r, v.want) {
			t.Fatal("historical replay changed", e)
		}
	}
	mu.Lock()
	if effects != 2 || projection != 3 || len(saved) != 3 {
		t.Error("fixture repeated effect")
	}
	mu.Unlock()
	assertMessageReleased(t, f)
	for _, status := range []string{"expired", "rejected"} {
		t.Run(status, func(t *testing.T) {
			g := newMessageFixture(t, func(w http.ResponseWriter, r *http.Request) { respond(w, messageResult(messageInput(), status, 0)) })
			r, e := messageCall(t, g.messageClient(t), messageInput())
			if e != nil || r.Status != status || r.ProjectionVersion != 0 || r.ReasonCode == "" {
				t.Fatal("saved zero negative", e)
			}
			assertMessageReleased(t, g)
		})
	}
}

func TestMessageTLSAndCancellation(t *testing.T) {
	for _, kind := range []string{"untrusted", "wrong-name", "before", "during", "expiry", "parent-deadline"} {
		t.Run(kind, func(t *testing.T) {
			started, ended := make(chan struct{}), make(chan struct{})
			f := newMessageFixture(t, func(w http.ResponseWriter, r *http.Request) {
				_, _ = io.Copy(io.Discard, r.Body)
				close(started)
				<-r.Context().Done()
				close(ended)
			})
			if kind == "untrusted" {
				other := newMessageFixture(t, nil)
				raw, _ := os.ReadFile(other.original.BackendCA.Path)
				f.original.BackendCA = pin(t, f.original.BackendCA.Path, raw)
			}
			if kind == "wrong-name" {
				mutateJSON(t, f.original.Endpoint.Path, func(m map[string]any) { m["server_name"] = "other.invalid" })
				raw, _ := os.ReadFile(f.original.Endpoint.Path)
				f.original.Endpoint.SHA256 = sha(raw)
			}
			if kind == "expiry" {
				setExpiry(t, f, time.Now().Add(2*time.Second))
			}
			c := f.messageClient(t)
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			if kind == "parent-deadline" {
				ctx, cancel = context.WithTimeout(ctx, 200*time.Millisecond)
				defer cancel()
			}
			if kind == "before" {
				cancel()
			}
			in := messageInput()
			body, _ := in.request()
			done := make(chan error, 1)
			go func() {
				r, e := c.commit(ctx, in, body)
				if r.Status != "" {
					t.Error("cancellation returned receipt")
				}
				done <- e
			}()
			if kind == "during" {
				select {
				case <-started:
					cancel()
				case <-time.After(time.Second):
					cancel()
					t.Error("handler not reached")
				}
			}
			select {
			case e := <-done:
				if e == nil {
					t.Error("invalid transport accepted")
				}
			case <-time.After(4 * time.Second):
				cancel()
				<-done
				t.Fatal("client did not join")
			}
			if kind == "during" || kind == "expiry" || kind == "parent-deadline" {
				select {
				case <-ended:
				case <-time.After(time.Second):
					t.Fatal("server connection remains")
				}
			} else if f.calls.Load() != 0 {
				t.Error("invalid transport sent HTTP")
			}
			assertMessageReleased(t, f)
		})
	}
}

func TestMessageOriginalChangesBeforeReceipt(t *testing.T) {
	for _, kind := range []string{"credential", "enrollment", "cancel-after-reply"} {
		t.Run(kind, func(t *testing.T) {
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			var f *fixture
			f = newMessageFixture(t, func(w http.ResponseWriter, r *http.Request) {
				if kind == "cancel-after-reply" {
					cancel()
				} else {
					path := filepath.Join(f.original.CredentialDirectory, "installed/response.json")
					if kind == "enrollment" {
						path = f.original.Enrollment.Path
					}
					raw, _ := os.ReadFile(path)
					put(t, path+".new", raw)
					if e := os.Rename(path+".new", path); e != nil {
						t.Error(e)
					}
				}
				respond(w, messageResult(messageInput(), "applied", 2))
			})
			c := f.messageClient(t)
			in := messageInput()
			body, _ := in.request()
			r, e := c.commit(ctx, in, body)
			if e == nil || r.Status != "" {
				t.Fatal("changed original accepted")
			}
			assertMessageReleased(t, f)
		})
	}
}

func TestMessageReceiptCustodyRetainsEffectiveDeadline(t *testing.T) {
	f := newMessageFixture(t, nil)
	c := f.messageClient(t)
	ctx, cancel := context.WithTimeout(context.Background(), 250*time.Millisecond)
	defer cancel()
	in := messageInput()
	body, _ := in.request()
	_, snapshot, e := c.client.exchange(ctx, messagePurpose, in.TenantID, in.ApplicationProjectID, in.TemporalNamespace, in.CaseID, body)
	if e != nil {
		t.Fatal(e)
	}
	defer snapshot.close()
	<-ctx.Done()
	if snapshot.unchanged() {
		t.Error("receipt custody outlived the request deadline")
	}
	snapshot.close()
	assertMessageReleased(t, f)
}

// This opt-in component runs only with a declared private fixture produced by
// the existing Python local credential owner. The issuer is disposable fixture
// setup; the test establishes no genuine enrollment, installation or SQL right.
func TestMessagePythonCustodyComponent(t *testing.T) {
	path := os.Getenv("AEP_CASE_MESSAGE_CREDENTIAL_FIXTURE")
	if path == "" {
		t.Skip("requires declared Python local-custody fixture")
	}
	raw, e := os.ReadFile(path)
	if e != nil {
		t.Fatal(e)
	}
	var fixtureInput struct {
		Original OriginalFiles
		Input    MessageInput
	}
	if e = json.Unmarshal(raw, &fixtureInput); e != nil {
		t.Fatal(e)
	}
	f := newMessageFixture(t, nil)
	f.server.Close()
	trust, e := os.ReadFile(fixtureInput.Original.IssuerCA.Path)
	if e != nil {
		t.Fatal(e)
	}
	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM(trust) {
		t.Fatal("fixture issuer missing")
	}
	server := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		f.calls.Add(1)
		if r.TLS == nil || len(r.TLS.VerifiedChains) == 0 || r.URL.Path != "/internal/v1/cases/"+fixtureInput.Input.CaseID+"/messages/commit" {
			t.Error("Python credential not used on fixed TLS route")
		}
		body, _ := io.ReadAll(r.Body)
		want, _ := fixtureInput.Input.request()
		if !bytes.Equal(body, want) {
			t.Error("component request differs")
		}
		respond(w, messageResult(fixtureInput.Input, "applied", 2))
	}))
	server.TLS = f.server.TLS.Clone()
	server.TLS.ClientCAs = pool
	// httptest wraps ConnState with the originating server's closed-state owner;
	// never reuse that wrapper after closing the first fixture server.
	server.Config.ConnState = func(_ net.Conn, state http.ConnState) {
		if state == http.StateNew {
			f.connections.Add(1)
			f.active.Add(1)
		}
		if state == http.StateClosed || state == http.StateHijacked {
			f.active.Add(-1)
		}
	}
	server.StartTLS()
	defer server.Close()
	o := fixtureInput.Original
	o.BackendCA = f.original.BackendCA
	o.Endpoint = pin(t, filepath.Join(f.dir, "python-endpoint.json"), canonical(map[string]any{"schema_version": 1, "origin": server.URL, "server_name": "localhost"}))
	f.original = o
	c := f.messageClient(t)
	first, e := messageCall(t, c, fixtureInput.Input)
	if e != nil || first.Status != "applied" {
		t.Fatal("Python custody interoperability", e)
	}
	second, e := messageCall(t, c, fixtureInput.Input)
	if e != nil || second != first || f.calls.Load() != 2 {
		t.Fatal("Python custody replay", e)
	}
	assertMessageReleased(t, f)
}
