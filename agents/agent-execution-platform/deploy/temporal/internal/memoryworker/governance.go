// Package memoryworker coordinates top-level Memory requests. A worker composition
// must supply the Memory owner. This package has no database or purge authority.
package memoryworker

import (
	"context"
	"encoding/json"
	"errors"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/nebius/nebius-ps-services/agents/agent-execution-platform/deploy/temporal/internal/wirejson"
	"go.temporal.io/sdk/activity"
	"go.temporal.io/sdk/temporal"
	"go.temporal.io/sdk/workflow"
)

const (
	Queue        = "support-ingestion"
	WorkflowName = "MemoryGovernanceWorkflow"
	ActivityName = "advance_memory_request"
)

var (
	// ErrRegistrationUnavailable denotes only a transient failure to read
	// the original registration. Never return it for an uncertain mutation.
	ErrRegistrationUnavailable = errors.New("memory registration unavailable")
	identifier                 = regexp.MustCompile("^[a-zA-Z0-9_-]{1,512}$")
	digest                     = regexp.MustCompile("^[a-f0-9]{64}$")
	invalid                    = errors.New("invalid memory governance input")
)

// Start contains only coordinates of an already admitted immutable request.
// Neither the reason nor a proposed replacement belongs in workflow history.
type Start struct {
	Version            int    `json:"schema_version"`
	Namespace          string `json:"temporal_namespace"`
	TenantID           string `json:"tenant_id"`
	ProjectID          string `json:"application_project_id"`
	MemoryID           string `json:"memory_id"`
	RequestID          string `json:"request_id"`
	WorkflowID         string `json:"workflow_id"`
	Operation          string `json:"operation"`
	ExpectedRevisionID string `json:"expected_revision_id"`
	RequestDigest      string `json:"request_digest"`
	DeadlineUnix       int64  `json:"deadline_unix"`
}

// Command chains a transition to the exact preceding receipt. The owner uses
// request identity and stage, never an Activity attempt, as the transition key.
type Command struct {
	Start          Start  `json:"start"`
	Stage          string `json:"stage"`
	PreviousDigest string `json:"previous_digest"`
}

// Receipt is an internal projection of the owner's persisted transition.
// RecoverySafe requires the owner's authenticated independent journal receipt.
// A retention hold is distinct from a successful physical purge.
type Receipt struct {
	Command          Command `json:"command"`
	Digest           string  `json:"receipt_digest"`
	Status           string  `json:"status"`
	ResultRevisionID string  `json:"result_revision_id"`
	DenialEpoch      uint64  `json:"denial_epoch"`
	JournalSequence  uint64  `json:"journal_sequence"`
	DenialCommitted  bool    `json:"denial_committed"`
	JournalDigest    string  `json:"journal_digest"`
	RecoverySafe     bool    `json:"recovery_safe"`
	PurgeStatus      string  `json:"purge_status"`
}

func decode(raw []byte, names string, out any) error {
	obj, err := wirejson.Object(raw, 16384, 64)
	fields := strings.Fields(names)
	if err != nil || len(fields) != len(obj) {
		return invalid
	}
	for _, key := range fields {
		if obj[key] == nil {
			return invalid
		}
	}
	if json.Unmarshal(raw, out) != nil {
		return invalid
	}
	return nil
}

func (s *Start) UnmarshalJSON(raw []byte) error {
	type plain Start
	var v plain
	if err := decode(raw, "schema_version temporal_namespace tenant_id application_project_id memory_id request_id workflow_id operation expected_revision_id request_digest deadline_unix", &v); err != nil {
		return err
	}
	*s = Start(v)
	return nil
}
func (c *Command) UnmarshalJSON(raw []byte) error {
	type plain Command
	var v plain
	if err := decode(raw, "start stage previous_digest", &v); err != nil {
		return err
	}
	*c = Command(v)
	return nil
}
func (r *Receipt) UnmarshalJSON(raw []byte) error {
	type plain Receipt
	var v plain
	if err := decode(raw, "command receipt_digest status result_revision_id denial_epoch journal_sequence denial_committed journal_digest recovery_safe purge_status", &v); err != nil {
		return err
	}
	*r = Receipt(v)
	return nil
}

