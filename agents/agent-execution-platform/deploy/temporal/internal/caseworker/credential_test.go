package caseworker

import (
	"bytes"
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"math/big"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"golang.org/x/sys/unix"
)

type fixture struct {
	original    OriginalFiles
	uid, gid    uint32
	server      *httptest.Server
	calls       atomic.Int32
	connections atomic.Int32
	active      atomic.Int32
	ca          *x509.Certificate
	caKey       *ecdsa.PrivateKey
	dir         string
}

func put(t *testing.T, path string, raw []byte) {
	t.Helper()
	if e := os.WriteFile(path, raw, 0600); e != nil {
		t.Fatal(e)
	}
}
func pin(t *testing.T, path string, raw []byte) PinnedFile {
	t.Helper()
	put(t, path, raw)
	return PinnedFile{path, sha(raw)}
}
func privateKey(t *testing.T) *ecdsa.PrivateKey {
	t.Helper()
	k, e := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if e != nil {
		t.Fatal(e)
	}
	return k
}
func certPEM(t *testing.T, template, parent *x509.Certificate, key *ecdsa.PrivateKey, pub *ecdsa.PublicKey) []byte {
	t.Helper()
	der, e := x509.CreateCertificate(rand.Reader, template, parent, pub, key)
	if e != nil {
		t.Fatal(e)
	}
	return pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der})
}
func keyPEM(t *testing.T, key *ecdsa.PrivateKey) []byte {
	t.Helper()
	der, e := x509.MarshalPKCS8PrivateKey(key)
	if e != nil {
		t.Fatal(e)
	}
	return pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: der})
}
func newFixture(t *testing.T, handler http.HandlerFunc) *fixture {
	return newPurposeFixture(t, handler, initialPurpose)
}
func newPurposeFixture(t *testing.T, handler http.HandlerFunc, purpose credentialPurpose) *fixture {
	t.Helper()
	dir, e := filepath.EvalSymlinks(t.TempDir())
	if e != nil {
		t.Fatal(e)
	}
	if e = os.Chmod(dir, 0700); e != nil {
		t.Fatal(e)
	}
	f := &fixture{dir: dir, uid: uint32(os.Geteuid()), gid: uint32(os.Getegid()), caKey: privateKey(t)}
	now := time.Now().UTC().Truncate(time.Second)
	ca := &x509.Certificate{SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: "disposable initial activity fixture CA"}, NotBefore: now.Add(-time.Minute), NotAfter: now.Add(2 * time.Hour), BasicConstraintsValid: true, IsCA: true, KeyUsage: x509.KeyUsageCertSign | x509.KeyUsageCRLSign}
	caPEM := certPEM(t, ca, ca, f.caKey, &f.caKey.PublicKey)
	parsed, _ := certificates(caPEM)
	f.ca = parsed[0]
	clientKey := privateKey(t)
	leaf := &x509.Certificate{SerialNumber: big.NewInt(2), Subject: pkix.Name{CommonName: "aep-case-worker"}, NotBefore: now.Add(-time.Minute), NotAfter: now.Add(2 * time.Hour), BasicConstraintsValid: true, KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth}}
	chain := certPEM(t, leaf, f.ca, f.caKey, &clientKey.PublicKey)
	chainParsed, _ := certificates(chain)
	csrDER, e := x509.CreateCertificateRequest(rand.Reader, &x509.CertificateRequest{Subject: pkix.Name{CommonName: "aep-case-worker"}}, clientKey)
	if e != nil {
		t.Fatal(e)
	}
	csr := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE REQUEST", Bytes: csrDER})
	spki, _ := x509.MarshalPKIXPublicKey(&clientKey.PublicKey)
	en := map[string]any{"schema_version": 1, "expected_revision": 0, "command_id": "enroll-command", "registration_id": "worker-registration", "deployment_id": "fixture-deployment", "environment_id": "fixture-environment", "tenant_id": "tenant", "application_project_id": "project", "cluster_binding": "cluster", "temporal_namespace": "default-test-namespace", "worker_deployment_name": "case-workers", "worker_build_id": "build", "recovery_generation": "recovery", "service_role": "asa-case-worker", "audience": "asa-case-application", "operation": ActivityName, "release_manifest_digest": strings.Repeat("1", 64), "configuration_digest": strings.Repeat("2", 64), "expires_at": now.Add(time.Hour).Format("2006-01-02T15:04:05Z"), "namespace": map[string]any{"name": "aep", "uid": "namespace-uid"}, "deployment": map[string]any{"name": "worker", "uid": "deployment-uid"}, "replica_set": map[string]any{"name": "worker-rs", "uid": "replicaset-uid"}, "pod": map[string]any{"name": "worker-pod", "uid": "pod-uid", "container_name": "worker", "service_account_name": "worker", "image": "example.invalid/worker@sha256:" + strings.Repeat("3", 64)}}
	f.original = OriginalFiles{BackendCA: pin(t, filepath.Join(dir, "backend-ca.pem"), caPEM), IssuerCA: pin(t, filepath.Join(dir, "issuer-ca.pem"), caPEM), Enrollment: pin(t, filepath.Join(dir, "enrollment.json"), canonical(en)), CredentialDirectory: filepath.Join(dir, "private"), PodUID: "pod-uid"}
	if purpose == messagePurpose {
		en["operation"] = messageOperation
		f.original.Enrollment = pin(t, f.original.Enrollment.Path, canonical(en))
		f.original.CredentialDirectory = filepath.Join(dir, "private-commit-case-message")
	}
	if purpose == loaderPurpose {
		en["operation"] = loaderOperation
		f.original.Enrollment = pin(t, f.original.Enrollment.Path, canonical(en))
		f.original.CredentialDirectory = filepath.Join(dir, "private-load-case-commands")
	}
	for _, p := range []string{f.original.CredentialDirectory, filepath.Join(f.original.CredentialDirectory, "prepared"), filepath.Join(f.original.CredentialDirectory, "installed")} {
		if e = os.Mkdir(p, 0700); e != nil {
			t.Fatal(e)
		}
	}
	put(t, filepath.Join(f.original.CredentialDirectory, ".lock"), nil)
	prepared := map[string]any{"schema_version": 1, "operation": "prepare", "registration_id": en["registration_id"], "pod_uid": "pod-uid", "enrollment_digest": sha(canonical(en)), "issuer_trust_digest": chainDigest(parsed), "expires_at": en["expires_at"]}
	if purpose != initialPurpose {
		prepared["credential_purpose"] = purpose.operation()
	}
	response := map[string]any{}
	for k, v := range prepared {
		if k != "issuer_trust_digest" {
			response[k] = v
		}
	}
	response["request_digest"] = sha(canonical(prepared))
	response["csr_sha256"] = sha(csrDER)
	response["spki_sha256"] = sha(spki)
	response["csr_pem"] = string(csr)
	for path, raw := range map[string][]byte{"key.pem": keyPEM(t, clientKey), "csr.pem": csr, "request.json": canonical(prepared), "response.json": canonical(response)} {
		put(t, filepath.Join(f.original.CredentialDirectory, "prepared", path), raw)
	}
	prepared["operation"] = "install"
	prepared["csr_sha256"] = sha(csrDER)
	prepared["certificate_chain_digest"] = chainDigest(chainParsed)
	delete(response, "csr_pem")
	response["operation"] = "install"
	response["request_digest"] = sha(canonical(prepared))
	response["certificate_sha256"] = sha(chainParsed[0].Raw)
	response["certificate_chain_digest"] = chainDigest(chainParsed)
	delete(prepared, "certificate_chain_digest")
	prepared["certificate_chain_pem"] = string(chain)
	for path, raw := range map[string][]byte{"chain.pem": chain, "request.json": canonical(prepared), "response.json": canonical(response)} {
		put(t, filepath.Join(f.original.CredentialDirectory, "installed", path), raw)
	}
	serverKey := privateKey(t)
	serverTemplate := &x509.Certificate{SerialNumber: big.NewInt(3), Subject: pkix.Name{CommonName: "localhost"}, DNSNames: []string{"localhost"}, NotBefore: now.Add(-time.Minute), NotAfter: now.Add(2 * time.Hour), BasicConstraintsValid: true, KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth}}
	serverCert, e := tls.X509KeyPair(certPEM(t, serverTemplate, f.ca, f.caKey, &serverKey.PublicKey), keyPEM(t, serverKey))
	if e != nil {
		t.Fatal(e)
	}
	pool := x509.NewCertPool()
	pool.AddCert(f.ca)
	f.server = httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		f.calls.Add(1)
		if handler != nil {
			handler(w, r)
		} else {
			respond(w, applied())
		}
	}))
	f.server.TLS = &tls.Config{MinVersion: tls.VersionTLS12, Certificates: []tls.Certificate{serverCert}, ClientAuth: tls.RequireAndVerifyClientCert, ClientCAs: pool, NextProtos: []string{"http/1.1"}}
	f.server.Config.ConnState = func(_ net.Conn, state http.ConnState) {
		if state == http.StateNew {
			f.connections.Add(1)
			f.active.Add(1)
		}
		if state == http.StateClosed || state == http.StateHijacked {
			f.active.Add(-1)
		}
	}
	f.server.StartTLS()
	t.Cleanup(f.server.Close)
	f.original.Endpoint = pin(t, filepath.Join(dir, "endpoint.json"), canonical(map[string]any{"schema_version": 1, "origin": f.server.URL, "server_name": "localhost"}))
	return f
}
func (f *fixture) client(t *testing.T) *PrivateClient {
	t.Helper()
	c, e := newPrivateClient(f.original, f.uid, f.gid)
	if e != nil {
		t.Fatal("fixture reader rejected:", e)
	}
	return c
}
func mutateJSON(t *testing.T, path string, change func(map[string]any)) {
	t.Helper()
	raw, e := os.ReadFile(path)
	if e != nil {
		t.Fatal(e)
	}
	m, e := object(raw, 100000)
	if e != nil {
		t.Fatal(e)
	}
	change(m)
	put(t, path, canonical(m))
}
func TestCredentialCorrespondence(t *testing.T) {
	f := newFixture(t, nil)
	s, en, e := loadCredential(f.original, f.uid, f.gid, f.uid, f.gid)
	if e != nil {
		t.Fatal(e)
	}
	defer s.close()
	if en["registration_id"] != "worker-registration" || !s.unchanged() {
		t.Fatal("bad original correspondence")
	}
	if _, e = NewPrivateClient(f.original); os.Geteuid() != 65532 && e == nil {
		t.Fatal("wrong production owner accepted")
	}
}
func TestCredentialRefusals(t *testing.T) {
	cases := map[string]func(*testing.T, *fixture){
		"pod":            func(t *testing.T, f *fixture) { f.original.PodUID = "other" },
		"enrollment-pin": func(t *testing.T, f *fixture) { f.original.Enrollment.SHA256 = strings.Repeat("0", 64) },
		"issuer-pin":     func(t *testing.T, f *fixture) { f.original.IssuerCA.SHA256 = strings.Repeat("0", 64) },
		"permissions": func(t *testing.T, f *fixture) {
			_ = os.Chmod(filepath.Join(f.original.CredentialDirectory, "prepared/key.pem"), 0640)
		},
		"directory-mode": func(t *testing.T, f *fixture) {
			_ = os.Chmod(filepath.Join(f.original.CredentialDirectory, "installed"), 0755)
		},
		"extra-file": func(t *testing.T, f *fixture) {
			put(t, filepath.Join(f.original.CredentialDirectory, "installed/extra"), []byte("x"))
		},
		"symlink": func(t *testing.T, f *fixture) {
			p := filepath.Join(f.original.CredentialDirectory, "prepared/key.pem")
			_ = os.Rename(p, p+".original")
			_ = os.Symlink(p+".original", p)
		},
		"hard-link": func(t *testing.T, f *fixture) {
			p := filepath.Join(f.original.CredentialDirectory, "prepared/key.pem")
			_ = os.Link(p, filepath.Join(f.dir, "hardlink"))
		},
		"wrong-key": func(t *testing.T, f *fixture) {
			put(t, filepath.Join(f.original.CredentialDirectory, "prepared/key.pem"), keyPEM(t, privateKey(t)))
		},
		"oversize": func(t *testing.T, f *fixture) {
			put(t, filepath.Join(f.original.CredentialDirectory, "prepared/csr.pem"), bytes.Repeat([]byte("x"), 16385))
		},
		"duplicate": func(t *testing.T, f *fixture) {
			p := filepath.Join(f.original.CredentialDirectory, "prepared/request.json")
			raw, _ := os.ReadFile(p)
			put(t, p, append([]byte(`{"schema_version":1,`), raw[1:]...))
		},
	}
	for _, path := range []string{"prepared/request.json", "prepared/response.json", "installed/request.json", "installed/response.json"} {
		for _, field := range []string{"pod_uid", "enrollment_digest", "expires_at", "request_digest", "csr_sha256", "spki_sha256", "certificate_sha256", "certificate_chain_digest"} {
			path, field := path, field
			cases[path+"/"+field] = func(t *testing.T, f *fixture) {
				mutateJSON(t, filepath.Join(f.original.CredentialDirectory, path), func(m map[string]any) { m[field] = "different" })
			}
		}
	}
	for name, change := range cases {
		t.Run(name, func(t *testing.T) {
			f := newFixture(t, nil)
			change(t, f)
			s, _, e := loadCredential(f.original, f.uid, f.gid, f.uid, f.gid)
			if s != nil {
				s.close()
			}
			if e == nil {
				t.Fatal("accepted invalid credential")
			}
			if f.calls.Load() != 0 {
				t.Fatal("credential read sent traffic")
			}
		})
	}
}
func TestCredentialReplacementAndExpiry(t *testing.T) {
	f := newFixture(t, nil)
	s, _, e := loadCredential(f.original, f.uid, f.gid, f.uid, f.gid)
	if e != nil {
		t.Fatal(e)
	}
	defer s.close()
	path := filepath.Join(f.original.CredentialDirectory, "installed/response.json")
	raw, _ := os.ReadFile(path)
	put(t, path+".new", raw)
	if e = os.Rename(path+".new", path); e != nil {
		t.Fatal(e)
	}
	if s.unchanged() {
		t.Fatal("same-byte replacement accepted")
	}
	s.expires = time.Now().Add(-time.Second)
	if s.unchanged() {
		t.Fatal("expired snapshot accepted")
	}
}

