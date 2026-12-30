"""Confirmed repair retries after terminal provider failures, preserving receipts."""

from __future__ import annotations

from ..nebius.errors import FailureKind, failure_kind
from ..nebius.observations import ObservedSecurityGroup, ObservedSecurityRule
from ..nebius.prepared import PreparedRequest
from .replacement_cloud import Cloud, effect_key
from .vm_ha_cloud import VM_HA_EXACT_READ


class RepairCloud(Cloud):
    def settle(
        self,
        *,
        require_success: bool = False,
        current: tuple[str, PreparedRequest] | None = None,
        admitted: frozenset[str] = frozenset(),
    ) -> None:
        # Check persisted receipts on entry and any new rejection from replay.
        # A terminal operation failure still permits an independently verified retry.
        self._require_definitive_rejections()
        super().settle(require_success=require_success, current=current, admitted=admitted)
        self._require_definitive_rejections()

    def _require_definitive_rejections(self) -> None:
        for key, record in self.records.items():
            if record["status"] == "rejected" and (
                type(record.get("submission_count")) is not int
                or record["submission_count"] != 1
                or record.get("single_attempt") is not True
                or record.get("dispatch_key") != key
                or record.get("cloud_operation_id") is not None
            ):
                raise RuntimeError(
                    "The original repair request may still have taken effect. "
                    "Retain the receipt and verify its outcome before retrying."
                )

    def _latest(self, label: str) -> tuple[str, dict | None, int]:
        prefix = label + "-repair-retry-"
        matches = []
        for record in self.records.values():
            candidate = record["label"]
            if candidate == label:
                matches.append((0, record))
            elif candidate.startswith(prefix) and candidate[len(prefix) :].isdigit():
                matches.append((int(candidate[len(prefix) :]), record))
        if not matches:
            return label, None, 0
        ordinal, record = max(matches, key=lambda item: item[0])
        return record["label"], record, ordinal

    def _creation_absent(self, request: PreparedRequest) -> None:
        context = "Repair failed quarantine creation"
        values: tuple[ObservedSecurityGroup, ...] | tuple[ObservedSecurityRule, ...]
        if request.request_type == "CreateSecurityGroupRequest":
            values = self.services.vpc.list_security_groups(
                project_id=request.parent_id,
                page_size=500,
                context=context,
                policy=VM_HA_EXACT_READ,
            )
        else:
            values = self.services.vpc.list_security_rules(
                group_id=request.parent_id,
                page_size=500,
                context=context,
                policy=VM_HA_EXACT_READ,
            )
        if any(value.name == request.name for value in values):
            raise RuntimeError(
                "Failed quarantine creation left an existing resource; retain its receipt for settlement"
            )

    def _deleted(self, request: PreparedRequest) -> bool:
        try:
            if request.request_type == "DeleteSecurityGroupRequest":
                self.services.vpc.get_security_group(
                    group_id=request.resource_id, policy=VM_HA_EXACT_READ
                )
            else:
                self.services.vpc.get_security_rule(
                    rule_id=request.resource_id, policy=VM_HA_EXACT_READ
                )
        except Exception as error:
            if failure_kind(error) is FailureKind.NOT_FOUND:
                return True
            raise
        return False

    def mutate(
        self,
        label: str,
        request: PreparedRequest,
        *,
        allow_terminal_predecessors: bool = True,
    ) -> str:
        selected, previous, ordinal = self._latest(label)
        current = None
        if previous is not None and previous["status"] in {"intent", "accepted"}:
            # An unsettled receipt for this label is this intent only with the
            # same bytes and type. Refuse anything else before settling it.
            self._require_intent(previous, selected, request)
            transaction = self.journal.state["transaction"]
            current = (
                effect_key(
                    transaction["approval"], self.member_index, selected, self.operation_scope
                ),
                request,
            )
        self.settle(current=current)
        selected, previous, ordinal = self._latest(label)
        if previous is not None and previous["status"] in {"failed", "rejected"}:
            kind = request.request_type
            # An update is rebuilt from fresh Compute state and its revision.
            # Every other retry retains the exact original request bytes.
            if kind != "UpdateInstanceRequest" and previous["request_sha256"] != request.sha256:
                raise RuntimeError("Repair retry changed its retained resource request")
            if kind in {"CreateSecurityGroupRequest", "CreateSecurityRuleRequest"}:
                self._creation_absent(request)
            elif kind in {"DeleteSecurityGroupRequest", "DeleteSecurityRuleRequest"}:
                if self._deleted(request):
                    # Do not rewrite failed evidence as success. Typed absence
                    # independently proves cleanup, and is reread on every retry.
                    return request.resource_id
            selected = label + "-repair-retry-" + str(ordinal + 1)
        return super().mutate(
            selected, request, allow_terminal_predecessors=allow_terminal_predecessors
        )

    def completed(self, label: str) -> str | None:
        self.settle()
        selected, record, _ = self._latest(label)
        if record is None:
            return None
        transaction = self.journal.state["transaction"]
        key = effect_key(transaction["approval"], self.member_index, selected, self.operation_scope)
        return self.settled_result(key, record)
