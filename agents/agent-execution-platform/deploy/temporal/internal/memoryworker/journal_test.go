package memoryworker

import (
	"context"
	"errors"
	"strings"
	"testing"

	"go.temporal.io/sdk/testsuite"
)

func TestRecoveryAcknowledgementRequiresExactProtectedOriginal(t *testing.T) {
	for _, field := range []string{"original", "undurable", "read-error", "tenant", "project", "request", "memory", "revision", "digest", "epoch", "sequence", "receipt"} {
		t.Run(field, func(t *testing.T) {
			in := input("deletion")
			calls, reads := 0, 0
			receipt, err := runWithJournal(t, in, Queue, in.WorkflowID, func(_ context.Context, c Command, _ string) (Receipt, error) {
				calls++
				return observe(c, "completed"), nil
			}, func(ctx context.Context, key JournalKey) (DenialRecord, error) {
				reads++
				if key != (JournalKey{in.TenantID, in.ProjectID, in.RequestID}) {
					return DenialRecord{}, errors.New("wrong lookup scope")
				}
				original, err := verifiedOriginal(ctx, key)
				switch field {
				case "undurable":
					original.Durable = false
				case "read-error":
					err = errors.New("protected journal detail")
				case "tenant":
					original.Key.TenantID = "other"
				case "project":
					original.Key.ProjectID = "other"
				case "request":
					original.Key.RequestID = "other"
				case "memory":
					original.MemoryID = "other"
				case "revision":
					original.ExpectedRevisionID = "other"
				case "digest":
					original.RequestDigest = strings.Repeat("e", 64)
				case "epoch":
					original.Epoch++
				case "sequence":
					original.Sequence++
				case "receipt":
					original.ReceiptDigest = strings.Repeat("e", 64)
				}
				return original, err
			})
			if calls != 1 || reads != 1 {
				t.Fatalf("calls %d reads %d", calls, reads)
			}
			if field == "original" {
				if err != nil || !receipt.RecoverySafe || receipt.PurgeStatus != "held" {
					t.Fatalf("missing protected response: %v", err)
				}
			} else if err == nil || strings.Contains(err.Error(), "protected journal detail") || receipt != (Receipt{}) {
				t.Fatal("invalid proof escaped")
			}
		})
	}
}

func TestNoJournalAcknowledgementOnCorrectionOrUnresolvedDeletion(t *testing.T) {
	for _, op := range []string{"correction", "deletion"} {
		in := input(op)
		status := "completed"
		if op == "deletion" {
			status = "reconciliation_required"
		}
		reads := 0
		out, err := runWithJournal(t, in, Queue, in.WorkflowID, func(_ context.Context, c Command, _ string) (Receipt, error) {
			return observe(c, status), nil
		}, func(context.Context, JournalKey) (DenialRecord, error) { reads++; return DenialRecord{}, nil })
		if err != nil || out.Status != status || reads != 0 || out.RecoverySafe {
			t.Fatal("journal lookup without an acknowledgement")
		}
	}
}

func TestDenialContinuity(t *testing.T) {
	c := Command{Start: input("deletion"), Stage: "register"}
	first := observe(c, "completed")
	first.Status = "applying"
	next := first
	next.Status = "completed"
	if !next.follows(first) {
		t.Fatal("preserved barrier rejected")
	}
	for _, field := range []string{"epoch", "sequence", "digest", "purge"} {
		prior, after := first, next
		switch field {
		case "epoch":
			after.DenialEpoch++
		case "sequence":
			after.JournalSequence++
		case "digest":
			after.JournalDigest = strings.Repeat("e", 64)
		case "purge":
			prior.PurgeStatus = "completed"
		}
		if after.follows(prior) {
			t.Fatal("lost durable deletion state", field)
		}
	}
	if first.verified(context.Background(), nil) {
		t.Fatal("missing journal reader")
	}
	var suite testsuite.WorkflowTestSuite
	if Register(suite.NewTestWorkflowEnvironment(), func(context.Context, Command, string) (Receipt, error) { return Receipt{}, nil }, nil) == nil {
		t.Fatal("missing journal accepted")
	}
}

func TestNoImplicitEpochOrJournalPosition(t *testing.T) {
	c := Command{Start: input("deletion"), Stage: "register"}
	r := observe(c, "completed")
	r.JournalSequence = 0
	if r.matches(c) {
		t.Fatal("no position")
	}
	r = observe(c, "received")
	r.DenialEpoch = 0
	if r.matches(c) {
		t.Fatal("no denial")
	}
	r = observe(c, "received")
	r.JournalSequence = 19
	if r.matches(c) {
		t.Fatal("unacknowledged journal position")
	}
}
