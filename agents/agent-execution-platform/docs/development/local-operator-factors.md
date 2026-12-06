# Local-operator factor primitives

`ai_support.local_factors` performs private factor computations. It does not read
credentials, write storage, consume bootstrap state, throttle attempts, issue a
session or grant authentication. Local login and independent recovery remain
unimplemented at this boundary.

## Passwords

`create_password_verifier(password)` accepts 15–1024 NFC-normalized characters.
Both enrollment and verification reject submissions longer than 1024 characters
before normalization, NUL, unpaired surrogates and normalized values exceeding
1024 characters or 4096 UTF-8 bytes. Whitespace is preserved.
`verify_password(password, verifier)` accepts well-formed submissions starting
at one character and returns `False` for a mismatch.

The fixed profile is Argon2id v19, 65536 KiB, three passes, four lanes, a fresh
16-byte salt and 32-byte output. `PasswordVerifier(stored_phc)` rejects unsupported
parameters, malformed lengths and noncanonical unpadded Base64 before derivation.
Verification repeats that check. The immutable object's `storage_value()` is the
explicit storage boundary; routine representations redact it. Unsupported crypto
raises a fixed `FactorUnavailable` error without an alternate algorithm.

## TOTP

`generate_totp_seed()` returns a redacted `TOTPSeed` holding 32 random bytes.
`TOTPSeed(stored_bytes)` restores the exact seed shape. `reveal()` is explicit
protected storage/provisioning access; `release()` invalidates the handle.

`match_totp(seed, token, observed_at, last_counter=-1)` implements HMAC-SHA-256,
six ASCII digits, 30-second steps and epoch zero. Trusted time is an exact integer
from zero through `2**63 - 1`; booleans and floats reject. The consumed counter is
an exact integer from `-1` through `(2**63 - 1) // 30`.

The helper computes `observed_at // 30` with integer arithmetic and invokes the
library's HOTP primitive. This avoids floating-point rounding in the library's
TOTP time conversion near the supported upper boundary. It checks current and
prior counters and returns the greatest matching counter strictly above the
consumed counter, or `None`. It never consumes a counter.

## Recovery codes

`generate_recovery_set()` returns separate tuples of ten `RecoveryCode` handles
and ten immutable `RecoveryVerifier` records. Each code contains 160 random bits,
encoded as exactly 40 lowercase hexadecimal characters; all ten codes differ.
The local slot identities are exact integers 0–9, not account identities.

Each verifier has a fresh 16-byte salt. Its digest is SHA-256 of
`b"AEP local-operator recovery v1\x00" + salt + decoded_code`. This fast hash is
restricted to these generated high-entropy codes, never passwords. Explicit
`storage_record()` returns detached `slot_id`, `salt` and `digest` fields; salt and
digest use lowercase hexadecimal, of lengths 32 and 64 respectively.
`RecoveryVerifier(slot_id, salt, digest)` validates a restored record.

`match_recovery(code, verifiers)` first validates the complete ten-slot set,
including distinct identities and canonical records. It computes and compares
all ten digests without a match-position early exit. It returns a unique matching
slot or `None`, including `None` for ambiguous matches. Consumed slots must remain
in the set; the future identity owner atomically checks and consumes the returned
slot. The helper does not manage consumed state.

## Handling and proof limits

Seed/code handles redact display, reject serialization and support release.
Verifier objects are immutable, redacted and nonserializable except through their
explicit storage accessors. Dropping references does not erase Python memory.
Malformed inputs raise fixed errors without supplied factors or verifiers.
Only digest comparisons use constant-time comparison; parsing, normalization and
complete function execution have no constant-time guarantee.

Unit checks exercise real fixed-profile Argon2id round trips, canonical admission
before KDF work, RFC SHA-256 TOTP vectors and the selected six-digit profile,
integer-time boundaries, replay counters, complete recovery-set comparison,
ambiguous matches and material lifetime. These checks do not claim an Argon2
RFC vector with different parameters, authenticator interoperability, database
atomicity or local-login delivery. Future callers own current authority, trusted
time, attempt admission/throttling, unknown-account dummy work, atomic consumption
and the authentication decision.

References: [cryptography Argon2id](https://cryptography.io/en/48.0.0/hazmat/primitives/key-derivation-functions/),
[cryptography two-factor primitives](https://cryptography.io/en/48.0.0/hazmat/primitives/twofactor/),
[RFC 6238](https://www.rfc-editor.org/rfc/rfc6238.html) and
[RFC 9106](https://www.rfc-editor.org/rfc/rfc9106.html).
