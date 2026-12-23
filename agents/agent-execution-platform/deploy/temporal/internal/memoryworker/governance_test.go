package memoryworker

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"testing"
	"time"

	"go.temporal.io/sdk/activity"
	"go.temporal.io/sdk/client"
	"go.temporal.io/sdk/temporal"
	"go.temporal.io/sdk/testsuite"
	"go.temporal.io/sdk/workflow"
)

var epoch = time.Now().UTC().Truncate(time.Second)

func input(op string) Start {
	return Start{
		Version: 1, Namespace: "default-test-namespace", TenantID: "tenant", ProjectID: "project",
		RequestID: "request", MemoryID: "memory", WorkflowID: "memory-request/opaque",
		Operation: op, ExpectedRevisionID: "before", RequestDigest: strings.Repeat("a", 64),
		DeadlineUnix: epoch.Add(5 * time.Minute).Unix(),
	}
}

func observe(c Command, status string) Receipt {
	r := Receipt{Command: c, Status: status, Digest: strings.Repeat("b", 64)}
	if c.Start.Operation == "deletion" {
		r.DenialCommitted = true
		r.DenialEpoch = 8
		r.PurgeStatus = "pending"
		if status == "reconciliation_required" {
			r.PurgeStatus = "held"
		}
		if status == "completed" {
			r.PurgeStatus = "held"
			r.JournalSequence = 19
			r.JournalDigest = strings.Repeat("c", 64)
			r.RecoverySafe = true
		}
	} else if status == "completed" {
		r.ResultRevisionID = "after"
	}
	if c.Stage == "settle" {
		r.Digest = strings.Repeat("d", 64)
	}
	return r
}

func verifiedOriginal(context.Context, JournalKey) (DenialRecord, error) {
	return DenialRecord{Key: JournalKey{"tenant", "project", "request"}, MemoryID: "memory", ExpectedRevisionID: "before", RequestDigest: strings.Repeat("a", 64), Epoch: 8, Sequence: 19, ReceiptDigest: strings.Repeat("c", 64), Durable: true}, nil
}

func execute(t *testing.T, in Start, queue, id string, owner Owner) (Receipt, error) {
	t.Helper()
	return runWithJournal(t, in, queue, id, owner, verifiedOriginal)
}

func runWithJournal(t *testing.T, in Start, queue, id string, owner Owner, journal Journal) (Receipt, error) {
	t.Helper()
	var suite testsuite.WorkflowTestSuite
	env := suite.NewTestWorkflowEnvironment()
	env.SetStartTime(epoch)
	env.SetStartWorkflowOptions(client.StartWorkflowOptions{ID: id, TaskQueue: queue})
	if err := Register(env, owner, journal); err != nil {
		t.Fatal(err)
	}
	env.ExecuteWorkflow("MemoryGovernanceWorkflow", in)
	if !env.IsWorkflowCompleted() {
		t.Fatal("workflow did not finish")
	}
	if err := env.GetWorkflowError(); err != nil {
		return Receipt{}, err
	}
	var out Receipt
	err := env.GetWorkflowResult(&out)
	return out, err
}

func TestIndependentGovernance(t *testing.T) {
	for _, op := range []string{"correction", "deletion"} {
		t.Run(op, func(t *testing.T) {
			in := input(op)
			var stages []string
			prev := ""
			out, err := execute(t, in, "support-ingestion", in.WorkflowID, func(ctx context.Context, c Command, run string) (Receipt, error) {
				info := activity.GetInfo(ctx)
				if c.Start != in || run == "" || run != info.WorkflowExecution.RunID || info.IsLocalActivity ||
					info.TaskQueue != "support-ingestion" || c.PreviousDigest != prev {
					return Receipt{}, errors.New("binding")
				}
				stages = append(stages, c.Stage)
				status := map[string]string{"register": "received", "begin": "applying", "settle": "completed"}[c.Stage]
				receipt := observe(c, status)
				receipt.Digest = strings.Repeat(string(rune('a'+len(stages))), 64)
				prev = receipt.Digest
				return receipt, nil
			})
			if err != nil || out.Status != "completed" || strings.Join(stages, ",") != "register,begin,settle" {
				t.Fatalf("invalid result: %v %v", stages, err)
			}
			if op == "deletion" && (!out.DenialCommitted || !out.RecoverySafe || out.PurgeStatus != "held") {
				t.Fatal("lost held denial")
			}
			if op == "correction" && out.ResultRevisionID != "after" {
				t.Fatal("missing published revision")
			}
		})
	}
}