// Fixture-only owner selection; product construction fixes worker 65532 and root trust.
func newPrivateClient(original OriginalFiles, uid, gid uint32) (*PrivateClient, error) {
	return openPrivateClient(original, uid, gid, uid, gid)
}

func TestCredentialCustodyLockAndTrust(t *testing.T) {
	for _, kind := range []string{"trust-write", "ancestor-symlink", "lock-replaced", "directory-replaced", "lock-held", "lock-content"} {
		t.Run(kind, func(t *testing.T) {
			f := newFixture(t, nil)
			if kind == "lock-content" {
				put(t, filepath.Join(f.original.CredentialDirectory, ".lock"), []byte("invalid"))
				if s, _, e := loadCredential(f.original, f.uid, f.gid, f.uid, f.gid); e == nil {
					s.close()
					t.Fatal("nonempty lock accepted")
				}
				return
			}
			if kind == "trust-write" {
				_ = os.Chmod(f.original.IssuerCA.Path, 0666)
				if s, _, e := loadCredential(f.original, f.uid, f.gid, f.uid, f.gid); e == nil {
					s.close()
					t.Fatal("writable trust accepted")
				}
				return
			}
			if kind == "ancestor-symlink" {
				alias := filepath.Join(f.dir, "alias")
				if e := os.Symlink(f.original.CredentialDirectory, alias); e != nil {
					t.Fatal(e)
				}
				f.original.CredentialDirectory = alias
				if s, _, e := loadCredential(f.original, f.uid, f.gid, f.uid, f.gid); e == nil {
					s.close()
					t.Fatal("ancestor symlink accepted")
				}
				return
			}
			if kind == "lock-held" {
				lock, e := os.OpenFile(filepath.Join(f.original.CredentialDirectory, ".lock"), os.O_RDWR, 0)
				if e != nil {
					t.Fatal(e)
				}
				defer lock.Close()
				if e = unix.Flock(int(lock.Fd()), unix.LOCK_EX|unix.LOCK_NB); e != nil {
					t.Fatal(e)
				}
				defer unix.Flock(int(lock.Fd()), unix.LOCK_UN)
				if s, _, e := loadCredential(f.original, f.uid, f.gid, f.uid, f.gid); e == nil {
					s.close()
					t.Fatal("writer lock ignored")
				}
				return
			}
			s, _, e := loadCredential(f.original, f.uid, f.gid, f.uid, f.gid)
			if e != nil {
				t.Fatal(e)
			}
			defer s.close()
			if kind == "lock-replaced" {
				p := filepath.Join(f.original.CredentialDirectory, ".lock")
				put(t, p+".new", nil)
				if e = os.Rename(p+".new", p); e != nil {
					t.Fatal(e)
				}
			} else {
				_ = os.Chmod(filepath.Join(f.original.CredentialDirectory, "installed"), 0755)
			}
			if s.unchanged() {
				t.Fatal("changed custody accepted")
			}
		})
	}
}
func setExpiry(t *testing.T, f *fixture, expiry time.Time) {
	t.Helper()
	value := expiry.UTC().Truncate(time.Second).Format("2006-01-02T15:04:05Z")
	mutateJSON(t, f.original.Enrollment.Path, func(m map[string]any) { m["expires_at"] = value })
	raw, _ := os.ReadFile(f.original.Enrollment.Path)
	f.original.Enrollment.SHA256 = sha(raw)
	en, _ := object(raw, 8192)
	for _, dir := range []string{"prepared", "installed"} {
		p := filepath.Join(f.original.CredentialDirectory, dir, "request.json")
		mutateJSON(t, p, func(m map[string]any) { m["expires_at"] = value; m["enrollment_digest"] = sha(canonical(en)) })
		raw, _ := os.ReadFile(p)
		request, _ := object(raw, 98304)
		if dir == "installed" {
			cs, _ := certificates([]byte(scalar(request, "certificate_chain_pem")))
			delete(request, "certificate_chain_pem")
			request["certificate_chain_digest"] = chainDigest(cs)
		}
		mutateJSON(t, filepath.Join(f.original.CredentialDirectory, dir, "response.json"), func(m map[string]any) {
			m["expires_at"] = value
			m["enrollment_digest"] = sha(canonical(en))
			m["request_digest"] = sha(canonical(request))
		})
	}
}
func TestConsistentExpiredAndOverlongCredential(t *testing.T) {
	for _, duration := range []time.Duration{-time.Second, 25 * time.Hour} {
		t.Run(duration.String(), func(t *testing.T) {
			f := newFixture(t, nil)
			setExpiry(t, f, time.Now().Add(duration))
			if s, _, e := loadCredential(f.original, f.uid, f.gid, f.uid, f.gid); e == nil {
				s.close()
				t.Fatal("invalid credential lifetime accepted")
			}
		})
	}
}

