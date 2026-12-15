package caseworker

import (
	"bytes"
	"context"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"go.temporal.io/sdk/client"
	"go.temporal.io/sdk/temporal"
	"go.temporal.io/sdk/testsuite"
	"go.temporal.io/sdk/workflow"
)

func TestClosedInput(t *testing.T) {
	raw, _ := json.Marshal(input())
	var in InitialCreateInput
	if e := json.Unmarshal(raw, &in); e != nil || in != input() {
		t.Fatal(e)
	}
	for name, raw := range map[string][]byte{
		"extra":        append([]byte(`{"payload":{},`), raw[1:]...),
		"duplicate":    append([]byte(`{"schema_version":1,`), raw[1:]...),
		"float":        bytes.ReplaceAll(raw, []byte(`"generation":1`), []byte(`"generation":1.0`)),
		"exponent":     bytes.ReplaceAll(raw, []byte(`"schema_version":1`), []byte(`"schema_version":1e0`)),
		"surrogate":    bytes.ReplaceAll(raw, []byte(`"command"`), []byte(`"\ud800"`)),
		"invalid-utf8": bytes.ReplaceAll(raw, []byte(`"command"`), []byte{'"', 255, '"'}),
		"path":         bytes.ReplaceAll(raw, []byte(`"case-1"`), []byte(`"../case"`)),
		"nul":          bytes.ReplaceAll(raw, []byte(`"command"`), []byte(`"a\u0000"`)),
		"digest":       bytes.ReplaceAll(raw, []byte(strings.Repeat("a", 64)), []byte(strings.Repeat("A", 64))),
		"trailing":     append(append([]byte{}, raw...), []byte(`{}`)...),
	} {
		t.Run(name, func(t *testing.T) {
			var v InitialCreateInput
			if json.Unmarshal(raw, &v) == nil {
				t.Fatal("invalid input accepted")
			}
		})
	}
}
func TestPythonDecisionGoldens(t *testing.T) {
	// Golden digests are generated independently by the accepted Python
	// canonical_json over initial_application_sql.RECORD_FIELDS['decision'].
	samples := []struct{ text, digest string }{
		{"plain", "91cb7edf2b12faf0943d73f43a5a8fefaa5445056f9193badd92d10e63b0bcca"},
		{"quote\"slash\\control\n\t\b\f\r", "67bebce21ea83da1deb4de6764f1b7642d77b632ab6e5f861628321f8b344bcc"},
		{"é中😀\u2028\u2029", "6361d32bcb61c57a1870d7f5633e90fbd7a3535fff5520c2c71857e138f5b1ff"},
		{"e\u0301<>&\x01", "901ec3126fbfceb5882cb02ffc3a6d3d62d462a9326d8d4cfb02b8cb313d9877"},
	}
	for _, s := range samples {
		t.Run(s.digest[:8], func(t *testing.T) {
			in := input()
			in.CommandID = s.text
			in.WorkflowBindingID = s.text
			raw, e := in.request()
			if e != nil {
				t.Fatal(e)
			}
			m, e := object(raw, 4096)
			if e != nil || m["decision_digest"] != s.digest {
				t.Fatal("cross-language digest differs", m["decision_digest"], e)
			}
		})
	}
}
func TestActualSDKActivityContext(t *testing.T) {
	for _, name := range []string{"valid", "wrong-workflow-type", "wrong-queue", "wrong-namespace", "wrong-workflow-id", "local"} {
		t.Run(name, func(t *testing.T) {
			f := newFixture(t, nil)
			a, e := NewInitialCreate(f.client(t))
			if e != nil {
				t.Fatal(e)
			}
			var suite testsuite.WorkflowTestSuite
			env := suite.NewTestWorkflowEnvironment()
			a.Register(env)
			in := input()
			workflowName := "CaseWorkflow"
			queue := "support-control"
			if name == "wrong-workflow-type" {
				workflowName = "OtherWorkflow"
			}
			if name == "wrong-queue" {
				queue = "other"
			}
			if name == "wrong-namespace" {
				in.TemporalNamespace = "other"
			}
			if name == "wrong-workflow-id" {
				in.WorkflowID = "other"
			}
			env.SetStartWorkflowOptions(client.StartWorkflowOptions{ID: "case-workflow", TaskQueue: "support-control"})
			// Test-only workflow scaffolding exercises genuine SDK activity contexts.
			run := func(ctx workflow.Context) (CommandReceipt, error) {
				var r CommandReceipt
				if name == "local" {
					ctx = workflow.WithLocalActivityOptions(ctx, workflow.LocalActivityOptions{StartToCloseTimeout: 20 * time.Second, RetryPolicy: &temporal.RetryPolicy{MaximumAttempts: 1}})
					e := workflow.ExecuteLocalActivity(ctx, ActivityName, in).Get(ctx, &r)
					return r, e
				}
				ctx = workflow.WithActivityOptions(ctx, workflow.ActivityOptions{TaskQueue: queue, StartToCloseTimeout: 20 * time.Second, RetryPolicy: &temporal.RetryPolicy{MaximumAttempts: 1}})
				e := workflow.ExecuteActivity(ctx, ActivityName, in).Get(ctx, &r)
				return r, e
			}
			env.RegisterWorkflowWithOptions(run, workflow.RegisterOptions{Name: workflowName})
			env.ExecuteWorkflow(workflowName)
			if name == "valid" {
				if e := env.GetWorkflowError(); e != nil {
					t.Fatal(e)
				}
				var r CommandReceipt
				if e := env.GetWorkflowResult(&r); e != nil || r.Status != "applied" || f.calls.Load() != 1 {
					t.Fatal(e)
				}
			} else if env.GetWorkflowError() == nil || f.calls.Load() != 0 {
				t.Fatal("invalid SDK context accepted")
			}
		})
	}
}
func TestNonSDKAndStandaloneContext(t *testing.T) {
	f := newFixture(t, nil)
	a, _ := NewInitialCreate(f.client(t))
	if _, e := a.Commit(context.Background(), input()); e == nil {
		t.Fatal("ordinary context accepted")
	}
	var suite testsuite.WorkflowTestSuite
	env := suite.NewTestActivityEnvironment()
	env.SetExecuteActivitiesInWorkflow(false)
	a.Register(env)
	if _, e := env.ExecuteActivity(ActivityName, input()); e == nil {
		t.Fatal("standalone activity accepted")
	}
	if f.calls.Load() != 0 {
		t.Fatal("context refusal sent traffic")
	}
}
func TestReceiptSchemaRefusals(t *testing.T) {
	for name, change := range map[string]func(map[string]any){"run": func(m map[string]any) { m["run_id"] = "run" }, "generation": func(m map[string]any) { m["generation"] = 2 }, "sequence": func(m map[string]any) { m["sequence"] = 2 }, "extra": func(m map[string]any) { m["payload"] = "hidden" }, "applied-reason": func(m map[string]any) { m["reason_code"] = "reason" }, "negative-no-reason": func(m map[string]any) { m["status"] = "rejected"; m["projection_version"] = 0 }, "projection": func(m map[string]any) { m["projection_version"] = 0 }} {
		t.Run(name, func(t *testing.T) {
			m := applied()
			change(m)
			if _, e := receipt(canonical(m), input()); e == nil {
				t.Fatal("invalid receipt accepted")
			}
		})
	}
}
