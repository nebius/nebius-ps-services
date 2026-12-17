"""One owned synchronous Nebius SDK and its typed service groups.

``NebiusClient`` is the only owner of an SDK instance. It is built by one of
the existing credential factories in ``sdk.py`` (operator, route reader, or a
gateway's credentials file) and releases that SDK exactly once.

The service groups under ``client.cloud`` wrap the existing read helpers in
this package. They hold no SDK service handles: each call resolves the live
SDK and delegates to the helper, so generated service clients are still built
where the helpers build them today, including inside each retry attempt of a
Compute authority read. Request deadlines, project scope, retry budgets and
observation snapshots stay with each call through its ``ReadPolicy`` and are
never cached on the client.

Callers not yet migrated to the service groups use ``client.sdk``: the same
raw SDK their existing ``sdk``-taking functions accept. It, like
``client.cloud``, raises ``NebiusClientClosedError`` once the client is closed.

A client is not shared across threads or processes. Each command thread,
gateway service and isolated pair worker builds and closes its own.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from typing import Any

from . import iam as _iam
from . import sdk as _sdk_module
from .auth import VMHACredentialIdentityError
from .mutations import MUTATIONS
from .policy import ReadPolicy
from .services import CloudServices, SDKProvider


class NebiusClientClosedError(RuntimeError):
    """The client's SDK was released; build a new client instead of reusing it."""

    def __init__(self) -> None:
        super().__init__("Nebius client is closed")


class IamServices:
    """Identity proof and exact IAM reads against the owning client's SDK."""

    def __init__(self, sdk: SDKProvider) -> None:
        self._sdk = sdk

    def find_service_account(self, project_id: str, name: str) -> Any | None:
        service = MUTATIONS["CreateServiceAccountRequest"].service(self._sdk())
        return _iam.find_service_account(service, project_id, name)

    def find_group(self, project_id: str, name: str) -> Any | None:
        service = MUTATIONS["CreateGroupRequest"].service(self._sdk())
        return _iam.find_group(service, project_id, name)

    def get_group(self, identifier: str, *, policy: ReadPolicy) -> Any:
        service = MUTATIONS["CreateGroupRequest"].service(self._sdk())
        return _iam.get_iam_resource(service, "Group", identifier, policy=policy)

    def get_group_membership(self, identifier: str, *, policy: ReadPolicy) -> Any:
        service = MUTATIONS["CreateGroupMembershipRequest"].service(self._sdk())
        return _iam.get_iam_resource(service, "GroupMembership", identifier, policy=policy)

    def get_access_permit(self, identifier: str, *, policy: ReadPolicy) -> Any:
        service = MUTATIONS["CreateAccessPermitRequest"].service(self._sdk())
        return _iam.get_iam_resource(service, "AccessPermit", identifier, policy=policy)

    def list_group_member_ids(self, group_id: str) -> tuple[str, ...]:
        service = MUTATIONS["CreateGroupMembershipRequest"].service(self._sdk())
        return _iam.list_group_member_ids(service, group_id)

    def list_access_permits(self, group_id: str) -> tuple[tuple[str, str], ...]:
        service = MUTATIONS["CreateAccessPermitRequest"].service(self._sdk())
        return _iam.list_access_permits(service, group_id)

    def list_service_account_keys(
        self, service_account_id: str, *, policy: ReadPolicy
    ) -> tuple[Any, ...]:
        service = MUTATIONS["CreateAuthPublicKeyRequest"].service(self._sdk())
        return _iam.list_service_account_keys(service, service_account_id, policy=policy)

    def verify_service_account_profile(
        self,
        *,
        expected_service_account_id: str,
        expected_project_id: str | None,
        expected_service_account_name: str | None = None,
    ) -> tuple[str, str, str]:
        """Force one same-identity token renewal and prove the authenticated account.

        This is a read. Renewal never submits, resubmits, or authorizes a mutation.
        """
        return _iam.verify_sdk_service_account_profile(
            self._sdk(),
            expected_service_account_id=expected_service_account_id,
            expected_project_id=expected_project_id,
            expected_service_account_name=expected_service_account_name,
        )


