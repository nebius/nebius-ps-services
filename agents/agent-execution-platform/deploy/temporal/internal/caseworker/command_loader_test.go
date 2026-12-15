package caseworker

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	commonpb "go.temporal.io/api/common/v1"
	"go.temporal.io/sdk/activity"
	"go.temporal.io/sdk/client"
	"go.temporal.io/sdk/converter"
	"go.temporal.io/sdk/interceptor"
	"go.temporal.io/sdk/temporal"
	"go.temporal.io/sdk/testsuite"
	"go.temporal.io/sdk/worker"
	"go.temporal.io/sdk/workflow"
	"golang.org/x/sys/unix"
)

func TestLoaderCancellationWhileJoiningOverridesSuccessfulPage(t *testing.T) {
	h := &loaderHeartbeats{block: make(chan struct{}), entered: make(chan struct{})}
	f := newLoaderFixture(t, func(w http.ResponseWriter, r *http.Request) {
		select {
		case <-h.entered:
			respond(w, loaderResult(loaderInput(), 2, 2))
		case <-r.Context().Done():
			return
		}
	})
	a, _ := NewCommandLoader(f.loaderClient(t))
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	type outcome struct {
		batch CommandBatch
		err   error
	}
	done := make(chan outcome, 1)
	go func() { b, e := executeLoaderActivity(a, loaderInput(), ctx, "valid", h); done <- outcome{b, e} }()
	// Observe the actual Load goroutine waiting at its heartbeat join. The
	// outbound heartbeat is separately held; no callback replaces client work.
	deadline := time.Now().Add(4 * time.Second)
	joining := false
	for time.Now().Before(deadline) {
		buf := make([]byte, 1<<20)
		stacks := string(buf[:runtime.Stack(buf, true)])
		for _, stack := range strings.Split(stacks, "\n\n") {
			if strings.Contains(stack, "[chan receive]") && strings.Contains(stack, ".(*CommandLoader).Load") && !strings.Contains(stack, "RecordHeartbeat(") {
				joining = true
			}
		}
		if joining && len(ownedCustodyDescriptors(t, f.original.CredentialDirectory)) == 0 {
			break
		}
		time.Sleep(time.Millisecond)
	}
	if !joining {
		cancel()
		close(h.block)
		<-done
		t.Fatal("actual heartbeat join not reached")
	}
	cancel()
	close(h.block)
	select {
	case result := <-done:
		if !temporal.IsCanceledError(result.err) || !reflect.DeepEqual(result.batch, CommandBatch{}) {
			t.Fatal("joined cancellation returned success", result.err)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("loader did not join")
	}
	assertMessageReleased(t, f)
}

type loaderDecodeCounter struct {
	converter.DataConverter
	attempts atomic.Int32
}

func (c *loaderDecodeCounter) FromPayloads(payloads *commonpb.Payloads, values ...interface{}) error {
	for _, value := range values {
		switch value.(type) {
		case *LoaderInput, *json.RawMessage:
			c.attempts.Add(1)
		}
	}
	return c.DataConverter.FromPayloads(payloads, values...)
}

func executeSerializedLoader(a *CommandLoader, raw json.RawMessage) (error, int32) {
	var suite testsuite.WorkflowTestSuite
	env := suite.NewTestWorkflowEnvironment()
	env.SetTestTimeout(10 * time.Second)
	counter := &loaderDecodeCounter{DataConverter: converter.GetDefaultDataConverter()}
	env.SetDataConverter(counter)
	env.SetStartWorkflowOptions(client.StartWorkflowOptions{ID: loaderInput().WorkflowID, TaskQueue: "support-control"})
	a.Register(env)
	run := func(ctx workflow.Context) error {
		ctx = workflow.WithActivityOptions(ctx, workflow.ActivityOptions{TaskQueue: "support-control", StartToCloseTimeout: 5 * time.Second, HeartbeatTimeout: 5 * time.Second, WaitForCancellation: true, RetryPolicy: &temporal.RetryPolicy{MaximumAttempts: 3, InitialInterval: time.Millisecond, BackoffCoefficient: 1}})
		var b CommandBatch
		return workflow.ExecuteActivity(ctx, loaderOperation, raw).Get(ctx, &b)
	}
	env.RegisterWorkflowWithOptions(run, workflow.RegisterOptions{Name: "CaseWorkflow"})
	env.ExecuteWorkflow("CaseWorkflow")
	return env.GetWorkflowError(), counter.attempts.Load()
}

func TestLoaderSerializedSemanticInvalidIsNonretryable(t *testing.T) {
	f := newLoaderFixture(t, nil)
	a, _ := NewCommandLoader(f.loaderClient(t))
	in := loaderInput()
	in.Limit = 101
	raw, e := json.Marshal(in)
	if e != nil {
		t.Fatal(e)
	}
	e, attempts := executeSerializedLoader(a, raw)
	var app *temporal.ApplicationError
	if !errors.As(e, &app) || app.Type() != "CaseCommandLoaderInvalid" || !app.NonRetryable() {
		t.Fatal("serialized invalid input escaped classification", e)
	}
	if f.calls.Load() != 0 || f.connections.Load() != 0 {
		t.Fatal("invalid input reached HTTP")
	}
	if attempts != 1 {
		t.Fatal("semantic refusal retried despite nonretryable classification", attempts)
	}
	assertMessageReleased(t, f)
}

func TestLoaderSerializedStrictRefusalsThroughSDK(t *testing.T) {
	valid, _ := json.Marshal(loaderInput())
	variants := map[string]json.RawMessage{
		"unknown":   append([]byte(`{"extra":1,`), valid[1:]...),
		"duplicate": append([]byte(`{"limit":2,`), valid[1:]...),
		"array":     json.RawMessage(`[]`), "null": json.RawMessage(`null`),
		"scalar":        json.RawMessage(`"input"`),
		"unsafe-cursor": bytes.Replace(valid, []byte(`"after_sequence":0`), []byte(`"after_sequence":9007199254740992`), 1),
		"boolean":       bytes.Replace(valid, []byte(`"generation":1`), []byte(`"generation":true`), 1),
		"float":         bytes.Replace(valid, []byte(`"after_sequence":0`), []byte(`"after_sequence":0.0`), 1),
		"nul":           bytes.Replace(valid, []byte(`"tenant"`), []byte(`"\u0000"`), 1),
		"surrogate":     bytes.Replace(valid, []byte(`"tenant"`), []byte(`"\ud800"`), 1),
	}
	large := loaderInput()
	large.TenantID = strings.Repeat("x", 17000)
	variants["oversize"], _ = json.Marshal(large)
	for name, raw := range variants {
		t.Run(name, func(t *testing.T) {
			var strict LoaderInput
			if json.Unmarshal(raw, &strict) == nil {
				t.Fatal("public strict decoder weakened")
			}
			f := newLoaderFixture(t, nil)
			a, _ := NewCommandLoader(f.loaderClient(t))
			err, attempts := executeSerializedLoader(a, raw)
			var app *temporal.ApplicationError
			if !errors.As(err, &app) || app.Type() != "CaseCommandLoaderInvalid" || !app.NonRetryable() || attempts != 1 {
				t.Fatal("SDK refusal classification/retry", attempts, err)
			}
			if f.calls.Load() != 0 || f.connections.Load() != 0 {
				t.Fatal("malformed input reached network")
			}
			assertMessageReleased(t, f)
		})
	}
}

func TestLoaderEscapedPageThroughActualSDKActivity(t *testing.T) {
	m := escapedLoaderPage()
	f := newLoaderFixture(t, func(w http.ResponseWriter, r *http.Request) { respond(w, m) })
	a, _ := NewCommandLoader(f.loaderClient(t))
	b, e := executeLoaderActivity(a, loaderInput(), context.Background(), "valid", nil)
	want, _, decodeErr := decodeCommandBatch(canonical(m), true)
	if e != nil || decodeErr != nil || !reflect.DeepEqual(b, want) || f.calls.Load() != 1 {
		t.Fatal("SDK Activity full escaped page", e)
	}
	assertMessageReleased(t, f)
}

type loaderHeartbeats struct {
	interceptor.WorkerInterceptorBase
	mu             sync.Mutex
	times          []time.Time
	details        int
	block, entered chan struct{}
}
type loaderInbound struct {
	interceptor.ActivityInboundInterceptorBase
	observe *loaderHeartbeats
}
type loaderOutbound struct {
	interceptor.ActivityOutboundInterceptorBase
	observe *loaderHeartbeats
}

func (h *loaderHeartbeats) InterceptActivity(ctx context.Context, next interceptor.ActivityInboundInterceptor) interceptor.ActivityInboundInterceptor {
	return &loaderInbound{interceptor.ActivityInboundInterceptorBase{Next: next}, h}
}
func (h *loaderInbound) Init(next interceptor.ActivityOutboundInterceptor) error {
	return h.Next.Init(&loaderOutbound{interceptor.ActivityOutboundInterceptorBase{Next: next}, h.observe})
}
func (h *loaderOutbound) RecordHeartbeat(ctx context.Context, details ...interface{}) {
	h.observe.mu.Lock()
	h.observe.times = append(h.observe.times, time.Now())
	h.observe.details += len(details)
	n := len(h.observe.times)
	h.observe.mu.Unlock()
	if n == 2 && h.observe.block != nil {
		close(h.observe.entered)
		<-h.observe.block
	}
	h.Next.RecordHeartbeat(ctx, details...)
}

// Test workflow only: one Activity, one attempt, no production polling/startup.
func executeLoaderActivity(a *CommandLoader, in LoaderInput, parent context.Context, variant string, h *loaderHeartbeats) (CommandBatch, error) {
	var suite testsuite.WorkflowTestSuite
	env := suite.NewTestWorkflowEnvironment()
	env.SetTestTimeout(25 * time.Second)
	options := worker.Options{BackgroundActivityContext: parent}
	if h != nil {
		options.Interceptors = []interceptor.WorkerInterceptor{h}
	}
	env.SetWorkerOptions(options)
	env.SetStartWorkflowOptions(client.StartWorkflowOptions{ID: in.WorkflowID, TaskQueue: "support-control"})
	name, queue, wname := loaderOperation, "support-control", "CaseWorkflow"
	if variant == "wrong-name" {
		name = "other"
		env.RegisterActivityWithOptions(a.Load, activity.RegisterOptions{Name: name})
	} else if variant == "local-typed" {
		env.RegisterActivityWithOptions(a.Load, activity.RegisterOptions{Name: name})
	} else {
		a.Register(env)
	}
	if variant == "wrong-queue" {
		queue = "other"
	}
	if variant == "wrong-workflow" {
		wname = "OtherWorkflow"
	}
	if variant == "wrong-id" {
		env.SetStartWorkflowOptions(client.StartWorkflowOptions{ID: "other", TaskQueue: queue})
	}
	run := func(ctx workflow.Context) (CommandBatch, error) {
		var b CommandBatch
		if variant == "local" || variant == "local-typed" || variant == "local-typed-to-wire" {
			ctx = workflow.WithLocalActivityOptions(ctx, workflow.LocalActivityOptions{StartToCloseTimeout: 20 * time.Second, RetryPolicy: &temporal.RetryPolicy{MaximumAttempts: 1}})
			var input any = in
			if variant == "local" {
				raw, e := json.Marshal(in)
				if e != nil {
					return b, e
				}
				input = json.RawMessage(raw)
			}
			e := workflow.ExecuteLocalActivity(ctx, name, input).Get(ctx, &b)
			return b, e
		}
		hb := 5 * time.Second
		if variant == "no-heartbeat" {
			hb = 0
		}
		if variant == "wrong-heartbeat" {
			hb = time.Second
		}
		ctx = workflow.WithActivityOptions(ctx, workflow.ActivityOptions{TaskQueue: queue, StartToCloseTimeout: 20 * time.Second, HeartbeatTimeout: hb, WaitForCancellation: true, RetryPolicy: &temporal.RetryPolicy{MaximumAttempts: 1}})
		e := workflow.ExecuteActivity(ctx, name, in).Get(ctx, &b)
		return b, e
	}
	env.RegisterWorkflowWithOptions(run, workflow.RegisterOptions{Name: wname})
	env.ExecuteWorkflow(wname)
	if e := env.GetWorkflowError(); e != nil {
		return CommandBatch{}, e
	}
	var b CommandBatch
	e := env.GetWorkflowResult(&b)
	return b, e
}
func TestLoaderSDKContextAndStatus(t *testing.T) {
	for _, variant := range []string{"valid", "wrong-name", "wrong-queue", "wrong-workflow", "wrong-id", "wrong-namespace", "local", "local-typed", "no-heartbeat", "wrong-heartbeat", "unavailable"} {
		t.Run(variant, func(t *testing.T) {
			var handler http.HandlerFunc
			if variant == "unavailable" {
				handler = func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(503) }
			}
			f := newLoaderFixture(t, handler)
			a, _ := NewCommandLoader(f.loaderClient(t))
			in := loaderInput()
			if variant == "wrong-namespace" {
				in.TemporalNamespace = "other"
			}
			h := &loaderHeartbeats{}
			b, e := executeLoaderActivity(a, in, context.Background(), variant, h)
			if variant == "valid" {
				if e != nil || len(b.Commands) != 2 || f.calls.Load() != 1 {
					t.Fatal("valid activity", e)
				}
			} else {
				var app *temporal.ApplicationError
				want := "CaseCommandLoaderInvalid"
				calls := int32(0)
				if variant == "unavailable" {
					want = "CaseCommandLoadUnavailable"
					calls = 1
				}
				if !errors.As(e, &app) || !app.NonRetryable() || app.Type() != want || !reflect.DeepEqual(b, CommandBatch{}) || f.calls.Load() != calls {
					t.Fatal("failure classification", e)
				}
			}
			h.mu.Lock()
			n, details := len(h.times), h.details
			h.mu.Unlock()
			if details != 0 || (variant == "valid" || variant == "unavailable") && n < 1 || variant != "valid" && variant != "unavailable" && n != 0 {
				t.Fatal("heartbeat boundary")
			}
			assertMessageReleased(t, f)
		})
	}
}
func TestLoaderRequiresConcreteClientAndWorkflowContext(t *testing.T) {
	if _, e := NewCommandLoader(nil); e == nil {
		t.Fatal("nil client")
	}
	f := newLoaderFixture(t, nil)
	a, _ := NewCommandLoader(f.loaderClient(t))
	for _, candidate := range []*CommandLoader{nil, {}, a} {
		if _, e := candidate.Load(context.Background(), loaderInput()); e == nil {
			t.Fatal("non-SDK")
		}
	}
	var suite testsuite.WorkflowTestSuite
	env := suite.NewTestActivityEnvironment()
	env.SetExecuteActivitiesInWorkflow(false)
	a.Register(env)
	if _, e := env.ExecuteActivity(loaderOperation, loaderInput()); e == nil {
		t.Fatal("standalone")
	}
	if f.calls.Load() != 0 {
		t.Fatal("context sent traffic")
	}
	assertMessageReleased(t, f)
}

