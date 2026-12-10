"""Best-effort deployment status reporting during long-running apply operations."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any

from google.rpc import code_pb2
from nebius.api.nebius.common.v1 import GetOperationRequest, ListOperationsRequest
from nebius.api.nebius.mk8s.v1 import (
    ClusterServiceClient,
    ClusterStatus,
    ListClustersRequest,
    ListNodeGroupsRequest,
    NodeGroupServiceClient,
    NodeGroupStatus,
)
from rich.markup import escape

from .component_instances import component_instance_label
from .components import component_lookup
from .mk8s_node_groups import cluster_name as mk8s_cluster_name
from .runtime_config import read_path, to_plain_data
from .sdk_auth import init_nebius_sdk, suppress_expected_sdk_retry_logs


def _is_not_found(exc: Exception) -> bool:
    code = getattr(getattr(exc, "status", None), "code", None)
    return getattr(code, "name", "") == "NOT_FOUND"


def _as_text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _format_elapsed(seconds: float) -> str:
    total_seconds = max(0, int(seconds))
    minutes, seconds_part = divmod(total_seconds, 60)
    hours, minutes_part = divmod(minutes, 60)
    if hours:
        return f"{hours}h{minutes_part:02d}m{seconds_part:02d}s"
    if minutes:
        return f"{minutes}m{seconds_part:02d}s"
    return f"{seconds_part}s"


def _shorten(text: str, *, limit: int = 72) -> str:
    value = _as_text(text)
    if len(value) <= limit:
        return value
    return value[: limit - 3] + "..."


def _resource_address(text: str, *, limit: int = 72) -> str:
    """Keep the instance key visible when long Terraform addresses share a prefix."""
    if len(text) <= limit:
        return text
    suffix = min(32, (limit - 3) // 2)
    return text[: limit - suffix - 3] + "..." + text[-suffix:]


def _event_level_rank(level: str) -> int:
    normalized = _as_text(level).upper()
    if normalized == "ERROR":
        return 3
    if normalized == "WARN":
        return 2
    if normalized == "INFO":
        return 1
    return 0


def _enum_value_name(value: Any, *, prefixes: tuple[str, ...] = ()) -> str:
    if isinstance(value, Enum):
        name = _as_text(getattr(value, "name", None)).upper()
    else:
        name = _as_text(value).upper()
    if not name:
        return "UNKNOWN"
    for prefix in prefixes:
        if name.startswith(prefix):
            name = name[len(prefix) :]
            break
    return name or "UNKNOWN"


def _is_transient_node_group_warning(*, level: str, message: str, state_name: str) -> bool:
    if _as_text(level).upper() != "WARN":
        return False
    if _as_text(state_name).upper() not in {"PROVISIONING", "CREATING"}:
        return False
    normalized = _as_text(message).lower()
    return (
        "node condition ready is false" in normalized
        or "waiting for a node with matching providerid to exist" in normalized
    )


def _transient_node_group_note(message: str) -> str | None:
    normalized = _as_text(message).lower()
    if "waiting for a node with matching providerid to exist" in normalized:
        return "waiting for node registration"
    if "node condition ready is false" in normalized:
        return "waiting for node readiness"
    return None


def _resource_event_message(last_occurrence: Any) -> str:
    message = _as_text(getattr(last_occurrence, "message", None))
    error_text = _event_error_text(getattr(last_occurrence, "error", None))
    if error_text and error_text not in message:
        if message:
            return f"{message}; {error_text}"
        return error_text
    return message


def _event_error_text(error: Any) -> str:
    if isinstance(error, str):
        return error.strip()
    if error is None:
        return ""
    for field_name in ("message", "detail", "details", "description"):
        value = getattr(error, field_name, None)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _node_group_retry_note(last_occurrence: Any, *, state_name: str) -> str | None:
    if _as_text(state_name).upper() not in {"PROVISIONING", "CREATING", "UPDATING"}:
        return None
    if _enum_value_name(getattr(last_occurrence, "level", None)) != "ERROR":
        return None
    if _as_text(getattr(last_occurrence, "code", None)) != "ComputeInstanceCreationFailed":
        return None
    error = getattr(last_occurrence, "error", None)
    if isinstance(error, str):
        code, separator, detail = error.partition(":")
        if not separator:
            return None
    else:
        code = _enum_value_name(getattr(error, "code", None))
        detail = _event_error_text(error)
    # A recurrent instance-creation event is not a failed node-group operation.
    # Let the cloud reconciler retry transient service unavailability while the
    # existing Terraform operation and its bounded timeout remain authoritative.
    if code.strip().upper() == "UNAVAILABLE":
        return "waiting for cloud provisioning retry"
    # RESOURCE_EXHAUSTED alone also covers quota failures. Only the known
    # scheduler-capacity wait is advisory while the group is still reconciling.
    if code.strip().upper() == "RESOURCE_EXHAUSTED" and detail.strip().lower() in {
        "vm schedule timeout",
        "vm schedule timeout.",
    }:
        return "waiting for cloud capacity"
    return None


def _coerce_utc_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    to_datetime = getattr(value, "ToDatetime", None)
    if callable(to_datetime):
        with suppress(Exception):
            return _coerce_utc_datetime(to_datetime(tzinfo=UTC))
        with suppress(Exception):
            return _coerce_utc_datetime(to_datetime())

    text = _as_text(value)
    if not text:
        return None
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    with suppress(ValueError):
        return _coerce_utc_datetime(datetime.fromisoformat(normalized))
    return None


def _event_occurred_at(event: Any) -> datetime | None:
    last_occurrence = getattr(event, "last_occurrence", None)
    for candidate in (
        getattr(last_occurrence, "occurred_at", None),
        getattr(event, "first_occurred_at", None),
    ):
        resolved = _coerce_utc_datetime(candidate)
        if resolved is not None:
            return resolved
    return None


def _event_is_stale(event: Any, *, monitor_started_at: datetime | None) -> bool:
    started_at = _coerce_utc_datetime(monitor_started_at)
    if started_at is None:
        return False
    occurred_at = _event_occurred_at(event)
    if occurred_at is None:
        return False
    return occurred_at < (started_at - timedelta(seconds=1))


@dataclass(frozen=True)
class Mk8sDeploymentTarget:
    project_id: str
    cluster_name: str
    operation: str = "apply"


@dataclass(frozen=True)
class StatusWatcherTarget:
    component_id: str
    kind: str
    parent_id: str
    resource_name: str
    instance_id: str = ""
    operation: str = "apply"


def _mk8s_deployment_target(config: Any) -> Mk8sDeploymentTarget | None:
    payload = to_plain_data(config)
    if not isinstance(payload, dict):
        return None
    project_id = _as_text(payload.get("client_info", {}).get("nebius", {}).get("project_id"))
    if not project_id:
        return None
    infra = payload.get("infra")
    if not isinstance(infra, dict):
        return None
    components = infra.get("components")
    if not isinstance(components, list):
        return None

    entry_by_id = component_lookup("infra")
    for item in components:
        if not isinstance(item, Mapping) or not bool(item.get("enabled", False)):
            continue
        component_id = _as_text(item.get("id")).lower()
        entry = entry_by_id.get(component_id)
        status = getattr(entry, "status", None) if entry is not None else None
        if status is None or getattr(status, "kind", "") != "nebius.mk8s.cluster":
            continue
        inputs = item.get("inputs")
        if not isinstance(inputs, Mapping):
            continue
        # Use status.name_input to find the cluster name field dynamically.
        name_input = getattr(status, "name_input", "cluster.cluster_name") or "cluster.cluster_name"
        cluster_name = _as_text(read_path(inputs, name_input)) or (
            mk8s_cluster_name(inputs) if name_input == "cluster.cluster_name" else ""
        )
        if not cluster_name:
            continue
        return Mk8sDeploymentTarget(project_id=project_id, cluster_name=cluster_name)
    return None


def _resource_metadata_name(resource: Any) -> str:
    metadata = getattr(resource, "metadata", None)
    return _as_text(getattr(metadata, "name", None))


def _resource_metadata_id(resource: Any) -> str:
    metadata = getattr(resource, "metadata", None)
    return _as_text(getattr(metadata, "id", None) or getattr(resource, "id", None))


def _missing_resource_summary(
    *,
    resource_label: str,
    resource_name: str,
    project_id: str,
    operation: str,
) -> str:
    if _as_text(operation).lower() == "destroy":
        return f"{resource_label} '{resource_name}' is already absent in project {project_id}."
    return f"{resource_label} '{resource_name}' is not visible yet in project {project_id}."


def _response_collection(response: Any, *field_names: str) -> list[Any]:
    for field_name in field_names:
        values = getattr(response, field_name, None)
        if values is not None:
            return list(values or [])
    return []


def _paged_response_collection(
    *,
    request_factory: Callable[[str], Any],
    request_call: Callable[[Any], Any],
    context: str,
    field_names: tuple[str, ...],
) -> list[Any]:
    items: list[Any] = []
    page_token = ""
    seen_tokens: set[str] = set()
    while True:
        response = request_call(request_factory(page_token)).wait()
        items.extend(_response_collection(response, *field_names))
        next_page_token = _as_text(getattr(response, "next_page_token", None))
        if not next_page_token:
            return items
        if next_page_token == page_token or next_page_token in seen_tokens:
            raise RuntimeError(
                f"{context} listing returned a repeated pagination token; "
                "aborting to avoid an infinite status-polling loop."
            )
        seen_tokens.add(next_page_token)
        page_token = next_page_token


def _enum_field_name(message: Any, field_name: str, *, prefixes: tuple[str, ...] = ()) -> str:
    if message is None:
        return "UNKNOWN"
    raw_value = getattr(message, field_name, None)
    if isinstance(raw_value, Enum):
        name = _as_text(getattr(raw_value, "name", None)).upper()
        for prefix in prefixes:
            if name.startswith(prefix):
                name = name[len(prefix) :]
                break
        return name or "UNKNOWN"
    descriptor = getattr(message, "DESCRIPTOR", None)
    field = (
        getattr(descriptor, "fields_by_name", {}).get(field_name)
        if descriptor is not None
        else None
    )
    enum_type = getattr(field, "enum_type", None)
    if enum_type is not None:
        with suppress(Exception):
            value = enum_type.values_by_number.get(int(raw_value))
            if value is not None:
                name = _as_text(value.name).upper()
                for prefix in prefixes:
                    if name.startswith(prefix):
                        name = name[len(prefix) :]
                        break
                return name or "UNKNOWN"
    text = _as_text(raw_value).upper()
    if not text:
        return "UNKNOWN"
    for prefix in prefixes:
        if text.startswith(prefix):
            text = text[len(prefix) :]
            break
    return text or "UNKNOWN"


def _latest_operation(operation_service: Any, resource_id: str) -> Any | None:
    response = operation_service.list(ListOperationsRequest(resource_id=resource_id)).wait()
    operations = list(getattr(response, "operations", []) or [])
    if not operations:
        return None

    latest = operations[0]
    latest_created = getattr(latest, "created_at", None)
    for item in operations[1:]:
        created_at = getattr(item, "created_at", None)
        if created_at and (not latest_created or created_at > latest_created):
            latest = item
            latest_created = created_at
    return latest


def _load_full_operation(operation_service: Any, operation: Any) -> Any:
    operation_id = _as_text(getattr(operation, "id", None))
    if operation_id:
        with suppress(Exception):
            return operation_service.get(GetOperationRequest(id=operation_id)).wait()
    return operation


def _rpc_status_code_name(raw_code: Any) -> str:
    if raw_code is None:
        return ""
    with suppress(Exception):
        return _as_text(code_pb2.Code.Name(int(raw_code))).upper()
    return _enum_value_name(raw_code)


def _latest_operation_failure(operation_service: Any, resource_id: str) -> str | None:
    latest = _latest_operation(operation_service, resource_id)
    if latest is None:
        return None
    full = _load_full_operation(operation_service, latest)
    done = False
    with suppress(Exception):
        done = bool(full.done())
    if not done:
        return None

    status = getattr(full, "status", None)
    raw_code = getattr(status, "code", None)
    with suppress(Exception):
        if int(raw_code) == code_pb2.OK:
            return None

    description = _as_text(getattr(full, "description", None)) or _as_text(
        getattr(latest, "description", None)
    )
    description = description or "operation"
    code_name = _rpc_status_code_name(raw_code)
    message = _event_error_text(status)
    detail_summary = f" [{code_name}]" if code_name and code_name != "OK" else ""
    if message:
        return f"{description}{detail_summary}: {message}"
    return f"{description}{detail_summary}"


def _latest_operation_summary(
    operation_service: Any,
    resource_id: str,
    *,
    monitor_started_at: datetime | None = None,
    observed_running_operation_ids: set[str] | None = None,
) -> str | None:
    response = operation_service.list(ListOperationsRequest(resource_id=resource_id)).wait()
    operations = list(getattr(response, "operations", []) or [])
    if not operations:
        return None

    started_at = _coerce_utc_datetime(monitor_started_at)
    observed_operation_ids = (
        observed_running_operation_ids if observed_running_operation_ids is not None else set()
    )

    def _created_at(operation: Any) -> datetime:
        return _coerce_utc_datetime(getattr(operation, "created_at", None)) or datetime.min.replace(
            tzinfo=UTC
        )

    for latest in sorted(operations, key=_created_at, reverse=True):
        operation_id = _as_text(getattr(latest, "id", None))
        description = _as_text(getattr(latest, "description", None)) or "operation"
        age_summary = ""
        latest_created = _coerce_utc_datetime(getattr(latest, "created_at", None))
        if latest_created is not None:
            with suppress(Exception):
                age_summary = _format_elapsed(
                    max(
                        0.0,
                        (datetime.now(latest_created.tzinfo) - latest_created).total_seconds(),
                    )
                )
        done_summary = "state unknown"
        full = _load_full_operation(operation_service, latest)
        done = False
        with suppress(Exception):
            done = bool(full.done())
            done_summary = "done" if done else "running"
        if not done and observed_running_operation_ids is not None and operation_id:
            observed_running_operation_ids.add(operation_id)
        if (
            done
            and operation_id not in observed_operation_ids
            and started_at is not None
            and latest_created is not None
            and latest_created < (started_at - timedelta(seconds=1))
        ):
            continue
        parts = [description]
        if operation_id:
            parts.append(operation_id)
        parts.append(done_summary)
        if age_summary and not done:
            parts.append(age_summary)
        return "op " + " ".join(parts)
    return None


def _terminal_operation_failure_message(
    *,
    resource_label: str,
    resource_name: str,
    operation_failure: str,
) -> str:
    return f"{resource_label} '{resource_name}' reported a terminal API error: {operation_failure}"


class _HeartbeatPoller:
    def __init__(self, *, summary: str = "API unavailable; heartbeat only") -> None:
        self._summary = summary

    def summary(self) -> str:
        return self._summary

    def terminal_failure(self) -> str | None:
        return None

    def close(self) -> None:
        return


class _Mk8sStatusPoller:
    def __init__(self, target: Mk8sDeploymentTarget) -> None:
        self._target = target
        self._cluster_id: str | None = None
        self._auth_warning: str | None = None
        self._monitor_started_at = datetime.now(UTC)
        self._running_operation_ids: set[str] = set()

        self._sdk = init_nebius_sdk(
            parent_id=target.project_id,
            context="deployment status polling",
        )
        self._cluster_client = ClusterServiceClient(self._sdk)
        self._node_group_client = NodeGroupServiceClient(self._sdk)

    def _cluster_state_name(self, raw_state: Any) -> str:
        try:
            return ClusterStatus.State(int(raw_state)).name
        except Exception:
            text = _as_text(raw_state)
            return text or "UNKNOWN"

    def _node_group_state_name(self, raw_state: Any) -> str:
        try:
            return NodeGroupStatus.State(int(raw_state)).name
        except Exception:
            text = _as_text(raw_state)
            return text or "UNKNOWN"

    def _find_cluster(self):
        items = _paged_response_collection(
            request_factory=lambda page_token: ListClustersRequest(
                parent_id=self._target.project_id,
                page_token=page_token,
            ),
            request_call=self._cluster_client.list,
            context="MK8s cluster status",
            field_names=("items", "clusters"),
        )
        for item in items:
            metadata = getattr(item, "metadata", None)
            if _as_text(getattr(metadata, "name", None)) == self._target.cluster_name:
                return item
        return None

    def _list_node_groups(self, cluster_id: str) -> list[Any]:
        return _paged_response_collection(
            request_factory=lambda page_token: ListNodeGroupsRequest(
                parent_id=cluster_id,
                page_token=page_token,
            ),
            request_call=self._node_group_client.list,
            context="MK8s node-group status",
            field_names=("items", "node_groups"),
        )

    def _node_group_event_summaries(
        self, item: Any, *, state_name: str
    ) -> tuple[str | None, tuple[str, ...]]:
        status = getattr(item, "status", None)
        events = list(getattr(status, "events", []) or [])
        best_level = ""
        best_message = ""
        transient_notes: list[str] = []
        for event in events:
            if _event_is_stale(
                event,
                monitor_started_at=getattr(self, "_monitor_started_at", None),
            ):
                continue
            last_occurrence = getattr(event, "last_occurrence", None)
            level = _enum_value_name(getattr(last_occurrence, "level", None))
            if _event_level_rank(level) < _event_level_rank("WARN"):
                continue
            message = _resource_event_message(last_occurrence)
            if not message:
                continue
            retry_note = _node_group_retry_note(last_occurrence, state_name=state_name)
            if retry_note:
                if retry_note not in transient_notes:
                    transient_notes.append(retry_note)
                continue
            if _is_transient_node_group_warning(
                level=level, message=message, state_name=state_name
            ):
                note = _transient_node_group_note(message)
                if note and note not in transient_notes:
                    transient_notes.append(note)
                continue
            if _event_level_rank(level) > _event_level_rank(best_level):
                best_level = level
                best_message = message
        if not best_level or not best_message:
            return None, tuple(transient_notes)
        metadata = getattr(item, "metadata", None)
        name = _as_text(getattr(metadata, "name", None)) or _as_text(
            getattr(metadata, "id", None) or getattr(item, "id", None)
        )
        return f"{best_level} {name}: {_shorten(best_message, limit=96)}", tuple(transient_notes)

    def _node_group_terminal_failure(self, item: Any, *, state_name: str) -> str | None:
        status = getattr(item, "status", None)
        ready = getattr(status, "ready_node_count", None)
        target = getattr(status, "target_node_count", None)
        state_normalized = _as_text(state_name).upper()
        if state_normalized in {"DELETING", "DELETED"}:
            return None
        if (
            state_normalized in {"RUNNING", "READY"}
            and isinstance(ready, int)
            and isinstance(target, int)
            and ready >= target
        ):
            return None

        events = list(getattr(status, "events", []) or [])
        metadata = getattr(item, "metadata", None)
        name = _as_text(getattr(metadata, "name", None)) or _as_text(
            getattr(metadata, "id", None) or getattr(item, "id", None)
        )
        for event in events:
            if _event_is_stale(
                event,
                monitor_started_at=getattr(self, "_monitor_started_at", None),
            ):
                continue
            last_occurrence = getattr(event, "last_occurrence", None)
            level = _enum_value_name(getattr(last_occurrence, "level", None))
            if level != "ERROR":
                continue
            if _node_group_retry_note(last_occurrence, state_name=state_name):
                continue
            message = _resource_event_message(last_occurrence)
            if not message:
                continue
            error = getattr(last_occurrence, "error", None)
            details: list[str] = []
            event_code = _as_text(getattr(last_occurrence, "code", None))
            if event_code:
                details.append(event_code)
            status_code = _enum_value_name(getattr(error, "code", None))
            if status_code and status_code != "UNKNOWN":
                details.append(status_code)
            detail_summary = f" [{' / '.join(details)}]" if details else ""
            return (
                f"mk8s node group '{name}' reported a terminal API error{detail_summary}: {message}"
            )
        return None

    def _latest_operation_summary(self, cluster_id: str) -> str | None:
        observed = getattr(self, "_running_operation_ids", None)
        if observed is None:
            observed = set()
            self._running_operation_ids = observed
        return _latest_operation_summary(
            self._cluster_client.operation_service(),
            cluster_id,
            monitor_started_at=getattr(self, "_monitor_started_at", None),
            observed_running_operation_ids=observed,
        )

    def summary(self) -> str:
        cluster = self._find_cluster()
        if cluster is None:
            return _missing_resource_summary(
                resource_label="mk8s cluster",
                resource_name=self._target.cluster_name,
                project_id=self._target.project_id,
                operation=self._target.operation,
            )

        metadata = getattr(cluster, "metadata", None)
        status = getattr(cluster, "status", None)
        cluster_id = _as_text(getattr(metadata, "id", None) or getattr(cluster, "id", None))
        if cluster_id:
            self._cluster_id = cluster_id
        state_name = self._cluster_state_name(getattr(status, "state", None))
        control_plane = getattr(status, "control_plane", None)
        endpoints = getattr(control_plane, "endpoints", None)
        public_endpoint = _as_text(getattr(endpoints, "public_endpoint", None))
        private_endpoint = _as_text(getattr(endpoints, "private_endpoint", None))
        endpoint_summary = (
            "public endpoint ready"
            if public_endpoint
            else "private endpoint ready"
            if private_endpoint
            else "endpoints pending"
        )
        operation_summary = self._latest_operation_summary(cluster_id) if cluster_id else None

        node_groups = self._list_node_groups(cluster_id) if cluster_id else []
        if not node_groups:
            node_group_summary = "node groups 0"
            alert_summary = ""
            note_summary = ""
        else:
            summaries: list[str] = []
            alerts: list[str] = []
            notes: list[str] = []
            for item in node_groups:
                group_meta = getattr(item, "metadata", None)
                group_status = getattr(item, "status", None)
                name = _as_text(getattr(group_meta, "name", None)) or _as_text(
                    getattr(group_meta, "id", None) or getattr(item, "id", None)
                )
                state = self._node_group_state_name(getattr(group_status, "state", None))
                ready = getattr(group_status, "ready_node_count", None)
                target = getattr(group_status, "target_node_count", None)
                if ready is not None and target is not None:
                    summaries.append(f"{name}:{state} {ready}/{target} ready")
                else:
                    summaries.append(f"{name}:{state}")
                alert, transient_notes = self._node_group_event_summaries(item, state_name=state)
                if alert:
                    alerts.append(alert)
                if transient_notes:
                    rendered_notes = "/".join(transient_notes)
                    note_text = f"{name}: {rendered_notes}"
                    if note_text not in notes:
                        notes.append(note_text)
            node_group_summary = "node groups " + ", ".join(summaries)
            alert_summary = f"; alerts {' | '.join(alerts[:2])}" if alerts else ""
            note_summary = f"; notes {' | '.join(notes[:2])}" if notes else ""

        cluster_label = self._target.cluster_name
        if cluster_id:
            cluster_label = f"{cluster_label} ({cluster_id})"
        parts = [
            f"mk8s {cluster_label}: {state_name}",
            endpoint_summary,
            node_group_summary,
        ]
        if operation_summary:
            parts.append(operation_summary)
        rendered = "; ".join(parts) + "."
        return f"{rendered}{note_summary}{alert_summary}"

    def terminal_failure(self) -> str | None:
        cluster = self._find_cluster()
        if cluster is None:
            return None
        cluster_id = _resource_metadata_id(cluster)
        node_groups = self._list_node_groups(cluster_id) if cluster_id else []
        for item in node_groups:
            group_status = getattr(item, "status", None)
            state = self._node_group_state_name(getattr(group_status, "state", None))
            failure = self._node_group_terminal_failure(item, state_name=state)
            if failure:
                return failure
        return None

    def close(self) -> None:
        self._sdk.sync_close()


class _PostgreSQLStatusPoller:
    def __init__(self, target: StatusWatcherTarget) -> None:
        self._target = target
        self._sdk = init_nebius_sdk(
            parent_id=target.parent_id,
            context="deployment status polling",
        )

        from nebius.api.nebius.msp.postgresql.v1alpha1 import (
            ClusterServiceClient,
            ListClustersRequest,
        )

        self._cluster_client = ClusterServiceClient(self._sdk)
        self._list_request = ListClustersRequest

    def _find_cluster(self):
        items = _paged_response_collection(
            request_factory=lambda page_token: self._list_request(
                parent_id=self._target.parent_id,
                page_token=page_token,
            ),
            request_call=self._cluster_client.list,
            context="managed-postgresql status",
            field_names=("items", "clusters"),
        )
        for item in items:
            if _resource_metadata_name(item) == self._target.resource_name:
                return item
        return None

    def summary(self) -> str:
        cluster = self._find_cluster()
        if cluster is None:
            return _missing_resource_summary(
                resource_label="managed-postgresql",
                resource_name=self._target.resource_name,
                project_id=self._target.parent_id,
                operation=self._target.operation,
            )

        status = getattr(cluster, "status", None)
        cluster_id = _resource_metadata_id(cluster)
        phase = _enum_field_name(status, "phase", prefixes=("PHASE_",))
        state = _enum_field_name(status, "state", prefixes=("STATE_",))
        endpoints = getattr(status, "connection_endpoints", None)
        endpoint_parts: list[str] = []
        if _as_text(getattr(endpoints, "private_read_write", None)):
            endpoint_parts.append("private rw ready")
        if _as_text(getattr(endpoints, "public_read_write", None)):
            endpoint_parts.append("public rw ready")
        if not endpoint_parts:
            endpoint_parts.append("endpoints pending")

        operation_summary = (
            _latest_operation_summary(self._cluster_client.operation_service(), cluster_id)
            if cluster_id
            else None
        )
        cluster_label = self._target.resource_name
        if cluster_id:
            cluster_label = f"{cluster_label} ({cluster_id})"
        parts = [
            f"managed-postgresql {cluster_label}: {phase}",
            f"state {state}",
            ", ".join(endpoint_parts),
        ]
        if operation_summary:
            parts.append(operation_summary)
        return "; ".join(parts) + "."

    def terminal_failure(self) -> str | None:
        cluster = self._find_cluster()
        if cluster is None:
            return None

        status = getattr(cluster, "status", None)
        cluster_id = _resource_metadata_id(cluster)
        phase = _enum_field_name(status, "phase", prefixes=("PHASE_",))
        state = _enum_field_name(status, "state", prefixes=("STATE_",))
        normalized = {phase.upper(), state.upper()}
        if normalized & {"FAILED", "ERROR"}:
            failure = (
                _latest_operation_failure(self._cluster_client.operation_service(), cluster_id)
                if cluster_id
                else None
            )
            if failure:
                return _terminal_operation_failure_message(
                    resource_label="managed-postgresql",
                    resource_name=self._target.resource_name,
                    operation_failure=failure,
                )
            return (
                f"managed-postgresql '{self._target.resource_name}' entered terminal state "
                f"phase={phase} state={state}"
            )

        if normalized & {"RUNNING", "READY", "FINISHED"}:
            return None

        failure = (
            _latest_operation_failure(self._cluster_client.operation_service(), cluster_id)
            if cluster_id
            else None
        )
        if failure:
            return _terminal_operation_failure_message(
                resource_label="managed-postgresql",
                resource_name=self._target.resource_name,
                operation_failure=failure,
            )
        return None

    def close(self) -> None:
        self._sdk.sync_close()


class _FilesystemStatusPoller:
    def __init__(self, target: StatusWatcherTarget) -> None:
        self._target = target
        self._sdk = init_nebius_sdk(
            parent_id=target.parent_id,
            context="deployment status polling",
        )

        from nebius.api.nebius.compute.v1 import FilesystemServiceClient, ListFilesystemsRequest

        self._filesystem_client = FilesystemServiceClient(self._sdk)
        self._list_request = ListFilesystemsRequest

    def _find_filesystem(self):
        items = _paged_response_collection(
            request_factory=lambda page_token: self._list_request(
                parent_id=self._target.parent_id,
                page_token=page_token,
            ),
            request_call=self._filesystem_client.list,
            context="shared-filesystem status",
            field_names=("items", "filesystems"),
        )
        for item in items:
            if _resource_metadata_name(item) == self._target.resource_name:
                return item
        return None

    def summary(self) -> str:
        filesystem = self._find_filesystem()
        if filesystem is None:
            return _missing_resource_summary(
                resource_label="sfs",
                resource_name=self._target.resource_name,
                project_id=self._target.parent_id,
                operation=self._target.operation,
            )

        status = getattr(filesystem, "status", None)
        filesystem_id = _resource_metadata_id(filesystem)
        state = _enum_field_name(status, "state")
        state_description = _as_text(getattr(status, "state_description", None))
        read_write_attachments = tuple(getattr(status, "read_write_attachments", []) or [])
        read_only_attachments = tuple(getattr(status, "read_only_attachments", []) or [])
        attachment_summary = (
            f"attachments rw:{len(read_write_attachments)} ro:{len(read_only_attachments)}"
        )
        if bool(getattr(status, "reconciling", False)):
            attachment_summary = f"{attachment_summary}; reconciling"

        operation_summary = (
            _latest_operation_summary(self._filesystem_client.operation_service(), filesystem_id)
            if filesystem_id
            else None
        )
        filesystem_label = self._target.resource_name
        if filesystem_id:
            filesystem_label = f"{filesystem_label} ({filesystem_id})"
        parts = [
            f"sfs {filesystem_label}: {state}",
            attachment_summary,
        ]
        if state_description:
            parts.append(state_description)
        if operation_summary:
            parts.append(operation_summary)
        return "; ".join(parts) + "."

    def terminal_failure(self) -> str | None:
        filesystem = self._find_filesystem()
        if filesystem is None:
            return None

        status = getattr(filesystem, "status", None)
        filesystem_id = _resource_metadata_id(filesystem)
        state = _enum_field_name(status, "state")
        state_normalized = state.upper()
        if state_normalized in {"DELETING", "DELETED"}:
            return None
        if state_normalized == "READY":
            return None
        failure = (
            _latest_operation_failure(self._filesystem_client.operation_service(), filesystem_id)
            if filesystem_id
            else None
        )
        if failure:
            return _terminal_operation_failure_message(
                resource_label="sfs",
                resource_name=self._target.resource_name,
                operation_failure=failure,
            )
        if state_normalized in {"ERROR", "FAILED"}:
            state_description = _as_text(getattr(status, "state_description", None))
            suffix = f": {state_description}" if state_description else ""
            return f"sfs '{self._target.resource_name}' entered terminal state {state}{suffix}"
        return None

    def close(self) -> None:
        self._sdk.sync_close()


class _ObjectStorageBucketStatusPoller:
    def __init__(self, target: StatusWatcherTarget) -> None:
        self._target = target
        self._sdk = init_nebius_sdk(
            parent_id=target.parent_id,
            context="deployment status polling",
        )

        from nebius.api.nebius.storage.v1 import BucketServiceClient, GetBucketByNameRequest

        self._bucket_client = BucketServiceClient(self._sdk)
        self._get_by_name_request = GetBucketByNameRequest

    def _find_bucket(self):
        try:
            return self._bucket_client.get_by_name(
                self._get_by_name_request(
                    parent_id=self._target.parent_id,
                    name=self._target.resource_name,
                )
            ).wait()
        except Exception as exc:
            # Only a definite "not found" means absent; anything else is unknown.
            if _is_not_found(exc):
                return None
            raise

    def summary(self) -> str:
        bucket = self._find_bucket()
        if bucket is None:
            return _missing_resource_summary(
                resource_label="object-storage",
                resource_name=self._target.resource_name,
                project_id=self._target.parent_id,
                operation=self._target.operation,
            )

        status = getattr(bucket, "status", None)
        bucket_id = _resource_metadata_id(bucket)
        state = _enum_field_name(status, "state", prefixes=("STATE_",))
        operation_summary = (
            _latest_operation_summary(self._bucket_client.operation_service(), bucket_id)
            if bucket_id
            else None
        )
        bucket_label = self._target.resource_name
        if bucket_id:
            bucket_label = f"{bucket_label} ({bucket_id})"
        parts = [f"object-storage {bucket_label}: {state}"]
        if operation_summary:
            parts.append(operation_summary)
        return "; ".join(parts) + "."

    def terminal_failure(self) -> str | None:
        bucket = self._find_bucket()
        if bucket is None:
            return None

        status = getattr(bucket, "status", None)
        bucket_id = _resource_metadata_id(bucket)
        state = _enum_field_name(status, "state", prefixes=("STATE_",))
        state_normalized = state.upper()
        if state_normalized in {"ACTIVE", "SCHEDULED_FOR_DELETION", "DELETING", "DELETED"}:
            return None
        failure = (
            _latest_operation_failure(self._bucket_client.operation_service(), bucket_id)
            if bucket_id
            else None
        )
        if failure:
            return _terminal_operation_failure_message(
                resource_label="object-storage",
                resource_name=self._target.resource_name,
                operation_failure=failure,
            )
        if state_normalized in {"ERROR", "FAILED"}:
            return f"object-storage '{self._target.resource_name}' entered terminal state {state}"
        return None

    def close(self) -> None:
        self._sdk.sync_close()


class _ComputeInstanceStatusPoller:
    def __init__(self, target: StatusWatcherTarget) -> None:
        self._target = target
        self._sdk = init_nebius_sdk(
            parent_id=target.parent_id,
            context="deployment status polling",
        )

        from nebius.api.nebius.compute.v1 import InstanceServiceClient, ListInstancesRequest

        self._instance_client = InstanceServiceClient(self._sdk)
        self._list_request = ListInstancesRequest

    def _find_instance(self):
        items = _paged_response_collection(
            request_factory=lambda page_token: self._list_request(
                parent_id=self._target.parent_id,
                page_token=page_token,
            ),
            request_call=self._instance_client.list,
            context="compute instance status",
            field_names=("items", "instances"),
        )
        for item in items:
            if _resource_metadata_name(item) == self._target.resource_name:
                return item
        return None

    def summary(self) -> str:
        instance = self._find_instance()
        if instance is None:
            return _missing_resource_summary(
                resource_label="compute instance",
                resource_name=self._target.resource_name,
                project_id=self._target.parent_id,
                operation=self._target.operation,
            )

        status = getattr(instance, "status", None)
        instance_id = _resource_metadata_id(instance)
        state = _enum_field_name(status, "state")
        network_interfaces = tuple(getattr(status, "network_interfaces", []) or [])
        public_ip_ready = False
        private_ip_ready = False
        for interface in network_interfaces:
            public_ip = getattr(interface, "public_ip_address", None)
            if _as_text(getattr(public_ip, "address", None)):
                public_ip_ready = True
            private_ip = getattr(interface, "ip_address", None)
            if _as_text(getattr(private_ip, "address", None)):
                private_ip_ready = True
        if public_ip_ready:
            network_summary = "public IP ready"
        elif private_ip_ready:
            network_summary = "private IP ready"
        elif not network_interfaces:
            network_summary = "interfaces pending"
        else:
            network_summary = "network pending"
        if bool(getattr(status, "reconciling", False)):
            network_summary = f"{network_summary}; reconciling"

        operation_summary = (
            _latest_operation_summary(self._instance_client.operation_service(), instance_id)
            if instance_id
            else None
        )
        instance_label = self._target.resource_name
        if instance_id:
            instance_label = f"{instance_label} ({instance_id})"
        parts = [f"compute instance {instance_label}: {state}", network_summary]
        if operation_summary:
            parts.append(operation_summary)
        return "; ".join(parts) + "."

    def terminal_failure(self) -> str | None:
        instance = self._find_instance()
        if instance is None:
            return None

        status = getattr(instance, "status", None)
        instance_id = _resource_metadata_id(instance)
        state = _enum_field_name(status, "state")
        state_normalized = state.upper()
        if state_normalized in {"RUNNING", "STOPPED", "STOPPING", "DELETING", "DELETED"}:
            return None
        failure = (
            _latest_operation_failure(self._instance_client.operation_service(), instance_id)
            if instance_id
            else None
        )
        if failure:
            return _terminal_operation_failure_message(
                resource_label="compute instance",
                resource_name=self._target.resource_name,
                operation_failure=failure,
            )
        if state_normalized in {"ERROR", "FAILED"}:
            return f"compute instance '{self._target.resource_name}' entered terminal state {state}"
        return None

    def close(self) -> None:
        self._sdk.sync_close()


class _MysteryBoxSecretStatusPoller:
    def __init__(self, target: StatusWatcherTarget) -> None:
        self._target = target
        self._sdk = init_nebius_sdk(
            parent_id=target.parent_id,
            context="deployment status polling",
        )

        from nebius.api.nebius.mysterybox.v1 import GetSecretByNameRequest, SecretServiceClient

        self._secret_client = SecretServiceClient(self._sdk)
        self._get_by_name_request = GetSecretByNameRequest

    def _find_secret(self):
        try:
            return self._secret_client.get_by_name(
                self._get_by_name_request(
                    parent_id=self._target.parent_id,
                    name=self._target.resource_name,
                )
            ).wait()
        except Exception as exc:
            # Only a definite "not found" means absent; anything else is unknown.
            if _is_not_found(exc):
                return None
            raise

    def summary(self) -> str:
        secret = self._find_secret()
        if secret is None:
            return _missing_resource_summary(
                resource_label="mysterybox secret",
                resource_name=self._target.resource_name,
                project_id=self._target.parent_id,
                operation=self._target.operation,
            )

        status = getattr(secret, "status", None)
        secret_id = _resource_metadata_id(secret)
        state = _enum_field_name(status, "state", prefixes=("STATE_",))
        kms_key_id = _as_text(getattr(status, "effective_kms_key_id", None))
        operation_summary = (
            _latest_operation_summary(self._secret_client.operation_service(), secret_id)
            if secret_id
            else None
        )
        secret_label = self._target.resource_name
        if secret_id:
            secret_label = f"{secret_label} ({secret_id})"
        parts = [f"mysterybox secret {secret_label}: {state}"]
        if kms_key_id:
            parts.append(f"kms key {kms_key_id}")
        if operation_summary:
            parts.append(operation_summary)
        return "; ".join(parts) + "."

    def terminal_failure(self) -> str | None:
        secret = self._find_secret()
        if secret is None:
            return None

        status = getattr(secret, "status", None)
        secret_id = _resource_metadata_id(secret)
        state = _enum_field_name(status, "state", prefixes=("STATE_",))
        state_normalized = state.upper()
        if state_normalized in {"ACTIVE", "SCHEDULED_FOR_DELETION", "DELETING", "DELETED"}:
            return None
        failure = (
            _latest_operation_failure(self._secret_client.operation_service(), secret_id)
            if secret_id
            else None
        )
        if failure:
            return _terminal_operation_failure_message(
                resource_label="mysterybox secret",
                resource_name=self._target.resource_name,
                operation_failure=failure,
            )
        if state_normalized in {"ERROR", "FAILED"}:
            return (
                f"mysterybox secret '{self._target.resource_name}' entered terminal state {state}"
            )
        return None

    def close(self) -> None:
        self._sdk.sync_close()


class _CompositeStatusPoller:
    def __init__(self, pollers: tuple[tuple[str, Any], ...]) -> None:
        self._pollers = pollers
        self._terminal_check_warnings: dict[str, str] = {}

    def _terminal_check_warning_summary(self) -> str:
        return " | ".join(
            f"{label}: terminal check unavailable ({detail})"
            for label, detail in self._terminal_check_warnings.items()
        )

    def summary(self) -> str:
        summaries: list[str] = []
        for label, poller in self._pollers:
            try:
                summaries.append(poller.summary())
            except Exception as exc:
                summaries.append(f"{label}: unavailable ({_shorten(str(exc), limit=96)})")
        diagnostic = self._terminal_check_warning_summary()
        if diagnostic:
            summaries.append(diagnostic)
        return (
            " | ".join(summary for summary in summaries if summary)
            or "API unavailable; heartbeat only"
        )

    def terminal_failure(self) -> str | None:
        for label, poller in self._pollers:
            try:
                failure = poller.terminal_failure()
            except Exception as exc:
                self._terminal_check_warnings[label] = _shorten(
                    str(exc) or exc.__class__.__name__,
                    limit=96,
                )
                continue
            self._terminal_check_warnings.pop(label, None)
            if failure:
                return f"{label}: {failure}"
        return None

    def close(self) -> None:
        for _label, poller in self._pollers:
            with suppress(Exception):
                poller.close()


def _mk8s_status_poller_from_target(target: StatusWatcherTarget) -> _Mk8sStatusPoller:
    return _Mk8sStatusPoller(
        Mk8sDeploymentTarget(
            project_id=target.parent_id,
            cluster_name=target.resource_name,
            operation=target.operation,
        )
    )


_STATUS_POLLER_FACTORIES: dict[str, Callable[[StatusWatcherTarget], Any]] = {
    "nebius.mk8s.cluster": _mk8s_status_poller_from_target,
    "nebius.msp.postgresql.cluster": _PostgreSQLStatusPoller,
    "nebius.compute.filesystem": _FilesystemStatusPoller,
    "nebius.compute.instance": _ComputeInstanceStatusPoller,
    "nebius.mysterybox.secret": _MysteryBoxSecretStatusPoller,
    "nebius.storage.bucket": _ObjectStorageBucketStatusPoller,
}


@dataclass
class TerraformApplyProgress:
    planned_add: int = 0
    planned_change: int = 0
    planned_destroy: int = 0
    total_planned: int | None = None
    completed: int = 0
    active: dict[str, str] = field(default_factory=dict)
    last_transition: str = "apply starting"
    final_summary: str | None = None

    def _record_planned_action(self, action: str) -> None:
        normalized = action.strip().lower()
        if normalized == "create":
            self.planned_add += 1
        elif normalized == "update":
            self.planned_change += 1
        elif normalized in {"delete", "destroy"}:
            self.planned_destroy += 1
        elif normalized == "replace":
            self.planned_destroy += 1
            self.planned_add += 1

    def update_from_event(self, event: Mapping[str, Any]) -> bool:
        event_type = _as_text(event.get("type"))
        if event_type == "planned_change":
            change = event.get("change")
            if isinstance(change, Mapping):
                self._record_planned_action(_as_text(change.get("action")))
            return False

        if event_type == "change_summary":
            changes = event.get("changes")
            if not isinstance(changes, Mapping):
                return False
            operation = _as_text(changes.get("operation"))
            add = int(changes.get("add", 0) or 0)
            change_count = int(changes.get("change", 0) or 0)
            destroy = int(changes.get("remove", 0) or 0)
            total = add + change_count + destroy
            if operation == "plan":
                self.planned_add = add
                self.planned_change = change_count
                self.planned_destroy = destroy
                self.total_planned = total
                self.last_transition = f"plan {add} add, {change_count} change, {destroy} destroy"
                return True
            if operation == "apply":
                self.final_summary = (
                    f"apply complete {add} add, {change_count} change, {destroy} destroy"
                )
                self.last_transition = self.final_summary
                if self.total_planned is None:
                    self.total_planned = total
                return True
            return False

        if event_type == "apply_start":
            hook = event.get("hook")
            if not isinstance(hook, Mapping):
                return False
            resource = hook.get("resource")
            if not isinstance(resource, Mapping):
                return False
            addr = _as_text(resource.get("addr"))
            action = _as_text(hook.get("action")) or "apply"
            if not addr:
                return False
            self.active[addr] = action
            self.last_transition = f"started {_resource_address(addr)} ({action})"
            return True

        if event_type == "apply_complete":
            hook = event.get("hook")
            if not isinstance(hook, Mapping):
                return False
            resource = hook.get("resource")
            if not isinstance(resource, Mapping):
                return False
            addr = _as_text(resource.get("addr"))
            action = _as_text(hook.get("action")) or "apply"
            elapsed_seconds = hook.get("elapsed_seconds")
            if addr:
                self.active.pop(addr, None)
            if action in {"create", "update", "delete", "destroy"}:
                self.completed += 1
            elif action == "replace":
                self.completed += 2
            elapsed_label = (
                f" after {_format_elapsed(float(elapsed_seconds))}"
                if isinstance(elapsed_seconds, (int, float))
                else ""
            )
            self.last_transition = f"completed {_resource_address(addr)} ({action}){elapsed_label}"
            return True

        if event_type == "diagnostic":
            diagnostic = event.get("diagnostic")
            if not isinstance(diagnostic, Mapping):
                return False
            severity = _as_text(diagnostic.get("severity")).lower()
            summary = _as_text(diagnostic.get("summary")) or "Terraform diagnostic"
            if severity not in {"warning", "error"}:
                return False
            self.last_transition = f"{severity}: {_shorten(summary)}"
            return True

        return False

    def summary(self) -> str:
        if self.final_summary:
            return self.final_summary

        parts: list[str] = []
        if self.total_planned is not None:
            parts.append(f"{self.completed}/{self.total_planned} complete")
        elif self.completed:
            parts.append(f"{self.completed} complete")
        else:
            parts.append("starting")

        if self.active:
            active_items = list(self.active.items())[:2]
            active_summary = ", ".join(
                f"{_resource_address(addr)} ({action})" for addr, action in active_items
            )
            if len(self.active) > 2:
                active_summary += f", +{len(self.active) - 2} more"
            parts.append(f"active {active_summary}")

        if self.last_transition:
            parts.append(self.last_transition)
        return "; ".join(parts)


class DeploymentStatusReporter:
    def __init__(
        self,
        config: Any,
        *,
        emit: Callable[[str], None],
        status_watchers: list[Mapping[str, Any]] | None = None,
        operation: str = "apply",
        poll_interval_seconds: float = 15.0,
        repeat_interval_seconds: float = 60.0,
    ) -> None:
        self._emit = emit
        self._poll_interval_seconds = poll_interval_seconds
        self._repeat_interval_seconds = repeat_interval_seconds
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._started_at = time.monotonic()
        self._last_message = ""
        self._last_emit_at = 0.0
        self._terraform = TerraformApplyProgress()
        self._thread: threading.Thread | None = None
        self._startup_notices: list[str] = []
        self._terminal_failure: str | None = None
        self._last_emitted_terminal_failure: str | None = None
        self._operation = _as_text(operation).lower() or "apply"

        explicit_watchers = tuple(status_watchers or ())
        if explicit_watchers:
            initialized_pollers: list[tuple[str, Any]] = []
            labels: list[str] = []
            for raw in explicit_watchers:
                if not isinstance(raw, Mapping):
                    continue
                target = StatusWatcherTarget(
                    component_id=_as_text(raw.get("component_id")).lower(),
                    instance_id=(
                        _as_text(raw.get("instance_id")).lower()
                        or _as_text(raw.get("component_id")).lower()
                    ),
                    kind=_as_text(raw.get("kind")).lower(),
                    parent_id=_as_text(raw.get("parent_id")),
                    resource_name=_as_text(raw.get("resource_name")),
                    operation=self._operation,
                )
                if not all(
                    (
                        target.component_id,
                        target.instance_id,
                        target.kind,
                        target.parent_id,
                        target.resource_name,
                    )
                ):
                    continue
                label = (
                    f"{component_instance_label(target.component_id, target.instance_id)} "
                    f"'{target.resource_name}'"
                )
                factory = _STATUS_POLLER_FACTORIES.get(target.kind)
                if factory is None:
                    self._startup_notices.append(
                        f"Nebius API status watcher kind '{target.kind}' is not supported for {label}; skipping."
                    )
                    continue
                try:
                    initialized_pollers.append((label, factory(target)))
                    labels.append(label)
                except Exception as exc:
                    self._startup_notices.append(
                        f"Nebius API status watcher unavailable for {label}; skipping. Reason: {exc}"
                    )
            if initialized_pollers:
                self._poller: _HeartbeatPoller | _Mk8sStatusPoller | _CompositeStatusPoller = (
                    _CompositeStatusPoller(tuple(initialized_pollers))
                )
                self._startup_notices.insert(
                    0,
                    "Watching Terraform + Nebius status for " + ", ".join(labels) + ".",
                )
            else:
                self._poller = _HeartbeatPoller()
                self._startup_notices.append(
                    "Nebius API status is unavailable; falling back to Terraform + elapsed heartbeat."
                )
        else:
            target = _mk8s_deployment_target(config)
            if target is None:
                self._poller = _HeartbeatPoller(
                    summary="no API status watcher; Terraform progress only"
                )
            else:
                try:
                    self._poller = _Mk8sStatusPoller(target)
                    self._startup_notices.append(
                        f"Watching Terraform + Nebius status for mk8s cluster '{target.cluster_name}' "
                        f"in project {target.project_id}."
                    )
                except Exception as exc:
                    self._poller = _HeartbeatPoller()
                    self._startup_notices.append(
                        "Nebius API status is unavailable; falling back to Terraform + elapsed heartbeat. "
                        f"Reason: {exc}"
                    )
        try:
            self._api_summary = self._poller.summary()
            self._terminal_failure = self._poller_terminal_failure()
        except Exception as exc:
            self._poller.close()
            self._poller = _HeartbeatPoller()
            self._api_summary = self._poller.summary()
            self._terminal_failure = None
            self._startup_notices.append(
                "Nebius API initial status lookup failed; falling back to Terraform + elapsed heartbeat. "
                f"Reason: {exc}"
            )

    def _poller_terminal_failure(self) -> str | None:
        terminal_failure = getattr(self._poller, "terminal_failure", None)
        if not callable(terminal_failure):
            return None
        return terminal_failure()

    def _build_status_message(self, *, force: bool = False) -> str | None:
        with self._lock:
            now = time.monotonic()
            elapsed = _format_elapsed(now - self._started_at)
            plain_message = f"TF: {self._terraform.summary()} | API: {self._api_summary}"
            message = (
                f"[bold white]Status[/bold white] [dim][{escape(elapsed)}][/dim]\n"
                f"[bold yellow]TF [/bold yellow] {escape(self._terraform.summary())}\n"
                f"[bold cyan]API[/bold cyan] {escape(self._api_summary)}"
            )
            if not force and self._last_message:
                interval = (
                    self._repeat_interval_seconds if plain_message == self._last_message else 1.0
                )
                if now - self._last_emit_at < interval:
                    return None
            self._last_message = plain_message
            self._last_emit_at = now
            return message

    def _emit_status(self, *, force: bool = False) -> None:
        message = self._build_status_message(force=force)
        if message:
            self._emit(message)

    def snapshot(self) -> str:
        with self._lock:
            elapsed = _format_elapsed(time.monotonic() - self._started_at)
            return f"Status [{elapsed}] TF: {self._terraform.summary()} | API: {self._api_summary}"

    def abort_reason(self) -> str | None:
        with self._lock:
            failure = self._terminal_failure
        if not failure:
            return None
        return f"Nebius API reported a terminal deployment error: {failure}"

    def _emit_terminal_failure_notice(self, failure: str) -> None:
        if self._last_emitted_terminal_failure == failure:
            return
        self._last_emitted_terminal_failure = failure
        self._emit(
            escape(
                "Nebius API reported terminal deployment error; aborting Terraform wait early: "
                f"{failure}"
            )
        )

    def _run(self) -> None:
        while not self._stop_event.wait(self._poll_interval_seconds):
            try:
                api_summary = self._poller.summary()
                terminal_failure = self._poller_terminal_failure()
            except Exception as exc:
                self._emit(
                    escape(
                        "Nebius API status reporter failed; continuing with Terraform + elapsed heartbeat: "
                        f"{exc}"
                    )
                )
                self._poller.close()
                self._poller = _HeartbeatPoller()
                api_summary = self._poller.summary()
                terminal_failure = None
            with self._lock:
                self._api_summary = api_summary
                failure_changed = terminal_failure and terminal_failure != self._terminal_failure
                self._terminal_failure = terminal_failure
            if failure_changed:
                self._emit_terminal_failure_notice(terminal_failure)
            self._emit_status()

    def start(self) -> DeploymentStatusReporter:
        for notice in self._startup_notices:
            self._emit(escape(notice))
        self._emit_status(force=True)
        if self._terminal_failure:
            self._emit_terminal_failure_notice(self._terminal_failure)
        self._thread = threading.Thread(
            target=self._run,
            name="nebius-cxcli-deploy-status",
            daemon=True,
        )
        self._thread.start()
        return self

    def handle_terraform_event(self, event: Mapping[str, Any]) -> None:
        with self._lock:
            changed = self._terraform.update_from_event(event)
        if changed:
            self._emit_status(force=event.get("type") in {"diagnostic", "change_summary"})

    def close(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=max(1.0, self._poll_interval_seconds + 1.0))
        # Flush a coalesced final transition without duplicating an unchanged snapshot.
        with self._lock:
            changed = (
                f"TF: {self._terraform.summary()} | API: {self._api_summary}" != self._last_message
            )
        if changed:
            self._emit_status(force=True)
        self._poller.close()


@contextmanager
def deployment_status_reporting(
    config: Any,
    *,
    emit: Callable[[str], None],
    status_watchers: list[Mapping[str, Any]] | None = None,
    operation: str = "apply",
    poll_interval_seconds: float = 15.0,
    repeat_interval_seconds: float = 60.0,
):
    with suppress_expected_sdk_retry_logs():
        reporter = DeploymentStatusReporter(
            config,
            emit=emit,
            status_watchers=status_watchers,
            operation=operation,
            poll_interval_seconds=poll_interval_seconds,
            repeat_interval_seconds=repeat_interval_seconds,
        ).start()
        try:
            yield reporter
        finally:
            reporter.close()
