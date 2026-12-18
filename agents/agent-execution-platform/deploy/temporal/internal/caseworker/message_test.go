package caseworker

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"path/filepath"
	"testing"
	"time"

	"go.temporal.io/sdk/activity"
	"go.temporal.io/sdk/client"
	"go.temporal.io/sdk/temporal"
	"go.temporal.io/sdk/testsuite"
	"go.temporal.io/sdk/worker"
	"go.temporal.io/sdk/workflow"
	"golang.org/x/sys/unix"
)

// This workflow exists only in the SDK test harness. It supplies no command
// loader, startup admission, polling identity or production workflow behavior.
func executeMessageActivity(a *Message, in MessageInput, parent context.Context, variant string) (MessageReceipt, error) {
	var suite testsuite.WorkflowTestSuite
	env := suite.NewTestWorkflowEnvironment()
	env.SetTestTimeout(25 * time.Second)
	env.SetWorkerOptions(worker.Options{BackgroundActivityContext: parent})
	env.SetStartWorkflowOptions(client.StartWorkflowOptions{ID: in.WorkflowID, TaskQueue: "support-control"})
	name, queue, workflowName := messageOperation, "support-control", "CaseWorkflow"
	if variant == "wrong-name" {
		name = "other_activity"
		env.RegisterActivityWithOptions(a.Commit, activity.RegisterOptions{Name: name})
	} else {
		a.Register(env)
	}
	if variant == "wrong-queue" {
		queue = "other"
	}
	if variant == "wrong-workflow" {
		workflowName = "OtherWorkflow"
	}
	if variant == "wrong-workflow-id" {
		env.SetStartWorkflowOptions(client.StartWorkflowOptions{ID: "other", TaskQueue: "support-control"})
	}
	run := func(ctx workflow.Context) (MessageReceipt, error) {
		var receipt MessageReceipt
		if variant == "local" {
			ctx = workflow.WithLocalActivityOptions(ctx, workflow.LocalActivityOptions{StartToCloseTimeout: 20 * time.Second, RetryPolicy: &temporal.RetryPolicy{MaximumAttempts: 1}})
			err := workflow.ExecuteLocalActivity(ctx, name, in).Get(ctx, &receipt)
			return receipt, err
		}
		ctx = workflow.WithActivityOptions(ctx, workflow.ActivityOptions{TaskQueue: queue, StartToCloseTimeout: 20 * time.Second, WaitForCancellation: true, RetryPolicy: &temporal.RetryPolicy{MaximumAttempts: 1}})
		err := workflow.ExecuteActivity(ctx, name, in).Get(ctx, &receipt)
		return receipt, err
	}
	env.RegisterWorkflowWithOptions(run, workflow.RegisterOptions{Name: workflowName})
	env.ExecuteWorkflow(workflowName)
	if err := env.GetWorkflowError(); err != nil {
		return MessageReceipt{}, err
	}
	var receipt MessageReceipt
	err := env.GetWorkflowResult(&receipt)
	return receipt, err
}

func TestMessageActivitySDKContext(t *testing.T) {
	for _, variant := range []string{"valid", "wrong-workflow", "wrong-queue", "wrong-namespace", "wrong-workflow-id", "wrong-name", "local", "invalid-input"} {
		t.Run(variant, func(t *testing.T) {
			f := newMessageFixture(t, nil)
			a, err := NewMessage(f.messageClient(t))
			if err != nil {
				t.Fatal(err)
			}
			in := messageInput()
			if variant == "wrong-namespace" {
				in.TemporalNamespace = "other"
			}
			if variant == "invalid-input" {
				in.ExpectedObjectiveRevision = 0
			}
			receipt, err := executeMessageActivity(a, in, context.Background(), variant)
			if variant == "valid" {
				if err != nil || receipt.Status != "applied" || f.calls.Load() != 1 {
					t.Fatal("valid SDK Activity failed", err)
				}
			} else if err == nil || receipt != (MessageReceipt{}) || f.calls.Load() != 0 {
				t.Fatal("invalid SDK context reached transport")
			}
			assertMessageReleased(t, f)
		})
	}
}