func TestLoaderTypedLocalCallToSerializedEntryIsUnsupported(t *testing.T) {
	f := newLoaderFixture(t, nil)
	a, _ := NewCommandLoader(f.loaderClient(t))
	b, e := executeLoaderActivity(a, loaderInput(), context.Background(), "local-typed-to-wire", nil)
	var panicErr *temporal.PanicError
	if !errors.As(e, &panicErr) || !reflect.DeepEqual(b, CommandBatch{}) {
		t.Fatal("unsupported SDK argument dispatch boundary changed", e)
	}
	if f.calls.Load() != 0 || f.connections.Load() != 0 {
		t.Fatal("unsupported local call reached HTTP")
	}
	// This is a retained SDK reflection refusal, never a claimed successful
	// CaseCommandLoaderInvalid classification or a compatibility dispatch.
	assertMessageReleased(t, f)
}
func TestLoaderHeartbeatCadenceAndCancellationJoin(t *testing.T) {
	ended := make(chan struct{})
	f := newLoaderFixture(t, func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		<-r.Context().Done()
		close(ended)
	})
	a, _ := NewCommandLoader(f.loaderClient(t))
	h := &loaderHeartbeats{block: make(chan struct{}), entered: make(chan struct{})}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() {
		b, e := executeLoaderActivity(a, loaderInput(), ctx, "valid", h)
		if !reflect.DeepEqual(b, CommandBatch{}) {
			t.Error("cancel batch")
		}
		done <- e
	}()
	select {
	case <-h.entered:
	case <-time.After(4 * time.Second):
		cancel()
		close(h.block)
		<-done
		t.Fatal("heartbeat cadence missing")
	}
	cancel()
	select {
	case <-done:
		close(h.block)
		t.Fatal("returned before heartbeat joined")
	case <-time.After(30 * time.Millisecond):
	}
	close(h.block)
	select {
	case e := <-done:
		if !temporal.IsCanceledError(e) {
			t.Fatal("cancel became unavailable", e)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("activity unjoined")
	}
	select {
	case <-ended:
	case <-time.After(time.Second):
		t.Fatal("connection remains")
	}
	h.mu.Lock()
	count := len(h.times)
	delta := h.times[1].Sub(h.times[0])
	details := h.details
	h.mu.Unlock()
	if count != 2 || delta < 900*time.Millisecond || delta > 3*time.Second || details != 0 {
		t.Fatal("empty one-second SDK cadence")
	}
	time.Sleep(1100 * time.Millisecond)
	h.mu.Lock()
	after := len(h.times)
	h.mu.Unlock()
	if after != count {
		t.Fatal("heartbeat after return")
	}
	assertMessageReleased(t, f)
}

