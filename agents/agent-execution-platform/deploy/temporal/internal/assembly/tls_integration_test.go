package assembly

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"errors"
	"math/big"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/nebius/nebius-ps-services/agents/agent-execution-platform/deploy/temporal/internal/access"
	workflowservice "go.temporal.io/api/workflowservice/v1"
	"go.temporal.io/server/common/authorization"
	"go.temporal.io/server/common/config"
	"go.temporal.io/server/common/log"
	"go.temporal.io/server/common/metrics"
	"go.temporal.io/server/common/namespace"
	"go.temporal.io/server/common/rpc/encryption"
	"go.temporal.io/server/service/frontend"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/health/grpc_health_v1"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/peer"
)

// These tests establish an in-memory TLS/provider/interceptor join. They do not
// construct a Temporal server, start a listener or qualify its service wiring.
type tlsTestCA struct {
	cert *x509.Certificate
	key  *ecdsa.PrivateKey
}

type tlsTestLeaf struct {
	cert tls.Certificate
	der  []byte
	key  []byte
}

func newTLSCA(t *testing.T) tlsTestCA {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal("synthetic CA key generation failed")
	}
	now := time.Now()
	template := &x509.Certificate{SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: "synthetic test CA"}, NotBefore: now.Add(-time.Hour), NotAfter: now.Add(time.Hour), IsCA: true, BasicConstraintsValid: true, KeyUsage: x509.KeyUsageCertSign}
	der, err := x509.CreateCertificate(rand.Reader, template, template, &key.PublicKey, key)
	if err != nil {
		t.Fatal("synthetic CA signing failed")
	}
	cert, err := x509.ParseCertificate(der)
	if err != nil {
		t.Fatal("synthetic CA parsing failed")
	}
	return tlsTestCA{cert, key}
}

func issueTLSLeaf(t *testing.T, ca tlsTestCA, dns string, usage x509.ExtKeyUsage) tlsTestLeaf {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal("synthetic leaf key generation failed")
	}
	now := time.Now()
	template := &x509.Certificate{SerialNumber: big.NewInt(2), DNSNames: []string{dns}, NotBefore: now.Add(-time.Minute), NotAfter: now.Add(time.Hour), ExtKeyUsage: []x509.ExtKeyUsage{usage}, KeyUsage: x509.KeyUsageDigitalSignature}
	der, err := x509.CreateCertificate(rand.Reader, template, ca.cert, &key.PublicKey, ca.key)
	if err != nil {
		t.Fatal("synthetic leaf signing failed")
	}
	keyDER, err := x509.MarshalPKCS8PrivateKey(key)
	if err != nil {
		t.Fatal("synthetic key encoding failed")
	}
	keyPEM := pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: keyDER})
	certificate, err := tls.X509KeyPair(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}), keyPEM)
	if err != nil {
		t.Fatal("synthetic key pair failed")
	}
	return tlsTestLeaf{certificate, der, keyPEM}
}

func writeTLSInput(t *testing.T, root, name string, data []byte) string {
	t.Helper()
	path := filepath.Join(root, name)
	if err := os.WriteFile(path, data, 0600); err != nil {
		t.Fatal("protected synthetic input write failed")
	}
	return path
}

func tlsLeafHash(der []byte) string { sum := sha256.Sum256(der); return hex.EncodeToString(sum[:]) }

func tlsTestGate(t *testing.T, leaf tlsTestLeaf) *access.Gate {
	t.Helper()
	data, err := json.Marshal(map[string]any{
		"schema_version": 1, "policy_id": "tls-fixture", "deployment_id": "tls-fixture", "environment_id": "test",
		"bindings": []any{map[string]any{
			"workload_id": "tls-relay", "role": "relay", "namespace": "fixture-namespace",
			"san": map[string]string{"kind": "dns", "value": "relay.fixture.invalid"}, "certificate_sha256": tlsLeafHash(leaf.der),
		}},
	})
	if err != nil {
		t.Fatal("synthetic policy encoding failed")
	}
	policy, err := access.Parse(data, tlsLeafHash(data))
	if err != nil {
		t.Fatal("synthetic policy rejected")
	}
	return access.New(policy)
}

type tlsHandshakeResult struct {
	server bool
	state  tls.ConnectionState
	err    error
}

// Each side has the same absolute deadline. On an error, close both exactly
// owned pipe endpoints, then collect both goroutines before returning.
func pipeTLSHandshake(t *testing.T, serverConfig, clientConfig *tls.Config) (tlsHandshakeResult, tlsHandshakeResult) {
	t.Helper()
	serverRaw, clientRaw := net.Pipe()
	defer serverRaw.Close()
	defer clientRaw.Close()
	deadline := time.Now().Add(3 * time.Second)
	if serverRaw.SetDeadline(deadline) != nil || clientRaw.SetDeadline(deadline) != nil {
		t.Fatal("pipe deadline failed")
	}
	server, client := tls.Server(serverRaw, serverConfig), tls.Client(clientRaw, clientConfig)
	results := make(chan tlsHandshakeResult, 2)
	go func() { err := server.Handshake(); results <- tlsHandshakeResult{true, server.ConnectionState(), err} }()
	go func() { err := client.Handshake(); results <- tlsHandshakeResult{false, client.ConnectionState(), err} }()
	var serverResult, clientResult tlsHandshakeResult
	for range 2 {
		r := <-results
		if r.err != nil {
			serverRaw.Close()
			clientRaw.Close()
		}
		if r.server {
			serverResult = r
		} else {
			clientResult = r
		}
	}
	return serverResult, clientResult
}

