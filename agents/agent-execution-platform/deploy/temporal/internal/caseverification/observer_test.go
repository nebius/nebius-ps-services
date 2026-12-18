package caseverification

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	d "go.temporal.io/api/deployment/v1"
	e "go.temporal.io/api/enums/v1"
	q "go.temporal.io/api/taskqueue/v1"
	w "go.temporal.io/api/workflowservice/v1"
	"google.golang.org/grpc/credentials"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/types/known/timestamppb"
	"testing"
	"time"
)

func TestOnlyFourDescribeRequests(t *testing.T) {
	p := spec{Namespace: "scope", Deployment: "dep", Build: "build"}
	calls := requests(p)
	if len(calls) != 4 {
		t.Fatal("RPC count")
	}
	for i, c := range calls {
		if c.method != []string{"DescribeTaskQueue", "DescribeTaskQueue", "DescribeWorkerDeployment", "DescribeWorkerDeploymentVersion"}[i] {
			t.Fatal("method")
		}
		if c.request.(interface{ GetNamespace() string }).GetNamespace() != "scope" {
			t.Fatal("namespace")
		}
	}
	if calls[0].request.(*w.DescribeTaskQueueRequest).TaskQueueType != e.TASK_QUEUE_TYPE_WORKFLOW ||
		calls[1].request.(*w.DescribeTaskQueueRequest).TaskQueueType != e.TASK_QUEUE_TYPE_ACTIVITY {
		t.Fatal("queues")
	}
}

func TestPollerIdentityAloneDoesNotMatch(t *testing.T) {
	p := spec{Worker: "worker", Deployment: "dep", Build: "build"}
	now := time.Now()
	poll := &q.PollerInfo{Identity: "worker", LastAccessTime: timestamppb.New(now)}
	resp := &w.DescribeTaskQueueResponse{Pollers: []*q.PollerInfo{poll}}
	if matches(p, resp, now) {
		t.Fatal("missing options")
	}
	poll.DeploymentOptions = &d.WorkerDeploymentOptions{DeploymentName: "dep", BuildId: "build", WorkerVersioningMode: e.WORKER_VERSIONING_MODE_VERSIONED}
	if !matches(p, resp, now) {
		t.Fatal("exact options")
	}
	for _, mutate := range []func(*q.PollerInfo){
		func(x *q.PollerInfo) { x.Identity = "other" },
		func(x *q.PollerInfo) { x.DeploymentOptions.BuildId = "other" },
		func(x *q.PollerInfo) { x.DeploymentOptions.DeploymentName = "other" },
		func(x *q.PollerInfo) { x.DeploymentOptions.WorkerVersioningMode = 0 },
		func(x *q.PollerInfo) { x.LastAccessTime = timestamppb.New(now.Add(-10 * time.Second)) },
		func(x *q.PollerInfo) { x.LastAccessTime = timestamppb.New(now.Add(-11 * time.Second)) },
		func(x *q.PollerInfo) { x.LastAccessTime = timestamppb.New(now.Add(time.Second)) },
	} {
		c := proto.Clone(resp).(*w.DescribeTaskQueueResponse)
		mutate(c.Pollers[0])
		if matches(p, c, now) {
			t.Fatal("foreign poller")
		}
	}
}

func TestVersionsRequireBothQueueTypes(t *testing.T) {
	p := spec{Deployment: "dep", Build: "build"}
	version := &d.WorkerDeploymentVersion{DeploymentName: "dep", BuildId: "build"}
	info := &d.WorkerDeploymentVersionInfo{DeploymentVersion: version, TaskQueueInfos: []*d.WorkerDeploymentVersionInfo_VersionTaskQueueInfo{{Name: "support-control", Type: e.TASK_QUEUE_TYPE_WORKFLOW}}}
	response := &w.DescribeWorkerDeploymentVersionResponse{WorkerDeploymentVersionInfo: info}
	if matches(p, response, time.Now()) {
		t.Fatal("missing activity queue")
	}
	info.TaskQueueInfos = append(info.TaskQueueInfos, &d.WorkerDeploymentVersionInfo_VersionTaskQueueInfo{Name: "support-control", Type: e.TASK_QUEUE_TYPE_ACTIVITY})
	if !matches(p, response, time.Now()) {
		t.Fatal("version")
	}
	dep := &w.DescribeWorkerDeploymentResponse{WorkerDeploymentInfo: &d.WorkerDeploymentInfo{Name: "dep", VersionSummaries: []*d.WorkerDeploymentInfo_WorkerDeploymentVersionSummary{{DeploymentVersion: version}}}}
	if !matches(p, dep, time.Now()) {
		t.Fatal("deployment")
	}
	version.BuildId = "other"
	if matches(p, response, time.Now()) || matches(p, dep, time.Now()) {
		t.Fatal("wrong build")
	}
}

func TestExpiryAndCancellationBeforeDescriptorAccess(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := observe(ctx, control{}); err == nil {
		t.Fatal("cancel ignored")
	}
	if _, err := observe(context.Background(), control{Deadline: time.Now().Add(-time.Second)}); err == nil {
		t.Fatal("expiry ignored")
	}
}

