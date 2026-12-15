package caseworker

import (
	"bufio"
	"bytes"
	"context"
	"crypto/tls"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"time"
)

const requestTimeout = 15 * time.Second

// PrivateClient has a single fixed route, no configurable transport, proxy,
// cookie jar, redirect handler, identity headers or application retry loop.
// Every call reloads and verifies original pins and complete credential custody.
type PrivateClient struct {
	original           OriginalFiles
	uid, gid           uint32
	trustUID, trustGID uint32
}

func NewPrivateClient(original OriginalFiles) (*PrivateClient, error) {
	return openPrivateClient(original, 65532, 65532, 0, 0)
}
func openPrivateClient(original OriginalFiles, uid, gid, trustUID, trustGID uint32) (*PrivateClient, error) {
	c := &PrivateClient{original: original, uid: uid, gid: gid, trustUID: trustUID, trustGID: trustGID}
	s, _, e := loadCredential(original, uid, gid, trustUID, trustGID)
	if e != nil {
		return nil, invalid
	}
	defer s.close()
	if _, _, e = endpoint(s.files[original.Endpoint.Path].raw); e != nil {
		return nil, invalid
	}
	return c, nil
}
func endpoint(raw []byte) (*url.URL, string, error) {
	m, e := object(raw, 4096)
	if e != nil || !fields(m, "schema_version origin server_name") || !one(m["schema_version"]) {
		return nil, "", invalid
	}
	origin, name := scalar(m, "origin"), scalar(m, "server_name")
	u, e := url.Parse(origin)
	if e != nil || u.Scheme != "https" || u.Host == "" || u.User != nil || u.Path != "" || u.RawPath != "" || u.RawQuery != "" || u.ForceQuery || u.Fragment != "" || u.Opaque != "" || u.String() != origin || name == "" || strings.ContainsAny(name, " /\\\x00\r\n\t:@") || (!dnsName(name, false) && net.ParseIP(name) == nil) {
		return nil, "", invalid
	}
	if strings.HasSuffix(u.Host, ":") || u.Hostname() == "" {
		return nil, "", invalid
	}
	return u, name, nil
}
func (c *PrivateClient) commit(parent context.Context, in InitialCreateInput, body []byte) (CommandReceipt, error) {
	var empty CommandReceipt
	if c == nil || !in.valid() || len(body) > bodyLimit {
		return empty, invalid
	}
	// Derive again at the concrete transport boundary; no caller-selected body.
	expected, e := in.request()
	if e != nil || !bytes.Equal(body, expected) {
		return empty, invalid
	}
	raw, s, e := c.exchange(parent, initialPurpose, in.TenantID, in.ApplicationProjectID, in.TemporalNamespace, in.CaseID, body)
	if e != nil {
		return empty, invalid
	}
	defer s.close()
	result, e := receipt(raw, in)
	if e != nil || !s.unchanged() || parent.Err() != nil {
		return empty, invalid
	}
	return result, nil
}

