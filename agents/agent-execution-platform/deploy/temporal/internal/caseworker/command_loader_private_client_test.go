package caseworker

import (
	"bytes"
	"context"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

func newLoaderFixture(t *testing.T, handler http.HandlerFunc) *fixture {
	t.Helper()
	if handler == nil {
		handler = func(w http.ResponseWriter, r *http.Request) { respond(w, loaderResult(loaderInput(), 2, 2)) }
	}
	return newPurposeFixture(t, handler, loaderPurpose)
}
func (f *fixture) loaderClient(t *testing.T) *CommandLoaderPrivateClient {
	t.Helper()
	c, e := openCommandLoaderPrivateClient(f.original, f.uid, f.gid, f.uid, f.gid)
	if e != nil {
		t.Fatal("loader original", e)
	}
	return c
}
func TestLoaderMTLSExactRequestAndLargeResponse(t *testing.T) {
	f := newLoaderFixture(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || r.URL.Path != "/internal/v1/cases/case-1/commands/load" || r.URL.RawQuery != "" || r.TLS == nil || len(r.TLS.VerifiedChains) == 0 || r.Header.Get("User-Agent") != "aep-case-command-loader/1" || !r.Close || len(r.TransferEncoding) != 0 {
			t.Error("transport contract")
		}
		for _, k := range []string{"Authorization", "Cookie", "X-Forwarded-For", "Accept-Encoding"} {
			if r.Header.Get(k) != "" {
				t.Error("ambient header")
			}
		}
		raw, _ := io.ReadAll(r.Body)
		want, _ := loaderInput().request()
		if !bytes.Equal(raw, want) {
			t.Error("request changed")
		}
		respond(w, loaderResult(loaderInput(), 100, 101))
	})
	t.Setenv("HTTPS_PROXY", "http://127.0.0.1:1")
	b, e := f.loaderClient(t).load(context.Background(), loaderInput())
	if e != nil || len(b.Commands) != 100 || f.calls.Load() != 1 {
		t.Fatal("large response", e)
	}
	assertMessageReleased(t, f)
}
func TestLoaderPurposeBoundInEveryOriginal(t *testing.T) {
	for _, path := range []string{"prepared/request.json", "prepared/response.json", "installed/request.json", "installed/response.json"} {
		for _, purpose := range []string{"", ActivityName, messageOperation, "other"} {
			t.Run(path+"/"+purpose, func(t *testing.T) {
				f := newLoaderFixture(t, nil)
				c := f.loaderClient(t)
				mutateJSON(t, filepath.Join(f.original.CredentialDirectory, path), func(m map[string]any) {
					if purpose == "" {
						delete(m, "credential_purpose")
					} else {
						m["credential_purpose"] = purpose
					}
				})
				if b, e := c.load(context.Background(), loaderInput()); e == nil || !reflect.DeepEqual(b, CommandBatch{}) {
					t.Fatal("purpose admitted")
				}
				if f.connections.Load() != 0 {
					t.Fatal("invalid original reached network")
				}
				assertMessageReleased(t, f)
			})
		}
	}
	for _, purpose := range []credentialPurpose{initialPurpose, messagePurpose} {
		f := newPurposeFixture(t, nil, purpose)
		if _, e := openCommandLoaderPrivateClient(f.original, f.uid, f.gid, f.uid, f.gid); e == nil {
			t.Fatal("foreign purpose constructor")
		}
		assertMessageReleased(t, f)
	}
	f := newLoaderFixture(t, nil)
	if _, e := newPrivateClient(f.original, f.uid, f.gid); e == nil {
		t.Fatal("loader used as initial")
	}
	if _, e := openMessagePrivateClient(f.original, f.uid, f.gid, f.uid, f.gid); e == nil {
		t.Fatal("loader used as message")
	}
	if _, e := NewCommandLoaderPrivateClient(f.original); os.Geteuid() != 65532 && e == nil {
		t.Fatal("production owner changed")
	}
	old := f.original.CredentialDirectory
	f.original.CredentialDirectory = filepath.Join(f.dir, "private")
	if e := os.Rename(old, f.original.CredentialDirectory); e != nil {
		t.Fatal(e)
	}
	if _, e := openCommandLoaderPrivateClient(f.original, f.uid, f.gid, f.uid, f.gid); e == nil {
		t.Fatal("wrong custody name")
	}
	assertMessageReleased(t, f)
}
func TestLoaderOriginalReloadAndHeldSnapshot(t *testing.T) {
	for _, kind := range []string{"tenant", "project", "namespace", "pin", "pod", "expired", "permissions", "changed-key", "changed-enrollment", "response-build", "response-recovery"} {
		t.Run(kind, func(t *testing.T) {
			var f *fixture
			f = newLoaderFixture(t, func(w http.ResponseWriter, r *http.Request) {
				m := loaderResult(loaderInput(), 2, 2)
				switch kind {
				case "changed-key":
					put(t, filepath.Join(f.original.CredentialDirectory, "prepared/key.pem"), keyPEM(t, privateKey(t)))
				case "changed-enrollment":
					mutateJSON(t, f.original.Enrollment.Path, func(m map[string]any) { m["worker_build_id"] = "other" })
				case "response-build":
					m["worker_build_id"] = "other"
				case "response-recovery":
					m["recovery_generation"] = "other"
				}
				respond(w, m)
			})
			c := f.loaderClient(t)
			in := loaderInput()
			switch kind {
			case "tenant":
				in.TenantID = "other"
			case "project":
				in.ApplicationProjectID = "other"
			case "namespace":
				in.TemporalNamespace = "other"
			case "pin":
				c.client.original.Enrollment.SHA256 = strings.Repeat("0", 64)
			case "pod":
				c.client.original.PodUID = "other"
			case "expired":
				setExpiry(t, f, time.Now().Add(-time.Second))
			case "permissions":
				if e := os.Chmod(filepath.Join(f.original.CredentialDirectory, "prepared/key.pem"), 0640); e != nil {
					t.Fatal(e)
				}
			}
			if b, e := c.load(context.Background(), in); e == nil || !reflect.DeepEqual(b, CommandBatch{}) {
				t.Fatal("changed original/response admitted")
			}
			assertMessageReleased(t, f)
		})
	}
}
func TestLoaderCancellationAndExpiryJoin(t *testing.T) {
	for _, kind := range []string{"before", "during", "expiry", "parent-deadline"} {
		t.Run(kind, func(t *testing.T) {
			started, ended := make(chan struct{}), make(chan struct{})
			f := newLoaderFixture(t, func(w http.ResponseWriter, r *http.Request) {
				_, _ = io.Copy(io.Discard, r.Body)
				close(started)
				<-r.Context().Done()
				close(ended)
			})
			if kind == "expiry" {
				setExpiry(t, f, time.Now().Add(2*time.Second))
			}
			c := f.loaderClient(t)
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			if kind == "parent-deadline" {
				ctx, cancel = context.WithTimeout(ctx, 200*time.Millisecond)
				defer cancel()
			}
			if kind == "before" {
				cancel()
			}
			done := make(chan error, 1)
			go func() {
				b, e := c.load(ctx, loaderInput())
				if !reflect.DeepEqual(b, CommandBatch{}) {
					t.Error("failed batch")
				}
				done <- e
			}()
			if kind == "during" {
				select {
				case <-started:
					cancel()
				case <-time.After(time.Second):
					cancel()
					t.Error("not reached")
				}
			}
			select {
			case e := <-done:
				if e == nil {
					t.Error("missing error")
				}
			case <-time.After(4 * time.Second):
				cancel()
				<-done
				t.Fatal("unjoined client")
			}
			if kind != "before" {
				select {
				case <-ended:
				case <-time.After(time.Second):
					t.Fatal("server remains")
				}
			} else if f.calls.Load() != 0 {
				t.Fatal("cancel sent traffic")
			}
			assertMessageReleased(t, f)
		})
	}
}
func TestLoaderLostReplyDoesNotRetryOrInventEmptyPage(t *testing.T) {
	f := newLoaderFixture(t, func(w http.ResponseWriter, r *http.Request) {
		conn, _, e := w.(http.Hijacker).Hijack()
		if e != nil {
			t.Error(e)
			return
		}
		_ = conn.Close()
	})
	b, e := f.loaderClient(t).load(context.Background(), loaderInput())
	if e == nil || !reflect.DeepEqual(b, CommandBatch{}) || f.calls.Load() != 1 {
		t.Fatal("lost reply became page/retry")
	}
	assertMessageReleased(t, f)
}