type tlsTestNamespaceChecker struct{}

func (tlsTestNamespaceChecker) Exists(namespace.Name) error { return nil }

func tlsTestInterceptor(gate *access.Gate) *authorization.Interceptor {
	no := func() bool { return false }
	return authorization.NewInterceptor(gate, gate, metrics.NoopMetricsHandler, log.NewNoopLogger(), tlsTestNamespaceChecker{}, nil, "", "", no, no, func(string) bool { return false }, no)
}

func checkTLSInterceptor(t *testing.T, state tls.ConnectionState, gate *access.Gate, allowed bool) {
	t.Helper()
	ctx := peer.NewContext(context.Background(), &peer.Peer{AuthInfo: credentials.TLSInfo{State: state}})
	ctx = metadata.NewIncomingContext(ctx, metadata.Pairs("authorization", "Bearer synthetic-spoof"))
	ctx = context.WithValue(ctx, authorization.MappedClaims, &authorization.Claims{System: authorization.RoleAdmin})
	interceptor := tlsTestInterceptor(gate)
	calls := 0
	handler := func(context.Context, any) (any, error) { calls++; return &grpc_health_v1.HealthCheckResponse{}, nil }
	_, err := interceptor.Intercept(ctx, &grpc_health_v1.HealthCheckRequest{Service: frontend.WorkflowServiceName}, &grpc.UnaryServerInfo{FullMethod: "/grpc.health.v1.Health/Check"}, handler)
	if allowed {
		if err != nil || calls != 1 {
			t.Fatal("verified approved peer did not reach health handler")
		}
	} else if err == nil || calls != 0 {
		t.Fatal("TLS-valid unapproved identity reached handler")
	}
	if !allowed {
		return
	}
	for name, request := range map[string]any{
		"same_namespace":  &workflowservice.DescribeWorkflowExecutionRequest{Namespace: "fixture-namespace"},
		"other_namespace": &workflowservice.DescribeWorkflowExecutionRequest{Namespace: "foreign"},
	} {
		before := calls
		_, err := interceptor.Intercept(ctx, request, &grpc.UnaryServerInfo{FullMethod: "/temporal.api.workflowservice.v1.WorkflowService/DescribeWorkflowExecution"}, handler)
		if name == "same_namespace" {
			if err != nil || calls != before+1 {
				t.Fatal("approved namespaced RPC denied")
			}
		} else if err == nil || calls != before {
			t.Fatal("foreign namespace reached handler")
		}
	}
	before := calls
	_, err = interceptor.Intercept(ctx, &workflowservice.ResetWorkflowExecutionRequest{Namespace: "fixture-namespace"}, &grpc.UnaryServerInfo{FullMethod: "/temporal.api.workflowservice.v1.WorkflowService/ResetWorkflowExecution"}, handler)
	if err == nil || calls != before {
		t.Fatal("relay gained recovery authority")
	}
}

