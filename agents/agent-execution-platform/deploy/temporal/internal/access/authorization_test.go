package access

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"math/big"
	"net/url"
	"strings"
	"testing"
	"time"

	commandpb "go.temporal.io/api/command/v1"
	enumspb "go.temporal.io/api/enums/v1"
	workflowservice "go.temporal.io/api/workflowservice/v1"
	"go.temporal.io/server/common/authorization"
	"go.temporal.io/server/common/log"
	"go.temporal.io/server/common/metrics"
	"go.temporal.io/server/common/namespace"
	"go.temporal.io/server/service/frontend"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/health/grpc_health_v1"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/peer"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/reflect/protoreflect"
	"google.golang.org/protobuf/reflect/protoregistry"
)

func verifiedPeer(t *testing.T, names []string, uris []string) *credentials.TLSInfo {
	t.Helper()
	now := time.Now().UTC()
	key, e := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if e != nil {
		t.Fatal(e)
	}
	ca := &x509.Certificate{SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: "synthetic test CA"}, NotBefore: now.Add(-time.Hour), NotAfter: now.Add(time.Hour), IsCA: true, BasicConstraintsValid: true, KeyUsage: x509.KeyUsageCertSign}
	der, e := x509.CreateCertificate(rand.Reader, ca, ca, &key.PublicKey, key)
	if e != nil {
		t.Fatal(e)
	}
	ca, e = x509.ParseCertificate(der)
	if e != nil {
		t.Fatal(e)
	}
	leafKey, e := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if e != nil {
		t.Fatal(e)
	}
	leaf := &x509.Certificate{SerialNumber: big.NewInt(2), Subject: pkix.Name{CommonName: "fixture.example"}, DNSNames: names, NotBefore: now.Add(-time.Minute), NotAfter: now.Add(time.Minute), ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth}, KeyUsage: x509.KeyUsageDigitalSignature}
	for _, s := range uris {
		u, e := url.Parse(s)
		if e != nil {
			t.Fatal(e)
		}
		leaf.URIs = append(leaf.URIs, u)
	}
	der, e = x509.CreateCertificate(rand.Reader, leaf, ca, &leafKey.PublicKey, key)
	if e != nil {
		t.Fatal(e)
	}
	leaf, e = x509.ParseCertificate(der)
	if e != nil {
		t.Fatal(e)
	}
	roots := x509.NewCertPool()
	roots.AddCert(ca)
	chains, e := leaf.Verify(x509.VerifyOptions{Roots: roots, CurrentTime: now, KeyUsages: []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth}})
	if e != nil {
		t.Fatal(e)
	}
	return &credentials.TLSInfo{State: tls.ConnectionState{HandshakeComplete: true, PeerCertificates: []*x509.Certificate{leaf}, VerifiedChains: chains}}
}

func gateFor(t *testing.T, info *credentials.TLSInfo, role string) *Gate {
	t.Helper()
	data := documentBytes(t, policyDocument(role, hash(info.State.PeerCertificates[0].Raw)))
	p, e := Parse(data, hash(data))
	if e != nil {
		t.Fatal(e)
	}
	return New(p)
}
func peerContext(info *credentials.TLSInfo) context.Context {
	return peer.NewContext(context.Background(), &peer.Peer{AuthInfo: *info})
}
func requireDecision(t *testing.T, g *Gate, ctx context.Context, claims *authorization.Claims, target *authorization.CallTarget, want authorization.Decision) {
	t.Helper()
	result, e := g.Authorize(ctx, claims, target)
	if e != nil || result.Decision != want {
		t.Fatalf("decision=%v reason=%s error=%v", result.Decision, result.Reason, e)
	}
}

