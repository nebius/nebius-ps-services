package access

import (
	commonpb "go.temporal.io/api/common/v1"
	deploymentpb "go.temporal.io/api/deployment/v1"
	enumspb "go.temporal.io/api/enums/v1"
	workflowservice "go.temporal.io/api/workflowservice/v1"
	"google.golang.org/protobuf/proto"
)

// The binding comes only from Gate.match's verified TLS peer. Poll strings
// describe that peer; they never select another policy entry or confer rights.
func workerPollMatches(request proto.Message, b *binding) bool {
	switch r := request.(type) {
	case *workflowservice.PollWorkflowTaskQueueRequest:
		return r != nil && pollDeploymentMatches(b, r.Identity, r.DeploymentOptions, r.WorkerVersionCapabilities) &&
			(r.BinaryChecksum == "" || r.BinaryChecksum == b.WorkerBuildID) && pollFieldsKnown(r.TaskQueue)
	case *workflowservice.PollActivityTaskQueueRequest:
		return r != nil && pollDeploymentMatches(b, r.Identity, r.DeploymentOptions, r.WorkerVersionCapabilities) &&
			pollFieldsKnown(r.TaskQueue, r.TaskQueueMetadata, r.GetTaskQueueMetadata().GetMaxTasksPerSecond())
	default:
		return false
	}
}

func pollDeploymentMatches(b *binding, identity string, options *deploymentpb.WorkerDeploymentOptions, legacy *commonpb.WorkerVersionCapabilities) bool {
	if b == nil || b.Role != "worker" || identity != b.WorkloadID || options == nil ||
		options.DeploymentName != b.WorkerDeploymentName || options.BuildId != b.WorkerBuildID ||
		options.WorkerVersioningMode != enumspb.WORKER_VERSIONING_MODE_VERSIONED || !pollFieldsKnown(options, legacy) {
		return false
	}
	// SDK v1.44.0 sends both representations. Canonical options are mandatory;
	// nonempty deprecated aliases must agree. The proto3 legacy boolean has no
	// presence and cannot override canonical versioning or become a new gate.
	return legacy == nil || ((legacy.BuildId == "" || legacy.BuildId == b.WorkerBuildID) &&
		(legacy.DeploymentSeriesName == "" || legacy.DeploymentSeriesName == b.WorkerDeploymentName))
}

// These are the complete nested messages in the pinned poll request shape.
// Optional nil messages are allowed; native handlers own task-queue semantics.
func pollFieldsKnown(messages ...proto.Message) bool {
	for _, message := range messages {
		if message != nil && len(message.ProtoReflect().GetUnknown()) != 0 {
			return false
		}
	}
	return true
}
