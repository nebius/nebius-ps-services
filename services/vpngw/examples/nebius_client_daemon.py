"""Observe one gateway instance through the VPNGW Nebius client.

The daemon builds one client per owning lifecycle, binds it to the expected
service account and project, reads through typed services and catches typed
failures. It imports no SDK type, request or exception. Run it as::

    python examples/nebius_client_daemon.py CREDENTIALS_FILE ACCOUNT_ID PROJECT_ID NAME
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable

from nebius_vpngw.nebius.auth import VMHACredentialIdentityError
from nebius_vpngw.nebius.client import CredentialsFile, NebiusClient
from nebius_vpngw.nebius.errors import (
    NebiusCredentialError,
    NebiusError,
    NebiusIdentityError,
    NebiusReadUnavailable,
    failure_kind,
)
from nebius_vpngw.nebius.policy import ReadPolicy

READ_BUDGET_SECONDS = 20.0


def observe_gateway(
    credentials_path: str,
    account_id: str,
    project_id: str,
    name: str,
    *,
    budget: float = READ_BUDGET_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> str:
    """Return ``absent``, the observed lifecycle state, or ``unknown (<reason>)``.

    Only a verified miss inside the budget reports ``absent``. A failed or late
    read never proves absence or presence.
    """
    deadline = clock() + budget

    def remaining() -> float:
        left = deadline - clock()
        if left <= 0:
            raise TimeoutError("the read budget is exhausted")
        return left

    credentials = CredentialsFile(
        credentials_path,
        expected_service_account_id=account_id,
        expected_project_id=project_id,
    )
    try:
        client = NebiusClient.open(credentials)
    except VMHACredentialIdentityError as error:
        return f"unknown (credential identity: {error.reason})"
    except (ValueError, NebiusCredentialError):
        return "unknown (credentials)"
    except TimeoutError:
        return "unknown (deadline)"
    except NebiusError:
        return "unknown (client)"

    try:
        with client:
            # Each attempt asks for the time left in the workflow budget.
            policy = ReadPolicy(request_kwargs=lambda: {"timeout": remaining()})
            remaining()
            instance = client.compute.get_instance_by_name(
                project_id=project_id, name=name, policy=policy
            )
            remaining()  # A reply after the deadline is not evidence.
    except TimeoutError:
        return "unknown (deadline)"
    except NebiusIdentityError as error:
        return f"unknown (inexact {error.kind} identity: {error.field})"
    except NebiusReadUnavailable as error:
        return f"unknown ({failure_kind(error).name.lower()})"
    except NebiusError:
        return "unknown (client)"

    if instance is None:
        return "absent"
    return instance.state


if __name__ == "__main__":
    print(observe_gateway(*sys.argv[1:5]))
