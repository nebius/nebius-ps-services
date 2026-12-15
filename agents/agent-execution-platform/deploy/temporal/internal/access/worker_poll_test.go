package access

import (
	"context"
	"testing"
	"time"

	commonpb "go.temporal.io/api/common/v1"
	deploymentpb "go.temporal.io/api/deployment/v1"
	enumspb "go.temporal.io/api/enums/v1"
	taskqueuepb "go.temporal.io/api/taskqueue/v1"
	workflowservice "go.temporal.io/api/workflowservice/v1"
	"go.temporal.io/server/common/authorization"
	"go.temporal.io/server/common/log"
	"go.temporal.io/server/common/metrics"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/metadata"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/reflect/protoreflect"
	"google.golang.org/protobuf/types/dynamicpb"
	"google.golang.org/protobuf/types/known/wrapperspb"
)

// These generated requests mirror SDK v1.44.0's normal/sticky poll wire fields.
// They establish request compatibility, not a running or installed SDK worker.
func fixtureWorkerPoll(method string) proto.Message {
	options := &deploymentpb.WorkerDeploymentOptions{DeploymentName: "fixture-deployment", BuildId: "fixture-build", WorkerVersioningMode: enumspb.WORKER_VERSIONING_MODE_VERSIONED}
	legacy := &commonpb.WorkerVersionCapabilities{BuildId: "fixture-build", DeploymentSeriesName: "fixture-deployment", UseVersioning: true}
	queue := &taskqueuepb.TaskQueue{Name: "fixture-queue", Kind: enumspb.TASK_QUEUE_KIND_NORMAL}
	if method == "PollWorkflowTaskQueue" {
		return &workflowservice.PollWorkflowTaskQueueRequest{Namespace: "fixture-namespace", Identity: "fixture", TaskQueue: queue, DeploymentOptions: options, WorkerVersionCapabilities: legacy, BinaryChecksum: "fixture-build", WorkerInstanceKey: "fixture-instance"}
	}
	return &workflowservice.PollActivityTaskQueueRequest{Namespace: "fixture-namespace", Identity: "fixture", TaskQueue: queue, DeploymentOptions: options, WorkerVersionCapabilities: legacy, TaskQueueMetadata: &taskqueuepb.TaskQueueMetadata{MaxTasksPerSecond: wrapperspb.Double(10)}, WorkerInstanceKey: "fixture-instance"}
}

type pollFields interface {
	proto.Message
	GetDeploymentOptions() *deploymentpb.WorkerDeploymentOptions
	GetWorkerVersionCapabilities() *commonpb.WorkerVersionCapabilities
	GetTaskQueue() *taskqueuepb.TaskQueue
}

func setPollString(request proto.Message, name protoreflect.Name, value string) {
	message := request.ProtoReflect()
	message.Set(message.Descriptor().Fields().ByName(name), protoreflect.ValueOfString(value))
}

func pollWireRoundTrip(t *testing.T, request proto.Message) proto.Message {
	t.Helper()
	raw, err := proto.Marshal(request)
	if err != nil {
		t.Fatal(err)
	}
	result := request.ProtoReflect().Type().New().Interface()
	if err = proto.Unmarshal(raw, result); err != nil {
		t.Fatal(err)
	}
	return result
}

type pollControl struct {
	name                       string
	change                     func(proto.Message)
	allow                      bool
	workflowOnly, activityOnly bool
}

