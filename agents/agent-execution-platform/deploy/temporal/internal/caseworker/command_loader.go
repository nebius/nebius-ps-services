package caseworker

import (
	"context"
	"encoding/json"
	"sync"
	"time"

	"go.temporal.io/sdk/activity"
	"go.temporal.io/sdk/temporal"
)

type CommandLoader struct{ client *CommandLoaderPrivateClient }

func loaderUnavailable() error {
	return temporal.NewNonRetryableApplicationError("command load unavailable", "CaseCommandLoadUnavailable", nil)
}
func loaderInvalid() error {
	return temporal.NewNonRetryableApplicationError("invalid command loader", "CaseCommandLoaderInvalid", nil)
}
func loaderContextError(ctx context.Context) error {
	if ctx.Err() == context.Canceled {
		return temporal.NewCanceledError()
	}
	return loaderUnavailable()
}

func NewCommandLoader(client *CommandLoaderPrivateClient) (*CommandLoader, error) {
	if client == nil || client.client == nil {
		return nil, invalid
	}
	return &CommandLoader{client: client}, nil
}

// Register binds the serialized nonlocal SDK delivery entry. Load remains the
// typed owner; local activity argument dispatch is not a supported delivery API.
func (a *CommandLoader) Register(registry interface {
	RegisterActivityWithOptions(interface{}, activity.RegisterOptions)
}) {
	registry.RegisterActivityWithOptions(a.loadSerialized, activity.RegisterOptions{Name: loaderOperation})
}

// The SDK JSON converter erases typed UnmarshalJSON errors before Activity
// execution. Keep the strict public decoder unchanged and classify semantic
// wire refusals at this registered entry, before the concrete client is called.
func (a *CommandLoader) loadSerialized(ctx context.Context, raw json.RawMessage) (CommandBatch, error) {
	var in LoaderInput
	if e := in.UnmarshalJSON(raw); e != nil {
		return CommandBatch{}, loaderInvalid()
	}
	return a.Load(ctx, in)
}

// Load performs one bounded request. Heartbeats carry no command coordinates or
// details; this is SDK call cadence, not a guarantee of network delivery.
func (a *CommandLoader) Load(ctx context.Context, in LoaderInput) (CommandBatch, error) {
	bad := func() (CommandBatch, error) {
		return CommandBatch{}, loaderInvalid()
	}
	if a == nil || a.client == nil || a.client.client == nil || ctx == nil || !in.valid() || !activity.IsActivity(ctx) {
		return bad()
	}
	info := activity.GetInfo(ctx)
	if info.IsLocalActivity || info.WorkflowType == nil || info.WorkflowType.Name != "CaseWorkflow" || info.TaskQueue != "support-control" || info.Namespace != in.TemporalNamespace || info.WorkflowExecution.ID != in.WorkflowID || info.WorkflowExecution.RunID == "" || info.ActivityRunID != "" || info.ActivityType.Name != loaderOperation || info.HeartbeatTimeout != 5*time.Second {
		return bad()
	}
	if e := ctx.Err(); e != nil {
		return CommandBatch{}, loaderContextError(ctx)
	}
	activity.RecordHeartbeat(ctx)
	stop, joined := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(joined)
		ticker := time.NewTicker(time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-stop:
				return
			case <-ctx.Done():
				return
			case <-ticker.C:
				activity.RecordHeartbeat(ctx)
			}
		}
	}()
	var finish sync.Once
	join := func() { finish.Do(func() { close(stop); <-joined }) }
	defer join()
	b, e := a.client.load(ctx, in)
	join()
	if ctx.Err() != nil {
		return CommandBatch{}, loaderContextError(ctx)
	}
	if e != nil {
		return CommandBatch{}, loaderUnavailable()
	}
	return b, nil
}
