package caseworker

import (
	"bytes"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"encoding/pem"
	"io"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"strings"
	"time"

	"golang.org/x/sys/unix"
)

// PinnedFile names an original protected installation input. Its digest is an
// expectation from the original owner, not an authority assertion by this reader.
type PinnedFile struct {
	Path   string
	SHA256 string
}

// OriginalFiles is supplied outside workflow history by the installation owner.
// Endpoint is a protected closed object with schema_version, origin, server_name.
// BackendCA and IssuerCA are separate exact root-owned PEM originals (no
// group/world writes). Endpoint and Enrollment are owned by UID/GID 65532,0600.
// Custody directories are 0700 and singly linked regular files are 0600.
// Enrollment is the existing WorkerInputs document. This reader never creates,
// renews or enrolls credentials.
// Runtime mounting and the producer of Endpoint remain separate integration work.
type OriginalFiles struct {
	Endpoint            PinnedFile
	BackendCA           PinnedFile
	IssuerCA            PinnedFile
	Enrollment          PinnedFile
	CredentialDirectory string
	PodUID              string
}

type fileRecord struct {
	raw      []byte
	info     os.FileInfo
	uid, gid uint32
	mode     os.FileMode
}
type credentialSnapshot struct {
	enrolled    map[string]any
	certificate tls.Certificate
	roots       *x509.CertPool
	expires     time.Time
	files       map[string]fileRecord
	uid, gid    uint32
	lock        *os.File
	custody     map[string]os.FileInfo
}

func (s *credentialSnapshot) close() {
	if s.lock != nil {
		_ = unix.Flock(int(s.lock.Fd()), unix.LOCK_UN)
		_ = s.lock.Close()
		s.lock = nil
	}
}
func (s *credentialSnapshot) unchanged() bool {
	if !time.Now().Before(s.expires) {
		return false
	}
	for path, original := range s.custody {
		f, e := secureOpen(path)
		if e != nil {
			return false
		}
		directory := original.IsDir()
		mode := os.FileMode(0600)
		if directory {
			mode = 0700
		}
		current, e := metadata(f, s.uid, s.gid, mode, directory)
		_ = f.Close()
		if e != nil || !sameFile(original, current) {
			return false
		}
	}
	for path, original := range s.files {
		current, e := secureRead(path, len(original.raw)+1, original.uid, original.gid, original.mode)
		if e != nil || !sameFile(original.info, current.info) || !bytes.Equal(original.raw, current.raw) {
			return false
		}
	}
	// Protected-file reads can cross the effective deadline. A scan is current
	// only if it finishes before the same original expiry; never renew it.
	return time.Now().Before(s.expires)
}
func sameFile(a, b os.FileInfo) bool {
	return os.SameFile(a, b) && a.Size() == b.Size() && a.Mode() == b.Mode() && a.ModTime() == b.ModTime()
}

