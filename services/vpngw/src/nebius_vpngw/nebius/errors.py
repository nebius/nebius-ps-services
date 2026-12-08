def is_nebius_request_error(error: BaseException | None) -> bool:
    if error is None:
        return False
    try:
        from nebius.aio.service_error import RequestError
    except ImportError:
        return False
    return isinstance(error, RequestError)


def nebius_request_error_code(error: BaseException | None) -> str | None:
    """The status code name of a typed Nebius SDK request error, else ``None``.

    Only a ``nebius.aio.service_error.RequestError`` counts; any other error,
    whatever its attributes or message say, has no code.
    """

    if not is_nebius_request_error(error):
        return None
    name = getattr(getattr(getattr(error, "status", None), "code", None), "name", None)
    return name if isinstance(name, str) and name else None


def nebius_request_error_code_is(error: BaseException, code_name: str) -> bool:
    """Match one typed Nebius SDK request status without parsing its message."""

    return nebius_request_error_code(error) == code_name


class WorkloadProjectError(ValueError):
    """A configured workload scope contradicts verified provider identity."""


class NebiusReadUnavailable(RuntimeError):
    """A Nebius read failed in a way that does not prove the object is absent.

    ``kind`` is a fixed label such as ``"Network"``; it never carries a
    resource ID, so the message is safe to show. ``code`` is the SDK status
    code name (for example ``"NOT_FOUND"``) when ``cause`` is a typed
    ``RequestError``, else ``None``; the message then ends with it, as in
    ``"Subnet could not be read (NOT_FOUND)"``. Raise it ``from`` the same
    ``cause`` so the SDK error stays on ``__cause__``.
    """

    def __init__(self, kind: str, *, cause: BaseException | None = None) -> None:
        code = nebius_request_error_code(cause)
        suffix = f" ({code})" if code else ""
        super().__init__(f"{kind} could not be read{suffix}")
        self.kind = kind
        self.code = code


class NebiusIdentityError(RuntimeError):
    """A Nebius read returned an object whose identity is not the one requested.

    ``kind`` is a fixed label such as ``"Network"``; it never carries a
    resource ID, so the message is safe to show. ``field`` says what differed:
    ``"id-missing"`` (no id came back), ``"id"`` (a different id), ``"name"``,
    ``"parent"`` (another parent project, or for a listed route another route
    table), ``"network"`` (a listed subnet on another network), or
    ``"route-table"`` (a subnet's route-table attachment is not settled, so
    which table it uses cannot be told yet).
    """

    def __init__(self, kind: str, field: str, *, response_missing: bool = False) -> None:
        super().__init__(f"{kind} lookup returned an inexact identity")
        self.kind = kind
        self.field = field
        self.response_missing = response_missing


class NetworkResolutionError(RuntimeError):
    """The gateway network could not be resolved to exactly one network.

    ``reason`` is a stable machine label that callers map to their own
    user-visible messages. ``source`` is the selection source the failure
    belongs to (``"explicit"``, ``"default-network"`` or ``"only-network"``)
    when there is one. ``network_id`` and ``names`` carry the extra detail
    some reasons have (an offending network, or the candidate names of an
    ambiguous project).
    """

    def __init__(
        self,
        reason: str,
        message: str | None = None,
        *,
        source: str | None = None,
        network_id: str | None = None,
        names: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message or f"Gateway network could not be resolved ({reason})")
        self.reason = reason
        self.source = source
        self.network_id = network_id
        self.names = names