func TestVerifiedPeerIdentity(t *testing.T) {
	for _, name := range []string{"valid", "unverified", "incomplete", "no_presented_leaf", "different_chain", "expired_existing_context", "not_yet_valid", "wrong_pin", "wrong_case", "cn_only", "duplicate_san", "no_peer", "multiple_identical_chains"} {
		t.Run(name, func(t *testing.T) {
			names := []string{"fixture.example"}
			if name == "cn_only" {
				names = nil
			}
			if name == "duplicate_san" {
				names = append(names, names[0])
			}
			info := verifiedPeer(t, names, nil)
			g := gateFor(t, info, "relay")
			ctx := peerContext(info)
			want := authorization.DecisionDeny
			switch name {
			case "valid":
				want = authorization.DecisionAllow
			case "unverified":
				info.State.VerifiedChains = nil
			case "incomplete":
				info.State.HandshakeComplete = false
			case "no_presented_leaf":
				info.State.PeerCertificates = nil
			case "different_chain":
				other := verifiedPeer(t, names, nil)
				info.State.VerifiedChains = append(info.State.VerifiedChains, other.State.VerifiedChains[0])
			case "expired_existing_context":
				g.now = func() time.Time { return info.State.PeerCertificates[0].NotAfter }
			case "not_yet_valid":
				g.now = func() time.Time { return info.State.PeerCertificates[0].NotBefore.Add(-time.Second) }
			case "wrong_pin":
				g.policy.bindings[0].CertificateSHA256 = strings.Repeat("0", 64)
			case "wrong_case":
				g.policy.bindings[0].SAN.Value = "Fixture.example"
			case "multiple_identical_chains":
				info.State.VerifiedChains = append(info.State.VerifiedChains, info.State.VerifiedChains[0])
				want = authorization.DecisionAllow
			}
			if name != "no_peer" {
				ctx = peerContext(info)
			} else {
				ctx = context.Background()
			}
			ctx = metadata.NewIncomingContext(ctx, metadata.Pairs("authorization", "Bearer forged", "authorization-extras", "admin"))
			target := &authorization.CallTarget{APIName: workflowPrefix + "GetSystemInfo", Request: &workflowservice.GetSystemInfoRequest{}}
			requireDecision(t, g, ctx, &authorization.Claims{System: authorization.RoleAdmin, Subject: "forged"}, target, want)
			_, e := g.GetClaims(&authorization.AuthInfo{AuthToken: "forged", TLSConnection: info})
			if name != "no_peer" && (e == nil) != (want == authorization.DecisionAllow) {
				t.Fatal("mapper identity differs")
			}
		})
	}
}

func TestExactURISAN(t *testing.T) {
	info := verifiedPeer(t, nil, []string{"spiffe://fixture/workload%2Fa"})
	g := gateFor(t, info, "worker")
	g.policy.bindings[0].SAN = san{"uri", "spiffe://fixture/workload%2Fa"}
	if _, e := g.match(info); e != nil {
		t.Fatal(e)
	}
	g.policy.bindings[0].SAN.Value = "spiffe://fixture/workload/a"
	if _, e := g.match(info); e == nil {
		t.Fatal("URI normalized")
	}
	if _, e := g.GetClaims(nil); e == nil {
		t.Fatal("nil mapper auth accepted")
	}
}

// The expected matrix is independent of the production allowlist. Requests are
// actual generated pinned API messages, not caller-defined GetNamespace mocks.
func TestRoleMatrixAndRequestTypes(t *testing.T) {
	expected := map[string]string{
		"relay":     "StartWorkflowExecution SignalWorkflowExecution DescribeWorkflowExecution GetWorkflowExecutionHistory",
		"worker":    "PollWorkflowTaskQueue RespondWorkflowTaskCompleted RespondWorkflowTaskFailed GetWorkflowExecutionHistory PollActivityTaskQueue RespondActivityTaskCompleted RespondActivityTaskFailed RespondActivityTaskCanceled RecordActivityTaskHeartbeat ShutdownWorker RecordWorkerHeartbeat FetchWorkerConfig",
		"observer":  "DescribeWorkflowExecution DescribeTaskQueue DescribeWorkerDeployment DescribeWorkerDeploymentVersion",
		"release":   "DescribeWorkerDeployment DescribeWorkerDeploymentVersion SetWorkerDeploymentCurrentVersion SetWorkerDeploymentRampingVersion",
		"recovery":  "DescribeWorkflowExecution GetWorkflowExecutionHistory ResetWorkflowExecution TerminateWorkflowExecution RequestCancelWorkflowExecution",
		"bootstrap": "RegisterNamespace DescribeNamespace",
	}
	all := map[string]bool{}
	for _, names := range expected {
		for _, name := range strings.Fields(names) {
			all[name] = true
		}
	}
	info := verifiedPeer(t, []string{"fixture.example"}, nil)
	ctx := peerContext(info)
	for role, names := range expected {
		g := gateFor(t, info, role)
		allowed := methods(names)
		for name := range all {
			t.Run(role+"/"+name, func(t *testing.T) {
				typ, e := protoregistry.GlobalTypes.FindMessageByName(protoreflect.FullName("temporal.api.workflowservice.v1." + name + "Request"))
				if e != nil {
					t.Fatal(e)
				}
				req := typ.New()
				field := req.Descriptor().Fields().ByName("namespace")
				if field == nil {
					t.Fatal("missing actual namespace field")
				}
				req.Set(field, protoreflect.ValueOfString("fixture-namespace"))
				if name == "PollWorkflowTaskQueue" || name == "PollActivityTaskQueue" {
					req = fixtureWorkerPoll(name).ProtoReflect()
				}
				target := &authorization.CallTarget{APIName: workflowPrefix + name, Namespace: "fixture-namespace", Request: req.Interface()}
				want := authorization.DecisionDeny
				if allowed[name] {
					want = authorization.DecisionAllow
				}
				requireDecision(t, g, ctx, nil, target, want)
				if allowed[name] {
					target.Namespace = "foreign"
					requireDecision(t, g, ctx, nil, target, authorization.DecisionDeny)
					target.Namespace = "fixture-namespace"
					req.Set(field, protoreflect.ValueOfString("foreign"))
					requireDecision(t, g, ctx, nil, target, authorization.DecisionDeny)
				}
			})
		}
	}
}