func textID(s string) bool {
	return s != "" && utf8.ValidString(s) && utf8.RuneCountInString(s) <= 512 && !strings.ContainsRune(s, 0)
}

func (s Start) valid() bool {
	opaque, ok := strings.CutPrefix(s.WorkflowID, "memory-request/")
	return s.Version == 1 && ok && identifier.MatchString(opaque) && textID(s.WorkflowID) &&
		textID(s.Namespace) && textID(s.TenantID) && textID(s.ProjectID) && textID(s.ExpectedRevisionID) &&
		identifier.MatchString(s.MemoryID) && identifier.MatchString(s.RequestID) &&
		(s.Operation == "deletion" || s.Operation == "correction") && digest.MatchString(s.RequestDigest) &&
		s.DeadlineUnix > 0 && s.DeadlineUnix <= 253402300799
}

func (c Command) valid() bool {
	return c.Start.valid() && ((c.Stage == "register" && c.PreviousDigest == "") ||
		((c.Stage == "begin" || c.Stage == "settle") && digest.MatchString(c.PreviousDigest)))
}

func (r Receipt) matches(c Command) bool {
	if r.Command != c || !digest.MatchString(r.Digest) || r.Digest == c.PreviousDigest {
		return false
	}
	switch r.Status {
	case "received":
		if c.Stage != "register" {
			return false
		}
	case "applying":
		if c.Stage == "settle" {
			return false
		}
	case "completed", "expired", "rejected", "reconciliation_required":
	default:
		return false
	}
	if c.Start.Operation == "correction" {
		if r.DenialEpoch != 0 || r.JournalSequence != 0 || r.DenialCommitted || r.RecoverySafe || r.PurgeStatus != "" || r.JournalDigest != "" {
			return false
		}
		if r.Status == "completed" {
			return textID(r.ResultRevisionID) && r.ResultRevisionID != c.Start.ExpectedRevisionID
		}
		return r.ResultRevisionID == ""
	}
	if r.DenialEpoch == 0 || r.ResultRevisionID != "" || !r.DenialCommitted {
		return false
	}
	if r.RecoverySafe {
		if r.JournalSequence == 0 || !digest.MatchString(r.JournalDigest) {
			return false
		}
	} else if r.JournalSequence != 0 || r.JournalDigest != "" {
		return false
	}
	switch r.PurgeStatus {
	case "pending", "held", "completed":
	default:
		return false
	}
	switch r.Status {
	case "completed":
		return r.RecoverySafe && r.PurgeStatus != "pending"
	case "reconciliation_required":
		return r.PurgeStatus == "held"
	default:
		return true
	}
}

// Owner must authenticate the live worker and original start, check the
// deadline and fences inside each commit, serialize against PreviousDigest,
// and replay saved outcomes. Register observes existing state without
// reapplying a mutation. Uncertain transitions require explicit resolution.
type Owner func(context.Context, Command, string) (Receipt, error)

type registry interface {
	RegisterActivityWithOptions(interface{}, activity.RegisterOptions)
	RegisterWorkflowWithOptions(interface{}, workflow.RegisterOptions)
}

type activities struct {
	owner   Owner
	journal Journal
}

// Register binds both SDK names. It neither starts a poller nor enrolls a build.
func Register(reg registry, owner Owner, journal Journal) error {
	if reg == nil || owner == nil || journal == nil {
		return invalid
	}
	a := activities{owner: owner, journal: journal}
	reg.RegisterActivityWithOptions(a.advance, activity.RegisterOptions{Name: ActivityName})
	reg.RegisterWorkflowWithOptions(MemoryGovernanceWorkflow, workflow.RegisterOptions{Name: WorkflowName})
	return nil
}

func refused() error {
	return temporal.NewNonRetryableApplicationError("Memory request context rejected", "invalid", nil)
}

