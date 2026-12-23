package caseworker

import (
	"context"
)

// CommandLoaderPrivateClient uses only separately enrolled, protected originals.
// It has no injected transport, endpoint, authorization result or fallback.
type CommandLoaderPrivateClient struct{ client *PrivateClient }

func NewCommandLoaderPrivateClient(original OriginalFiles) (*CommandLoaderPrivateClient, error) {
	return openCommandLoaderPrivateClient(original, 65532, 65532, 0, 0)
}
func openCommandLoaderPrivateClient(original OriginalFiles, uid, gid, trustUID, trustGID uint32) (*CommandLoaderPrivateClient, error) {
	c := &PrivateClient{original: original, uid: uid, gid: gid, trustUID: trustUID, trustGID: trustGID}
	s, _, e := loadCredentialFor(original, uid, gid, trustUID, trustGID, loaderPurpose)
	if e != nil {
		return nil, invalid
	}
	defer s.close()
	if _, _, e := endpoint(s.files[original.Endpoint.Path].raw); e != nil || !s.unchanged() {
		return nil, invalid
	}
	return &CommandLoaderPrivateClient{client: c}, nil
}
func (c *CommandLoaderPrivateClient) load(ctx context.Context, in LoaderInput) (CommandBatch, error) {
	if c == nil || c.client == nil {
		return CommandBatch{}, invalid
	}
	body, e := in.request()
	if e != nil {
		return CommandBatch{}, invalid
	}
	raw, s, e := c.client.exchange(ctx, loaderPurpose, in.TenantID, in.ApplicationProjectID, in.TemporalNamespace, in.CaseID, body)
	if e != nil {
		return CommandBatch{}, e
	}
	defer s.close()
	b, e := commandBatch(raw, in, s.enrolled)
	if e != nil || !s.unchanged() {
		return CommandBatch{}, invalid
	}
	if e := ctx.Err(); e != nil {
		return CommandBatch{}, e
	}
	return b, nil
}
