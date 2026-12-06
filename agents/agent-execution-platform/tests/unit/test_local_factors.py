"""Local factor algorithms and fail-closed boundaries; no authentication grants."""

import base64
import copy
import hashlib
import hmac
import json
import pickle
import struct
import unicodedata

import pytest
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.twofactor.hotp import HOTP

from ai_support import local_factors as factors

PASSWORD = "A deliberately synthetic password"
PHC = (
    "$argon2id$v=19$m=65536,t=3,p=4$"
    + base64.b64encode(b"s" * 16).decode().rstrip("=")
    + "$"
    + base64.b64encode(b"d" * 32).decode().rstrip("=")
)


@pytest.fixture(scope="module")
def password_verifier():
    return factors.create_password_verifier(PASSWORD)


def test_password_real_fixed_profile_round_trip_and_mismatch(password_verifier):
    stored = password_verifier.storage_value()
    fields = stored.split("$")
    assert fields[:4] == ["", "argon2id", "v=19", "m=65536,t=3,p=4"]
    assert len(base64.b64decode(fields[4] + "==")) == 16
    assert len(base64.b64decode(fields[5] + "=")) == 32
    assert factors.verify_password(PASSWORD, factors.PasswordVerifier(stored))
    assert not factors.verify_password("x", password_verifier)
    assert not factors.verify_password(PASSWORD + " ", password_verifier)


def test_password_enrollment_salts_are_fresh(password_verifier):
    other = factors.create_password_verifier(PASSWORD)
    assert not hmac.compare_digest(other.storage_value(), password_verifier.storage_value())


def test_password_normalization_and_no_trimming():
    decomposed = "e\u0301" * 15
    verifier = factors.create_password_verifier(decomposed)
    assert factors.verify_password(unicodedata.normalize("NFC", decomposed), verifier)
    assert factors.verify_password(decomposed, verifier)
    spaced = factors.create_password_verifier(" " * 15)
    assert factors.verify_password(" " * 15, spaced)
    assert not factors.verify_password(" " * 14, spaced)


@pytest.mark.parametrize("value", ["a" * 15, "a" * 1024, "\U0001f642" * 1024])
def test_password_actual_enrollment_boundaries(value):
    verifier = factors.create_password_verifier(value)
    assert factors.verify_password(value, verifier)


@pytest.mark.parametrize(
    "value",
    [
        None,
        b"a" * 15,
        "",
        "a" * 14,
        "a" * 1025,
        "\x00" + "a" * 15,
        "\ud800" * 15,
        "e\u0301" * 513,
        "\u0344" * 600,
    ],
)
def test_password_bad_enrollment_rejected_before_kdf(monkeypatch, value):
    def forbidden(**kwargs):
        pytest.fail("KDF reached for malformed password")

    monkeypatch.setattr(factors, "Argon2id", forbidden)
    with pytest.raises(factors.FactorInputError, match="^Invalid password input$"):
        factors.create_password_verifier(value)


@pytest.mark.parametrize(
    "value", [None, b"x", "", "a" * 1025, "\x00", "\udfff", "e\u0301" * 513, "\u0344" * 600]
)
def test_password_bad_verification_input_before_kdf(monkeypatch, value):
    class NoKDF:
        @staticmethod
        def verify_phc_encoded(*args):
            pytest.fail("KDF reached for malformed input")

    monkeypatch.setattr(factors, "Argon2id", NoKDF)
    with pytest.raises(factors.FactorInputError, match="^Invalid password input$"):
        factors.verify_password(value, factors.PasswordVerifier(PHC))


