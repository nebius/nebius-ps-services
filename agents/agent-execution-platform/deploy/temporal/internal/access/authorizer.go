package access

import (
	"context"
	"strings"

	commandpb "go.temporal.io/api/command/v1"
	enumspb "go.temporal.io/api/enums/v1"
	workflowservice "go.temporal.io/api/workflowservice/v1"
	"go.temporal.io/server/common/authorization"
	"go.temporal.io/server/service/frontend"
	"google.golang.org/grpc/health/grpc_health_v1"
	"google.golang.org/protobuf/proto"
)

const workflowPrefix = "/temporal.api.workflowservice.v1.WorkflowService/"

var roleMethods = map[string]map[string]bool{
	"relay":     methods("StartWorkflowExecution SignalWorkflowExecution DescribeWorkflowExecution GetWorkflowExecutionHistory"),
	"worker":    methods("PollWorkflowTaskQueue RespondWorkflowTaskCompleted RespondWorkflowTaskFailed GetWorkflowExecutionHistory PollActivityTaskQueue RespondActivityTaskCompleted RespondActivityTaskFailed RespondActivityTaskCanceled RecordActivityTaskHeartbeat ShutdownWorker RecordWorkerHeartbeat FetchWorkerConfig"),
	"observer":  methods("DescribeWorkflowExecution DescribeTaskQueue DescribeWorkerDeployment DescribeWorkerDeploymentVersion"),
	"release":   methods("DescribeWorkerDeployment DescribeWorkerDeploymentVersion SetWorkerDeploymentCurrentVersion SetWorkerDeploymentRampingVersion"),
	"recovery":  methods("DescribeWorkflowExecution GetWorkflowExecutionHistory ResetWorkflowExecution TerminateWorkflowExecution RequestCancelWorkflowExecution"),
	"bootstrap": methods("RegisterNamespace DescribeNamespace"),
}

func methods(s string) map[string]bool {
	result := map[string]bool{}
	for _, m := range strings.Fields(s) {
		result[m] = true
	}
	return result
}

func (g *Gate) Authorize(ctx context.Context, _ *authorization.Claims, target *authorization.CallTarget) (authorization.Result, error) {
	deny := func(reason string) (authorization.Result, error) {
		return authorization.Result{Decision: authorization.DecisionDeny, Reason: reason}, nil
	}
	b, err := g.match(authorization.TLSInfoFromContext(ctx))
	if err != nil {
		return deny("peer_invalid")
	}
	if target == nil || target.Request == nil || target.NexusEndpointName != "" {
		return deny("request_invalid")
	}
	if target.APIName == "/grpc.health.v1.Health/Check" {
		r, ok := target.Request.(*grpc_health_v1.HealthCheckRequest)
		if !ok || r == nil || len(r.ProtoReflect().GetUnknown()) != 0 || target.Namespace != "" || r.Service != frontend.WorkflowServiceName {
			return deny("health_invalid")
		}
		return authorization.Result{Decision: authorization.DecisionAllow}, nil
	}
	if !strings.HasPrefix(target.APIName, workflowPrefix) {
		return deny("method_denied")
	}
	m := strings.TrimPrefix(target.APIName, workflowPrefix)
	if m != "GetSystemInfo" && !roleMethods[b.Role][m] {
		return deny("method_denied")
	}
	r, ok := target.Request.(proto.Message)
	if !ok || !r.ProtoReflect().IsValid() || string(r.ProtoReflect().Descriptor().FullName()) != "temporal.api.workflowservice.v1."+m+"Request" || len(r.ProtoReflect().GetUnknown()) != 0 {
		return deny("request_invalid")
	}
	if m == "GetSystemInfo" {
		if target.Namespace != "" {
			return deny("namespace_denied")
		}
	} else {
		n, ok := target.Request.(interface{ GetNamespace() string })
		if !ok || n.GetNamespace() != b.Namespace || target.Namespace != b.Namespace {
			return deny("namespace_denied")
		}
		// DescribeNamespace can otherwise resolve an unrelated namespace by ID.
		if d, ok := target.Request.(*workflowservice.DescribeNamespaceRequest); ok && d.GetId() != "" {
			return deny("namespace_denied")
		}
	}
	if (m == "PollWorkflowTaskQueue" || m == "PollActivityTaskQueue") && !workerPollMatches(r, b) {
		return deny("worker_poll_invalid")
	}
	if completed, ok := target.Request.(*workflowservice.RespondWorkflowTaskCompletedRequest); ok {
		for _, command := range completed.Commands {
			if !commandNamespace(command, b.Namespace) {
				return deny("command_denied")
			}
		}
	}
	return authorization.Result{Decision: authorization.DecisionAllow}, nil
}

func commandNamespace(c *commandpb.Command, namespace string) bool {
	if c == nil || len(c.ProtoReflect().GetUnknown()) != 0 || c.Attributes == nil {
		return false
	}
	if c.CommandType == enumspb.COMMAND_TYPE_SCHEDULE_NEXUS_OPERATION || c.CommandType == enumspb.COMMAND_TYPE_REQUEST_CANCEL_NEXUS_OPERATION {
		return false
	}
	// The pinned command enum and oneof must agree, including commands that do
	// not carry namespace metadata. Future/unknown command kinds fail closed.
	name := c.GetCommandType().Descriptor().Values().ByNumber(c.GetCommandType().Number())
	if name == nil {
		return false
	}
	oneof := c.ProtoReflect().Descriptor().Oneofs().ByName("attributes")
	field := c.ProtoReflect().WhichOneof(oneof)
	if field == nil || strings.ToLower(strings.TrimPrefix(string(name.Name()), "COMMAND_TYPE_"))+"_command_attributes" != string(field.Name()) {
		return false
	}
	attributes := c.ProtoReflect().Get(field).Message()
	if !attributes.IsValid() || len(attributes.GetUnknown()) != 0 {
		return false
	}
	var target string
	switch {
	case c.GetStartChildWorkflowExecutionCommandAttributes() != nil:
		target = c.GetStartChildWorkflowExecutionCommandAttributes().GetNamespace()
	case c.GetSignalExternalWorkflowExecutionCommandAttributes() != nil:
		target = c.GetSignalExternalWorkflowExecutionCommandAttributes().GetNamespace()
	case c.GetRequestCancelExternalWorkflowExecutionCommandAttributes() != nil:
		target = c.GetRequestCancelExternalWorkflowExecutionCommandAttributes().GetNamespace()
	}
	// Empty embedded namespace is the pinned API's inherit-current-namespace
	// representation. The outer namespace was independently matched above.
	return target == "" || target == namespace
}
