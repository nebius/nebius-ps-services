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
	"sync/atomic"
	"testing"
	"time"

	"github.com/nebius/nebius-ps-services/agents/agent-execution-platform/deploy/temporal/internal/access"
	commonpb "go.temporal.io/api/common/v1"
	deploymentpb "go.temporal.io/api/deployment/v1"
	enumspb "go.temporal.io/api/enums/v1"
	taskqueuepb "go.temporal.io/api/taskqueue/v1"
	workflowservice "go.temporal.io/api/workflowservice/v1"
	"go.temporal.io/server/common/authorization"
	"go.temporal.io/server/common/config"
	"go.temporal.io/server/common/log"
	"go.temporal.io/server/common/metrics"
	"go.temporal.io/server/common/namespace"
	"go.temporal.io/server/common/rpc/encryption"
	rpcinterceptor "go.temporal.io/server/common/rpc/interceptor"
	"go.temporal.io/server/service/frontend"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/health/grpc_health_v1"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/peer"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

// Provider tests use in-memory TLS. The poll test also starts an exactly owned
// loopback gRPC listener. Neither constructs a Temporal server or a worker.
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

// Handlers only observe which real TLS peer reached them; they supply no identity
// or authorization to the interceptor and do not implement Temporal polling.
type tlsPollHandlers struct {
	workflowservice.UnimplementedWorkflowServiceServer
	calls atomic.Int64
	peers chan string
}

func (h *tlsPollHandlers) observe(ctx context.Context) {
	h.calls.Add(1)
	digest := ""
	if p, ok := peer.FromContext(ctx); ok {
		if info, ok := p.AuthInfo.(credentials.TLSInfo); ok && info.State.HandshakeComplete && len(info.State.VerifiedChains) > 0 && len(info.State.PeerCertificates) > 0 {
			digest = tlsLeafHash(info.State.PeerCertificates[0].Raw)
		}
	}
	h.peers <- digest
}
func (h *tlsPollHandlers) PollWorkflowTaskQueue(ctx context.Context, _ *workflowservice.PollWorkflowTaskQueueRequest) (*workflowservice.PollWorkflowTaskQueueResponse, error) {
	h.observe(ctx)
	return &workflowservice.PollWorkflowTaskQueueResponse{}, nil
}
func (h *tlsPollHandlers) PollActivityTaskQueue(ctx context.Context, _ *workflowservice.PollActivityTaskQueueRequest) (*workflowservice.PollActivityTaskQueueResponse, error) {
	h.observe(ctx)
	return &workflowservice.PollActivityTaskQueueResponse{}, nil
}

func tlsWorkerGate(t *testing.T, firstLeaf, secondLeaf tlsTestLeaf) *access.Gate {
	t.Helper()
	binding := func(id string, leaf tlsTestLeaf) any {
		return map[string]any{
			"workload_id": id, "role": "worker", "namespace": "fixture-namespace",
			"san": map[string]string{"kind": "dns", "value": id + ".fixture.invalid"}, "certificate_sha256": tlsLeafHash(leaf.der),
			"worker_deployment_name": id + "-deployment", "worker_build_id": id + "-build", "release_digest": strings.Repeat("b", 64),
		}
	}
	raw, err := json.Marshal(map[string]any{"schema_version": 1, "policy_id": "tls-poll-fixture", "deployment_id": "tls-fixture", "environment_id": "test", "bindings": []any{binding("worker-a", firstLeaf), binding("worker-b", secondLeaf)}})
	if err != nil {
		t.Fatal("synthetic policy encoding failed")
	}
	policy, err := access.Parse(raw, tlsLeafHash(raw))
	if err != nil {
		t.Fatal("synthetic policy rejected")
	}
	return access.New(policy)
}