// Only this opt-in test reads fixture environment files; production has none.
func TestLoaderActivityTransportComponent(t *testing.T) {
	path := os.Getenv("AEP_CASE_LOADER_ACTIVITY_FIXTURE")
	if path == "" {
		t.Skip("requires declared local SQL/mTLS fixture")
	}
	raw, e := os.ReadFile(path)
	if e != nil {
		t.Fatal(e)
	}
	var setup struct {
		Original       OriginalFiles
		Input          LoaderInput
		Output, Cancel string
		CancelBefore   bool
	}
	if json.Unmarshal(raw, &setup) != nil {
		t.Fatal("component fixture")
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
					if _, e := os.Stat(setup.Cancel); e == nil {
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
	c, openErr := openCommandLoaderPrivateClient(setup.Original, uid, gid, uid, gid)
	var b CommandBatch
	var callErr error
	h := &loaderHeartbeats{}
	if openErr == nil {
		a, _ := NewCommandLoader(c)
		b, callErr = executeLoaderActivity(a, setup.Input, ctx, "valid", h)
	}
	if len(ownedCustodyDescriptors(t, setup.Original.CredentialDirectory)) != 0 {
		t.Fatal("custody descriptors remain")
	}
	lock, e := os.OpenFile(filepath.Join(setup.Original.CredentialDirectory, ".lock"), os.O_RDWR, 0)
	if e != nil {
		t.Fatal(e)
	}
	defer lock.Close()
	deadline := time.Now().Add(8 * time.Second)
	for {
		e = unix.Flock(int(lock.Fd()), unix.LOCK_EX|unix.LOCK_NB)
		if e == nil {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("custody remains")
		}
		time.Sleep(time.Millisecond)
	}
	if e = unix.Flock(int(lock.Fd()), unix.LOCK_UN); e != nil {
		t.Fatal(e)
	}
	if (openErr != nil || callErr != nil) && !reflect.DeepEqual(b, CommandBatch{}) {
		t.Fatal("failed load returned batch")
	}
	var app *temporal.ApplicationError
	unavailable := errors.As(callErr, &app) && app.Type() == "CaseCommandLoadUnavailable" && app.NonRetryable()
	h.mu.Lock()
	beats, details := len(h.times), h.details
	h.mu.Unlock()
	result := struct {
		Batch                                               CommandBatch
		OpenRefused, Unavailable, Canceled, CustodyReleased bool
		Heartbeats, HeartbeatDetails                        int
	}{b, openErr != nil, unavailable, temporal.IsCanceledError(callErr), true, beats, details}
	encoded, e := json.Marshal(result)
	if e != nil {
		t.Fatal(e)
	}
	if e = os.WriteFile(setup.Output, encoded, 0600); e != nil {
		t.Fatal(e)
	}
}
