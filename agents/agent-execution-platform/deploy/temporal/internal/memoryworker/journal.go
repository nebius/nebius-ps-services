package memoryworker

import "context"

// JournalKey is the independently stored denial lookup identity. Never send
// the expected journal digest or a candidate result to the journal reader.
type JournalKey struct {
	TenantID, ProjectID, RequestID string
}

// DenialRecord is content-free. The external journal owner verifies integrity
// and durability outside the Memory database's rollback domain before return.
type DenialRecord struct {
	Key                                         JournalKey
	MemoryID, ExpectedRevisionID, RequestDigest string
	Epoch, Sequence                             uint64
	ReceiptDigest                               string
	Durable                                     bool
}

// Journal reads the original protected denial, independently of the transition.
type Journal func(context.Context, JournalKey) (DenialRecord, error)

func (r Receipt) verified(ctx context.Context, read Journal) bool {
	if !r.RecoverySafe {
		return true
	}
	if read == nil {
		return false
	}
	s := r.Command.Start
	key := JournalKey{TenantID: s.TenantID, ProjectID: s.ProjectID, RequestID: s.RequestID}
	record, err := read(ctx, key)
	return err == nil && record.Durable && record.Key == key &&
		record.MemoryID == s.MemoryID && record.ExpectedRevisionID == s.ExpectedRevisionID &&
		record.RequestDigest == s.RequestDigest && record.Epoch == r.DenialEpoch &&
		record.Sequence == r.JournalSequence && record.ReceiptDigest == r.JournalDigest
}

// A later transition cannot drop or replace the original committed denial.
// Replaying the same history must preserve an acknowledged journal position.
func (r Receipt) follows(previous Receipt) bool {
	if previous.Digest == "" {
		return true
	}
	if previous.DenialEpoch != r.DenialEpoch {
		return false
	}
	if previous.PurgeStatus == "completed" && r.PurgeStatus != "completed" {
		return false
	}
	return !previous.RecoverySafe || (r.RecoverySafe && r.JournalDigest == previous.JournalDigest && r.JournalSequence == previous.JournalSequence)
}