func TestMessageActivityRequiresSDKAndConcreteClient(t *testing.T) {
	if _, err := NewMessage(nil); err == nil {
		t.Fatal("nil client accepted")
	}
	f := newMessageFixture(t, nil)
	a, _ := NewMessage(f.messageClient(t))
	for _, candidate := range []*Message{nil, {}, a} {
		r, err := candidate.Commit(context.Background(), messageInput())
		var application *temporal.ApplicationError
		if r != (MessageReceipt{}) || !errors.As(err, &application) || !application.NonRetryable() || application.Type() != "CaseMessageInvalid" {
			t.Fatal("non-SDK context accepted")
		}
	}
	var suite testsuite.WorkflowTestSuite
	env := suite.NewTestActivityEnvironment()
	env.SetExecuteActivitiesInWorkflow(false)
	a.Register(env)
	if _, err := env.ExecuteActivity(messageOperation, messageInput()); err == nil {
		t.Fatal("standalone context accepted")
	}
	if f.calls.Load() != 0 {
		t.Fatal("invalid context sent traffic")
	}
	assertMessageReleased(t, f)
}

func TestMessageActivityReceiptAndUnknown(t *testing.T) {
	for _, status := range []string{"applied", "rejected", "expired", "unknown"} {
		t.Run(status, func(t *testing.T) {
			f := newMessageFixture(t, func(w http.ResponseWriter, r *http.Request) {
				if status == "unknown" {
					w.WriteHeader(503)
					return
				}
				respond(w, messageResult(messageInput(), status, 7))
			})
			a, _ := NewMessage(f.messageClient(t))
			in := messageInput()
			r, err := executeMessageActivity(a, in, context.Background(), "valid")
			if status == "unknown" {
				var application *temporal.ApplicationError
				if r != (MessageReceipt{}) || !errors.As(err, &application) || application.Type() != "CaseMessageDeliveryUnknown" || application.NonRetryable() {
					t.Fatal("uncertainty converted into receipt", err)
				}
			} else if err != nil || r.Status != status || r.ProjectionVersion != 7 {
				t.Fatal("stored receipt changed", err)
			}
			if f.calls.Load() != 1 || in != messageInput() {
				t.Fatal("Activity retried or changed input")
			}
			assertMessageReleased(t, f)
		})
	}
}

// The opt-in Python fixture supplies protected local originals and a real
// service listener. Only this test reads environment files; the Activity and
// production credential constructors have no environment or callback fallback.
func TestMessageActivityTransportComponent(t *testing.T) {
	path := os.Getenv("AEP_CASE_MESSAGE_ACTIVITY_FIXTURE")
	if path == "" {
		t.Skip("requires declared local SQL/mTLS Activity fixture")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var setup struct {
		Original     OriginalFiles
		Input        MessageInput
		Output       string
		Cancel       string
		CancelBefore bool
	}
	if json.Unmarshal(raw, &setup) != nil {
		t.Fatal("invalid component fixture")
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	stop, joined := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(joined)
		ticker := time.NewTicker(time.Millisecond)
		defer ticker.Stop()
		for {
			select {
			case <-stop:
				return
			case <-ticker.C:
				if setup.Cancel != "" {
					if _, err := os.Stat(setup.Cancel); err == nil {
						cancel()
						return
					}
				}
			}
		}
	}()
	defer func() { close(stop); <-joined }()
	if setup.CancelBefore {
		cancel()
	}
	uid, gid := uint32(os.Geteuid()), uint32(os.Getegid())
	c, openErr := openMessagePrivateClient(setup.Original, uid, gid, uid, gid)
	var receipt MessageReceipt
	var callErr error
	if openErr == nil {
		a, err := NewMessage(c)
		if err != nil {
			t.Fatal(err)
		}
		receipt, callErr = executeMessageActivity(a, setup.Input, ctx, "valid")
	}
	if len(ownedCustodyDescriptors(t, setup.Original.CredentialDirectory)) != 0 {
		t.Fatal("Activity retained protected descriptors")
	}
	lock, err := os.OpenFile(filepath.Join(setup.Original.CredentialDirectory, ".lock"), os.O_RDWR, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer lock.Close()
	// Another declared duplicate may still own its shared read lease. Both
	// processes release their own descriptors before this independent check.
	deadline := time.Now().Add(8 * time.Second)
	for {
		err := unix.Flock(int(lock.Fd()), unix.LOCK_EX|unix.LOCK_NB)
		if err == nil {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("Activity retained custody", err)
		}
		time.Sleep(time.Millisecond)
	}
	if err := unix.Flock(int(lock.Fd()), unix.LOCK_UN); err != nil {
		t.Fatal(err)
	}
	result := struct {
		Receipt         MessageReceipt
		OpenRefused     bool
		DeliveryUnknown bool
		CustodyReleased bool
	}{receipt, openErr != nil, callErr != nil, true}
	if (openErr != nil || callErr != nil) && receipt != (MessageReceipt{}) {
		t.Fatal("failure produced receipt")
	}
	encoded, err := json.Marshal(result)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(setup.Output, encoded, 0o600); err != nil {
		t.Fatal(err)
	}
}