// exchange has only two private fixed profiles. Each concrete client derives its
// own closed body before entering; callers cannot supply a route or transport.
func (c *PrivateClient) exchange(parent context.Context, purpose credentialPurpose, tenant, project, namespace, caseID string, body []byte) ([]byte, *credentialSnapshot, error) {
	if c == nil || parent == nil || purpose.operation() == "" || !casePattern.MatchString(caseID) || len(body) == 0 || len(body) > bodyLimit {
		return nil, nil, invalid
	}
	ctx, cancel := context.WithTimeout(parent, requestTimeout)
	defer cancel()
	s, en, e := loadCredentialFor(c.original, c.uid, c.gid, c.trustUID, c.trustGID, purpose)
	if e != nil {
		return nil, nil, invalid
	}
	// Transfer snapshot custody only on success. The concrete client retains its
	// lock through decoding and the final original/expiry check, then closes it.
	transferred := false
	defer func() {
		if !transferred {
			s.close()
		}
	}()
	if en["tenant_id"] != tenant || en["application_project_id"] != project || en["temporal_namespace"] != namespace {
		return nil, nil, invalid
	}
	origin, serverName, e := endpoint(s.files[c.original.Endpoint.Path].raw)
	if e != nil {
		return nil, nil, invalid
	}
	deadline, _ := ctx.Deadline()
	if s.expires.Before(deadline) {
		deadline = s.expires
	}
	// The receipt decoder retains custody beyond the network exchange. Its final
	// original check must honor the same total/parent deadline as the connection.
	s.expires = deadline
	ctx, expire := context.WithDeadline(ctx, deadline)
	defer expire()
	address := origin.Host
	if origin.Port() == "" {
		address = net.JoinHostPort(origin.Hostname(), "443")
	}
	connection, e := (&net.Dialer{}).DialContext(ctx, "tcp", address)
	if e != nil {
		return nil, nil, invalid
	}
	// The only owned goroutine closes the exact connection on cancellation and is
	// always joined before return. HTTP and TLS execute synchronously below.
	stopped, joined := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(joined)
		select {
		case <-ctx.Done():
			_ = connection.Close()
		case <-stopped:
		}
	}()
	defer func() { _ = connection.Close(); close(stopped); <-joined }()
	if connection.SetDeadline(deadline) != nil {
		return nil, nil, invalid
	}
	secure := tls.Client(connection, &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: s.roots, ServerName: serverName, Certificates: []tls.Certificate{s.certificate}, NextProtos: []string{"http/1.1"}, Renegotiation: tls.RenegotiateNever})
	if secure.HandshakeContext(ctx) != nil {
		return nil, nil, invalid
	}
	negotiated := secure.ConnectionState().NegotiatedProtocol
	if negotiated != "" && negotiated != "http/1.1" {
		return nil, nil, invalid
	}
	suffix, agent := "/initial-create/commit", "aep-case-initial/1"
	if purpose == messagePurpose {
		suffix, agent = "/messages/commit", "aep-case-message/1"
	}
	responseLimit := bodyLimit
	if purpose == loaderPurpose {
		suffix, agent = "/commands/load", "aep-case-command-loader/1"
		responseLimit = loaderResponseLimit
	}
	origin.Path = "/internal/v1/cases/" + caseID + suffix
	request, e := http.NewRequestWithContext(ctx, http.MethodPost, origin.String(), bytes.NewReader(body))
	if e != nil {
		return nil, nil, invalid
	}
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("Accept", "application/json")
	request.Header.Set("User-Agent", agent)
	request.Close = true
	if !s.unchanged() || request.Write(secure) != nil {
		return nil, nil, invalid
	}
	// ReadResponse otherwise has no header-size limit. Bound the header before
	// parsing it, then separately bound the decoded body and reject chunking.
	reader := bufio.NewReaderSize(&headerBound{reader: secure}, bodyLimit)
	response, e := http.ReadResponse(reader, request)
	if e != nil {
		return nil, nil, invalid
	}
	defer response.Body.Close()
	if response.ProtoMajor != 1 || response.ProtoMinor != 1 || response.StatusCode != http.StatusOK || response.Header.Get("Content-Type") != "application/json" || len(response.Header.Values("Content-Type")) != 1 || response.Header.Get("Content-Encoding") != "" || len(response.TransferEncoding) != 0 || response.ContentLength < 1 || response.ContentLength > int64(responseLimit) {
		return nil, nil, invalid
	}
	raw, e := io.ReadAll(io.LimitReader(response.Body, int64(responseLimit+1)))
	if e != nil || len(raw) > responseLimit || int64(len(raw)) != response.ContentLength || ctx.Err() != nil || !s.unchanged() {
		return nil, nil, invalid
	}
	transferred = true
	return raw, s, nil
}

type headerBound struct {
	reader io.Reader
	count  int
	tail   [4]byte
	done   bool
}

func (h *headerBound) Read(p []byte) (int, error) {
	if len(p) == 0 {
		return 0, nil
	}
	if h.done {
		return h.reader.Read(p)
	}
	// Single-byte reads are confined to a maximum 4 KiB response header.
	n, e := h.reader.Read(p[:1])
	if n > 0 {
		h.count++
		copy(h.tail[:3], h.tail[1:])
		h.tail[3] = p[0]
		if h.tail == [4]byte{'\r', '\n', '\r', '\n'} {
			h.done = true
		}
		if h.count > bodyLimit {
			return 0, invalid
		}
	}
	return n, e
}
