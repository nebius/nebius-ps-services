package memoryworker

import (
	"context"
	"errors"
	"strings"
	"testing"
)

func snapshots() (Barrier, Replay, Journal) {
	scope := RecoveryScope{TenantID: "tenant", ProjectID: "project", PriorGeneration: "backup", RecoveryGeneration: "fenced-new", CutID: "sealed"}
	records := make(map[JournalKey]DenialRecord)
	barrier := Barrier{Scope: scope, Complete: true, Count: 3}
	replay := Replay{Scope: scope, ServingFenced: true, WritersFenced: true}
	for i, name := range []string{"first", "second", "third"} {
		record, _ := verifiedOriginal(context.Background(), JournalKey{})
		record.MemoryID = name
		record.Key.RequestID = name
		record.Sequence = []uint64{2, 7, 12}[i]
		record.ReceiptDigest = strings.Repeat(string(rune('b'+i)), 64)
		records[record.Key] = record
		barrier.Entries = append(barrier.Entries, JournalEntry{RequestID: name, Sequence: record.Sequence, ReceiptDigest: record.ReceiptDigest})
		replay.Entries = append(replay.Entries, AppliedDenial{Record: record, Generation: scope.RecoveryGeneration, Denied: true, PurgeStatus: "held"})
	}
	read := func(_ context.Context, k JournalKey) (DenialRecord, error) { return records[k], nil }
	return barrier, replay, read
}

func TestReconcileExactJournalSet(t *testing.T) {
	barrier, replay, read := snapshots()
	// Local enumeration may be unordered. The independent cut names the exact
	// scoped set, not every sequence allocated by a multi-project journal.
	replay.Entries[0], replay.Entries[2] = replay.Entries[2], replay.Entries[0]
	if err := CheckReplay(context.Background(), barrier, replay, read); err != nil {
		t.Fatal(err)
	}
	if replay.Entries[0].Record.Sequence != 12 {
		t.Fatal("mutated owner data")
	}
}

func TestUnknownOrIncompleteRecoveryRemainsQuarantined(t *testing.T) {
	for _, kind := range []string{"unknown", "nil", "empty", "missing-tail", "hole", "duplicate", "same-maximum", "manifest-truncated", "sequence", "reorder", "digest", "wrong-generation", "reuse", "other-cut", "old-writers", "serving", "other-project", "undurable", "local-revision", "denial", "held", "reader", "cancelled"} {
		t.Run(kind, func(t *testing.T) {
			barrier, replay, read := snapshots()
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			switch kind {
			case "unknown":
				barrier.Complete = false
			case "nil":
				read = nil
			case "empty":
				barrier.Entries = nil
				replay.Entries = nil
			case "missing-tail":
				replay.Entries = replay.Entries[:2]
			case "hole":
				replay.Entries = append(replay.Entries[:1], replay.Entries[2])
			case "duplicate":
				replay.Entries[0] = replay.Entries[1]
			case "same-maximum":
				replay.Entries[0].Record.Key.RequestID = "other"
			case "manifest-truncated":
				barrier.Entries = barrier.Entries[1:]
				replay.Entries = replay.Entries[1:]
			case "sequence":
				barrier.Entries[0].Sequence = barrier.Entries[1].Sequence
			case "reorder":
				barrier.Entries[1], barrier.Entries[0] = barrier.Entries[0], barrier.Entries[1]
			case "digest":
				barrier.Entries[1].ReceiptDigest = strings.Repeat("a", 64)
			case "wrong-generation":
				replay.Entries[1].Generation = "backup"
			case "reuse":
				barrier.Scope.RecoveryGeneration = "backup"
				replay.Scope = barrier.Scope
				for i := range replay.Entries {
					replay.Entries[i].Generation = "backup"
				}
			case "other-cut":
				replay.Scope.CutID = "earlier"
			case "old-writers":
				replay.WritersFenced = false
			case "serving":
				replay.ServingFenced = false
			case "other-project":
				replay.Entries[2].Record.Key.ProjectID = "other"
			case "undurable":
				replay.Entries[0].Record.Durable = false
			case "local-revision":
				replay.Entries[0].Record.ExpectedRevisionID = "different"
			case "denial":
				replay.Entries[1].Denied = false
			case "held":
				replay.Entries[1].PurgeStatus = "pending"
			case "reader":
				read = func(context.Context, JournalKey) (DenialRecord, error) {
					return DenialRecord{}, errors.New("protected diagnostic")
				}
			case "cancelled":
				cancel()
			}
			if err := CheckReplay(ctx, barrier, replay, read); err != ErrQuarantined {
				t.Fatalf("recovery was not quarantined: %v", err)
			}
		})
	}
}

func TestExplicitEmptyCutRequiresSameScopeAndBothFences(t *testing.T) {
	b, r, j := snapshots()
	b.Entries = nil
	b.Count = 0
	r.Entries = nil
	if err := CheckReplay(context.Background(), b, r, j); err != nil {
		t.Fatal(err)
	}
	b.Complete = false
	if err := CheckReplay(context.Background(), b, r, j); err != ErrQuarantined {
		t.Fatal("assumed empty cut")
	}
}

func TestReaderCannotRedirectLaterJournalLookups(t *testing.T) {
	for _, kind := range []string{"foreign", "denied", "barrier", "cancel"} {
		t.Run(kind, func(t *testing.T) {
			b, r, source := snapshots()
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			reads := 0
			redirected := false
			err := CheckReplay(ctx, b, r, func(ctx context.Context, k JournalKey) (DenialRecord, error) {
				reads++
				if k.ProjectID != "project" {
					redirected = true
				}
				if reads == 1 {
					switch kind {
					case "foreign":
						r.Entries[1].Record.Key.ProjectID = "other"
					case "denied":
						r.Entries[0].Denied = false
					case "barrier":
						b.Entries[1].Sequence++
					case "cancel":
						cancel()
					}
				}
				return source(ctx, k)
			})
			if err != ErrQuarantined || redirected {
				t.Errorf("accepted changed scope or looked up foreign identity: %v %v", err, redirected)
			}
		})
	}
}

func TestNoLookupForUnvalidatedReplay(t *testing.T) {
	b, r, _ := snapshots()
	r.Entries[2].Record.Key.ProjectID = "other"
	reads := 0
	err := CheckReplay(context.Background(), b, r, func(context.Context, JournalKey) (DenialRecord, error) { reads++; return DenialRecord{}, nil })
	if err != ErrQuarantined || reads != 0 {
		t.Fatalf("journal read without a complete scope %d", reads)
	}
}