@pytest.mark.parametrize(
    "value",
    [
        None,
        b"phc",
        "",
        "x" * 129,
        PHC + "\n",
        PHC + "=",
        PHC.replace("argon2id", "argon2i"),
        PHC.replace("v=19", "v=16"),
        PHC.replace("m=65536", "m=2147483647"),
        PHC.replace("m=65536", "m=065536"),
        PHC.replace("t=3", "t=1"),
        PHC.replace("p=4", "p=1"),
        PHC.replace("m=65536,t=3,p=4", "t=3,m=65536,p=4"),
        PHC.replace("$c3Nzc3Nzc3Nzc3Nzc3Nzcw$", "$c3Nzc3Nzc3Nzc3Nzc3Nzcx$"),
        PHC[:-1] + "B",
        PHC[:-2],
        PHC.replace("$c3Nz", "$-3Nz"),
    ],
)
def test_malformed_phc_never_reaches_kdf(monkeypatch, value):
    class NoKDF:
        @staticmethod
        def verify_phc_encoded(*args):
            pytest.fail("KDF reached before verifier admission")

    monkeypatch.setattr(factors, "Argon2id", NoKDF)
    with pytest.raises(factors.FactorInputError, match="^Invalid password verifier$"):
        factors.PasswordVerifier(value)
    corrupted = object.__new__(factors.PasswordVerifier)
    object.__setattr__(corrupted, "_encoded", value)
    with pytest.raises(factors.FactorInputError, match="^Invalid password verifier$"):
        factors.verify_password("x", corrupted)


@pytest.mark.parametrize("operation", ["create", "verify"])
def test_unsupported_argon2_has_no_fallback(monkeypatch, operation):
    class Unsupported:
        def __init__(self, **kwargs):
            raise UnsupportedAlgorithm("backend diagnostic")

        @staticmethod
        def verify_phc_encoded(*args):
            raise UnsupportedAlgorithm("backend diagnostic")

    monkeypatch.setattr(factors, "Argon2id", Unsupported)
    with pytest.raises(
        factors.FactorUnavailable, match="^Selected factor algorithm is unavailable$"
    ):
        if operation == "create":
            factors.create_password_verifier(PASSWORD)
        else:
            factors.verify_password(PASSWORD, factors.PasswordVerifier(PHC))