func TestRegistrationResumesExistingState(t *testing.T) {
	for _, state := range []string{"completed", "rejected", "expired", "reconciliation_required", "applying"} {
		t.Run(state, func(t *testing.T) {
			in := input("deletion")
			var stages []string
			out, err := execute(t, in, Queue, in.WorkflowID, func(_ context.Context, c Command, _ string) (Receipt, error) {
				stages = append(stages, c.Stage)
				if c.Stage == "register" {
					return observe(c, state), nil
				}
				return observe(c, "completed"), nil
			})
			expected, status := "register", state
			if state == "applying" {
				expected, status = "register,settle", "completed"
			}
			if err != nil || strings.Join(stages, ",") != expected || out.Status != status {
				t.Fatalf("%v %v", stages, err)
			}
		})
	}
}

func TestInvalidStartNeverCallsOwner(t *testing.T) {
	for _, kind := range []string{"queue", "id", "namespace", "deadline", "operation", "digest", "version", "project"} {
		t.Run(kind, func(t *testing.T) {
			in := input("correction")
			queue, id := Queue, in.WorkflowID
			switch kind {
			case "queue":
				queue = "support-control"
			case "id":
				id = "memory-request/different"
			case "namespace":
				in.Namespace = "different"
			case "deadline":
				in.DeadlineUnix = epoch.Unix()
			case "operation":
				in.Operation = "submission"
			case "digest":
				in.RequestDigest = "bad"
			case "version":
				in.Version = 2
			case "project":
				in.ProjectID = ""
			}
			count := 0
			_, err := execute(t, in, queue, id, func(_ context.Context, c Command, _ string) (Receipt, error) {
				count++
				return observe(c, "completed"), nil
			})
			if err == nil || count != 0 {
				t.Fatalf("invalid start reached owner: %d", count)
			}
		})
	}
}

func TestLostTransitionCannotBecomeSuccessOrNewMutation(t *testing.T) {
	in := input("deletion")
	writes := 0
	_, err := execute(t, in, Queue, in.WorkflowID, func(_ context.Context, c Command, _ string) (Receipt, error) {
		if c.Stage == "register" {
			return observe(c, "received"), nil
		}
		writes++
		return Receipt{}, errors.New("sensitive backend detail")
	})
	if err == nil || writes != 1 || strings.Contains(err.Error(), "sensitive backend detail") {
		t.Fatalf("unsafe replay: %d %v", writes, err)
	}
}

func TestClosedStart(t *testing.T) {
	in := input("correction")
	body, err := json.Marshal(in)
	if err != nil {
		t.Fatal(err)
	}
	for _, fragment := range []string{`"case_id":"case"`, `"operation":"deletion"`, `"reason":"private"`, `"worker":"privileged"`} {
		var other Start
		if json.Unmarshal([]byte("{"+fragment+","+string(body[1:])), &other) == nil {
			t.Fatal("accepted additional input")
		}
	}
}

