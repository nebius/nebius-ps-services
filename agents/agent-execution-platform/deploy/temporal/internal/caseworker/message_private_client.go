package caseworker

import (
	"bytes"
	"context"
)

// MessagePrivateClient delivers only commit_case_message using original protected
// message credentials. It cannot be used as an initial-create client, loader,
// issuer, polling identity or configurable HTTP transport.
type MessagePrivateClient struct{ client PrivateClient }

func NewMessagePrivateClient(original OriginalFiles) (*MessagePrivateClient, error) {
	return openMessagePrivateClient(original, 65532, 65532, 0, 0)
}

func openMessagePrivateClient(original OriginalFiles, uid, gid, trustUID, trustGID uint32) (*MessagePrivateClient, error) {
	s, _, e := loadCredentialFor(original, uid, gid, trustUID, trustGID, messagePurpose)
	if e != nil {
		return nil, invalid
	}
	defer s.close()
	if _, _, e = endpoint(s.files[original.Endpoint.Path].raw); e != nil {
		return nil, invalid
	}
	return &MessagePrivateClient{client: PrivateClient{original: original, uid: uid, gid: gid, trustUID: trustUID, trustGID: trustGID}}, nil
}

func (c *MessagePrivateClient) commit(ctx context.Context, in MessageInput, body []byte) (MessageReceipt, error) {
	var empty MessageReceipt
	if c == nil || !in.valid() {
		return empty, invalid
	}
	expected, e := in.request()
	if e != nil || !bytes.Equal(expected, body) {
		return empty, invalid
	}
	raw, s, e := c.client.exchange(ctx, messagePurpose, in.TenantID, in.ApplicationProjectID, in.TemporalNamespace, in.CaseID, body)
	if e != nil {
		return empty, invalid
	}
	defer s.close()
	result, e := messageReceipt(raw, in)
	if e != nil || !s.unchanged() || ctx.Err() != nil {
		return empty, invalid
	}
	return result, nil
}
