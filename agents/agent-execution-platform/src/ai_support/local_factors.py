"""Private local-operator factor computations; no authentication authority or I/O."""

import base64
import hashlib
import hmac
import re
import secrets
import unicodedata
from collections.abc import Sequence
from typing import Never, SupportsIndex

from cryptography.exceptions import InvalidKey, UnsupportedAlgorithm
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.primitives.twofactor.hotp import HOTP

_PHC = re.compile(r"\$argon2id\$v=19\$m=65536,t=3,p=4\$([A-Za-z0-9+/]{22})\$([A-Za-z0-9+/]{43})")
_MAX_TIME = 2**63 - 1
_MAX_COUNTER = _MAX_TIME // 30
_RECOVERY_DOMAIN = b"AEP local-operator recovery v1\x00"


class FactorInputError(ValueError):
    """Malformed factor or verifier; error text never includes supplied material."""


class FactorUnavailable(ValueError):
    """The selected cryptographic profile is unavailable; no fallback is permitted."""


def _password_bytes(value: str, *, enrollment: bool) -> bytes:
    if not isinstance(value, str) or not 1 <= len(value) <= 1024 or "\x00" in value:
        raise FactorInputError("Invalid password input")
    normalized = unicodedata.normalize("NFC", value)
    if not (15 if enrollment else 1) <= len(normalized) <= 1024:
        raise FactorInputError("Invalid password input")
    try:
        encoded = normalized.encode("utf-8", errors="strict")
    except UnicodeError:
        raise FactorInputError("Invalid password input") from None
    if len(encoded) > 4096:
        raise FactorInputError("Invalid password input")
    return encoded


def _validate_phc(value: str) -> None:
    if not isinstance(value, str) or len(value) > 128:
        raise FactorInputError("Invalid password verifier")
    match = _PHC.fullmatch(value)
    if match is None:
        raise FactorInputError("Invalid password verifier")
    for encoded, size in zip(match.groups(), (16, 32), strict=True):
        # Unpadded standard Base64 must have canonical trailing bits as well.
        decoded = base64.b64decode(encoded + "=" * (-len(encoded) % 4), validate=True)
        if len(decoded) != size or base64.b64encode(decoded).decode("ascii").rstrip("=") != encoded:
            raise FactorInputError("Invalid password verifier")


class PasswordVerifier:
    """Immutable PHC record with explicit storage access, never routine display."""

    __slots__ = ("_encoded",)
    _encoded: str

    def __init__(self, encoded: str) -> None:
        _validate_phc(encoded)
        object.__setattr__(self, "_encoded", encoded)

    def __setattr__(self, name: str, value: object) -> Never:
        raise AttributeError("Password verifier is immutable")

    def __delattr__(self, name: str) -> Never:
        raise AttributeError("Password verifier is immutable")

    def storage_value(self) -> str:
        return self._encoded

    def __repr__(self) -> str:
        return "<PasswordVerifier redacted>"

    def __reduce_ex__(self, protocol: SupportsIndex) -> Never:
        raise TypeError("Factor material cannot be serialized")


def create_password_verifier(password: str) -> PasswordVerifier:
    """Enroll the fixed Argon2id v19 profile; return a redacted immutable record."""
    encoded = _password_bytes(password, enrollment=True)
    try:
        kdf = Argon2id(
            salt=secrets.token_bytes(16), length=32, iterations=3, lanes=4, memory_cost=65536
        )
        return PasswordVerifier(kdf.derive_phc_encoded(encoded))
    except UnsupportedAlgorithm:
        raise FactorUnavailable("Selected factor algorithm is unavailable") from None


def verify_password(password: str, verifier: PasswordVerifier) -> bool:
    """Verify normalized input; validate the fixed PHC profile before any KDF work."""
    encoded = _password_bytes(password, enrollment=False)
    if not isinstance(verifier, PasswordVerifier):
        raise FactorInputError("Invalid password verifier")
    stored = verifier.storage_value()
    _validate_phc(stored)
    try:
        Argon2id.verify_phc_encoded(encoded, stored)
    except InvalidKey:
        return False
    except UnsupportedAlgorithm:
        raise FactorUnavailable("Selected factor algorithm is unavailable") from None
    return True


class TOTPSeed:
    """Transient seed handle; release drops a reference and does not erase memory."""

    __slots__ = ("_value",)

    def __init__(self, value: bytes) -> None:
        if not isinstance(value, bytes) or len(value) != 32:
            raise FactorInputError("Invalid TOTP seed")
        self._value: bytes | None = value

    def reveal(self) -> bytes:
        if self._value is None:
            raise FactorInputError("Factor material has been released")
        return self._value

    def release(self) -> None:
        self._value = None

    def __repr__(self) -> str:
        return "<TOTPSeed redacted>"

    def __reduce_ex__(self, protocol: SupportsIndex) -> Never:
        raise TypeError("Factor material cannot be serialized")


def generate_totp_seed() -> TOTPSeed:
    return TOTPSeed(secrets.token_bytes(32))