func TestControlRequiresCanonicalNoOverrideObject(t *testing.T) {
	allowed := `{"attempt_id":"attempt","config_sha256":"cfg","deadline":"2026-12-10T10:10:00Z","descriptors":[4,5,6,7]}`
	if decode([]byte(allowed), &control{}) != nil {
		t.Fatal("valid control")
	}
	for _, raw := range []string{
		`{"attempt_id":"forged",` + allowed[1:],
		`{"attempt_id":null}`,
		`{"endpoint":"untrusted",` + allowed[1:],
		`{"ATTEMPT_ID":"forged",` + allowed[1:],
		allowed + allowed,
	} {
		if decode([]byte(raw), &control{}) == nil {
			t.Fatal("untrusted control accepted")
		}
	}
}

func TestCaptureRetainsOriginalFrames(t *testing.T) {
	c := new(capture)
	// duplicate namespace fields collapse if decoded and remarshalled
	data := []byte{10, 1, 'x', 10, 1, 'y'}
	msg := new(w.DescribeWorkerDeploymentRequest)
	if c.Unmarshal(data, msg) != nil || msg.Namespace != "y" {
		t.Fatal("decode")
	}
	data[2] = 'z'
	if len(c.response) != 6 || c.response[2] != 'x' {
		t.Fatal("not original bytes")
	}
	if c.Unmarshal(data, msg) == nil {
		t.Fatal("second response")
	}
	if _, err := c.Marshal(msg); err != nil {
		t.Fatal(err)
	}
	if _, err := c.Marshal(msg); err == nil {
		t.Fatal("second request")
	}
	if new(capture).Unmarshal(make([]byte, responseLimit+1), msg) == nil {
		t.Fatal("response limit")
	}
}

func TestEmptyReceivedResponseIsNotMissing(t *testing.T) {
	c := new(capture)
	msg := new(w.DescribeTaskQueueResponse)
	if c.response != nil || c.Unmarshal(nil, msg) != nil || c.response == nil || len(c.response) != 0 || matches(spec{}, msg, time.Now()) {
		t.Fatal("empty frame lost or counted as qualification")
	}
	if c.Unmarshal(nil, msg) == nil {
		t.Fatal("second empty frame accepted")
	}
}

func TestRetainedPythonFramesAgreeWithTemporal(t *testing.T) {
	p := spec{Worker: "worker", Namespace: "scope", Build: "build", Deployment: "dep"}
	expected := []string{"0a0573636f706512110a0f737570706f72742d636f6e74726f6c1801", "0a0573636f706512110a0f737570706f72742d636f6e74726f6c1802", "0a0573636f70651203646570", "0a0573636f70651a0c0a056275696c641203646570"}
	frames := []string{"0a200a0608c091fad8061206776f726b65722a0e0a0364657012056275696c641802", "0a200a0608c091fad8061206776f726b65722a0e0a0364657012056275696c641802", "12150a03646570120e220c0a056275696c641203646570", "0a3842130a0f737570706f72742d636f6e74726f6c100142130a0f737570706f72742d636f6e74726f6c10025a0c0a056275696c641203646570"}
	for i, c := range requests(p) {
		b, err := proto.MarshalOptions{Deterministic: true}.Marshal(c.request)
		if err != nil || hex.EncodeToString(b) != expected[i] {
			t.Fatalf("request %d", i)
		}
		wire, err := hex.DecodeString(frames[i])
		if err != nil || proto.Unmarshal(wire, c.response) != nil || !matches(p, c.response, time.Date(2026, 12, 13, 12, 0, 1, 0, time.UTC)) {
			t.Fatalf("response %d", i)
		}
	}
}

func TestProofBelongsToThisHandshake(t *testing.T) {
	peer := &x509.Certificate{Raw: []byte("remote")}
	state := tls.ConnectionState{Version: tls.VersionTLS13, NegotiatedProtocol: "h2", HandshakeComplete: true, PeerCertificates: []*x509.Certificate{peer}, VerifiedChains: [][]*x509.Certificate{{peer}}}
	serverOnly := credentials.TLSInfo{State: state}
	p := spec{Peer: digest(peer.Raw), Client: digest([]byte("local"))}
	good := observerAuth{TLSInfo: serverOnly, client: p.Client}
	if !authenticatedPeer(good, p) {
		t.Fatal("valid binding")
	}
	resumed := good
	resumed.State.DidResume = true
	for _, auth := range []credentials.AuthInfo{nil, serverOnly, observerAuth{TLSInfo: serverOnly}, observerAuth{TLSInfo: serverOnly, client: p.Peer}, resumed} {
		if authenticatedPeer(auth, p) {
			t.Fatal("missing client proof")
		}
	}
	p.Peer = p.Client
	if authenticatedPeer(good, p) {
		t.Fatal("unbound peer")
	}
	c := &observerCredentials{profile: &tls.Config{ServerName: "observer", MinVersion: tls.VersionTLS13}}
	if _, ok := c.Clone().(*observerCredentials); !ok || c.OverrideServerName("foreign") == nil {
		t.Fatal("lost fixed policy")
	}
}

func TestMalformedSecondPollerCannotSupplyEvidence(t *testing.T) {
	valid, err := hex.DecodeString("0a200a0608c091fad8061206776f726b65722a0e0a0364657012056275696c641802")
	if err != nil {
		t.Fatal(err)
	}
	for _, suffix := range []string{"0a032a0180", "0a030a0180", "0a03220180", "0a031201ff", "0a052a031201ff", "0a0522030a01ff"} {
		other, err := hex.DecodeString(suffix)
		if err != nil {
			t.Fatal(err)
		}
		c := new(capture)
		if c.Unmarshal(append(valid, other...), new(w.DescribeTaskQueueResponse)) == nil || c.response != nil {
			t.Fatalf("accepted malformed nested poller %s", suffix)
		}
	}
}
