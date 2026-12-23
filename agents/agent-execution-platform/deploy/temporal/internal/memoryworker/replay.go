package memoryworker

import (
	"context"
	"errors"
)

// ErrQuarantined deliberately carries no record, owner error or permission detail.
var ErrQuarantined = errors.New("memory denial replay requires quarantine")

// RecoveryScope binds a sealed denial cut to an independently allocated recovery
// generation. A restored database counter cannot establish this binding.
type RecoveryScope struct {
	TenantID, ProjectID                 string
	PriorGeneration, RecoveryGeneration string
	CutID                               string
}

func (s RecoveryScope) valid() bool {
	return textID(s.TenantID) && textID(s.ProjectID) && textID(s.CutID) &&
		textID(s.PriorGeneration) && textID(s.RecoveryGeneration) && s.PriorGeneration != s.RecoveryGeneration
}

// JournalEntry references a single durable receipt in the verified barrier.
type JournalEntry struct {
	RequestID     string
	Sequence      uint64
	ReceiptDigest string
}

// Barrier comes from independent recovery custody. Count and completeness
// must come from the sealed cut, never from the restored rows or last ID.
type Barrier struct {
	Scope    RecoveryScope
	Count    uint64
	Complete bool
	Entries  []JournalEntry
}

// AppliedDenial describes the restored target's observed state. A hold
// prevents physical purge but never restores permission to serve content.
type AppliedDenial struct {
	Record      DenialRecord
	Generation  string
	Denied      bool
	PurgeStatus string
}

type Replay struct {
	Scope                        RecoveryScope
	WritersFenced, ServingFenced bool
	Entries                      []AppliedDenial
}

func (a AppliedDenial) valid(s RecoveryScope) bool {
	r := a.Record
	return a.Denied && (a.PurgeStatus == "completed" || a.PurgeStatus == "held") &&
		a.Generation == s.RecoveryGeneration && r.Key.TenantID == s.TenantID &&
		r.Key.ProjectID == s.ProjectID && identifier.MatchString(r.Key.RequestID) &&
		identifier.MatchString(r.MemoryID) && textID(r.ExpectedRevisionID) && digest.MatchString(r.RequestDigest) &&
		r.Durable && r.Epoch > 0 && r.Sequence > 0 && digest.MatchString(r.ReceiptDigest)
}

// CheckReplay compares a supplied complete scope with the target under its
// existing fences. The caller holds the fences, verifies independent cut
// custody, and supplies a journal reader for that cut. Success establishes
// only correspondence. It never releases quarantine or enables retrieval.
func CheckReplay(ctx context.Context, barrier Barrier, target Replay, read Journal) error {
	if ctx == nil || ctx.Err() != nil || read == nil || !barrier.Complete || !barrier.Scope.valid() ||
		target.Scope != barrier.Scope || !target.ServingFenced || !target.WritersFenced ||
		uint64(len(barrier.Entries)) != barrier.Count || len(target.Entries) != len(barrier.Entries) {
		return ErrQuarantined
	}
	// Sequences may skip other projects. Require each scoped request exactly
	// once and in commit order in the independent manifest.
	// The caller owns both slices. Pin their values before the first call
	// outside this package so a reader cannot redirect a later lookup.
	manifest := append([]JournalEntry(nil), barrier.Entries...)
	applied := append([]AppliedDenial(nil), target.Entries...)
	expected := make(map[string]JournalEntry, len(manifest))
	var previous uint64
	for _, e := range manifest {
		if _, duplicate := expected[e.RequestID]; duplicate || e.Sequence <= previous ||
			!identifier.MatchString(e.RequestID) || !digest.MatchString(e.ReceiptDigest) || ctx.Err() != nil {
			return ErrQuarantined
		}
		expected[e.RequestID] = e
		previous = e.Sequence
	}
	for _, a := range applied {
		r := a.Record
		e, ok := expected[r.Key.RequestID]
		if !ok || !a.valid(target.Scope) || e.Sequence != r.Sequence || e.ReceiptDigest != r.ReceiptDigest || ctx.Err() != nil {
			return ErrQuarantined
		}
		delete(expected, r.Key.RequestID)
	}
	// Do not read the journal for a different scope or an incomplete replay.
	for i, a := range applied {
		if ctx.Err() != nil || target.Entries[i] != a || barrier.Entries[i] != manifest[i] {
			return ErrQuarantined
		}
		record, err := read(ctx, a.Record.Key)
		if err != nil || record != a.Record || ctx.Err() != nil {
			return ErrQuarantined
		}
	}
	for i := range applied {
		if target.Entries[i] != applied[i] || barrier.Entries[i] != manifest[i] {
			return ErrQuarantined
		}
	}
	return nil
}
