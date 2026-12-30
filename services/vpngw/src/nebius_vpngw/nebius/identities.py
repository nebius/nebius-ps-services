"""Operation identities shared by the SDK boundary and durable effect owners."""

from __future__ import annotations

import re

from .errors import NebiusResponseError


class OperationIdentityError(NebiusResponseError):
    """An operation response contradicts its accepted identity."""


class OperationResourceIdentityError(OperationIdentityError):
    """An operation refers to a different resource than the effect targets."""


class CloudOperationIdError(OperationIdentityError, ValueError):
    """A provider or journal supplied a malformed operation ID."""


class IdempotencyKeyError(ValueError):
    """A supplied key cannot be sent as an idempotency header."""


class ActionOperationIdError(ValueError):
    """A feature supplied a malformed local action ID."""


class CloudOperationId(str):
    """An opaque provider ID, represented as a string in a journal."""

    def __new__(cls, value: object) -> CloudOperationId:
        # Opaque: any printable ASCII token. Receipts written by earlier
        # releases must reopen, so only empty, whitespace or control content
        # (which no provider ID contains) is rejected.
        if not (type(value) is str or isinstance(value, cls)) or not re.fullmatch(
            r"[!-~]{1,1024}", value
        ):
            raise CloudOperationIdError("Cloud operation identity is missing or malformed")
        return super().__new__(cls, value)


class IdempotencyKey(str):
    """The exact value sent in the provider's idempotency header."""

    def __new__(cls, value: object) -> IdempotencyKey:
        if not (type(value) is str or isinstance(value, cls)) or not re.fullmatch(
            r"[A-Za-z0-9-]+", value
        ):
            raise IdempotencyKeyError("Wire idempotency key is missing or malformed")
        return super().__new__(cls, value)


class ActionOperationId(str):
    """The feature-owned identity used to correlate a local effect."""

    def __new__(cls, value: object) -> ActionOperationId:
        # The complete UTF-8 ID is durable identity and is hashed into the wire
        # key when it is not already a valid header value (REQ wire-key rule),
        # so any non-empty string is admitted unchanged.
        if not (type(value) is str or isinstance(value, cls)) or not value:
            raise ActionOperationIdError("Local action identity is missing or malformed")
        return super().__new__(cls, value)