func TestReceiptCannotChangeRequestOrReportUnsupportedCompletion(t *testing.T) {
	for _, kind := range []string{"project", "key", "digest", "previous", "stage", "denial", "pending", "unsafe", "no-journal", "journal-only", "unresolved-purge", "revision", "correction-hold", "unchanged-revision", "phantom-revision", "unknown"} {
		t.Run(kind, func(t *testing.T) {
			op := "deletion"
			if kind == "correction-hold" || kind == "unchanged-revision" || kind == "phantom-revision" {
				op = "correction"
			}
			in := input(op)
			var count int
			_, err := execute(t, in, Queue, in.WorkflowID, func(_ context.Context, c Command, _ string) (Receipt, error) {
				count++
				r := observe(c, "completed")
				switch kind {
				case "project":
					r.Command.Start.ProjectID = "other"
				case "key":
					r.Command.Start.RequestID = "other"
				case "digest":
					r.Digest = "invalid"
				case "previous":
					r.Command.PreviousDigest = strings.Repeat("1", 64)
				case "stage":
					r.Command.Stage = "settle"
				case "denial":
					r.DenialCommitted = false
				case "pending":
					r.PurgeStatus = "pending"
				case "unsafe":
					r.RecoverySafe = false
					r.JournalDigest = ""
				case "no-journal":
					r.JournalDigest = ""
				case "journal-only":
					r.RecoverySafe = false
				case "unresolved-purge":
					r.Status = "reconciliation_required"
					r.PurgeStatus = "pending"
				case "revision":
					r.ResultRevisionID = "forged"
				case "correction-hold":
					r.PurgeStatus = "held"
				case "unchanged-revision":
					r.ResultRevisionID = c.Start.ExpectedRevisionID
				case "phantom-revision":
					r.Status = "rejected"
				case "unknown":
					r.Status = "ignored"
				}
				return r, nil
			})
			if err == nil || count != 1 {
				t.Fatalf("unsupported result escaped verification: %d %v", count, err)
			}
		})
	}
}

func TestPriorReceiptDigestCannotAttestADifferentState(t *testing.T) {
	in := input("deletion")
	calls := 0
	_, err := execute(t, in, Queue, in.WorkflowID, func(_ context.Context, c Command, _ string) (Receipt, error) {
		calls++
		if c.Stage == "register" {
			return observe(c, "applying"), nil
		}
		r := observe(c, "completed")
		r.Digest = c.PreviousDigest
		return r, nil
	})
	if err == nil || calls != 2 {
		t.Fatal("reused receipt accepted")
	}
}

func TestWorkflowBounds(t *testing.T) {
	for _, stage := range []string{"register", "begin", "settle"} {
		for _, remaining := range []time.Duration{3 * time.Second, 20 * time.Second, 120 * time.Second} {
			opts := options(stage, remaining)
			want := int32(1)
			if stage == "register" {
				want = 5
			}
			if opts.ScheduleToCloseTimeout != min(remaining, time.Minute) ||
				opts.StartToCloseTimeout != min(remaining, 10*time.Second) ||
				opts.RetryPolicy.MaximumAttempts != want || opts.ScheduleToStartTimeout != 0 || opts.TaskQueue != Queue {
				t.Fatal("incorrect timeout or retry")
			}
		}
	}
}

func TestOutOfOrderActivityReceipt(t *testing.T) {
	for _, stage := range []string{"begin", "settle"} {
		c := Command{Start: input("deletion"), Stage: stage, PreviousDigest: strings.Repeat("a", 64)}
		if observe(c, "received").matches(c) {
			t.Fatal("returned to received")
		}
		if stage == "settle" && observe(c, "applying").matches(c) {
			t.Fatal("unbounded settle loop")
		}
	}
}

func TestNoActivityOutsideSDK(t *testing.T) {
	c := Command{Start: input("correction"), Stage: "register"}
	if _, err := (activities{}).advance(context.Background(), c); err == nil {
		t.Fatal("no activity context")
	}
	var suite testsuite.WorkflowTestSuite
	if Register(suite.NewTestWorkflowEnvironment(), nil, verifiedOriginal) == nil {
		t.Fatal("missing owner")
	}
}

func TestCommandAndReceiptRejectMalformedEnvelope(t *testing.T) {
	c := Command{Start: input("deletion"), Stage: "register"}
	r := observe(c, "received")
	b, err := json.Marshal(r)
	if err != nil {
		t.Fatal(err)
	}
	for _, key := range []string{`"command":`, `"start":`, `"schema_version":`, `"receipt_digest":`} {
		bad := strings.Replace(string(b), key, `"private_reason":"never",`+key, 1)
		var result Receipt
		if err := json.Unmarshal([]byte(bad), &result); err == nil || strings.Contains(err.Error(), "never") {
			t.Fatal("bad envelope or disclosure")
		}
	}
}