func pollControls() []pollControl {
	unknown := []byte{0xa0, 0x06, 0x01}
	return []pollControl{
		{name: "faithful_sdk", allow: true},
		{name: "canonical_only", allow: true, change: func(r proto.Message) {
			r.ProtoReflect().Clear(r.ProtoReflect().Descriptor().Fields().ByName("worker_version_capabilities"))
		}},
		{name: "legacy_default_boolean", allow: true, change: func(r proto.Message) { r.(pollFields).GetWorkerVersionCapabilities().UseVersioning = false }},
		{name: "legacy_empty_strings", allow: true, change: func(r proto.Message) {
			v := r.(pollFields).GetWorkerVersionCapabilities()
			v.BuildId = ""
			v.DeploymentSeriesName = ""
			v.UseVersioning = false
		}},
		{name: "negotiated_checksum", allow: true, workflowOnly: true, change: func(r proto.Message) { r.(*workflowservice.PollWorkflowTaskQueueRequest).BinaryChecksum = "" }},
		{name: "sticky", allow: true, workflowOnly: true, change: func(r proto.Message) {
			q := r.(pollFields).GetTaskQueue()
			q.Name = "fixture-sticky"
			q.Kind = enumspb.TASK_QUEUE_KIND_STICKY
			q.NormalName = "fixture-queue"
		}},
		{name: "other_identity", change: func(r proto.Message) { setPollString(r, "identity", "second") }},
		{name: "empty_identity", change: func(r proto.Message) { setPollString(r, "identity", "") }},
		{name: "other_deployment", change: func(r proto.Message) { r.(pollFields).GetDeploymentOptions().DeploymentName = "second-deployment" }},
		{name: "other_build", change: func(r proto.Message) { r.(pollFields).GetDeploymentOptions().BuildId = "second-build" }},
		{name: "missing_options", change: func(r proto.Message) {
			r.ProtoReflect().Clear(r.ProtoReflect().Descriptor().Fields().ByName("deployment_options"))
		}},
		{name: "empty_deployment", change: func(r proto.Message) { r.(pollFields).GetDeploymentOptions().DeploymentName = "" }},
		{name: "empty_build", change: func(r proto.Message) { r.(pollFields).GetDeploymentOptions().BuildId = "" }},
		{name: "unversioned", change: func(r proto.Message) {
			r.(pollFields).GetDeploymentOptions().WorkerVersioningMode = enumspb.WORKER_VERSIONING_MODE_UNVERSIONED
		}},
		{name: "unspecified_mode", change: func(r proto.Message) {
			r.(pollFields).GetDeploymentOptions().WorkerVersioningMode = enumspb.WORKER_VERSIONING_MODE_UNSPECIFIED
		}},
		{name: "unknown_mode", change: func(r proto.Message) {
			r.(pollFields).GetDeploymentOptions().WorkerVersioningMode = enumspb.WorkerVersioningMode(777)
		}},
		{name: "legacy_other_build", change: func(r proto.Message) { r.(pollFields).GetWorkerVersionCapabilities().BuildId = "second-build" }},
		{name: "legacy_other_deployment", change: func(r proto.Message) {
			r.(pollFields).GetWorkerVersionCapabilities().DeploymentSeriesName = "second-deployment"
		}},
		{name: "legacy_other_checksum", workflowOnly: true, change: func(r proto.Message) {
			r.(*workflowservice.PollWorkflowTaskQueueRequest).BinaryChecksum = "second-build"
		}},
		{name: "unknown_request", change: func(r proto.Message) { r.ProtoReflect().SetUnknown(unknown) }},
		{name: "unknown_options", change: func(r proto.Message) { r.(pollFields).GetDeploymentOptions().ProtoReflect().SetUnknown(unknown) }},
		{name: "unknown_capabilities", change: func(r proto.Message) {
			r.(pollFields).GetWorkerVersionCapabilities().ProtoReflect().SetUnknown(unknown)
		}},
		{name: "unknown_queue", change: func(r proto.Message) { r.(pollFields).GetTaskQueue().ProtoReflect().SetUnknown(unknown) }},
		{name: "unknown_metadata", activityOnly: true, change: func(r proto.Message) {
			r.(*workflowservice.PollActivityTaskQueueRequest).TaskQueueMetadata.ProtoReflect().SetUnknown(unknown)
		}},
		{name: "unknown_rate_wrapper", activityOnly: true, change: func(r proto.Message) {
			r.(*workflowservice.PollActivityTaskQueueRequest).TaskQueueMetadata.MaxTasksPerSecond.ProtoReflect().SetUnknown(unknown)
		}},
	}
}

func twoWorkerGate(t *testing.T) (*Gate, *credentials.TLSInfo, *credentials.TLSInfo) {
	t.Helper()
	firstPeer := verifiedPeer(t, []string{"fixture.example"}, nil)
	secondPeer := verifiedPeer(t, []string{"second.example"}, nil)
	document := policyDocument("worker", hash(firstPeer.State.PeerCertificates[0].Raw))
	other := first(policyDocument("worker", hash(secondPeer.State.PeerCertificates[0].Raw)))
	other["workload_id"] = "second"
	other["san"] = map[string]any{"kind": "dns", "value": "second.example"}
	other["worker_deployment_name"] = "second-deployment"
	other["worker_build_id"] = "second-build"
	document["bindings"] = append(document["bindings"].([]any), other)
	raw := documentBytes(t, document)
	policy, err := Parse(raw, hash(raw))
	if err != nil {
		t.Fatal(err)
	}
	return New(policy), firstPeer, secondPeer
}

func TestWorkerPollPeerBinding(t *testing.T) {
	for _, method := range []string{"PollWorkflowTaskQueue", "PollActivityTaskQueue"} {
		for _, control := range pollControls() {
			if control.workflowOnly && method != "PollWorkflowTaskQueue" || control.activityOnly && method != "PollActivityTaskQueue" {
				continue
			}
			t.Run(method+"/"+control.name, func(t *testing.T) {
				gate, info, _ := twoWorkerGate(t)
				request := fixtureWorkerPoll(method)
				if control.change != nil {
					control.change(request)
				}
				request = pollWireRoundTrip(t, request)
				before := proto.Clone(request)
				want := authorization.DecisionDeny
				if control.allow {
					want = authorization.DecisionAllow
				}
				requireDecision(t, gate, peerContext(info), &authorization.Claims{Subject: "second", System: authorization.RoleAdmin}, &authorization.CallTarget{APIName: workflowPrefix + method, Namespace: "fixture-namespace", Request: request}, want)
				if !proto.Equal(request, before) {
					t.Fatal("authorization rewrote request")
				}
			})
		}
	}
}