func TestWorkerPollLoopbackTLS(t *testing.T) {
	ca := newTLSCA(t)
	serverLeaf := issueTLSLeaf(t, ca, "server.fixture.invalid", x509.ExtKeyUsageServerAuth)
	firstLeaf := issueTLSLeaf(t, ca, "worker-a.fixture.invalid", x509.ExtKeyUsageClientAuth)
	secondLeaf := issueTLSLeaf(t, ca, "worker-b.fixture.invalid", x509.ExtKeyUsageClientAuth)
	unapprovedLeaf := issueTLSLeaf(t, ca, "unapproved.fixture.invalid", x509.ExtKeyUsageClientAuth)
	roots := x509.NewCertPool()
	roots.AddCert(ca.cert)
	gate := tlsWorkerGate(t, firstLeaf, secondLeaf)
	interceptor := tlsTestInterceptor(gate)
	serverTLS := &tls.Config{Certificates: []tls.Certificate{serverLeaf.cert}, ClientCAs: roots, ClientAuth: tls.RequireAndVerifyClientCert, MinVersion: tls.VersionTLS12}
	// Match the native frontend ordering: service-error conversion wraps authorization.
	serviceErrors := rpcinterceptor.NewServiceErrorInterceptor(func() int { return 4096 }, metrics.NoopMetricsHandler, log.NewNoopLogger())
	server := grpc.NewServer(grpc.Creds(credentials.NewTLS(serverTLS)), grpc.ChainUnaryInterceptor(serviceErrors.Intercept, interceptor.Intercept))
	handlers := &tlsPollHandlers{peers: make(chan string, 128)}
	workflowservice.RegisterWorkflowServiceServer(server, handlers)
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal("loopback listener failed")
	}
	address := listener.Addr().String()
	done := make(chan error, 1)
	go func() { done <- server.Serve(listener) }()
	t.Cleanup(func() {
		server.Stop()
		listener.Close()
		select {
		case err := <-done:
			if err != nil && !errors.Is(err, grpc.ErrServerStopped) {
				t.Error("loopback server cleanup failed")
			}
		case <-time.After(3 * time.Second):
			t.Error("loopback server did not join")
		}
		probe, err := net.DialTimeout("tcp", address, 100*time.Millisecond)
		if err == nil {
			probe.Close()
			t.Error("owned loopback listener remained reachable")
		}
	})
	for _, version := range []struct {
		name  string
		value uint16
	}{{"TLS12", tls.VersionTLS12}, {"TLS13", tls.VersionTLS13}} {
		t.Run(version.name, func(t *testing.T) {
			clients := map[string]workflowservice.WorkflowServiceClient{}
			for name, leaf := range map[string]tlsTestLeaf{"worker-a": firstLeaf, "worker-b": secondLeaf, "unapproved": unapprovedLeaf} {
				conn, err := grpc.NewClient(address, grpc.WithTransportCredentials(credentials.NewTLS(&tls.Config{RootCAs: roots, ServerName: "server.fixture.invalid", Certificates: []tls.Certificate{leaf.cert}, MinVersion: version.value, MaxVersion: version.value})))
				if err != nil {
					t.Fatal("loopback client construction failed")
				}
				t.Cleanup(func() {
					if err := conn.Close(); err != nil {
						t.Error("loopback client cleanup failed")
					}
				})
				clients[name] = workflowservice.NewWorkflowServiceClient(conn)
			}
			for _, method := range []string{"workflow", "activity"} {
				for _, name := range []string{"matched_a", "matched_b", "spoof_identity", "spoof_deployment", "spoof_build", "spoof_all", "missing_options", "unversioned", "legacy_conflict", "nested_unknown", "wrong_namespace", "unapproved_peer", "sticky"} {
					if name == "sticky" && method != "workflow" {
						continue
					}
					t.Run(method+"/"+name, func(t *testing.T) {
						id := "worker-a"
						client := clients[id]
						expectedLeaf := firstLeaf
						if name == "matched_b" {
							id = "worker-b"
							client = clients[id]
							expectedLeaf = secondLeaf
						}
						options := &deploymentpb.WorkerDeploymentOptions{DeploymentName: id + "-deployment", BuildId: id + "-build", WorkerVersioningMode: enumspb.WORKER_VERSIONING_MODE_VERSIONED}
						legacy := &commonpb.WorkerVersionCapabilities{BuildId: id + "-build", DeploymentSeriesName: id + "-deployment", UseVersioning: true}
						queue := &taskqueuepb.TaskQueue{Name: "fixture-queue", Kind: enumspb.TASK_QUEUE_KIND_NORMAL}
						namespace := "fixture-namespace"
						switch name {
						case "spoof_identity":
							id = "worker-b"
						case "spoof_deployment":
							options.DeploymentName = "worker-b-deployment"
						case "spoof_build":
							options.BuildId = "worker-b-build"
						case "spoof_all":
							id = "worker-b"
							options.DeploymentName = "worker-b-deployment"
							options.BuildId = "worker-b-build"
							legacy.DeploymentSeriesName = "worker-b-deployment"
							legacy.BuildId = "worker-b-build"
						case "missing_options":
							options = nil
						case "unversioned":
							options.WorkerVersioningMode = enumspb.WORKER_VERSIONING_MODE_UNVERSIONED
						case "legacy_conflict":
							legacy.BuildId = "worker-b-build"
						case "nested_unknown":
							options.ProtoReflect().SetUnknown([]byte{0xa0, 0x06, 0x01})
						case "wrong_namespace":
							namespace = "foreign"
						case "unapproved_peer":
							client = clients["unapproved"]
						case "sticky":
							queue.Name = "fixture-sticky"
							queue.Kind = enumspb.TASK_QUEUE_KIND_STICKY
							queue.NormalName = "fixture-queue"
						}
						ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
						defer cancel()
						ctx = metadata.NewOutgoingContext(ctx, metadata.Pairs("authorization", "Bearer synthetic-forged", "workload-id", "worker-b", "worker-build-id", "worker-b-build"))
						before := handlers.calls.Load()
						var request proto.Message
						var callErr error
						if method == "workflow" {
							r := &workflowservice.PollWorkflowTaskQueueRequest{Namespace: namespace, Identity: id, TaskQueue: queue, DeploymentOptions: options, WorkerVersionCapabilities: legacy, BinaryChecksum: legacy.BuildId}
							request = r
						} else {
							request = &workflowservice.PollActivityTaskQueueRequest{Namespace: namespace, Identity: id, TaskQueue: queue, DeploymentOptions: options, WorkerVersionCapabilities: legacy}
						}
						original := proto.Clone(request)
						switch r := request.(type) {
						case *workflowservice.PollWorkflowTaskQueueRequest:
							_, callErr = client.PollWorkflowTaskQueue(ctx, r)
						case *workflowservice.PollActivityTaskQueueRequest:
							_, callErr = client.PollActivityTaskQueue(ctx, r)
						}
						allowed := name == "matched_a" || name == "matched_b" || name == "sticky"
						if allowed {
							if callErr != nil || handlers.calls.Load() != before+1 {
								t.Fatalf("matching TLS poll did not reach handler: %v", callErr)
							}
							if observed := <-handlers.peers; observed != tlsLeafHash(expectedLeaf.der) {
								t.Fatal("handler observed wrong verified peer")
							}
						} else if status.Code(callErr) != codes.PermissionDenied || handlers.calls.Load() != before {
							t.Fatalf("unbound TLS poll was not denied before handler: %v", callErr)
						}
						if !proto.Equal(request, original) {
							t.Fatal("poll request mutated")
						}
					})
				}
			}
		})
	}
}
