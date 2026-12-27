"""Compose frozen ordinary route intent with the existing apply command owner."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..apply_approval import digest
from . import ordinary_route_plan
from .ordinary_route_conversion import EMPTIED_SOURCES, convert, retires_emptied_source
from .ordinary_route_discovery import Discovery, bound_subnets
from .ordinary_route_execute import _admit, execute
from .ordinary_route_ownership import RouteJournal
from .replacement_cloud import Cloud
from .route_manager import RouteManagementError, RouteManager


def _quota_review(manager: Any, local: dict, plan: dict, operations: dict | None = None) -> Any:
    """Read the quota for what ``plan`` still has to create (workstation planning only)."""
    from .ordinary_route_quota import review

    if not any(
        record["type"] in {"CreateRouteTableRequest", "CreateRouteRequest"}
        for record in plan["requests"].values()
    ):
        return None  # Nothing to create: no quota read.
    return review(
        plan,
        sdk=manager._get_client(),
        tenant_id=str(getattr(manager, "tenant_id", None) or local.get("tenant_id") or ""),
        project_id=str(manager.project_id or ""),
        region=str(
            getattr(manager, "region", None)
            or getattr(manager, "region_id", None)
            or local.get("region_id")
            or ""
        ),
        operations=operations,
    )


def _observe_plan(discovery: Discovery, observation: dict, *, defer_bgp: bool) -> tuple[dict, bool]:
    policy = observation["policy"]
    unknown = False
    learned: dict[str, tuple[str, ...]]
    if defer_bgp:
        learned = {
            connection.name: () for connection in policy.connections if connection.mode == "bgp"
        }
    else:
        try:
            learned = discovery.learned(policy)
        except RouteManagementError:
            # No new dynamic destinations are admitted from an incomplete
            # snapshot. The policy and admitted ledger still protect retirement.
            unknown = True
            learned = {
                connection.name: () for connection in policy.connections if connection.mode == "bgp"
            }
    plan = ordinary_route_plan.inspect(
        project=discovery.journal.project,
        gateway=discovery.journal.gateway,
        policy=policy,
        learned=learned,
        allocations=observation["allocations"],
        active_tables=observation["active_tables"],
        routes=observation["routes"],
        ownership=discovery.journal.inventory(),
        infrastructure=observation["infrastructure"],
        private_copies=tuple(observation.get("conversion_requests", {})),
        ha_conversion=observation.get("ha_conversion"),
    )
    plan["options"] = {"force_copy": discovery.force_copy}
    # Only the stage-4a rule (``isolate_tables``) selects stage-4a effects. The
    # earlier rule, which an intent frozen before 4a resumes under, selects as
    # it always did: no emptied-source retirement, and no conversion required
    # by its pending copy alone.
    current = discovery.isolate_tables
    converted = convert(
        plan,
        observation.get("conversion_requests", {}),
        # Runtime BGP ownership needs private tables even before a peer supplies
        # its first prefix. Preserve the reviewed conversion at execution time.
        # A pending conversion alone is required too (stage 4a): a static
        # deployment on a default or shared table converts with no route delta.
        required=bool(
            plan["requests"]
            or discovery.force_copy
            or policy.dynamic
            or policy.enforced
            or observation.get("ha_conversion")
            or current
            and observation.get("conversion_requests")
        ),
        retire_emptied=current,
    )
    from .enforced_predecessors import augment

    previous = observation.get("ha_conversion", {}).get(
        "predecessors", discovery.journal.enforced_predecessors()
    )
    return augment(converted, observation, previous), unknown


def _options_match(options: dict, force_copy: bool) -> bool:
    """A started plan's frozen options are this run's: ``force_copy`` exactly.

    Besides it, only the stage-4a ``EMPTIED_SOURCES`` list may be frozen.
    """
    return {key: value for key, value in options.items() if key != EMPTIED_SOURCES} == {
        "force_copy": force_copy
    }


def _frozen_rule(
    discovery: Discovery, frozen: dict, *, defer_bgp: bool
) -> tuple[Discovery, dict, dict, bool] | None:
    """Select an unstarted intent under the rules it was frozen with.

    Two earlier rules can explain a frozen intent that no longer matches a
    fresh observation. Before stage 4b no workload subnet of another project
    was selected, and one attached to the VPC since freezing is not named
    either: re-observe admitting only the workload subnets the intent names
    (``bound_subnets``). Before stage 4a a custom table that only selected
    subnets share was never copied: re-observe under the runtime owner's
    conversion rule (``isolate_tables=False``) as well. Return the first such
    discovery, its observation and its selection whose intent is exactly the
    frozen one. Any other difference returns None, and the caller keeps its
    existing refusal. The next apply after this intent completes plans under
    the current rules.
    """
    from dataclasses import replace

    bound = bound_subnets(frozen["infrastructure"])
    rules = []
    if discovery.admitted_foreign != bound:
        rules.append(replace(discovery, admitted_foreign=bound))
    rules.append(
        replace(discovery, isolate_tables=not discovery.isolate_tables, admitted_foreign=bound)
    )
    for earlier in rules:
        observation = earlier.observe()
        selected, unknown = _observe_plan(earlier, observation, defer_bgp=defer_bgp)
        if ordinary_route_plan.intent(selected) == frozen:
            return earlier, observation, selected, unknown
    return None


@dataclass
class PreparedRoutes:
    discovery: Discovery
    intent: dict
    preview: dict
    required: bool
    pending: dict | None
    completed: dict | None
    connectivity_unknown: bool
    publication: Any = None
    # The quota read for what the plan creates (``ordinary_route_quota``), set
    # by ``prepare(check_quota=True)``; None when not checked or nothing is created.
    quota: Any = None
    # The planning observation's ``cross_project_subnets``: the VPC's subnets
    # of other projects, which ``finish`` gates on before any effect (REQ-048).
    cross_project: tuple[str, ...] = ()

    def adopt_frozen_rule(self, frozen: dict, *, defer_bgp: bool, check_quota: bool) -> bool:
        """Select ``frozen`` under the earlier conversion rule when only it reproduces it.

        For a route intent frozen outside this route journal, before any route
        transaction began (provisioning freezes it in the command journal):
        the same narrow fallback ``prepare`` applies to an unstarted journal
        intent (``_frozen_rule``). False, and nothing changes, unless the
        earlier rule's intent is exactly ``frozen``.
        """
        earlier = _frozen_rule(self.discovery, frozen, defer_bgp=defer_bgp)
        if earlier is None:
            return False
        self.discovery, observation, self.preview, self.connectivity_unknown = earlier
        self.cross_project = observation.get("cross_project_subnets", ())
        self.intent = frozen
        self.quota = (
            _quota_review(self.discovery.manager, self.discovery.local, self.preview)
            if check_quota
            else None
        )
        return True

    def require_detached_support(self, selected: dict | None = None) -> None:
        if (
            self.publication is not None
            and ordinary_route_plan.retains_detached(self.preview if selected is None else selected)
            and self.publication.runtime_enabled
            and not self.publication.released()
        ):
            self.discovery.require_detached_agent()

    def require_quota(self) -> None:
        """Refuse, before approval and any effect, a plan its quota cannot hold."""
        refusal = self.quota.blocked() if self.quota is not None else None
        if refusal is not None:
            raise refusal

    @property
    def request_sha256(self) -> str:
        return digest(self.intent)

    def review_lines(self) -> tuple[str, ...]:
        """Describe the frozen authority, including deferred BGP selection."""
        policy = self.intent["policy"]
        lines = ["reconcile ordinary VPC routes within this destination policy"]
        for connection in policy["connections"]:
            name, index = connection["name"], connection["instance_index"]
            destinations = ", ".join(connection["prefixes"])
            if connection["mode"] == "bgp":
                destinations = (
                    "subprefixes of " + destinations
                    if destinations
                    else "all eligible prefixes learned from these configured peers"
                )
                lines.append(
                    f"{name} (gateway {index}): BGP peers {', '.join(connection['peers'])}; "
                    f"destinations: {destinations}; maximum {connection['max_prefixes']} prefixes"
                )
            else:
                lines.append(f"{name} (gateway {index}): Static destinations {destinations}")
        lines.append("exclude local/VPC destinations: " + ", ".join(policy["excluded_prefixes"]))
        lines.append("target route tables: " + ", ".join(self.intent["active_tables"]))
        for _key, conversion in sorted(self.intent["conversions"].items()):
            lines.append(
                f"copy route table {conversion['source']} to a new private table; preserve "
                "unrelated routes; reassign only subnets "
                + ", ".join(sorted(conversion["subnets"]))
            )
        emptied: dict[str, int] = {}
        for _key, request in sorted(self.preview["requests"].items()):
            if request["type"] != "DeleteRouteRequest":
                continue
            before = request["before"]
            if retires_emptied_source(request):
                # One line per emptied source, not one per route.
                emptied[before["parent_id"]] = emptied.get(before["parent_id"], 0) + 1
                continue
            lines.append(
                f"retire owned route {before['id']} ({before['destination']}) "
                f"from table {before['parent_id']}: {request['reason']}"
            )
        for table, count in sorted(emptied.items()):
            lines.append(
                f"retire {count} vpngw-owned route{'' if count == 1 else 's'} from route "
                f"table {table}, which no subnet uses after the move"
            )
        if self.quota is not None:
            lines.extend(self.quota.lines())
        if self.connectivity_unknown:
            lines.append("BGP evidence is incomplete; do not infer additions from this observation")
        return tuple(lines)

    def begin(self, approval: str) -> None:
        if self.publication is not None and self.publication.released():
            return
        if self.required:
            with self.discovery.journal:
                self.discovery.journal.begin_intent(self.intent, approval=approval)

    def verifies_completed(self) -> bool:
        """Recheck a lost terminal reply using its post-effect infrastructure."""
        if self.completed is None:
            return False
        if self.publication is not None and self.publication.verify_released(self.discovery):
            return True
        original = self.completed["intent"]
        if any(
            original[key] != self.intent[key]
            for key in ("project", "gateway", "policy", "allocations")
        ):
            return False
        state = self.discovery.journal.snapshot()
        assert state is not None
        self.discovery.journal.state = state
        _admit(
            Cloud(self.discovery.manager._get_client(), self.discovery.journal),
            self.completed["plan"],
            lambda: self.discovery.observe(completed=True),
        )
        return True

    def finish(self, approval: str) -> dict:
        journal = self.discovery.journal
        transaction = journal.transaction()
        if self.publication is not None and self.publication.verify_released(self.discovery):
            if (
                transaction is None
                or transaction["phase"] != "complete"
                or transaction["approval"] != approval
            ):
                raise RuntimeError("Released runtime routes lost their original deployment receipt")
            return {
                "approval": approval,
                "intent": digest(transaction["intent"]),
                "selection": digest(transaction["plan"]),
                "connectivity": "unknown" if self.connectivity_unknown else "observed",
            }
        # REQ-048 version skew: before any route effect (and a first runtime
        # writer reservation), every gateway must support the VPC's workload
        # subnets of other projects. No gateway is contacted without one.
        # ``run`` gates earlier still, since it upgrades no gateway.
        if self.cross_project:
            self.discovery.require_cross_project_agents(self.cross_project)
        self.require_detached_support()
        if self.publication is not None:
            self.publication.before_routes(self)
            journal = self.discovery.journal
            transaction = journal.transaction()
        if transaction and transaction["phase"] == "pending":
            if transaction["approval"] != approval or transaction["intent"] != self.intent:
                raise RuntimeError("Routes are not bound to this apply command")
            selected = transaction["plan"]
            if selected is None:
                observation = self.discovery.observe()
                selected, self.connectivity_unknown = _observe_plan(
                    self.discovery,
                    observation,
                    defer_bgp=False,
                )
                if ordinary_route_plan.intent(selected) != self.intent:
                    earlier = _frozen_rule(self.discovery, self.intent, defer_bgp=False)
                    if earlier is None:
                        raise RuntimeError("Route scope changed before post-activation selection")
                    self.discovery, observation, selected, self.connectivity_unknown = earlier
                if observation.get("cross_project_subnets"):
                    self.discovery.require_cross_project_agents(
                        observation["cross_project_subnets"]
                    )
        else:
            selected = self.preview
        self.require_detached_support(selected)
        admissions: dict[str, str] | None = None

        def admit_request(_request: Any) -> None:
            nonlocal admissions
            current = self.discovery.routing_admission()
            if admissions is not None and current != admissions:
                raise RuntimeError("Gateway routing admission changed during cloud mutation")
            admissions = current

        # Do not publish a replayable request for an unprepared predecessor.
        # The callback still rechecks at each actual submission boundary.
        if selected["requests"]:
            admit_request(None)
        execute(
            self.discovery.manager._get_client(),
            journal,
            selected,
            approval=approval,
            observe=self.discovery.observe,
            admit_request=admit_request,
        )
        return {
            "approval": approval,
            "intent": digest(self.intent),
            "selection": digest(selected),
            "connectivity": "unknown" if self.connectivity_unknown else "observed",
        }


def prepare(
    manager: Any,
    deployment: Any,
    local: dict,
    *,
    ssh_policy: Any,
    runtime_changes: bool,
    journal: RouteJournal | None = None,
    summarize: bool | None = None,
    force_copy: bool = False,
    publication: Any = None,
    check_quota: bool = False,
) -> PreparedRoutes:
    if deployment.vm_ha is not None:
        raise ValueError("Ordinary routes cannot bypass HA route ownership")
    journal = journal or (
        publication.preview_journal()
        if publication is not None
        else RouteJournal(manager.project_id, deployment.gateway_group.name)
    )
    transaction = journal.transaction()
    pending = transaction if transaction and transaction["phase"] == "pending" else None
    completed = transaction if transaction and transaction["phase"] == "complete" else None
    if pending and "runtime_binding" in pending["intent"]["options"]:
        # The runtime writer's own unfinished change (the journal observed on
        # the gateway). Only that agent resumes it: the gateway refuses a
        # workstation reservation until it settles. Refuse before any read.
        from .recovery import RuntimeRoutesPending

        raise RuntimeRoutesPending("The gateway route agent has an unfinished route change")
    if summarize is None:
        # An ordinary apply retains the route owner's admitted policy. An
        # explicit route command may change it, but cannot change pending work.
        owner = publication.observed["authority"] if publication is not None else None
        policy = (
            pending["intent"]["policy"]
            if pending
            else owner["binding"]["policy"]
            if owner and owner["binding"]
            else {}
        )
        summarize = policy.get("summarize", False)
    discovery = Discovery(
        manager,
        deployment,
        local,
        journal,
        RouteManager(manager.project_id, auth_token=manager.auth_token, ssh_policy=ssh_policy),
        summarize=summarize,
        force_copy=force_copy,
        # Workstation planning (this preview and the post-activation selection
        # in ``finish``): private tables for explicit cross-project opt-in.
        isolate_tables=bool(local.get("gateway_group", {}).get("additional_workload_project_ids")),
        # Explicit workload projects on the VPC (REQ-048), but
        # pending work resumes with exactly the ones its intent names.
        admitted_foreign=bound_subnets(pending["intent"]["infrastructure"]) if pending else None,
    )
    observation = discovery.observe()
    if (
        publication is not None
        and publication.journal.pending()
        and publication.verify_released(discovery)
    ):
        if completed is None:
            raise RuntimeError("Released runtime routes lack a completed deployment journal")
        return PreparedRoutes(
            discovery,
            completed["intent"],
            completed["plan"],
            False,
            None,
            completed,
            False,
            publication,
        )
    if pending and pending["plan"] is not None:
        original = pending["intent"]
        if digest(observation["policy"].mapping()) != digest(
            original["policy"]
        ) or not _options_match(original["options"], force_copy):
            raise RuntimeError("Pending ordinary routes have changed desired policy")
        state = journal.snapshot()
        assert state is not None
        journal.state = state
        _admit(
            Cloud(manager._get_client(), journal),
            pending["plan"],
            discovery.observe,
            uncertain=True,
        )
        return PreparedRoutes(
            discovery,
            original,
            pending["plan"],
            True,
            pending,
            completed,
            False,
            publication,
            _quota_review(manager, local, pending["plan"], pending["operations"])
            if check_quota
            else None,
            cross_project=observation.get("cross_project_subnets", ()),
        )
    preview, unknown = _observe_plan(discovery, observation, defer_bgp=runtime_changes)
    current_intent = ordinary_route_plan.intent(preview)
    if pending and pending["plan"] is None and current_intent != pending["intent"]:
        # An unstarted intent frozen before stage 4a resumes under its own
        # conversion rule, and only when that reproduces it exactly.
        earlier = _frozen_rule(discovery, pending["intent"], defer_bgp=runtime_changes)
        if earlier is not None:
            discovery, observation, preview, unknown = earlier
            current_intent = ordinary_route_plan.intent(preview)
    required = bool(
        preview["requests"]
        or preview["absent"]
        or discovery.isolate_tables
        and preview.get("conversions")
        or pending
        or runtime_changes
        and observation["policy"].dynamic
    )
    if pending:
        original = pending["intent"]
        if any(
            original[key] != current_intent[key]
            for key in (
                "project",
                "gateway",
                "policy",
                "infrastructure",
                "allocations",
                "active_tables",
                "options",
            )
        ):
            raise RuntimeError(
                "Pending ordinary routes have changed desired or infrastructure scope"
            )
        if pending["plan"] is None and current_intent != original:
            raise RuntimeError("Unstarted ordinary route predecessor changed")
        current_intent = original
    return PreparedRoutes(
        discovery,
        current_intent,
        preview,
        required,
        pending,
        completed,
        unknown,
        publication,
        _quota_review(manager, local, preview) if check_quota and required else None,
        cross_project=observation.get("cross_project_subnets", ()),
    )


def run(
    routes: RouteManager,
    deployment: Any,
    local: dict,
    *,
    summarize: bool,
    force_copy: bool,
    rollback_dir: Any,
) -> None:
    """Public route command, serialized with apply and sharing its exact owner."""
    from .apply_command import CommandJournal
    from .apply_plan import CommandPlan
    from .ordinary_command import inspect as inspect_command
    from .ordinary_route_publication import inspect as inspect_publication
    from .ssh_push import SSHPush
    from .vm_ha_lifecycle import VMHAApplyLock
    from .vm_manager import VMManager

    project = routes.project_id
    gateway = deployment.gateway_group.name
    if not project or deployment.vm_ha is not None:
        raise RouteManagementError(
            "Ordinary routing requires an exact project and ordinary gateway"
        )
    with VMHAApplyLock(project_id=project, gateway_name=gateway):
        command_journal = CommandJournal(project, gateway)
        pending = command_journal.pending()
        artifact = digest("add-routes-local")
        if pending and CommandPlan.parse(pending["plan"]).artifact_sha256 != artifact:
            raise RouteManagementError(
                "Resume the pending apply command before separate route management"
            )
        manager = VMManager(
            project,
            local.get("region"),
            auth_token=routes.auth_token,
            ssh_policy=routes._ssh_policy,
        )
        try:
            instances = tuple(deployment.iter_instance_configs())
            targets = manager.inspect_ordinary_targets(item.hostname for item in instances)
            publication = inspect_publication(
                command_journal, SSHPush(ssh_policy=routes._ssh_policy), instances, local, targets
            )
            prepared = prepare(
                manager,
                deployment,
                local,
                ssh_policy=routes._ssh_policy,
                runtime_changes=False,
                summarize=summarize,
                force_copy=force_copy,
                publication=publication,
                check_quota=True,
            )
            prepared.require_quota()
            command = inspect_command(
                command_journal,
                local={"configuration": local, "summarize": summarize, "force_copy": force_copy},
                targets=targets,
                plans={},
                attachments=None,
                attachment_pending=None,
                artifact_sha256=artifact,
                routes=prepared,
                publication=publication,
            )
            approval = command.approval
            if prepared.pending and prepared.pending["approval"] != approval:
                raise RouteManagementError("Resume routes through their original approved command")
            # REQ-048 version skew, before the command journal begins and the
            # runtime writer is reserved: this command upgrades no gateway.
            if prepared.cross_project:
                prepared.discovery.require_cross_project_agents(prepared.cross_project)
            prepared.require_detached_support()
            if force_copy and rollback_dir is not None:
                # Refuse an unsafe destination before any route or subnet changes.
                # The writer checks it again against the post-cutover revision.
                import os

                from .operator_keys import protected_directory

                protected_directory(rollback_dir)
                if rollback_dir.stat().st_mode & 0o300 != 0o300 or not os.access(
                    rollback_dir, os.W_OK | os.X_OK
                ):
                    raise ValueError("Rollback directory must be writable and searchable")
                for record in prepared.preview["requests"].values():
                    if record["type"] == "UpdateSubnetRequest":
                        _rollback_payload(prepared.discovery, record, prepared.preview)
            if command.plan.effects:
                with command_journal:
                    command.begin()
                    if prepared.required:
                        command_journal.started("routes")
                    receipt = prepared.finish(approval)
                    if prepared.required:
                        command_journal.verified("routes", receipt)
                    if publication is not None:
                        publication.finish(prepared)
                    command_journal.complete()
            else:
                prepared.finish(approval)
            if force_copy and rollback_dir is not None:
                _write_rollbacks(prepared, rollback_dir)
            if prepared.connectivity_unknown:
                raise RouteManagementError(
                    "BGP evidence is incomplete; admitted routes were preserved, but connectivity remains unknown"
                )
        finally:
            manager.close()


def _rollback_payload(
    discovery: Discovery, record: dict, plan: dict, *, current_metadata: Any = None
) -> bytes:
    """Check JSON fidelity before cutover and again with the verified subnet revision."""
    from google.protobuf.json_format import ParseDict  # type: ignore[import-untyped]
    from google.protobuf.unknown_fields import UnknownFieldSet  # type: ignore[import-untyped]

    from ..apply_lock import encode
    from ..nebius.vpc import get_subnet_by_name
    from .ordinary_route_conversion import resolve
    from .vm_ha_cloud import clone_nebius_sdk_message

    rollback = resolve(dict(record, table_source=None), plan, {})
    if current_metadata is not None:
        rollback.metadata = clone_nebius_sdk_message(current_metadata)
    metadata = rollback.metadata
    frozen = ordinary_route_plan.request_record(rollback)
    original = frozen["request"]
    projected = type(rollback)()
    ParseDict(original, projected.__pb2_message__)
    unknown = list(UnknownFieldSet(metadata.__pb2_message__))
    # Nebius common.v1.ResourceMetadata field 9 is immutable region. The
    # pinned SDK can't name it. Omission selects the project's default, so
    # prove that exact lookup before omitting only this one field.
    if len(unknown) == 1 and unknown[0].field_number == 9 and unknown[0].wire_type == 2:
        region = discovery.local.get("region_id")
        if not region or unknown[0].data != region.encode():
            raise RuntimeError("Rollback subnet region differs from the configured region")
        regional = get_subnet_by_name(
            discovery.manager._get_client(), project_id=metadata.parent_id, name=metadata.name
        )
        if regional is None or regional.metadata.id != metadata.id:
            raise RuntimeError("Rollback subnet is not in the owning project's default region")
        # Restore just that field for the round-trip comparison. Recursively
        # discarding unknown fields would also erase evidence of nested loss.
        region_only = clone_nebius_sdk_message(metadata).__pb2_message__
        for field, _ in region_only.ListFields():
            region_only.ClearField(field.name)
        projected.metadata.__pb2_message__.MergeFrom(region_only)
    if ordinary_route_plan.request_record(projected)["sha256"] != frozen["sha256"]:
        raise RuntimeError("Rollback JSON cannot preserve unknown cloud fields")
    return encode(original)


def _write_rollbacks(prepared: PreparedRoutes, directory: Any) -> None:
    """Exact post-cutover CAS files; never overwrite later customer subnet edits."""
    import os
    from pathlib import Path

    from .operator_keys import protected_directory
    from .ordinary_route_conversion import readback_matches, resolve

    directory = Path(directory)
    protected_directory(directory)
    current = prepared.discovery.observe()
    transaction = prepared.discovery.journal.transaction()
    if transaction is None or transaction["phase"] != "complete":
        raise RuntimeError("Rollback guidance requires verified route completion")
    for record in transaction["plan"]["requests"].values():
        if record["type"] != "UpdateSubnetRequest":
            continue
        request = resolve(record, transaction["plan"], transaction["operations"])
        observed = current["subnet_resources"][request.metadata.id]
        if not readback_matches(observed, request):
            raise RuntimeError("Subnet changed before rollback guidance could be recorded")
        payload = _rollback_payload(
            prepared.discovery, record, transaction["plan"], current_metadata=observed.metadata
        )
        path = directory / ("rollback-" + digest(payload.hex())[:32] + ".json")
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            from .operator_guest import read_file

            previous = read_file(path)
            if (
                previous is None
                or previous["content"].encode() != payload
                or previous["uid"] != os.getuid()
                or previous["mode"] != 0o600
            ):
                raise RuntimeError("Rollback artifact conflicts with exact cutover evidence")
        else:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
        import shlex

        print(
            "Verified subnet cutover. To restore its prior table while the subnet is unchanged: nebius vpc subnet update --file "
            + shlex.quote(str(path))
        )