func TestCertificatesRequireNonemptyPEM(t *testing.T) {
	for _, test := range []struct {
		name string
		raw  []byte
	}{
		{"empty", nil},
		{"spaces", []byte("   ")},
		{"line-whitespace", []byte("\r\n\t ")},
		{"unicode-whitespace", []byte("\u2003\u00a0")},
		{"malformed", []byte("-----BEGIN CERTIFICATE-----\nnot-base64\n-----END CERTIFICATE-----\n")},
		{"invalid-DER", pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: []byte("not a DER certificate")})},
	} {
		t.Run(test.name, func(t *testing.T) {
			chain, err := certificates(test.raw)
			if err == nil || len(chain) != 0 {
				t.Fatalf("invalid certificate input accepted: count=%d error=%v", len(chain), err)
			}
		})
	}
	t.Run("valid-chain", func(t *testing.T) {
		f := newFixture(t, nil)
		raw, err := os.ReadFile(filepath.Join(f.original.CredentialDirectory, "installed/chain.pem"))
		if err != nil {
			t.Fatal(err)
		}
		// The existing protocol permits surrounding whitespace on a nonempty chain.
		raw = append(append([]byte(" \t\n"), raw...), []byte("\r\n ")...)
		chain, err := certificates(raw)
		if err != nil || len(chain) != 1 {
			t.Fatal("valid chain rejected", err)
		}
	})
}