func TestClosedRPCSurface(t *testing.T) {
	info := verifiedPeer(t, []string{"fixture.example"}, nil)
	g := gateFor(t, info, "worker")
	ctx := peerContext(info)
	for name, target := range map[string]*authorization.CallTarget{
		"nil":                  nil,
		"stream":               {APIName: workflowPrefix + "PollWorkflowTaskQueue", Request: nil},
		"operator":             {APIName: "/temporal.api.operatorservice.v1.OperatorService/ListClusters", Request: &workflowservice.GetSystemInfoRequest{}},
		"schedule":             {APIName: workflowPrefix + "CreateSchedule", Request: &workflowservice.CreateScheduleRequest{}},
		"query":                {APIName: workflowPrefix + "QueryWorkflow", Request: &workflowservice.QueryWorkflowRequest{}},
		"by_id":                {APIName: workflowPrefix + "RespondActivityTaskCompletedById", Request: &workflowservice.RespondActivityTaskCompletedByIdRequest{}},
		"wrong_type":           {APIName: workflowPrefix + "PollWorkflowTaskQueue", Namespace: "fixture-namespace", Request: &workflowservice.PollActivityTaskQueueRequest{Namespace: "fixture-namespace"}},
		"missing_namespace":    {APIName: workflowPrefix + "PollWorkflowTaskQueue", Request: &workflowservice.PollWorkflowTaskQueueRequest{}},
		"typed_nil":            {APIName: workflowPrefix + "PollWorkflowTaskQueue", Request: (*workflowservice.PollWorkflowTaskQueueRequest)(nil)},
		"systeminfo_namespace": {APIName: workflowPrefix + "GetSystemInfo", Namespace: "fixture-namespace", Request: &workflowservice.GetSystemInfoRequest{}},
		"health_empty":         {APIName: "/grpc.health.v1.Health/Check", Request: &grpc_health_v1.HealthCheckRequest{}},
		"health_other":         {APIName: "/grpc.health.v1.Health/Check", Request: &grpc_health_v1.HealthCheckRequest{Service: "other"}},
		"health_watch":         {APIName: "/grpc.health.v1.Health/Watch", Request: &grpc_health_v1.HealthCheckRequest{Service: frontend.WorkflowServiceName}},
	} {
		t.Run(name, func(t *testing.T) {
			requireDecision(t, g, ctx, &authorization.Claims{System: authorization.RoleAdmin}, target, authorization.DecisionDeny)
		})
	}
	for role := range roleMethods {
		g = gateFor(t, info, role)
		requireDecision(t, g, ctx, nil, &authorization.CallTarget{APIName: "/grpc.health.v1.Health/Check", Request: &grpc_health_v1.HealthCheckRequest{Service: frontend.WorkflowServiceName}}, authorization.DecisionAllow)
		requireDecision(t, g, ctx, nil, &authorization.CallTarget{APIName: workflowPrefix + "GetSystemInfo", Request: &workflowservice.GetSystemInfoRequest{}}, authorization.DecisionAllow)
	}
	g = gateFor(t, info, "bootstrap")
	requireDecision(t, g, ctx, nil, &authorization.CallTarget{APIName: workflowPrefix + "DescribeNamespace", Namespace: "fixture-namespace", Request: &workflowservice.DescribeNamespaceRequest{Namespace: "fixture-namespace", Id: "foreign-id"}}, authorization.DecisionDeny)
	r := &workflowservice.GetSystemInfoRequest{}
	r.ProtoReflect().SetUnknown([]byte{0x78, 1})
	requireDecision(t, g, ctx, nil, &authorization.CallTarget{APIName: workflowPrefix + "GetSystemInfo", Request: r}, authorization.DecisionDeny)
}

