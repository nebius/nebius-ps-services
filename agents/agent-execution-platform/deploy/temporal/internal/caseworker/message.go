package caseworker

import (
	"context"

	"go.temporal.io/sdk/activity"
	"go.temporal.io/sdk/temporal"
)

// Message delivers one original-bound message decision. It neither loads
// commands nor advances a workflow cursor, polls, or retries a delivery.
type Message struct{ client *MessagePrivateClient }

func NewMessage(client *MessagePrivateClient) (*Message, error) {
	if client == nil {
		return nil, invalid
	}
	return &Message{client: client}, nil
}

// Register binds only the message Activity; it does not start a worker.
func (a *Message) Register(registry interface {
	RegisterActivityWithOptions(interface{}, activity.RegisterOptions)
}) {
	registry.RegisterActivityWithOptions(a.Commit, activity.RegisterOptions{Name: messageOperation})
}

func (a *Message) Commit(ctx context.Context, in MessageInput) (MessageReceipt, error) {
	reject := func() (MessageReceipt, error) {
		return MessageReceipt{}, temporal.NewNonRetryableApplicationError("Case message activity context rejected", "CaseMessageInvalid", nil)
	}
	if a == nil || a.client == nil || !in.valid() || !activity.IsActivity(ctx) {
		return reject()
	}
	info := activity.GetInfo(ctx)
	if info.IsLocalActivity || info.WorkflowType == nil || info.WorkflowType.Name != "CaseWorkflow" || info.TaskQueue != "support-control" || info.Namespace != in.TemporalNamespace || info.WorkflowExecution.ID != in.WorkflowID || info.WorkflowExecution.RunID == "" || info.ActivityRunID != "" || info.ActivityType.Name != messageOperation {
		return reject()
	}
	raw, err := in.request()
	if err != nil {
		return reject()
	}
	result, err := a.client.commit(ctx, in, raw)
	if err != nil {
		// Delivery may already have committed. Only the caller can retry the
		// identical input; transport errors never establish a business result.
		return MessageReceipt{}, temporal.NewApplicationError("Case message delivery unknown", "CaseMessageDeliveryUnknown")
	}
	return result, nil
}