// Inspect descriptor ownership by device/inode, not the process-wide descriptor
// count: unrelated runtime sockets and test goroutines are outside this oracle.
func ownedCustodyDescriptors(t *testing.T, directory string) []int {
	t.Helper()
	owned := map[[2]uint64]bool{}
	for _, name := range []string{".", ".lock", "prepared", "installed", "prepared/key.pem", "prepared/csr.pem", "prepared/request.json", "prepared/response.json", "installed/chain.pem", "installed/request.json", "installed/response.json"} {
		var info unix.Stat_t
		if err := unix.Stat(filepath.Join(directory, name), &info); err != nil {
			t.Fatal(err)
		}
		owned[[2]uint64{uint64(info.Dev), uint64(info.Ino)}] = true
	}
	// Read names without statting transient descriptors owned by the server or
	// runtime. Fstat below checks only descriptors still present in this sample.
	directoryHandle, err := os.Open("/dev/fd")
	if err != nil {
		t.Fatal("cannot observe fixture descriptors", err)
	}
	defer directoryHandle.Close()
	entries, err := directoryHandle.Readdirnames(-1)
	if err != nil {
		t.Fatal("cannot enumerate fixture descriptors", err)
	}
	var descriptors []int
	for _, entry := range entries {
		fd, err := strconv.Atoi(entry)
		if err != nil {
			continue
		}
		var info unix.Stat_t
		if unix.Fstat(fd, &info) == nil && owned[[2]uint64{uint64(info.Dev), uint64(info.Ino)}] {
			descriptors = append(descriptors, fd)
		}
	}
	return descriptors
}