func TestUnauthorizedInvocationCannotReachTheOwner(t *testing.T) {
	for _, mode := range []string{"case-child", "wrong-workflow", "wrong-activity-queue", "wrong-identity", "activity-expiry", "local"} {
		t.Run(mode, func(t *testing.T) {
			in := input("deletion")
			var suite testsuite.WorkflowTestSuite
			env := suite.NewTestWorkflowEnvironment()
			env.SetStartTime(epoch)
			id := in.WorkflowID
			if mode == "case-child" {
				id = "case-workflow"
			}
			env.SetStartWorkflowOptions(client.StartWorkflowOptions{ID: id, TaskQueue: Queue})
			calls := 0
			if err := Register(env, Owner(func(_ context.Context, c Command, _ string) (Receipt, error) {
				calls++
				return observe(c, "completed"), nil
			}), verifiedOriginal); err != nil {
				t.Fatal(err)
			}
			driver := func(ctx workflow.Context) error {
				if mode == "case-child" {
					ctx = workflow.WithChildOptions(ctx, workflow.ChildWorkflowOptions{WorkflowID: in.WorkflowID, TaskQueue: Queue})
					return workflow.ExecuteChildWorkflow(ctx, WorkflowName, in).Get(ctx, nil)
				}
				c := Command{Start: in, Stage: "register"}
				if mode == "wrong-identity" {
					c.Start.WorkflowID = "memory-request/other"
				}
				if mode == "activity-expiry" {
					c.Start.DeadlineUnix = epoch.Unix()
				}
				if mode == "local" {
					ctx = workflow.WithLocalActivityOptions(ctx, workflow.LocalActivityOptions{StartToCloseTimeout: time.Second, RetryPolicy: &temporal.RetryPolicy{MaximumAttempts: 1}})
					return workflow.ExecuteLocalActivity(ctx, ActivityName, c).Get(ctx, nil)
				}
				opts := options("register", time.Minute)
				if mode == "wrong-activity-queue" {
					opts.TaskQueue = "support-control"
				}
				return workflow.ExecuteActivity(workflow.WithActivityOptions(ctx, opts), ActivityName, c).Get(ctx, nil)
			}
			// The registry for a harness workflow must not replace an existing registration.
			other := suite.NewTestWorkflowEnvironment()
			if mode == "case-child" || mode == "wrong-workflow" {
				env.RegisterWorkflowWithOptions(driver, workflow.RegisterOptions{Name: "OtherWorkflow"})
				env.ExecuteWorkflow("OtherWorkflow")
			} else {
				a := activities{owner: Owner(func(_ context.Context, c Command, _ string) (Receipt, error) {
					calls++
					return observe(c, "completed"), nil
				})}
				other.RegisterActivityWithOptions(a.advance, activity.RegisterOptions{Name: ActivityName})
				other.RegisterWorkflowWithOptions(driver, workflow.RegisterOptions{Name: WorkflowName})
				other.SetStartTime(epoch)
				other.SetStartWorkflowOptions(client.StartWorkflowOptions{ID: id, TaskQueue: Queue})
				other.ExecuteWorkflow(WorkflowName)
				env = other
			}
			if env.GetWorkflowError() == nil || calls != 0 {
				t.Fatalf("unauthorized entry: %d", calls)
			}
		})
	}
}

func TestClosedTypedPayloads(t *testing.T) {
	s := input("correction")
	b, _ := json.Marshal(s)
	for _, replacement := range []string{`"schema_version":null`, `"schema_version":1.0`, `"SCHEMA_VERSION":1`, `"schema_version":true`} {
		var result Start
		if json.Unmarshal([]byte(strings.Replace(string(b), `"schema_version":1`, replacement, 1)), &result) == nil {
			t.Fatal("ambiguous input")
		}
	}
	c := Command{Start: input("deletion"), Stage: "register"}
	r := observe(c, "completed")
	r.PurgeStatus = "ignored"
	if r.matches(c) {
		t.Fatal("unknown purge state")
	}
}