# RFC 6238 Appendix B SHA-256, 32-byte ASCII seed, eight digits. The selected
# six-digit profile is the last six digits of the same truncated integer.
@pytest.mark.parametrize(
    "timestamp,expected",
    [
        (59, "46119246"),
        (1111111109, "68084774"),
        (1111111111, "67062674"),
        (1234567890, "91819424"),
        (2000000000, "90698825"),
        (20000000000, "77737706"),
    ],
)
def test_published_sha256_vectors_and_selected_six_digits(timestamp, expected):
    seed = b"12345678901234567890123456789012"
    assert HOTP(seed, 8, SHA256()).generate(timestamp // 30).decode() == expected
    assert factors.match_totp(factors.TOTPSeed(seed), expected[-6:], timestamp) == timestamp // 30


def independent_code(seed, counter):
    digest = hmac.new(seed, struct.pack(">Q", counter), hashlib.sha256).digest()
    offset = digest[-1] & 15
    truncated = int.from_bytes(digest[offset : offset + 4], "big") & 0x7FFFFFFF
    return f"{truncated % 1_000_000:06d}"


@pytest.mark.parametrize("timestamp", [0, 29, 30, 31, 2**63 - 1])
def test_totp_exact_integer_epoch_and_maximum(timestamp):
    seed = factors.TOTPSeed(b"t" * 32)
    counter = timestamp // 30
    code = independent_code(seed.reveal(), counter)
    assert factors.match_totp(seed, code, timestamp) == counter
    assert factors.match_totp(seed, code, timestamp, counter) is None


def test_totp_prior_window_and_future_rejection():
    seed = factors.TOTPSeed(b"t" * 32)
    assert factors.match_totp(seed, independent_code(seed.reveal(), 2), 90) == 2
    assert factors.match_totp(seed, independent_code(seed.reveal(), 2), 90, 2) is None
    assert factors.match_totp(seed, independent_code(seed.reveal(), 1), 90) is None
    assert factors.match_totp(seed, independent_code(seed.reveal(), 4), 90) is None
    assert factors.match_totp(seed, independent_code(seed.reveal(), 3), 90, 4) is None


def test_totp_greatest_match_without_early_exit(monkeypatch):
    seen = []

    class Collision:
        def __init__(self, *args):
            pass

        def generate(self, counter):
            seen.append(counter)
            return b"123456"

    monkeypatch.setattr(factors, "HOTP", Collision)
    assert factors.match_totp(factors.TOTPSeed(b"t" * 32), "123456", 90) == 3
    assert seen == [2, 3]


@pytest.mark.parametrize(
    "token", [None, 123456, "12345", "1234567", "123456\n", "１２３４５６", "12345 "]
)
def test_totp_strict_full_ascii_token(token):
    with pytest.raises(factors.FactorInputError, match="^Invalid TOTP token$"):
        factors.match_totp(factors.TOTPSeed(b"t" * 32), token, 60)


@pytest.mark.parametrize("timestamp", [-1, 2**63, True, False, 0.0, "0", None])
def test_totp_invalid_time(timestamp):
    with pytest.raises(factors.FactorInputError, match="^Invalid TOTP observation time$"):
        factors.match_totp(factors.TOTPSeed(b"t" * 32), "000000", timestamp)


@pytest.mark.parametrize("counter", [-2, (2**63 - 1) // 30 + 1, True, False, 0.0, "0", None])
def test_totp_invalid_consumed_counter(counter):
    with pytest.raises(factors.FactorInputError, match="^Invalid TOTP consumed counter$"):
        factors.match_totp(factors.TOTPSeed(b"t" * 32), "000000", 60, counter)


def test_totp_unsupported_crypto_has_no_fallback(monkeypatch):
    def unsupported(*args):
        raise UnsupportedAlgorithm("backend diagnostic")

    monkeypatch.setattr(factors, "HOTP", unsupported)
    with pytest.raises(
        factors.FactorUnavailable, match="^Selected factor algorithm is unavailable$"
    ):
        factors.match_totp(factors.TOTPSeed(b"t" * 32), "000000", 60)


@pytest.mark.parametrize("value", [b"", b"a" * 31, b"a" * 33, "a" * 32, bytearray(32)])
def test_bad_seed(value):
    with pytest.raises(factors.FactorInputError, match="^Invalid TOTP seed$"):
        factors.TOTPSeed(value)


def test_generated_seed_and_recovery_randomness_and_round_trip():
    seed, other = factors.generate_totp_seed(), factors.generate_totp_seed()
    assert len(seed.reveal()) == 32
    assert not hmac.compare_digest(seed.reveal(), other.reveal())
    codes, verifiers = factors.generate_recovery_set()
    assert len(codes) == len(verifiers) == 10
    assert len({code.reveal() for code in codes}) == 10
    assert len({verifier.storage_record()["salt"] for verifier in verifiers}) == 10
    for slot, code in enumerate(codes):
        assert factors.match_recovery(code.reveal(), tuple(reversed(verifiers))) == slot
    assert factors.match_recovery("00" * 20, verifiers) is None


def test_recovery_generation_retries_duplicate_entropy(monkeypatch):
    values = iter([b"a" * 20, b"a" * 20] + [bytes([n]) * 20 for n in range(9)] + [b"s" * 16] * 10)
    monkeypatch.setattr(factors.secrets, "token_bytes", lambda size: next(values))
    codes, verifiers = factors.generate_recovery_set()
    assert len({code.reveal() for code in codes}) == len(verifiers) == 10


def fixed_recovery():
    codes = [bytes([i]) * 20 for i in range(10)]
    records = []
    for slot, code in enumerate(codes):
        salt = bytes([slot]) * 16
        digest = hashlib.sha256(b"AEP local-operator recovery v1\0" + salt + code).hexdigest()
        records.append(factors.RecoveryVerifier(slot, salt.hex(), digest))
    return codes, records


@pytest.mark.parametrize("slot", [0, 5, 9, None])
def test_recovery_computes_and_compares_all_ten_slots(monkeypatch, slot):
    codes, verifiers = fixed_recovery()
    compare = hmac.compare_digest
    comparisons = []

    def observed(left, right):
        comparisons.append(1)
        return compare(left, right)

    monkeypatch.setattr(factors.hmac, "compare_digest", observed)
    token = codes[slot].hex() if slot is not None else "ff" * 20
    assert factors.match_recovery(token, verifiers) == slot
    assert len(comparisons) == 10


def test_recovery_ambiguous_match_returns_no_slot(monkeypatch):
    codes, records = fixed_recovery()
    first = records[0].storage_record()
    records[1] = factors.RecoveryVerifier(1, first["salt"], first["digest"])
    assert factors.match_recovery(codes[0].hex(), records) is None


@pytest.mark.parametrize(
    "mutation", ["short", "long", "duplicate", "wrong_type", "bad_last_record"]
)
def test_recovery_validates_entire_set_before_comparison(monkeypatch, mutation):
    codes, records = fixed_recovery()
    if mutation == "short":
        records.pop()
    elif mutation == "long":
        records.append(records[0])
    elif mutation == "duplicate":
        records[-1] = records[0]
    elif mutation == "wrong_type":
        records[-1] = records[-1].storage_record()
    else:
        corrupted = object.__new__(factors.RecoveryVerifier)
        object.__setattr__(corrupted, "_slot_id", 9)
        object.__setattr__(corrupted, "_salt", "invalid")
        object.__setattr__(corrupted, "_digest", "00" * 32)
        records[-1] = corrupted

    def forbidden(*args):
        pytest.fail("Comparison reached before complete verifier-set validation")

    monkeypatch.setattr(factors.hmac, "compare_digest", forbidden)
    with pytest.raises(factors.FactorInputError, match="^Invalid recovery verifier( set)?$"):
        factors.match_recovery(codes[0].hex(), records)


@pytest.mark.parametrize(
    "slot,salt,digest",
    [
        (True, "00" * 16, "00" * 32),
        (-1, "00" * 16, "00" * 32),
        (10, "00" * 16, "00" * 32),
        (0, "AA" * 16, "00" * 32),
        (0, "00" * 15, "00" * 32),
        (0, "00" * 17, "00" * 32),
        (0, "00" * 16, "AA" * 32),
        (0, "00" * 16, "00" * 31),
        (0, "00" * 16, "00" * 33),
        (0, None, "00" * 32),
        (0, "00" * 16, None),
    ],
)
def test_recovery_canonical_records(slot, salt, digest):
    with pytest.raises(factors.FactorInputError, match="^Invalid recovery verifier$"):
        factors.RecoveryVerifier(slot, salt, digest)


@pytest.mark.parametrize(
    "value", [None, b"00" * 20, "", "00" * 19, "00" * 21, "AA" * 20, "00" * 20 + "\n", "０" * 40]
)
def test_recovery_strict_code(value):
    _, verifiers = fixed_recovery()
    with pytest.raises(factors.FactorInputError, match="^Invalid recovery code$"):
        factors.match_recovery(value, verifiers)


def test_redaction_immutability_nonserialization_and_release(password_verifier):
    seed = factors.generate_totp_seed()
    codes, verifiers = factors.generate_recovery_set()
    for handle in (seed, codes[0], password_verifier, verifiers[0]):
        assert "redacted" in repr(handle)
        with pytest.raises(TypeError):
            pickle.dumps(handle)
        with pytest.raises(TypeError):
            copy.deepcopy(handle)
        with pytest.raises(TypeError):
            json.dumps(handle)
    with pytest.raises(AttributeError):
        password_verifier._encoded = "replacement"
    with pytest.raises(AttributeError):
        verifiers[0]._digest = "replacement"
    with pytest.raises(AttributeError):
        del password_verifier._encoded
    with pytest.raises(AttributeError):
        del verifiers[0]._digest
    detached = verifiers[0].storage_record()
    detached["slot_id"] = 99
    assert verifiers[0].slot_id == 0
    seed.release()
    codes[0].release()
    for handle in (seed, codes[0]):
        handle.release()
        with pytest.raises(factors.FactorInputError, match="^Factor material has been released$"):
            handle.reveal()
    with pytest.raises(factors.FactorInputError, match="^Factor material has been released$"):
        factors.match_totp(seed, "000000", 0)
