"""One owned synchronous Nebius SDK and its typed service groups.

``NebiusClient`` is the only owner of an SDK instance. Call ``NebiusClient.open``
with the credential source for this process. The client releases its SDK exactly once.

Each service call resolves the live SDK, including calls on retained groups.
Request deadlines, project scope, and observations stay with the caller.

A client is not shared across threads or processes. Each command thread,
gateway service and isolated pair worker builds and closes its own.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from dataclasses import KW_ONLY, dataclass, field
from typing import Any

from . import iam as _iam
from . import sdk as _sdk_module
from .auth import VMHACredentialIdentityError
from .errors import NebiusError, NebiusResponseError
from .mutations import MUTATIONS
from .observations import (
    ObservedAccessPermit,
    ObservedAuthorizedKey,
    ObservedGroup,
    ObservedGroupMembership,
    ObservedServiceAccount,
)
from .policy import ReadPolicy
from .services import (
    ComputeServices,
    IamServices,
    OperationServices,
    VpcServices,
    _ComputeServices,
    _OperationServices,
    _SDKProvider,
    _VpcServices,
)


@dataclass(frozen=True)
class CliProfile:
    """Use the bound CLI profile and endpoint rules. An explicit token overrides renewal."""

    explicit_token: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class BearerToken:
    """Use a fixed token, reading NEBIUS_IAM_TOKEN when the caller omits it."""

    explicit_token: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class CredentialsFile:
    """Use a private service-account file and optionally verify its authenticated identity."""

    path: str = field(repr=False)
    _: KW_ONLY
    expected_service_account_id: str | None = None
    expected_project_id: str | None = None
    expected_service_account_name: str | None = None
    credential_check: Callable[[], object] | None = field(default=None, repr=False)


class NebiusClientClosedError(NebiusError):
    """The client's SDK was released; build a new client instead of reusing it."""

    def __init__(self) -> None:
        super().__init__("Nebius client is closed")


class _IamServices:
    """Identity proof and exact IAM reads against the owning client's SDK."""

    def __init__(self, sdk: _SDKProvider) -> None:
        self._sdk = sdk

    def find_service_account(self, project_id: str, name: str) -> ObservedServiceAccount | None:
        service = MUTATIONS["CreateServiceAccountRequest"].service(self._sdk())
        return _iam.find_service_account(service, project_id, name)

    def find_group(self, project_id: str, name: str) -> ObservedGroup | None:
        service = MUTATIONS["CreateGroupRequest"].service(self._sdk())
        return _iam.find_group(service, project_id, name)

    def get_group(self, identifier: str, *, policy: ReadPolicy) -> ObservedGroup:
        service = MUTATIONS["CreateGroupRequest"].service(self._sdk())
        return _iam.get_group(service, identifier, policy=policy)

    def get_group_membership(
        self, identifier: str, *, policy: ReadPolicy
    ) -> ObservedGroupMembership:
        service = MUTATIONS["CreateGroupMembershipRequest"].service(self._sdk())
        return _iam.get_group_membership(service, identifier, policy=policy)

    def get_access_permit(self, identifier: str, *, policy: ReadPolicy) -> ObservedAccessPermit:
        service = MUTATIONS["CreateAccessPermitRequest"].service(self._sdk())
        return _iam.get_access_permit(service, identifier, policy=policy)

    def list_group_member_ids(self, group_id: str) -> tuple[str, ...]:
        service = MUTATIONS["CreateGroupMembershipRequest"].service(self._sdk())
        return _iam.list_group_member_ids(service, group_id)

    def list_access_permits(self, group_id: str) -> tuple[tuple[str, str], ...]:
        service = MUTATIONS["CreateAccessPermitRequest"].service(self._sdk())
        return _iam.list_access_permits(service, group_id)

    def list_service_account_keys(
        self, service_account_id: str, *, policy: ReadPolicy
    ) -> tuple[ObservedAuthorizedKey, ...]:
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


class NebiusClient:
    """Own one synchronous Nebius SDK; close it exactly once.

    Build with ``open(credentials)``. A constructor failure, including a failed
    identity proof, releases any SDK it built before raising. ``close`` and
    ``__exit__`` release the SDK once. Later use raises ``NebiusClientClosedError``.
    """

    @classmethod
    def open(cls, credentials: CliProfile | BearerToken | CredentialsFile) -> NebiusClient:
        """Open one owned client using only the selected credential source."""
        return cls(credentials)

    def __init__(self, credentials: CliProfile | BearerToken | CredentialsFile) -> None:
        self._closed = False
        self._sdk: Any | None = None
        self._verified_identity: tuple[str, str, str] | None = None
        try:
            self._sdk = self._build(credentials)
            if _sdk_module.optional_sdk_closer(self._sdk) is None:
                raise NebiusResponseError(
                    "Nebius SDK does not provide the required synchronous lifecycle"
                )
            self._compute = _ComputeServices(self._require_sdk)
            self._vpc = _VpcServices(self._require_sdk)
            self._iam = _IamServices(self._require_sdk)
            self._operations = _OperationServices(self._require_sdk)
            if isinstance(credentials, CredentialsFile):
                self._verified_identity = self._verify(credentials)
        except BaseException:
            self._closed = True
            if self._sdk is not None:
                _sdk_module.close_sdk_quietly(self._sdk)
                self._sdk = None
            raise

    @staticmethod
    def _build(credentials: CliProfile | BearerToken | CredentialsFile) -> Any:
        if isinstance(credentials, CliProfile):
            return _sdk_module.build_operator_sdk_client(explicit_token=credentials.explicit_token)
        if isinstance(credentials, BearerToken):
            return _sdk_module.build_route_read_sdk(explicit_token=credentials.explicit_token)
        if not isinstance(credentials, CredentialsFile):
            raise TypeError("Unsupported Nebius credential source")

        path = _sdk_module._credential_file(credentials.path, "Nebius credentials")
        if credentials.credential_check is not None:
            credentials.credential_check()
        return _sdk_module.build_credentials_file_sdk(credentials_file_name=str(path))

    def _verify(self, credentials: CredentialsFile) -> tuple[str, str, str] | None:
        account = credentials.expected_service_account_id
        project = credentials.expected_project_id
        name = credentials.expected_service_account_name
        if account is None and project is None and name is None:
            return None
        if not account or not project:
            raise VMHACredentialIdentityError("binding-incomplete")
        return self.iam.verify_service_account_profile(
            expected_service_account_id=account,
            expected_project_id=project,
            expected_service_account_name=name,
        )

    @property
    def verified_identity(self) -> tuple[str, str, str] | None:
        """Account ID, project ID and account name proven when this client was opened."""
        self._require_sdk()
        return self._verified_identity

    @property
    def closed(self) -> bool:
        return self._closed

    def _require_sdk(self) -> Any:
        if self._closed or self._sdk is None:
            raise NebiusClientClosedError()
        return self._sdk

    @property
    def compute(self) -> ComputeServices:
        self._require_sdk()
        return self._compute

    @property
    def vpc(self) -> VpcServices:
        self._require_sdk()
        return self._vpc

    @property
    def iam(self) -> IamServices:
        self._require_sdk()
        return self._iam

    @property
    def operations(self) -> OperationServices:
        self._require_sdk()
        return self._operations

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        sdk, self._sdk = self._sdk, None
        if sdk is not None:
            try:
                _sdk_module.close_sdk(sdk)
            except (AssertionError, AttributeError, TypeError, NameError):
                raise
            except Exception as error:
                raise NebiusError(
                    "Failed to close the Nebius SDK", action="close", cause=error
                ) from error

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