func TestNoAccidentalRegistrationOfNilOwner(t *testing.T) {
	var suite testsuite.WorkflowTestSuite
	var owner Owner
	if Register(suite.NewTestWorkflowEnvironment(), owner, verifiedOriginal) == nil {
		t.Fatal("nil owner registered")
	}
}

func TestRegistrationRetryBudget(t *testing.T) {
	for _, trial := range []struct {
		name    string
		failFor int
		tries   int
		success bool
	}{
		{"temporary", 2, 3, true}, {"exhausted", 8, 5, false},
	} {
		t.Run(trial.name, func(t *testing.T) {
			in := input("correction")
			attempts := 0
			out, err := execute(t, in, Queue, in.WorkflowID, func(ctx context.Context, c Command, _ string) (Receipt, error) {
				attempts++
				if c.Stage != "register" || int(activity.GetInfo(ctx).Attempt) != attempts {
					return Receipt{}, errors.New("bad retry")
				}
				if attempts <= trial.failFor {
					return Receipt{}, ErrRegistrationUnavailable
				}
				return observe(c, "completed"), nil
			})
			if attempts != trial.tries || (err == nil) != trial.success || trial.success && out.Status != "completed" {
				t.Fatalf("attempts %d, outcome %v", attempts, err)
			}
		})
	}
}

func TestRegistrationErrorCannotRestartAnotherStage(t *testing.T) {
	for _, status := range []string{"received", "applying"} {
		t.Run(status, func(t *testing.T) {
			in := input("deletion")
			calls := 0
			_, err := execute(t, in, Queue, in.WorkflowID, func(_ context.Context, c Command, _ string) (Receipt, error) {
				calls++
				if c.Stage == "register" {
					return observe(c, status), nil
				}
				return Receipt{}, ErrRegistrationUnavailable
			})
			if err == nil || calls != 2 {
				t.Fatalf("unexpected write retry: %d", calls)
			}
		})
	}
}

func TestWorkflowChecksTheReturnedEnvelope(t *testing.T) {
	// Supply an inconsistent response through the SDK conversion layer. A
	// foreign Activity result must not become a workflow success.
	var suite testsuite.WorkflowTestSuite
	env := suite.NewTestWorkflowEnvironment()
	in := input("correction")
	env.SetStartWorkflowOptions(client.StartWorkflowOptions{ID: in.WorkflowID, TaskQueue: Queue})
	env.SetStartTime(epoch)
	env.RegisterWorkflowWithOptions(MemoryGovernanceWorkflow, workflow.RegisterOptions{Name: WorkflowName})
	calls := 0
	env.RegisterActivityWithOptions(func(_ context.Context, c Command) (Receipt, error) {
		calls++
		r := observe(c, "completed")
		r.Command.Start.ProjectID = "other"
		return r, nil
	}, activity.RegisterOptions{Name: ActivityName})
	env.ExecuteWorkflow(WorkflowName, in)
	if env.GetWorkflowError() == nil || calls != 1 {
		t.Fatal("foreign response passed")
	}
}

func TestJournalCannotDisappearAfterAcknowledgement(t *testing.T) {
	in := input("deletion")
	calls := 0
	_, err := execute(t, in, Queue, in.WorkflowID, func(_ context.Context, c Command, _ string) (Receipt, error) {
		calls++
		if c.Stage == "register" {
			r := observe(c, "applying")
			r.RecoverySafe = true
			r.JournalSequence = 19
			r.JournalDigest = strings.Repeat("c", 64)
			return r, nil
		}
		return observe(c, "reconciliation_required"), nil
	})
	if err == nil || calls != 2 {
		t.Fatalf("dropped prior journal acknowledgement, %d calls", calls)
	}
}

func TestOwnerCannotSubstituteAnIndependentJournalReceipt(t *testing.T) {
	in := input("deletion")
	_, err := execute(t, in, Queue, in.WorkflowID, func(_ context.Context, c Command, _ string) (Receipt, error) {
		r := observe(c, "completed")
		r.JournalDigest = strings.Repeat("f", 64)
		return r, nil
	})
	if err == nil {
		t.Fatal("accepted an unrelated journal digest")
	}
}