class ClientServices(CloudServices):
    """The owned client's groups: the shared ones plus identity administration."""

    def __init__(self, sdk: SDKProvider) -> None:
        super().__init__(sdk)
        self.iam = IamServices(sdk)


class NebiusClient:
    """Own one synchronous Nebius SDK; close it exactly once.

    Build with ``for_operator``, ``for_route_reads`` or ``for_gateway``. A
    constructor failure, including a failed identity proof, releases any SDK
    it built before raising. ``close`` and ``__exit__`` release the SDK; a
    second close is a no-op, and any later use raises ``NebiusClientClosedError``.
    """

    def __init__(
        self,
        build: Callable[[], Any],
        *,
        verify: Callable[[Any], object] | None = None,
    ) -> None:
        self._sdk: Any | None = None
        self._closed = False
        built: Any | None = None
        try:
            built = build()
            if _sdk_module.optional_sdk_closer(built) is None:
                raise RuntimeError("Nebius SDK does not provide the required synchronous lifecycle")
            if verify is not None:
                verify(built)
        except BaseException:
            self._closed = True
            if built is not None:
                _sdk_module.close_sdk_quietly(built)
            raise
        self._sdk = built
        self._cloud = ClientServices(self._require_sdk)

    @classmethod
    def for_operator(cls, *, explicit_token: str | None) -> NebiusClient:
        """Workstation operator credentials: a fixed token, or the bound CLI profile."""
        return cls(lambda: _sdk_module.build_operator_sdk_client(explicit_token=explicit_token))

    @classmethod
    def for_route_reads(cls, *, explicit_token: str | None) -> NebiusClient:
        """The route reader's explicit or ``NEBIUS_IAM_TOKEN`` fixed bearer."""
        return cls(lambda: _sdk_module.build_route_read_sdk(explicit_token=explicit_token))

    @classmethod
    def for_gateway(
        cls,
        credentials_file_name: str,
        *,
        factory: Callable[..., Any] | None = None,
        credential_check: Callable[[], object] | None = None,
        expected_service_account_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> NebiusClient:
        """A gateway's renewable service-account credentials file.

        The file must be a private regular file. ``credential_check`` runs before
        the SDK is built. With ``expected_service_account_id`` the SDK must also
        prove that exact account and project before the client is returned.
        """
        credentials = _sdk_module._credential_file(credentials_file_name, "Nebius credentials")
        if credential_check is not None:
            credential_check()
        build_sdk = factory if factory is not None else _sdk_module.build_credentials_file_sdk

        def verify(sdk: Any) -> None:
            if expected_service_account_id is None:
                return
            if expected_project_id is None:
                raise VMHACredentialIdentityError("binding-incomplete")
            _iam.verify_sdk_service_account_profile(
                sdk,
                expected_service_account_id=expected_service_account_id,
                expected_project_id=expected_project_id,
            )

        return cls(lambda: build_sdk(credentials_file_name=str(credentials)), verify=verify)

    @property
    def closed(self) -> bool:
        return self._closed

    def _require_sdk(self) -> Any:
        if self._closed or self._sdk is None:
            raise NebiusClientClosedError()
        return self._sdk

    @property
    def cloud(self) -> ClientServices:
        self._require_sdk()
        return self._cloud

    @property
    def sdk(self) -> Any:
        """The raw SDK, only for callers not yet migrated to ``cloud``."""
        return self._require_sdk()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        sdk, self._sdk = self._sdk, None
        if sdk is not None:
            _sdk_module.close_sdk(sdk)

    def __enter__(self) -> NebiusClient:
        self._require_sdk()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: object,
    ) -> None:
        del exc_value, traceback
        if exc_type is None:
            self.close()
            return
        # The body's failure is the outcome; a release failure must not replace it.
        with suppress(Exception):
            self.close()

    def __repr__(self) -> str:
        return f"{type(self).__name__}(closed={self._closed})"