func TestCredentialPEMRefusalReleasesCustody(t *testing.T) {
	for _, location := range []string{"installed-chain", "issuer-trust", "backend-trust"} {
		for _, test := range []struct {
			name string
			raw  []byte
		}{
			{"empty", nil},
			{"spaces", []byte("   ")},
			{"line-whitespace", []byte("\r\n\t ")},
			{"unicode-whitespace", []byte("\u2003\u00a0")},
			{"malformed", []byte("-----BEGIN CERTIFICATE-----\ninvalid\n-----END CERTIFICATE-----\n")},
		} {
			t.Run(location+"/"+test.name, func(t *testing.T) {
				f := newFixture(t, nil)
				c := f.client(t)
				switch location {
				case "installed-chain":
					put(t, filepath.Join(f.original.CredentialDirectory, "installed/chain.pem"), test.raw)
					// Preserve the exact existing install-request/chain byte correspondence so
					// the original parser reaches the reported empty-chain boundary.
					mutateJSON(t, filepath.Join(f.original.CredentialDirectory, "installed/request.json"), func(m map[string]any) { m["certificate_chain_pem"] = string(test.raw) })
				case "issuer-trust":
					f.original.IssuerCA = pin(t, f.original.IssuerCA.Path, test.raw)
				case "backend-trust":
					f.original.BackendCA = pin(t, f.original.BackendCA.Path, test.raw)
				}
				c.original = f.original // Explicit fixture original pins, before the trial.
				if before := ownedCustodyDescriptors(t, f.original.CredentialDirectory); len(before) != 0 {
					t.Fatalf("fixture began with owned descriptors: %v", before)
				}
				in := input()
				body, err := in.request()
				if err != nil {
					t.Fatal(err)
				}
				var result CommandReceipt
				var failure error
				var panicked any
				func() {
					defer func() { panicked = recover() }()
					result, failure = c.commit(context.Background(), in, body)
				}()
				if panicked != nil {
					t.Errorf("credential refusal panicked: %v", panicked)
				}
				if failure == nil || result.Status != "" {
					t.Errorf("invalid credential did not return refusal: status=%q error=%v", result.Status, failure)
				}
				if count := f.calls.Load(); count != 0 {
					t.Errorf("invalid credential sent %d requests", count)
				}
				if count := f.connections.Load(); count != 0 {
					t.Errorf("invalid credential opened %d connections", count)
				}
				// These assertions run before fixture cleanup or any forced GC. A panic
				// recovered by the SDK cannot rely on finalizers to release file custody.
				if leaked := ownedCustodyDescriptors(t, f.original.CredentialDirectory); len(leaked) != 0 {
					t.Errorf("credential custody descriptors remain open: %v", leaked)
				}
				probe, err := os.OpenFile(filepath.Join(f.original.CredentialDirectory, ".lock"), os.O_RDWR, 0)
				if err != nil {
					t.Fatal(err)
				}
				defer probe.Close()
				if err = unix.Flock(int(probe.Fd()), unix.LOCK_EX|unix.LOCK_NB); err != nil {
					t.Errorf("credential custody lock remains held: %v", err)
				} else if err = unix.Flock(int(probe.Fd()), unix.LOCK_UN); err != nil {
					t.Error(err)
				}
			})
		}
	}
}