func TestEmbeddedNamespaceCommands(t *testing.T) {
	info := verifiedPeer(t, []string{"fixture.example"}, nil)
	g := gateFor(t, info, "worker")
	ctx := peerContext(info)
	commands := []*commandpb.Command{
		{CommandType: enumspb.COMMAND_TYPE_START_CHILD_WORKFLOW_EXECUTION, Attributes: &commandpb.Command_StartChildWorkflowExecutionCommandAttributes{StartChildWorkflowExecutionCommandAttributes: &commandpb.StartChildWorkflowExecutionCommandAttributes{Namespace: "fixture-namespace"}}},
		{CommandType: enumspb.COMMAND_TYPE_SIGNAL_EXTERNAL_WORKFLOW_EXECUTION, Attributes: &commandpb.Command_SignalExternalWorkflowExecutionCommandAttributes{SignalExternalWorkflowExecutionCommandAttributes: &commandpb.SignalExternalWorkflowExecutionCommandAttributes{Namespace: "fixture-namespace"}}},
		{CommandType: enumspb.COMMAND_TYPE_REQUEST_CANCEL_EXTERNAL_WORKFLOW_EXECUTION, Attributes: &commandpb.Command_RequestCancelExternalWorkflowExecutionCommandAttributes{RequestCancelExternalWorkflowExecutionCommandAttributes: &commandpb.RequestCancelExternalWorkflowExecutionCommandAttributes{Namespace: "fixture-namespace"}}},
	}
	for _, c := range commands {
		t.Run(c.CommandType.String(), func(t *testing.T) {
			for _, ns := range []string{"fixture-namespace", "", "foreign"} {
				clone := proto.Clone(c).(*commandpb.Command)
				msg := clone.ProtoReflect()
				one := msg.WhichOneof(msg.Descriptor().Oneofs().ByName("attributes"))
				attr := msg.Get(one).Message()
				attr.Set(attr.Descriptor().Fields().ByName("namespace"), protoreflect.ValueOfString(ns))
				req := &workflowservice.RespondWorkflowTaskCompletedRequest{Namespace: "fixture-namespace", Commands: []*commandpb.Command{clone}}
				want := authorization.DecisionAllow
				if ns == "foreign" {
					want = authorization.DecisionDeny
				}
				requireDecision(t, g, ctx, nil, &authorization.CallTarget{APIName: workflowPrefix + "RespondWorkflowTaskCompleted", Namespace: "fixture-namespace", Request: req}, want)
			}
		})
	}
	for _, bad := range []*commandpb.Command{nil, {}, {CommandType: enumspb.COMMAND_TYPE_START_TIMER, Attributes: commands[0].Attributes}, {CommandType: 999, Attributes: commands[0].Attributes}, {CommandType: enumspb.COMMAND_TYPE_START_CHILD_WORKFLOW_EXECUTION, Attributes: &commandpb.Command_StartChildWorkflowExecutionCommandAttributes{}}} {
		if commandNamespace(bad, "fixture-namespace") {
			t.Fatal("invalid command accepted")
		}
	}
}

