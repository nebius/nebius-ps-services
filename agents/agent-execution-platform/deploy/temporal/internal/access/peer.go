package access

import (
	"bytes"
	"crypto/sha256"
	"encoding/asn1"
	"encoding/hex"
	"errors"
	"time"

	"go.temporal.io/server/common/authorization"
	"google.golang.org/grpc/credentials"
)

// Gate rederives identity for each call. Mapper output is descriptive, not an
// authorization capability. The clock is private and fixed at construction.
type Gate struct {
	policy *Policy
	now    func() time.Time
}

func New(p *Policy) *Gate { return &Gate{policy: p, now: time.Now} }

func (g *Gate) match(info *credentials.TLSInfo) (*binding, error) {
	deny := errors.New("peer_invalid")
	if g == nil || g.policy == nil || info == nil || !info.State.HandshakeComplete || len(info.State.PeerCertificates) == 0 || len(info.State.VerifiedChains) == 0 {
		return nil, deny
	}
	leaf := info.State.PeerCertificates[0]
	if leaf == nil || len(leaf.Raw) == 0 {
		return nil, deny
	}
	for _, chain := range info.State.VerifiedChains {
		if len(chain) == 0 || chain[0] == nil || !bytes.Equal(chain[0].Raw, leaf.Raw) {
			return nil, deny
		}
	}
	now := g.now()
	if now.Before(leaf.NotBefore) || !now.Before(leaf.NotAfter) {
		return nil, deny
	}
	sum := sha256.Sum256(leaf.Raw)
	pin := hex.EncodeToString(sum[:])
	// Read the original IA5String bytes, not URL.String(), CN or normalized DNS.
	var names []san
	found := false
	for _, ext := range leaf.Extensions {
		if !ext.Id.Equal(asn1.ObjectIdentifier{2, 5, 29, 17}) {
			continue
		}
		if found {
			return nil, deny
		}
		found = true
		var seq asn1.RawValue
		rest, err := asn1.Unmarshal(ext.Value, &seq)
		if err != nil || len(rest) != 0 || seq.Class != 0 || seq.Tag != 16 || !seq.IsCompound {
			return nil, deny
		}
		for remaining := seq.Bytes; len(remaining) > 0; {
			var name asn1.RawValue
			remaining, err = asn1.Unmarshal(remaining, &name)
			if err != nil {
				return nil, deny
			}
			if name.Class != 2 || name.IsCompound {
				continue
			}
			switch name.Tag {
			case 2:
				names = append(names, san{"dns", string(name.Bytes)})
			case 6:
				names = append(names, san{"uri", string(name.Bytes)})
			}
		}
	}
	var matched *binding
	for i := range g.policy.bindings {
		b := &g.policy.bindings[i]
		count := 0
		for _, name := range names {
			if name == b.SAN {
				count++
			}
		}
		if count > 1 {
			return nil, deny
		}
		if count == 1 {
			if b.CertificateSHA256 != pin || matched != nil {
				return nil, deny
			}
			matched = b
		}
	}
	if matched == nil {
		return nil, deny
	}
	return matched, nil
}

func (g *Gate) GetClaims(info *authorization.AuthInfo) (*authorization.Claims, error) {
	if info == nil {
		return nil, errors.New("peer_invalid")
	}
	b, err := g.match(info.TLSConnection)
	if err != nil {
		return nil, err
	}
	// No coarse Temporal admin/read/write role can substitute for Authorize.
	return &authorization.Claims{Subject: b.WorkloadID}, nil
}

func (*Gate) AuthInfoRequired() bool { return false }