func TestFrontendTLSProviderAndInterceptor(t *testing.T) {
	serverCA, defaultCA, alternateCA, untrustedCA := newTLSCA(t), newTLSCA(t), newTLSCA(t), newTLSCA(t)
	defaultServer := issueTLSLeaf(t, serverCA, "default.fixture.invalid", x509.ExtKeyUsageServerAuth)
	alternateServer := issueTLSLeaf(t, serverCA, "alternate.fixture.invalid", x509.ExtKeyUsageServerAuth)
	defaultClient := issueTLSLeaf(t, defaultCA, "relay.fixture.invalid", x509.ExtKeyUsageClientAuth)
	alternateClient := issueTLSLeaf(t, alternateCA, "relay.fixture.invalid", x509.ExtKeyUsageClientAuth)
	wrongCAClient := issueTLSLeaf(t, untrustedCA, "relay.fixture.invalid", x509.ExtKeyUsageClientAuth)
	defaultWrongSAN := issueTLSLeaf(t, defaultCA, "other.fixture.invalid", x509.ExtKeyUsageClientAuth)
	alternateWrongSAN := issueTLSLeaf(t, alternateCA, "other.fixture.invalid", x509.ExtKeyUsageClientAuth)
	root := t.TempDir()
	cfg := validConfig()
	cfg.Global.TLS.Frontend.Server.CertFile = writeTLSInput(t, root, "default.crt", pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: defaultServer.der}))
	cfg.Global.TLS.Frontend.Server.KeyFile = writeTLSInput(t, root, "default.key", defaultServer.key)
	cfg.Global.TLS.Frontend.Server.ClientCAFiles = []string{writeTLSInput(t, root, "default-ca.crt", pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: defaultCA.cert.Raw}))}
	override := cfg.Global.TLS.Frontend.Server
	override.CertFile = writeTLSInput(t, root, "alternate.crt", pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: alternateServer.der}))
	override.KeyFile = writeTLSInput(t, root, "alternate.key", alternateServer.key)
	override.ClientCAFiles = []string{writeTLSInput(t, root, "alternate-ca.crt", pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: alternateCA.cert.Raw}))}
	cfg.Global.TLS.Frontend.PerHostOverrides = map[string]config.ServerTLS{"alternate.fixture.invalid": override}
	// Zero refresh/check intervals deliberately start no upstream timer goroutines.
	if cfg.Global.TLS.RefreshInterval != 0 || cfg.Global.TLS.ExpirationChecks.CheckInterval != 0 {
		t.Fatal("unexpected background monitor configuration")
	}
	if err := Validate(cfg, "frontend"); err != nil {
		t.Fatal("valid synthetic startup configuration rejected")
	}
	provider, err := encryption.NewTLSConfigProviderFromConfig(cfg.Global.TLS, metrics.NoopMetricsHandler, log.NewNoopLogger(), nil)
	if err != nil {
		t.Fatal("upstream TLS provider construction failed")
	}
	closer, ok := provider.(interface{ Close() })
	if !ok {
		t.Fatal("upstream provider cleanup interface unavailable")
	}
	t.Cleanup(closer.Close)
	serverTLS, err := provider.GetFrontendServerConfig()
	if err != nil || serverTLS == nil || serverTLS.ClientAuth != tls.RequireAndVerifyClientCert {
		t.Fatal("upstream frontend did not require verified client certificates")
	}
	roots := x509.NewCertPool()
	roots.AddCert(serverCA.cert)
	for _, version := range []struct {
		name  string
		value uint16
	}{{"TLS12", tls.VersionTLS12}, {"TLS13", tls.VersionTLS13}} {
		for _, route := range []struct {
			name, host               string
			client, wrongSAN, server tlsTestLeaf
		}{
			{"default", "default.fixture.invalid", defaultClient, defaultWrongSAN, defaultServer},
			{"SNI", "alternate.fixture.invalid", alternateClient, alternateWrongSAN, alternateServer},
		} {
			for _, kind := range []string{"approved", "anonymous", "wrong_CA", "wrong_SAN", "other_host_CA"} {
				t.Run(version.name+"/"+route.name+"/"+kind, func(t *testing.T) {
					clientTLS := &tls.Config{RootCAs: roots, ServerName: route.host, MinVersion: version.value, MaxVersion: version.value}
					chosen := route.client
					switch kind {
					case "wrong_CA":
						chosen = wrongCAClient
					case "wrong_SAN":
						chosen = route.wrongSAN
					case "other_host_CA":
						if route.name == "default" {
							chosen = alternateClient
						} else {
							chosen = defaultClient
						}
					}
					if kind != "anonymous" {
						// Deliberately send even an untrusted certificate, so the negative
						// proves server chain verification rather than client-side omission.
						clientTLS.GetClientCertificate = func(*tls.CertificateRequestInfo) (*tls.Certificate, error) { return &chosen.cert, nil }
					}
					serverResult, clientResult := pipeTLSHandshake(t, serverTLS, clientTLS)
					if kind == "anonymous" || kind == "wrong_CA" || kind == "other_host_CA" {
						if serverResult.err == nil || serverResult.state.HandshakeComplete || len(serverResult.state.VerifiedChains) != 0 {
							t.Fatal("untrusted client completed server authentication")
						}
						if kind == "anonymous" {
							if !strings.Contains(serverResult.err.Error(), "client didn't provide a certificate") {
								t.Fatal("anonymous refusal was not certificate-required denial")
							}
						} else {
							var authority x509.UnknownAuthorityError
							if !errors.As(serverResult.err, &authority) {
								t.Fatal("wrong-CA refusal was not chain-verification denial")
							}
						}
						return
					}
					if serverResult.err != nil || clientResult.err != nil || !serverResult.state.HandshakeComplete || !clientResult.state.HandshakeComplete {
						t.Fatal("trusted in-memory TLS handshake failed")
					}
					if len(serverResult.state.VerifiedChains) == 0 || tlsLeafHash(serverResult.state.PeerCertificates[0].Raw) != tlsLeafHash(chosen.der) {
						t.Fatal("server peer identity does not match actual client")
					}
					if len(clientResult.state.VerifiedChains) == 0 || tlsLeafHash(clientResult.state.PeerCertificates[0].Raw) != tlsLeafHash(route.server.der) {
						t.Fatal("default/SNI server identity mismatch")
					}
					checkTLSInterceptor(t, serverResult.state, tlsTestGate(t, route.client), kind == "approved")
				})
			}
		}
	}
}