def match_totp(seed: TOTPSeed, token: str, observed_at: int, last_counter: int = -1) -> int | None:
    """Return the greatest fresh matching current/prior counter; consume nothing."""
    if not isinstance(seed, TOTPSeed):
        raise FactorInputError("Invalid TOTP seed")
    if not isinstance(token, str) or re.fullmatch(r"[0-9]{6}", token) is None:
        raise FactorInputError("Invalid TOTP token")
    if type(observed_at) is not int or not 0 <= observed_at <= _MAX_TIME:
        raise FactorInputError("Invalid TOTP observation time")
    if type(last_counter) is not int or not -1 <= last_counter <= _MAX_COUNTER:
        raise FactorInputError("Invalid TOTP consumed counter")
    key = seed.reveal()
    counter = observed_at // 30
    matched = None
    try:
        # Use exact integer counters: TOTP.generate divides through float at large times.
        hotp = HOTP(key, 6, SHA256())
        for candidate in (counter - 1, counter):
            if candidate >= 0:
                equal = hmac.compare_digest(hotp.generate(candidate), token.encode("ascii"))
                if equal and candidate > last_counter:
                    matched = candidate
    except UnsupportedAlgorithm:
        raise FactorUnavailable("Selected factor algorithm is unavailable") from None
    return matched


def _recovery_bytes(value: str) -> bytes:
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{40}", value) is None:
        raise FactorInputError("Invalid recovery code")
    return bytes.fromhex(value)


class RecoveryCode:
    """One generated high-entropy code; explicit reveal is a protected delivery step."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        _recovery_bytes(value)
        self._value: str | None = value

    def reveal(self) -> str:
        if self._value is None:
            raise FactorInputError("Factor material has been released")
        return self._value

    def release(self) -> None:
        self._value = None

    def __repr__(self) -> str:
        return "<RecoveryCode redacted>"

    def __reduce_ex__(self, protocol: SupportsIndex) -> Never:
        raise TypeError("Factor material cannot be serialized")


def _validate_recovery_record(slot_id: int, salt: str, digest: str) -> None:
    if (
        type(slot_id) is not int
        or not 0 <= slot_id < 10
        or not isinstance(salt, str)
        or re.fullmatch(r"[0-9a-f]{32}", salt) is None
        or not isinstance(digest, str)
        or re.fullmatch(r"[0-9a-f]{64}", digest) is None
    ):
        raise FactorInputError("Invalid recovery verifier")


class RecoveryVerifier:
    """Immutable local slot (0–9), canonical salt and domain-separated digest."""

    __slots__ = ("_slot_id", "_salt", "_digest")
    _slot_id: int
    _salt: str
    _digest: str

    def __init__(self, slot_id: int, salt: str, digest: str) -> None:
        _validate_recovery_record(slot_id, salt, digest)
        object.__setattr__(self, "_slot_id", slot_id)
        object.__setattr__(self, "_salt", salt)
        object.__setattr__(self, "_digest", digest)

    def __setattr__(self, name: str, value: object) -> Never:
        raise AttributeError("Recovery verifier is immutable")

    def __delattr__(self, name: str) -> Never:
        raise AttributeError("Recovery verifier is immutable")

    @property
    def slot_id(self) -> int:
        return self._slot_id

    def storage_record(self) -> dict[str, int | str]:
        return {"slot_id": self._slot_id, "salt": self._salt, "digest": self._digest}

    def __repr__(self) -> str:
        return "<RecoveryVerifier redacted>"

    def __reduce_ex__(self, protocol: SupportsIndex) -> Never:
        raise TypeError("Factor material cannot be serialized")


def _recovery_digest(salt: bytes, code: bytes) -> bytes:
    return hashlib.sha256(_RECOVERY_DOMAIN + salt + code).digest()


def generate_recovery_set() -> tuple[tuple[RecoveryCode, ...], tuple[RecoveryVerifier, ...]]:
    """Generate ten unique 160-bit codes and their separately storable verifiers."""
    values: list[str] = []
    while len(values) < 10:
        value = secrets.token_bytes(20).hex()
        if value not in values:
            values.append(value)
    verifiers = []
    for slot, value in enumerate(values):
        salt = secrets.token_bytes(16)
        verifiers.append(
            RecoveryVerifier(slot, salt.hex(), _recovery_digest(salt, bytes.fromhex(value)).hex())
        )
    return tuple(RecoveryCode(value) for value in values), tuple(verifiers)


def match_recovery(code: str, verifiers: Sequence[RecoveryVerifier]) -> int | None:
    """Validate the entire ten-slot set, compare every slot, return a unique match."""
    value = _recovery_bytes(code)
    if not isinstance(verifiers, (tuple, list)) or len(verifiers) != 10:
        raise FactorInputError("Invalid recovery verifier set")
    records = []
    slots = set()
    for verifier in verifiers:
        if not isinstance(verifier, RecoveryVerifier):
            raise FactorInputError("Invalid recovery verifier set")
        _validate_recovery_record(verifier._slot_id, verifier._salt, verifier._digest)
        slots.add(verifier.slot_id)
        records.append(
            (verifier.slot_id, bytes.fromhex(verifier._salt), bytes.fromhex(verifier._digest))
        )
    if len(slots) != 10:
        raise FactorInputError("Invalid recovery verifier set")
    matches = []
    for slot, salt, expected in records:
        if hmac.compare_digest(_recovery_digest(salt, value), expected):
            matches.append(slot)
    return matches[0] if len(matches) == 1 else None