func TestOrdinaryCommandsAndNexusDenial(t *testing.T) {
	for name, c := range map[string]*commandpb.Command{
		"activity": {CommandType: enumspb.COMMAND_TYPE_SCHEDULE_ACTIVITY_TASK, Attributes: &commandpb.Command_ScheduleActivityTaskCommandAttributes{ScheduleActivityTaskCommandAttributes: &commandpb.ScheduleActivityTaskCommandAttributes{}}},
		"timer":    {CommandType: enumspb.COMMAND_TYPE_START_TIMER, Attributes: &commandpb.Command_StartTimerCommandAttributes{StartTimerCommandAttributes: &commandpb.StartTimerCommandAttributes{}}},
		"complete": {CommandType: enumspb.COMMAND_TYPE_COMPLETE_WORKFLOW_EXECUTION, Attributes: &commandpb.Command_CompleteWorkflowExecutionCommandAttributes{CompleteWorkflowExecutionCommandAttributes: &commandpb.CompleteWorkflowExecutionCommandAttributes{}}},
	} {
		t.Run(name, func(t *testing.T) {
			if !commandNamespace(c, "fixture-namespace") {
				t.Fatal("ordinary workflow command denied")
			}
		})
	}
	for name, c := range map[string]*commandpb.Command{
		"schedule_nexus": {CommandType: enumspb.COMMAND_TYPE_SCHEDULE_NEXUS_OPERATION, Attributes: &commandpb.Command_ScheduleNexusOperationCommandAttributes{ScheduleNexusOperationCommandAttributes: &commandpb.ScheduleNexusOperationCommandAttributes{}}},
		"cancel_nexus":   {CommandType: enumspb.COMMAND_TYPE_REQUEST_CANCEL_NEXUS_OPERATION, Attributes: &commandpb.Command_RequestCancelNexusOperationCommandAttributes{RequestCancelNexusOperationCommandAttributes: &commandpb.RequestCancelNexusOperationCommandAttributes{}}},
	} {
		t.Run(name, func(t *testing.T) {
			if commandNamespace(c, "fixture-namespace") {
				t.Fatal("Nexus path accepted")
			}
		})
	}
}

type testNamespaces struct{}

func (testNamespaces) Exists(namespace.Name) error { return nil }

func TestPinnedUpstreamInterceptor(t *testing.T) {
	info := verifiedPeer(t, []string{"fixture.example"}, nil)
	g := gateFor(t, info, "worker")
	no := func() bool { return false }
	i := authorization.NewInterceptor(g, g, metrics.NoopMetricsHandler, log.NewNoopLogger(), testNamespaces{}, nil, "", "", no, no, func(string) bool { return false }, no)
	called := 0
	handler := func(context.Context, any) (any, error) { called++; return &grpc_health_v1.HealthCheckResponse{}, nil }
	request := &grpc_health_v1.HealthCheckRequest{Service: frontend.WorkflowServiceName}
	method := &grpc.UnaryServerInfo{FullMethod: "/grpc.health.v1.Health/Check"}
	if _, e := i.Intercept(peerContext(info), request, method, handler); e != nil || called != 1 {
		t.Fatalf("valid health: %v", e)
	}
	for _, ctx := range []context.Context{context.Background(), metadata.NewIncomingContext(context.Background(), metadata.Pairs("authorization", "Bearer admin"))} {
		if _, e := i.Intercept(ctx, request, method, handler); e == nil {
			t.Fatal("anonymous/spoofed caller reached handler")
		}
	}
	g.now = func() time.Time { return info.State.PeerCertificates[0].NotAfter }
	if _, e := i.Intercept(peerContext(info), request, method, handler); e == nil {
		t.Fatal("expired existing TLS context reached handler")
	}
	if called != 1 {
		t.Fatal("denied handler executed")
	}
}

type testStream struct {
	grpc.ServerStream
	ctx context.Context
}

func (s testStream) Context() context.Context { return s.ctx }

func TestPinnedStreamInterceptorDeniesBeforeHandler(t *testing.T) {
	info := verifiedPeer(t, []string{"fixture.example"}, nil)
	g := gateFor(t, info, "worker")
	no := func() bool { return false }
	i := authorization.NewInterceptor(g, g, metrics.NoopMetricsHandler, log.NewNoopLogger(), testNamespaces{}, nil, "", "", no, no, func(string) bool { return false }, no)
	for _, method := range []string{"/grpc.health.v1.Health/Watch", workflowPrefix + "PollWorkflowTaskQueue"} {
		called := false
		err := i.InterceptStream(nil, testStream{ctx: peerContext(info)}, &grpc.StreamServerInfo{FullMethod: method}, func(any, grpc.ServerStream) error { called = true; return nil })
		if err == nil || called {
			t.Fatal("stream reached handler")
		}
	}
}