func unresolved() error {
	return temporal.NewNonRetryableApplicationError("Memory request requires reconciliation", "reconciliation_required", nil)
}

func (a activities) advance(ctx context.Context, c Command) (Receipt, error) {
	if !activity.IsActivity(ctx) || !c.valid() {
		return Receipt{}, refused()
	}
	info := activity.GetInfo(ctx)
	s := c.Start
	if info.IsLocalActivity || info.ActivityRunID != "" || info.ActivityType.Name != ActivityName ||
		info.WorkflowType == nil || info.WorkflowType.Name != WorkflowName || info.TaskQueue != Queue ||
		info.Namespace != s.Namespace || info.WorkflowExecution.ID != s.WorkflowID || info.WorkflowExecution.RunID == "" ||
		time.Now().Unix() >= s.DeadlineUnix || ctx.Err() != nil {
		return Receipt{}, refused()
	}
	receipt, err := a.owner(ctx, c, info.WorkflowExecution.RunID)
	if ctx.Err() != nil || time.Now().Unix() >= s.DeadlineUnix {
		return Receipt{}, unresolved()
	}
	if c.Stage == "register" && err == ErrRegistrationUnavailable && receipt == (Receipt{}) {
		return Receipt{}, temporal.NewApplicationError("Memory registration unavailable", "transient")
	}
	if err != nil || !receipt.matches(c) || !receipt.verified(ctx, a.journal) || ctx.Err() != nil || time.Now().Unix() >= s.DeadlineUnix {
		return Receipt{}, unresolved()
	}
	return receipt, nil
}

func options(stage string, remaining time.Duration) workflow.ActivityOptions {
	attempts := int32(1)
	if stage == "register" {
		attempts = 5
	}
	return workflow.ActivityOptions{
		TaskQueue:              Queue,
		ScheduleToCloseTimeout: min(60*time.Second, remaining),
		StartToCloseTimeout:    min(10*time.Second, remaining),
		RetryPolicy:            &temporal.RetryPolicy{MaximumAttempts: attempts, InitialInterval: time.Second, BackoffCoefficient: 2, MaximumInterval: 10 * time.Second},
	}
}

// MemoryGovernanceWorkflow never waits for a case or starts another request.
// Observe registration first. A terminal or unresolved receipt is returned
// unchanged. The owner alone may settle an applying request.
func MemoryGovernanceWorkflow(ctx workflow.Context, s Start) (Receipt, error) {
	info := workflow.GetInfo(ctx)
	if !s.valid() || info.WorkflowExecution.ID != s.WorkflowID || info.WorkflowType.Name != WorkflowName ||
		info.Namespace != s.Namespace || info.TaskQueueName != Queue || info.ParentWorkflowExecution != nil ||
		info.CronSchedule != "" || info.Attempt > 1 || info.ContinuedExecutionRunID != "" {
		return Receipt{}, refused()
	}
	deadline := time.Unix(s.DeadlineUnix, 0).UTC()
	c := Command{Start: s, Stage: "register"}
	var previous Receipt
	for {
		remaining := deadline.Sub(workflow.Now(ctx)).Truncate(time.Second)
		if remaining <= 0 {
			return Receipt{}, unresolved()
		}
		call := workflow.WithActivityOptions(ctx, options(c.Stage, remaining))
		var r Receipt
		if err := workflow.ExecuteActivity(call, ActivityName, c).Get(ctx, &r); err != nil {
			if ctx.Err() != nil {
				return Receipt{}, ctx.Err()
			}
			return Receipt{}, unresolved()
		}
		if !r.matches(c) || !r.follows(previous) || !workflow.Now(ctx).Before(deadline) {
			return Receipt{}, unresolved()
		}
		switch r.Status {
		case "received":
			c.Stage = "begin"
		case "applying":
			c.Stage = "settle"
		default:
			return r, nil
		}
		c.PreviousDigest = r.Digest
		previous = r
	}
}