// Open each path component relative to an already-open directory. This forbids
// symlinks even in ancestors and makes FIFO/device opens nonblocking.
func secureOpen(path string) (*os.File, error) {
	if !filepath.IsAbs(path) || filepath.Clean(path) != path || path == "/" {
		return nil, invalid
	}
	dir, e := unix.Open("/", unix.O_RDONLY|unix.O_DIRECTORY|unix.O_CLOEXEC, 0)
	if e != nil {
		return nil, invalid
	}
	parts := strings.Split(strings.TrimPrefix(path, "/"), "/")
	for _, part := range parts[:len(parts)-1] {
		next, e := unix.Openat(dir, part, unix.O_RDONLY|unix.O_DIRECTORY|unix.O_NOFOLLOW|unix.O_CLOEXEC, 0)
		_ = unix.Close(dir)
		if e != nil {
			return nil, invalid
		}
		dir = next
	}
	fd, e := unix.Openat(dir, parts[len(parts)-1], unix.O_RDONLY|unix.O_NOFOLLOW|unix.O_NONBLOCK|unix.O_CLOEXEC, 0)
	_ = unix.Close(dir)
	if e != nil {
		return nil, invalid
	}
	return os.NewFile(uintptr(fd), "protected-worker-input"), nil
}
func metadata(f *os.File, uid, gid uint32, mode os.FileMode, directory bool) (os.FileInfo, error) {
	st, e := f.Stat()
	var u unix.Stat_t
	if e != nil || unix.Fstat(int(f.Fd()), &u) != nil || u.Uid != uid || u.Gid != gid || (mode != 0 && st.Mode().Perm() != mode) || (mode == 0 && st.Mode().Perm()&0022 != 0) || st.Mode()&(os.ModeSetuid|os.ModeSetgid|os.ModeSticky) != 0 {
		return nil, invalid
	}
	if directory {
		if !st.IsDir() {
			return nil, invalid
		}
	} else if !st.Mode().IsRegular() || u.Nlink != 1 {
		return nil, invalid
	}
	return st, nil
}
func secureRead(path string, limit int, uid, gid uint32, mode os.FileMode) (fileRecord, error) {
	f, e := secureOpen(path)
	if e != nil {
		return fileRecord{}, invalid
	}
	defer f.Close()
	before, e := metadata(f, uid, gid, mode, false)
	if e != nil || before.Size() < 1 || before.Size() > int64(limit) {
		return fileRecord{}, invalid
	}
	raw, e := io.ReadAll(io.LimitReader(f, int64(limit+1)))
	after, se := f.Stat()
	if e != nil || se != nil || len(raw) > limit || !sameFile(before, after) {
		return fileRecord{}, invalid
	}
	again, e := secureOpen(path)
	if e != nil {
		return fileRecord{}, invalid
	}
	defer again.Close()
	now, e := metadata(again, uid, gid, mode, false)
	if e != nil || !sameFile(before, now) {
		return fileRecord{}, invalid
	}
	return fileRecord{raw: raw, info: before, uid: uid, gid: gid, mode: mode}, nil
}
func checkDirectory(path string, uid, gid uint32, names string) error {
	f, e := secureOpen(path)
	if e != nil {
		return invalid
	}
	defer f.Close()
	if _, e = metadata(f, uid, gid, 0700, true); e != nil {
		return invalid
	}
	entries, e := f.ReadDir(-1)
	if e != nil {
		return invalid
	}
	want := map[string]bool{}
	for _, n := range strings.Fields(names) {
		want[n] = true
	}
	if len(entries) != len(want) {
		return invalid
	}
	for _, entry := range entries {
		if !want[entry.Name()] {
			return invalid
		}
	}
	return nil
}
func pinned(pin PinnedFile, limit int, uid, gid uint32, mode os.FileMode) (fileRecord, error) {
	if !digestPattern.MatchString(pin.SHA256) {
		return fileRecord{}, invalid
	}
	f, e := secureRead(pin.Path, limit, uid, gid, mode)
	if e != nil || sha(f.raw) != pin.SHA256 {
		return fileRecord{}, invalid
	}
	return f, nil
}
func certificates(raw []byte) ([]*x509.Certificate, error) {
	if len(raw) == 0 || len(raw) > 65536 {
		return nil, invalid
	}
	var result []*x509.Certificate
	seen := map[string]bool{}
	for len(bytes.TrimSpace(raw)) > 0 {
		raw = bytes.TrimSpace(raw)
		if !bytes.HasPrefix(raw, []byte("-----BEGIN CERTIFICATE-----")) {
			return nil, invalid
		}
		block, rest := pem.Decode(raw)
		if block == nil || block.Type != "CERTIFICATE" || len(block.Headers) != 0 {
			return nil, invalid
		}
		c, e := x509.ParseCertificate(block.Bytes)
		if e != nil || seen[sha(c.Raw)] || len(result) >= 8 {
			return nil, invalid
		}
		seen[sha(c.Raw)] = true
		result = append(result, c)
		raw = rest
	}
	if len(result) == 0 {
		return nil, invalid
	}
	return result, nil
}
func chainDigest(cs []*x509.Certificate) string {
	values := make([]any, len(cs))
	for i, c := range cs {
		values[i] = sha(c.Raw)
	}
	return sha(canonical(values))
}
func scalar(m map[string]any, key string) string { s, _ := m[key].(string); return s }
func instant(s string) (time.Time, error) {
	if len(s) != 20 {
		return time.Time{}, invalid
	}
	t, e := time.Parse("2006-01-02T15:04:05Z", s)
	if e != nil || t.Format("2006-01-02T15:04:05Z") != s {
		return time.Time{}, invalid
	}
	return t, nil
}

var identityPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$`)

// Only the two concrete clients select these private profiles. There is no
// caller-supplied purpose, route, custody name or credential fallback.
type credentialPurpose uint8

const (
	initialPurpose credentialPurpose = iota
	messagePurpose
	loaderPurpose
)

func (p credentialPurpose) operation() string {
	switch p {
	case initialPurpose:
		return ActivityName
	case messagePurpose:
		return messageOperation
	case loaderPurpose:
		return loaderOperation
	default:
		return ""
	}
}

func enrollment(raw []byte, podUID string, purpose credentialPurpose) (map[string]any, error) {
	m, e := object(raw, 8192)
	if purpose.operation() == "" || e != nil || !fields(m, "schema_version expected_revision command_id registration_id deployment_id environment_id tenant_id application_project_id cluster_binding temporal_namespace worker_deployment_name worker_build_id recovery_generation service_role audience operation release_manifest_digest configuration_digest expires_at namespace deployment replica_set pod") || !one(m["schema_version"]) || m["expected_revision"] != json.Number("0") || m["service_role"] != "asa-case-worker" || m["audience"] != "asa-case-application" || m["operation"] != purpose.operation() {
		return nil, invalid
	}
	for _, k := range strings.Fields("command_id registration_id deployment_id environment_id tenant_id application_project_id cluster_binding temporal_namespace worker_deployment_name worker_build_id recovery_generation") {
		if !identityPattern.MatchString(scalar(m, k)) {
			return nil, invalid
		}
	}
	for _, k := range []string{"release_manifest_digest", "configuration_digest"} {
		if !digestPattern.MatchString(scalar(m, k)) {
			return nil, invalid
		}
	}
	for _, k := range []string{"namespace", "deployment", "replica_set", "pod"} {
		v, ok := m[k].(map[string]any)
		expected := "name uid"
		if k == "pod" {
			expected += " container_name service_account_name image"
		}
		if !ok || !fields(v, expected) || !identityPattern.MatchString(scalar(v, "uid")) || !dnsName(scalar(v, "name"), k == "namespace") {
			return nil, invalid
		}
		if k == "pod" {
			if v["uid"] != podUID || !dnsName(scalar(v, "container_name"), true) || !dnsName(scalar(v, "service_account_name"), false) || (len(scalar(v, "image")) > 512 || !imagePattern.MatchString(scalar(v, "image"))) {
				return nil, invalid
			}
		}
	}
	if _, e = instant(scalar(m, "expires_at")); e != nil {
		return nil, invalid
	}
	return m, nil
}

var imagePattern = regexp.MustCompile(`^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[1-9][0-9]{0,4})?(?:/[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*)+@sha256:[0-9a-f]{64}$`)
var namePattern = regexp.MustCompile(`^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$`)

func dnsName(s string, label bool) bool {
	max := 253
	if label {
		max = 63
	}
	return len(s) > 0 && len(s) <= max && namePattern.MatchString(s) && (!label || !strings.Contains(s, "."))
}

func loadCredential(o OriginalFiles, uid, gid, trustUID, trustGID uint32) (*credentialSnapshot, map[string]any, error) {
	return loadCredentialFor(o, uid, gid, trustUID, trustGID, initialPurpose)
}

func loadCredentialFor(o OriginalFiles, uid, gid, trustUID, trustGID uint32, purpose credentialPurpose) (*credentialSnapshot, map[string]any, error) {
	s := &credentialSnapshot{files: map[string]fileRecord{}, uid: uid, gid: gid, custody: map[string]os.FileInfo{}}
	fail := func() (*credentialSnapshot, map[string]any, error) { s.close(); return nil, nil, invalid }
	if purpose.operation() == "" || (purpose == messagePurpose && filepath.Base(o.CredentialDirectory) != "private-commit-case-message") || (purpose == loaderPurpose && filepath.Base(o.CredentialDirectory) != "private-load-case-commands") {
		return fail()
	}
	for _, spec := range []struct {
		pin   PinnedFile
		limit int
	}{{o.Endpoint, 4096}, {o.BackendCA, 65536}, {o.IssuerCA, 65536}, {o.Enrollment, 8192}} {
		ownerUID, ownerGID, mode := uid, gid, os.FileMode(0600)
		if spec.pin == o.BackendCA || spec.pin == o.IssuerCA {
			ownerUID, ownerGID, mode = trustUID, trustGID, 0
		}
		f, e := pinned(spec.pin, spec.limit, ownerUID, ownerGID, mode)
		if e != nil {
			return fail()
		}
		s.files[spec.pin.Path] = f
	}
	en, e := enrollment(s.files[o.Enrollment.Path].raw, o.PodUID, purpose)
	if e != nil {
		return fail()
	}
	if checkDirectory(o.CredentialDirectory, uid, gid, ".lock prepared installed") != nil {
		return fail()
	}
	lock, e := secureOpen(filepath.Join(o.CredentialDirectory, ".lock"))
	if e != nil {
		return fail()
	}
	s.lock = lock
	lockInfo, e := lock.Stat()
	if e != nil || lockInfo.Size() != 0 {
		return fail()
	}
	if _, e = metadata(lock, uid, gid, 0600, false); e != nil || unix.Flock(int(lock.Fd()), unix.LOCK_SH|unix.LOCK_NB) != nil {
		return fail()
	}
	for _, dir := range []struct{ name, files string }{{"prepared", "key.pem csr.pem request.json response.json"}, {"installed", "chain.pem request.json response.json"}} {
		if checkDirectory(filepath.Join(o.CredentialDirectory, dir.name), uid, gid, dir.files) != nil {
			return fail()
		}
	}
	for _, path := range []string{o.CredentialDirectory, filepath.Join(o.CredentialDirectory, "prepared"), filepath.Join(o.CredentialDirectory, "installed"), filepath.Join(o.CredentialDirectory, ".lock")} {
		f, e := secureOpen(path)
		if e != nil {
			return fail()
		}
		st, e := f.Stat()
		_ = f.Close()
		if e != nil {
			return fail()
		}
		if path == filepath.Join(o.CredentialDirectory, ".lock") {
			st, e = lock.Stat()
			if e != nil {
				return fail()
			}
		}
		s.custody[path] = st
	}
	total := 0
	for _, spec := range []struct {
		path  string
		limit int
	}{{"prepared/key.pem", 16384}, {"prepared/csr.pem", 16384}, {"prepared/request.json", 98304}, {"prepared/response.json", 32768}, {"installed/chain.pem", 65536}, {"installed/request.json", 98304}, {"installed/response.json", 32768}} {
		path := filepath.Join(o.CredentialDirectory, spec.path)
		f, e := secureRead(path, spec.limit, uid, gid, 0600)
		if e != nil {
			return fail()
		}
		total += len(f.raw)
		s.files[path] = f
	}
	if total > 262144 {
		return fail()
	}
	get := func(name string) []byte { return s.files[filepath.Join(o.CredentialDirectory, name)].raw }
	trust, e := certificates(s.files[o.IssuerCA.Path].raw)
	if e != nil {
		return fail()
	}
	expected := map[string]any{"schema_version": json.Number("1"), "operation": "prepare", "registration_id": en["registration_id"], "pod_uid": o.PodUID, "enrollment_digest": sha(canonical(en)), "issuer_trust_digest": chainDigest(trust), "expires_at": en["expires_at"]}
	if purpose != initialPurpose {
		expected["credential_purpose"] = purpose.operation()
	}
	prep, e := object(get("prepared/request.json"), 98304)
	if e != nil || !reflect.DeepEqual(prep, expected) {
		return fail()
	}
	keyBlock, keyRest := pem.Decode(get("prepared/key.pem"))
	if keyBlock == nil || keyBlock.Type != "PRIVATE KEY" || len(keyBlock.Headers) != 0 || len(bytes.TrimSpace(keyRest)) != 0 {
		return fail()
	}
	key, e := x509.ParsePKCS8PrivateKey(keyBlock.Bytes)
	if e != nil {
		return fail()
	}
	ec, ok := key.(*ecdsa.PrivateKey)
	if !ok || ec.Curve != elliptic.P256() {
		return fail()
	}
	csrBlock, csrRest := pem.Decode(get("prepared/csr.pem"))
	if csrBlock == nil || csrBlock.Type != "CERTIFICATE REQUEST" || len(csrBlock.Headers) != 0 || len(bytes.TrimSpace(csrRest)) != 0 {
		return fail()
	}
	csr, e := x509.ParseCertificateRequest(csrBlock.Bytes)
	if e != nil || csr.CheckSignature() != nil {
		return fail()
	}
	spki, e := x509.MarshalPKIXPublicKey(ec.Public())
	if e != nil || !bytes.Equal(spki, csr.RawSubjectPublicKeyInfo) {
		return fail()
	}
	preparedResponse := map[string]any{}
	for k, v := range expected {
		if k != "issuer_trust_digest" {
			preparedResponse[k] = v
		}
	}
	preparedResponse["request_digest"] = sha(canonical(expected))
	preparedResponse["csr_sha256"] = sha(csr.Raw)
	preparedResponse["spki_sha256"] = sha(spki)
	preparedResponse["csr_pem"] = string(get("prepared/csr.pem"))
	response, e := object(get("prepared/response.json"), 32768)
	if e != nil || !reflect.DeepEqual(response, preparedResponse) {
		return fail()
	}
	installed, e := object(get("installed/request.json"), 98304)
	if e != nil {
		return fail()
	}
	expected["operation"] = "install"
	expected["csr_sha256"] = sha(csr.Raw)
	expected["certificate_chain_pem"] = string(get("installed/chain.pem"))
	if !reflect.DeepEqual(installed, expected) {
		return fail()
	}
	chain, e := certificates(get("installed/chain.pem"))
	if e != nil || !bytes.Equal(chain[0].RawSubjectPublicKeyInfo, spki) {
		return fail()
	}
	leaf := chain[0]
	if leaf.IsCA || !leaf.BasicConstraintsValid || leaf.KeyUsage&x509.KeyUsageDigitalSignature == 0 || leaf.KeyUsage&x509.KeyUsageCertSign != 0 {
		return fail()
	}
	hasClient := false
	for _, u := range leaf.ExtKeyUsage {
		hasClient = hasClient || u == x509.ExtKeyUsageClientAuth
	}
	if !hasClient {
		return fail()
	}
	now := time.Now()
	expires, e := instant(scalar(en, "expires_at"))
	if e != nil || !now.Before(expires) || expires.After(now.Add(24*time.Hour)) || expires.After(leaf.NotAfter) {
		return fail()
	}
	s.expires = expires
	roots := x509.NewCertPool()
	for _, c := range trust {
		if !c.IsCA || c.KeyUsage&x509.KeyUsageCertSign == 0 || now.Before(c.NotBefore) || !now.Before(c.NotAfter) {
			return fail()
		}
		roots.AddCert(c)
		if c.NotAfter.Before(s.expires) {
			s.expires = c.NotAfter
		}
	}
	intermediates := x509.NewCertPool()
	for _, c := range chain[1:] {
		intermediates.AddCert(c)
	}
	verified, e := leaf.Verify(x509.VerifyOptions{Roots: roots, Intermediates: intermediates, CurrentTime: now, KeyUsages: []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth}})
	if e != nil {
		return fail()
	}
	exact := false
	for _, candidate := range verified {
		if len(candidate) > 8 {
			continue
		}
		n := len(chain)
		if n != len(candidate) && n != len(candidate)-1 {
			continue
		}
		match := true
		for i, c := range chain {
			match = match && bytes.Equal(c.Raw, candidate[i].Raw)
		}
		exact = exact || match
	}
	if !exact {
		return fail()
	}
	for _, c := range chain {
		if now.Before(c.NotBefore) || !now.Before(c.NotAfter) {
			return fail()
		}
		if c.NotAfter.Before(s.expires) {
			s.expires = c.NotAfter
		}
	}
	delete(expected, "certificate_chain_pem")
	expected["certificate_chain_digest"] = chainDigest(chain)
	installedResponse := map[string]any{}
	for k, v := range expected {
		if k != "issuer_trust_digest" {
			installedResponse[k] = v
		}
	}
	installedResponse["request_digest"] = sha(canonical(expected))
	installedResponse["spki_sha256"] = sha(spki)
	installedResponse["certificate_sha256"] = sha(leaf.Raw)
	response, e = object(get("installed/response.json"), 32768)
	if e != nil || !reflect.DeepEqual(response, installedResponse) {
		return fail()
	}
	s.certificate, e = tls.X509KeyPair(get("installed/chain.pem"), get("prepared/key.pem"))
	if e != nil {
		return fail()
	}
	backend, e := certificates(s.files[o.BackendCA.Path].raw)
	if e != nil {
		return fail()
	}
	s.roots = x509.NewCertPool()
	for _, c := range backend {
		if !c.IsCA || c.KeyUsage&x509.KeyUsageCertSign == 0 || now.Before(c.NotBefore) || !now.Before(c.NotAfter) {
			return fail()
		}
		s.roots.AddCert(c)
		if c.NotAfter.Before(s.expires) {
			s.expires = c.NotAfter
		}
	}
	if !s.unchanged() {
		return fail()
	}
	s.enrolled = en
	return s, en, nil
}