func TestPinnedWorkerPollInterceptor(t *testing.T) {
	for _, method := range []string{"PollWorkflowTaskQueue", "PollActivityTaskQueue"} {
		for _, name := range []string{"peer_a", "peer_b", "identity_b", "deployment_b", "build_b", "all_fields_b", "missing_options", "unversioned", "legacy_conflict", "nested_unknown", "wrong_namespace", "expired", "wrong_role", "no_peer", "dynamic_type", "wrong_type", "typed_nil", "nil"} {
			t.Run(method+"/"+name, func(t *testing.T) {
				gate, info, secondPeer := twoWorkerGate(t)
				request := fixtureWorkerPoll(method)
				fields := request.(pollFields)
				switch name {
				case "peer_b", "all_fields_b":
					setPollString(request, "identity", "second")
					fields.GetDeploymentOptions().DeploymentName = "second-deployment"
					fields.GetDeploymentOptions().BuildId = "second-build"
					fields.GetWorkerVersionCapabilities().DeploymentSeriesName = "second-deployment"
					fields.GetWorkerVersionCapabilities().BuildId = "second-build"
					if r, ok := request.(*workflowservice.PollWorkflowTaskQueueRequest); ok {
						r.BinaryChecksum = "second-build"
					}
					if name == "peer_b" {
						info = secondPeer
					}
				case "identity_b":
					setPollString(request, "identity", "second")
				case "deployment_b":
					fields.GetDeploymentOptions().DeploymentName = "second-deployment"
				case "build_b":
					fields.GetDeploymentOptions().BuildId = "second-build"
				case "missing_options":
					request.ProtoReflect().Clear(request.ProtoReflect().Descriptor().Fields().ByName("deployment_options"))
				case "unversioned":
					fields.GetDeploymentOptions().WorkerVersioningMode = enumspb.WORKER_VERSIONING_MODE_UNVERSIONED
				case "legacy_conflict":
					fields.GetWorkerVersionCapabilities().BuildId = "second-build"
				case "nested_unknown":
					fields.GetDeploymentOptions().ProtoReflect().SetUnknown([]byte{0xa0, 0x06, 0x01})
				case "wrong_namespace":
					setPollString(request, "namespace", "foreign")
				case "expired":
					gate.now = func() time.Time { return info.State.PeerCertificates[0].NotAfter }
				case "wrong_role":
					gate = gateFor(t, info, "relay")
				case "dynamic_type":
					dynamic := dynamicpb.NewMessage(request.ProtoReflect().Descriptor())
					proto.Merge(dynamic, request)
					request = dynamic
				case "wrong_type":
					if method == "PollWorkflowTaskQueue" {
						request = fixtureWorkerPoll("PollActivityTaskQueue")
					} else {
						request = fixtureWorkerPoll("PollWorkflowTaskQueue")
					}
				case "typed_nil":
					if method == "PollWorkflowTaskQueue" {
						request = (*workflowservice.PollWorkflowTaskQueueRequest)(nil)
					} else {
						request = (*workflowservice.PollActivityTaskQueueRequest)(nil)
					}
				case "nil":
					request = nil
				}
				ctx := peerContext(info)
				if name == "no_peer" {
					ctx = context.Background()
				}
				ctx = metadata.NewIncomingContext(ctx, metadata.Pairs("authorization", "Bearer synthetic-forged", "workload-id", "second", "worker-build-id", "second-build"))
				ctx = context.WithValue(ctx, authorization.MappedClaims, &authorization.Claims{Subject: "second", System: authorization.RoleAdmin})
				no := func() bool { return false }
				interceptor := authorization.NewInterceptor(gate, gate, metrics.NoopMetricsHandler, log.NewNoopLogger(), testNamespaces{}, nil, "", "", no, no, func(string) bool { return false }, no)
				called := 0
				_, err := interceptor.Intercept(ctx, request, &grpc.UnaryServerInfo{FullMethod: workflowPrefix + method}, func(_ context.Context, r any) (any, error) {
					called++
					if r != request {
						t.Fatal("interceptor replaced request")
					}
					return nil, nil
				})
				allow := name == "peer_a" || name == "peer_b"
				if allow && (err != nil || called != 1) {
					t.Fatal("matching verified peer failed native interceptor")
				}
				if !allow && (err == nil || called != 0) {
					t.Fatal("unbound request reached native handler")
				}
			})
		}
	}
}
