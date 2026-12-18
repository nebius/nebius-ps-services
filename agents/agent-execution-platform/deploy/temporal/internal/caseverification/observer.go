// Package caseverification owns the fixed observer. Its output is evidence,
// never a qualification receipt. The parent owns admission and joins the
// installed startup, lifecycle and policy originals before evaluating it.
package caseverification

import (
	"bytes"
	"context"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net"
	"os"
	"regexp"
	"strconv"
	"syscall"
	"time"

	d "go.temporal.io/api/deployment/v1"
	e "go.temporal.io/api/enums/v1"
	q "go.temporal.io/api/taskqueue/v1"
	w "go.temporal.io/api/workflowservice/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/peer"
	"google.golang.org/protobuf/proto"
)

const (
	queue         = "support-control"
	prefix        = "/temporal.api.workflowservice.v1.WorkflowService/"
	responseLimit = 1 << 20
	installed     = "/run/aep/case-verification/"
)

var refused = errors.New("case observation unavailable")
var identifier = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}$`)
var pin = regexp.MustCompile(`^[0-9a-f]{64}$`)

type control struct {
	Attempt     string    `json:"attempt_id"`
	Deadline    time.Time `json:"deadline"`
	Descriptors []int     `json:"descriptors"`
	Config      string    `json:"config_sha256"`
}

// This document comes from the fixed private installation, never the selector.
type spec struct {
	Namespace  string `json:"namespace"`
	Deployment string `json:"deployment"`
	Build      string `json:"build"`
	Worker     string `json:"worker"`
	Observer   string `json:"observer"`
	Address    string `json:"address"`
	Server     string `json:"server"`
	Client     string `json:"client_sha256"`
	CA         string `json:"ca_sha256"`
	Peer       string `json:"peer_sha256"`
}

type call struct {
	method            string
	request, response proto.Message
}
type evidence struct {
	Method   string `json:"method"`
	Request  []byte `json:"request"`
	Response []byte `json:"response"`
	Started  string `json:"started_at"`
	Observed string `json:"observed_at"`
	Peer     string `json:"peer_sha256"`
	Frames   string `json:"frames_sha256"`
	Matched  bool   `json:"matched"`
}
type transcript struct {
	Attempt  string     `json:"attempt_id"`
	Observer string     `json:"observer"`
	Client   string     `json:"client_sha256"`
	Calls    []evidence `json:"calls"`
	Joined   bool       `json:"joined"`
}

func requests(p spec) []call {
	task := func(typ e.TaskQueueType) call {
		return call{"DescribeTaskQueue", &w.DescribeTaskQueueRequest{Namespace: p.Namespace, TaskQueue: &q.TaskQueue{Name: queue}, TaskQueueType: typ}, &w.DescribeTaskQueueResponse{}}
	}
	return []call{
		task(e.TASK_QUEUE_TYPE_WORKFLOW), task(e.TASK_QUEUE_TYPE_ACTIVITY),
		{"DescribeWorkerDeployment", &w.DescribeWorkerDeploymentRequest{Namespace: p.Namespace, DeploymentName: p.Deployment}, &w.DescribeWorkerDeploymentResponse{}},
		{"DescribeWorkerDeploymentVersion", &w.DescribeWorkerDeploymentVersionRequest{Namespace: p.Namespace, DeploymentVersion: &d.WorkerDeploymentVersion{DeploymentName: p.Deployment, BuildId: p.Build}}, &w.DescribeWorkerDeploymentVersionResponse{}},
	}
}

func matches(p spec, response proto.Message, now time.Time) bool {
	version := &d.WorkerDeploymentVersion{DeploymentName: p.Deployment, BuildId: p.Build}
	if response == nil || len(response.ProtoReflect().GetUnknown()) != 0 {
		return false
	}
	switch r := response.(type) {
	case *w.DescribeTaskQueueResponse:
		found := false
		for _, x := range r.GetPollers() {
			if x.GetIdentity() != p.Worker {
				continue
			}
			opts := x.GetDeploymentOptions()
			seen := x.GetLastAccessTime()
			if found || !seen.IsValid() || seen.AsTime().After(now) || now.Sub(seen.AsTime()) >= 10*time.Second ||
				opts.GetWorkerVersioningMode() != e.WORKER_VERSIONING_MODE_VERSIONED ||
				opts.GetBuildId() != p.Build || opts.GetDeploymentName() != p.Deployment ||
				len(opts.ProtoReflect().GetUnknown()) != 0 {
				return false
			}
			old := x.GetWorkerVersionCapabilities()
			if old != nil && ((old.BuildId != "" && old.BuildId != p.Build) || (old.DeploymentSeriesName != "" && old.DeploymentSeriesName != p.Deployment)) {
				return false
			}
			found = true
		}
		return found
	case *w.DescribeWorkerDeploymentResponse:
		info := r.GetWorkerDeploymentInfo()
		if info.GetName() != p.Deployment {
			return false
		}
		count := 0
		for _, x := range info.GetVersionSummaries() {
			if proto.Equal(x.GetDeploymentVersion(), version) {
				count++
			}
		}
		return count == 1
	case *w.DescribeWorkerDeploymentVersionResponse:
		info := r.GetWorkerDeploymentVersionInfo()
		if !proto.Equal(info.GetDeploymentVersion(), version) || (info.GetDeploymentName() != "" && info.GetDeploymentName() != p.Deployment) {
			return false
		}
		seen := map[e.TaskQueueType]int{}
		for _, x := range info.GetTaskQueueInfos() {
			if x.GetName() == queue {
				seen[x.GetType()]++
			}
		}
		return seen[e.TASK_QUEUE_TYPE_WORKFLOW] == 1 && seen[e.TASK_QUEUE_TYPE_ACTIVITY] == 1
	}
	return false
}

func digest(raw []byte) string { v := sha256.Sum256(raw); return hex.EncodeToString(v[:]) }
func stamp(t time.Time) string { return t.UTC().Format("2006-01-02T15:04:05.000000Z") }

func readDescriptor(n int, name string) ([]byte, error) {
	if n <= 2 {
		return nil, refused
	}
	stream := os.NewFile(uintptr(n), "protected")
	if stream == nil {
		return nil, refused
	}
	defer stream.Close()
	st, err := stream.Stat()
	if err != nil || !st.Mode().IsRegular() || st.Mode().Perm()&0077 != 0 || st.Size() < 1 || st.Size() > 65536 {
		return nil, refused
	}
	native, ok := st.Sys().(*syscall.Stat_t)
	if !ok || native.Uid != uint32(os.Geteuid()) || native.Nlink != 1 {
		return nil, refused
	}
	path, err := os.Lstat(installed + name)
	if err != nil || !os.SameFile(st, path) {
		return nil, refused
	}
	b, err := io.ReadAll(io.LimitReader(stream, 65537))
	if err != nil || int64(len(b)) != st.Size() {
		return nil, refused
	}
	return b, nil
}

func decode(raw []byte, dst any) error {
	// The parent emits canonical ASCII JSON for both closed documents.
	// Reject duplicate and case-folded keys before Go's struct decoder.
	var fields map[string]json.RawMessage
	if json.Unmarshal(raw, &fields) != nil {
		return refused
	}
	canonical, err := json.Marshal(fields)
	if err != nil || !bytes.Equal(raw, canonical) {
		return refused
	}
	var keys []string
	switch dst.(type) {
	case *spec:
		keys = []string{"namespace", "deployment", "build", "worker", "observer", "address", "server", "client_sha256", "ca_sha256", "peer_sha256"}
	case *control:
		keys = []string{"attempt_id", "config_sha256", "deadline", "descriptors"}
	default:
		return refused
	}
	if len(fields) != len(keys) {
		return refused
	}
	for _, key := range keys {
		if len(fields[key]) == 0 || string(fields[key]) == "null" {
			return refused
		}
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(dst) != nil || decoder.Decode(new(any)) != io.EOF {
		return refused
	}
	return nil
}

// A configured identity alone does not prove that a connection used it.
// Keep selection local to one full handshake, including after gRPC reconnects.
type observerAuth struct {
	credentials.TLSInfo
	client string
}

type observerCredentials struct {
	profile *tls.Config
}

func (c *observerCredentials) Info() credentials.ProtocolInfo {
	return credentials.NewTLS(c.profile).Info()
}
func (c *observerCredentials) Clone() credentials.TransportCredentials {
	return &observerCredentials{profile: c.profile.Clone()}
}
func (c *observerCredentials) OverrideServerName(name string) error {
	if name != c.profile.ServerName {
		return refused
	}
	return nil
}
func (*observerCredentials) ServerHandshake(net.Conn) (net.Conn, credentials.AuthInfo, error) {
	return nil, nil, refused
}

func (c *observerCredentials) ClientHandshake(ctx context.Context, authority string, raw net.Conn) (net.Conn, credentials.AuthInfo, error) {
	cfg := c.profile.Clone()
	if len(cfg.Certificates) != 1 || len(cfg.Certificates[0].Certificate) == 0 {
		return nil, nil, refused
	}
	cert := &cfg.Certificates[0]
	cfg.Certificates = nil
	var selected string
	cfg.GetClientCertificate = func(req *tls.CertificateRequestInfo) (*tls.Certificate, error) {
		if req.SupportsCertificate(cert) != nil {
			return nil, refused
		}
		selected = digest(cert.Certificate[0])
		return cert, nil
	}
	conn, auth, err := credentials.NewTLS(cfg).ClientHandshake(ctx, authority, raw)
	if err != nil {
		return nil, nil, err
	}
	info, ok := auth.(credentials.TLSInfo)
	if !ok || selected == "" || !fullHandshake(info.State) {
		conn.Close()
		return nil, nil, refused
	}
	return conn, observerAuth{TLSInfo: info, client: selected}, nil
}

func fullHandshake(s tls.ConnectionState) bool {
	return s.HandshakeComplete && !s.DidResume && s.Version == tls.VersionTLS13 && s.NegotiatedProtocol == "h2" && len(s.VerifiedChains) > 0 && len(s.PeerCertificates) > 0
}

func authenticatedPeer(auth credentials.AuthInfo, p spec) bool {
	proof, ok := auth.(observerAuth)
	return ok && proof.client != "" && proof.client == p.Client && fullHandshake(proof.State) && digest(proof.State.PeerCertificates[0].Raw) == p.Peer
}

func client(c control) (spec, *grpc.ClientConn, error) {
	var p spec
	names := []string{"observer.json", "ca.pem", "observer.pem", "observer.key"}
	inputs := make([][]byte, len(names))
	if len(c.Descriptors) != len(names) || !pin.MatchString(c.Config) {
		return p, nil, refused
	}
	for i, name := range names {
		v, err := readDescriptor(c.Descriptors[i], name)
		if err != nil {
			return p, nil, refused
		}
		inputs[i] = v
	}
	defer clear(inputs[3])
	if digest(inputs[0]) != c.Config || decode(inputs[0], &p) != nil || digest(inputs[1]) != p.CA || !pin.MatchString(p.Peer) {
		return p, nil, refused
	}
	for _, id := range []string{p.Observer, p.Worker, p.Namespace, p.Build, p.Deployment, p.Server} {
		if !identifier.MatchString(id) {
			return p, nil, refused
		}
	}
	host, port, err := net.SplitHostPort(p.Address)
	value, portError := strconv.ParseUint(port, 10, 16)
	if err != nil || host != p.Server || portError != nil || value == 0 || strconv.FormatUint(value, 10) != port ||
		p.Worker == p.Observer || p.Namespace == "temporal-system" {
		return p, nil, refused
	}
	cert, err := tls.X509KeyPair(inputs[2], inputs[3])
	roots := x509.NewCertPool()
	if err != nil || !roots.AppendCertsFromPEM(inputs[1]) || digest(cert.Certificate[0]) != p.Client {
		return p, nil, refused
	}
	leaf, err := x509.ParseCertificate(cert.Certificate[0])
	if err != nil || leaf.IsCA || time.Now().Before(leaf.NotBefore) || c.Deadline.After(leaf.NotAfter) {
		return p, nil, refused
	}
	profile := &tls.Config{MinVersion: tls.VersionTLS13, RootCAs: roots, ServerName: p.Server, Certificates: []tls.Certificate{cert},
		VerifyConnection: func(s tls.ConnectionState) error {
			if len(s.VerifiedChains) == 0 || len(s.PeerCertificates) == 0 || digest(s.PeerCertificates[0].Raw) != p.Peer {
				return refused
			}
			return nil
		},
	}
	conn, err := grpc.NewClient("passthrough:///"+p.Address, grpc.WithTransportCredentials(&observerCredentials{profile: profile}), grpc.WithNoProxy(), grpc.WithDisableRetry(), grpc.WithDisableServiceConfig(), grpc.WithDefaultCallOptions(grpc.MaxCallRecvMsgSize(responseLimit)))
	return p, conn, err
}

// Capture the exact protobuf frames. Re-encoding the response after decoding
// would lose sender field ordering and other original wire details.
type capture struct{ request, response []byte }

func (*capture) Name() string { return "proto" }
func (c *capture) Marshal(v any) ([]byte, error) {
	msg, ok := v.(proto.Message)
	if !ok || c.request != nil {
		return nil, refused
	}
	b, err := proto.MarshalOptions{Deterministic: true}.Marshal(msg)
	if err != nil || len(b) > 65536 {
		return nil, refused
	}
	c.request = bytes.Clone(b)
	return b, nil
}
func (c *capture) Unmarshal(b []byte, v any) error {
	msg, ok := v.(proto.Message)
	if !ok || len(b) > responseLimit || c.response != nil {
		return refused
	}
	if err := proto.Unmarshal(b, msg); err != nil {
		return refused
	}
	c.response = make([]byte, len(b))
	copy(c.response, b)
	return nil
}

func describe(ctx context.Context, conn *grpc.ClientConn, p spec, c call) (evidence, error) {
	var remote peer.Peer
	wire := proto.MarshalOptions{Deterministic: true}
	raw, err := wire.Marshal(c.request)
	if err != nil {
		return evidence{}, refused
	}
	item := evidence{Method: c.method, Request: raw, Started: stamp(time.Now())}
	frames := new(capture)
	if err = conn.Invoke(ctx, prefix+c.method, c.request, c.response, grpc.Peer(&remote), grpc.ForceCodec(frames)); err != nil || !bytes.Equal(raw, frames.request) {
		return item, refused
	}
	now := time.Now().Truncate(time.Microsecond)
	if frames.response == nil || !authenticatedPeer(remote.AuthInfo, p) {
		return item, refused
	}
	item.Peer = p.Peer
	item.Observed = stamp(now)
	item.Response = frames.response
	item.Frames = digest([]byte(digest(raw) + digest(item.Response)))
	item.Matched = matches(p, c.response, now)
	return item, nil
}

func observe(parent context.Context, c control) (transcript, error) {
	remaining := time.Until(c.Deadline)
	if parent.Err() != nil || remaining <= 0 || remaining > 60*time.Second || !identifier.MatchString(c.Attempt) {
		return transcript{}, refused
	}
	ctx, cancel := context.WithDeadline(parent, c.Deadline)
	defer cancel()
	p, conn, err := client(c)
	if err != nil {
		return transcript{}, refused
	}
	result := transcript{Attempt: c.Attempt, Observer: p.Observer, Client: p.Client}
	for _, rpc := range requests(p) {
		item, err := describe(ctx, conn, p, rpc)
		result.Calls = append(result.Calls, item)
		if err != nil {
			break
		}
	}
	result.Joined = conn.Close() == nil
	return result, nil
}

// Run has no application arguments or callback. Only bounded anonymous pipes
// and descriptors for immutable installed files cross this process boundary.
func Run() error {
	for _, f := range []*os.File{os.Stdin, os.Stdout} {
		st, err := f.Stat()
		if err != nil || st.Mode()&os.ModeNamedPipe == 0 {
			return refused
		}
	}
	raw, err := io.ReadAll(io.LimitReader(os.Stdin, 4097))
	var c control
	if err != nil || len(raw) > 4096 || decode(raw, &c) != nil {
		return refused
	}
	result, err := observe(context.Background(), c)
	if err != nil {
		return refused
	}
	out, err := json.Marshal(result)
	if err != nil || len(out) > 6<<20 {
		return refused
	}
	n, err := os.Stdout.Write(out)
	if err != nil || n != len(out) {
		return refused
	}
	return nil
}
