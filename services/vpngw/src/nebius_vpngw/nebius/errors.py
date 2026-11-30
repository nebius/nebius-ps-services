def nebius_request_error_code_is(error: BaseException, code_name: str) -> bool:
    """Match one typed Nebius SDK request status without parsing its message."""

    try:
        from nebius.aio.service_error import RequestError
    except ImportError:
        return False
    status_code = getattr(getattr(error, "status", None), "code", None)
    return isinstance(error, RequestError) and (getattr(status_code, "name", None) == code_name)


class NebiusReadUnavailable(RuntimeError):
    """A Nebius read failed in a way that does not prove the object is absent.

    ``kind`` is a fixed label such as ``"Network"``; it never carries a
    resource ID, so the message is safe to show.
    """

    def __init__(self, kind: str) -> None:
        super().__init__(f"{kind} could not be read")
        self.kind = kind


class NebiusIdentityError(RuntimeError):
    """A Nebius read returned an object whose identity is not the one requested.

    ``kind`` is a fixed label such as ``"Network"``; it never carries a
    resource ID, so the message is safe to show. ``field`` says what differed:
    ``"id-missing"`` (no id came back), ``"id"`` (a different id), ``"name"``
    or ``"parent"``.
    """

    def __init__(self, kind: str, field: str) -> None:
        super().__init__(f"{kind} lookup returned an inexact identity")
        self.kind = kind
        self.field = field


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
