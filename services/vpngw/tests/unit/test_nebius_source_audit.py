"""Keep provider imports, types, and RPC dispatch inside the Nebius package.

The AST audit covers static imports, literal dynamic imports and attributes,
provider type references, and direct use of known or conventionally named SDK
handles. It follows local handle assignments and import aliases. The route
manager also rejects raw gRPC call names when the receiver is unknown. This
source boundary test does not resolve arbitrary runtime Python values.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

import nebius_vpngw

PACKAGE_ROOT = Path(nebius_vpngw.__file__).resolve().parent
NEBIUS_DIR = PACKAGE_ROOT / "nebius"
ROUTE_MANAGER_PATH = "deploy/route_manager.py"
ROUTE_MANAGER_RAW_CALLS = frozenset(
    {"Get", "GetByName", "List", "Create", "Update", "Delete", "secure_channel"}
)

PROVIDER_TYPE = re.compile(
    r"(?:SDK|RequestError|ResourceMetadata|OperationService|IPAlias|PublicIPAddress|"
    r"[A-Z]\w*Service(?:Client|Stub)|"
    r"(?:Get|List|Create|Delete|Update|Start|Stop|Put|Attach|Detach|Set|Watch)[A-Z]\w*"
    r"(?:Request|Response)|"
    r"(?:Instance|Disk|Subnet|Route|RouteTable|Pool|Allocation|SecurityGroup|SecurityRule|"
    r"ServiceAccount|Group|GroupMembership|AccessPermit|AuthPublicKey|NetworkInterface)Spec|"
    r"Rule(?:AccessAction|Protocol|Type|Ingress|Egress))"
)
SDK_ONLY_MEMBERS = frozenset(
    {
        "get_authorization_provider",
        "get_channel_by_domain",
        "get_by_address",
        "get_by_name",
        "list_by_account",
        "list_by_network",
        "list_members",
        "operation_service",
        "sync_close",
        "sync_wait",
        "whoami",
    }
)
RPC_MEMBERS = SDK_ONLY_MEMBERS | {
    "create",
    "delete",
    "get",
    "list",
    "put",
    "start",
    "stop",
    "update",
}
STUB_MEMBERS = frozenset(
    "".join(word.capitalize() for word in name.split("_")) for name in RPC_MEMBERS
)
GRPC_CHANNEL_FACTORIES = frozenset(
    {
        "grpc.secure_channel",
        "grpc.insecure_channel",
        "grpc.aio.secure_channel",
        "grpc.aio.insecure_channel",
    }
)
GRPC_BINDINGS = frozenset({"unary_unary", "unary_stream", "stream_unary", "stream_stream"})
SDK_FACTORIES = frozenset(
    {
        "_build_sdk_client",
        "_get_client",
        "_get_nebius_client",
        "_init_client",
        "allocation_service",
        "build_credentials_file_sdk",
        "build_operator_sdk_client",
        "build_route_read_sdk",
        "disk_service",
        "instance_service",
        "route_service",
        "route_table_service",
        "security_group_service",
        "security_rule_service",
        "subnet_service",
    }
)
SERVICE_NAMESPACES = frozenset(
    {
        "cloud",
        "compute",
        "iam",
        "network",
        "quota",
        "vpc",
        "allocation",
        "allocations",
        "disks",
        "instances",
        "routes",
        "route_tables",
        "security_groups",
        "security_rules",
    }
)
HANDLE_NAME = re.compile(r"(?:\w+_)?(?:sdk|api|client|service|stub)|raw")


@dataclass(frozen=True)
class Violation:
    kind: str
    name: str
    line: int


def _identifier(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted_name(node.value)
        if base:
            return f"{base}.{node.attr}"
    return ""


def _literal_text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _literal_text(node.left)
        right = _literal_text(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _is_sdk_module(module: str) -> bool:
    return module == "nebius" or module.startswith("nebius.")


def _absolute_imports(node: ast.AST) -> list[tuple[str, str]]:
    if isinstance(node, ast.Import):
        return [(item.name, item.asname or item.name.split(".")[0]) for item in node.names]
    if isinstance(node, ast.ImportFrom) and not node.level and node.module:
        return [(f"{node.module}.{item.name}", item.asname or item.name) for item in node.names]
    return []


class SourceAudit:
    def __init__(self, source: str, *, relative_path: str = "") -> None:
        self.relative_path = relative_path
        self.tree = ast.parse(source)
        self.parents = {
            child: parent
            for parent in ast.walk(self.tree)
            for child in ast.iter_child_nodes(parent)
        }
        self.import_aliases = {}
        for node in ast.walk(self.tree):
            for imported, binding in _absolute_imports(node):
                # `import importlib.util` binds the root, whereas `as util`
                # binds the selected module. The full import is audited either way.
                root = imported.split(".")[0]
                self.import_aliases[binding] = (
                    root if isinstance(node, ast.Import) and root == binding else imported
                )
        self.handles = self._assigned_handles()

    def _scope(self, node: ast.AST) -> ast.AST:
        while node in self.parents:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                return node
            node = self.parents[node]
        return self.tree

    def _handle_binding(self, node: ast.AST) -> tuple[ast.AST, str]:
        name = _dotted_name(node)
        scope = self._scope(node)
        if name.startswith("self."):
            owner = scope
            while owner in self.parents:
                owner = self.parents[owner]
                if isinstance(owner, ast.ClassDef):
                    return owner, name
        return scope, name

    def _resolved_name(self, node: ast.AST) -> str:
        name = _dotted_name(node)
        root, dot, tail = name.partition(".")
        imported = self.import_aliases.get(root, root)
        if dot and imported.endswith("." + tail):
            return imported
        return imported + dot + tail

    def _known_handle(self, node: ast.AST, known: set[tuple[ast.AST, str]]) -> bool:
        scope, name = self._handle_binding(node)
        while name:
            if (scope, name) in known:
                return True
            if scope is self.tree:
                break
            scope = self._scope(self.parents[scope])
        if _identifier(node) in {"sdk", "client", "raw_client"}:
            return True
        if not isinstance(node, ast.Call):
            return False
        name = _identifier(node.func)
        if name in SDK_FACTORIES or name.endswith(("ServiceClient", "ServiceStub")):
            return True
        if name in {"accepted_operation", "poll_once"}:
            return True
        if name in {"bind", "bind_service", "service", "submit", "submit_on"} and node.args:
            if self._raw_receiver(node.args[0], known):
                return True
        if isinstance(node.func, ast.Attribute) and (name in RPC_MEMBERS or name in STUB_MEMBERS):
            return self._known_handle(node.func.value, known)
        return bool(_dotted_name(node.func) and self._known_handle(node.func, known))

    def _raw_receiver(self, node: ast.AST, known: set[tuple[ast.AST, str]]) -> bool:
        if self._known_handle(node, known) or HANDLE_NAME.fullmatch(_identifier(node)):
            return True
        return (
            isinstance(node, ast.Attribute)
            and node.attr in SERVICE_NAMESPACES
            and self._raw_receiver(node.value, known)
        )

    def _assigned_handles(self) -> set[tuple[ast.AST, str]]:
        assignments = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                targets, value = [node.target], node.value
            else:
                continue
            for target in targets:
                binding = self._handle_binding(target)
                if binding[1]:
                    assignments.append((binding, value))

        known: set[tuple[ast.AST, str]] = set()
        changed = True
        while changed:
            changed = False
            for binding, value in assignments:
                if binding not in known and self._known_handle(value, known):
                    known.add(binding)
                    changed = True
        return known

    def _raw_rpc(self, node: ast.Attribute) -> bool:
        if node.attr in SDK_ONLY_MEMBERS:
            return True
        if not self._raw_receiver(node.value, self.handles):
            return False
        if node.attr not in {"get", "update"} or self._known_handle(node.value, self.handles):
            return True
        if _identifier(node.value) not in {"raw", "service"}:
            return True
        # `raw` and `service` also name mappings. For these unproven receivers,
        # only an RPC-shaped invocation distinguishes get/update from a mapping.
        call = self.parents.get(node)
        return (
            isinstance(call, ast.Call)
            and call.func is node
            and bool(call.args)
            and _identifier(call.args[0]) in {"req", "request"}
        )

    def _reflection(self, node: ast.Call) -> list[tuple[str, str]]:
        operation = self._resolved_name(node.func)
        if operation in {"__import__", "builtins.__import__", "importlib.import_module"}:
            module_arg = (
                node.args[0]
                if node.args
                else next(
                    (keyword.value for keyword in node.keywords if keyword.arg == "name"), None
                )
            )
            module = _literal_text(module_arg) if module_arg is not None else None
            return [("SDK import", module)] if module and _is_sdk_module(module) else []
        if (
            operation in {"getattr", "builtins.getattr", "inspect.getattr_static"}
            and len(node.args) >= 2
        ):
            return self._reflected_member(node.args[0], node.args[1])
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "__getattribute__"
            and node.args
        ):
            return self._reflected_member(node.func.value, node.args[0])
        if (
            isinstance(node.func, ast.Call)
            and self._resolved_name(node.func.func) == "operator.attrgetter"
            and node.args
        ):
            problems = []
            for member in node.func.args:
                problems.extend(self._reflected_member(node.args[0], member))
            return problems
        return []

    def _reflected_member(self, receiver: ast.AST, member: ast.AST) -> list[tuple[str, str]]:
        name = _literal_text(member)
        if name and PROVIDER_TYPE.fullmatch(name):
            return [("provider type", name)]
        if name:
            qualified = f"{self._resolved_name(receiver)}.{name}"
            if qualified in GRPC_CHANNEL_FACTORIES:
                return [("gRPC channel", qualified)]
        if name in GRPC_BINDINGS:
            return [("gRPC binding", name)]
        if name == "wait" and self._known_handle(receiver, self.handles):
            return [("raw wait", name)]
        if name in SDK_ONLY_MEMBERS:
            return [("raw RPC", name)]
        if not self._raw_receiver(receiver, self.handles):
            return []
        if name in RPC_MEMBERS or name in STUB_MEMBERS:
            return [("raw RPC", name)]
        if name is None:
            return [("dynamic raw RPC", _dotted_name(receiver) or "SDK handle")]
        return []

    def violations(self) -> list[Violation]:
        problems = []
        for node in ast.walk(self.tree):
            if self.relative_path == ROUTE_MANAGER_PATH:
                if isinstance(node, ast.ImportFrom) and node.module and "_pb2_grpc" in node.module:
                    problems.append(Violation("generated gRPC import", node.module, node.lineno))
                if isinstance(node, ast.alias) and "_pb2_grpc" in node.name:
                    problems.append(Violation("generated gRPC import", node.name, node.lineno))
                if isinstance(node, ast.Call):
                    name = _identifier(node.func)
                    if name in ROUTE_MANAGER_RAW_CALLS or name.endswith("ServiceStub"):
                        problems.append(Violation("raw route call", name, node.lineno))
            for imported, _alias in _absolute_imports(node):
                if _is_sdk_module(imported):
                    problems.append(Violation("SDK import", imported, node.lineno))
                if imported in GRPC_CHANNEL_FACTORIES:
                    problems.append(Violation("gRPC channel", imported, node.lineno))
            if isinstance(node, ast.Call):
                for kind, name in self._reflection(node):
                    problems.append(Violation(kind, name, node.lineno))
            if not isinstance(node, (ast.Attribute, ast.Name)) or not isinstance(
                node.ctx, ast.Load
            ):
                continue
            name = _identifier(node)
            if PROVIDER_TYPE.fullmatch(name):
                problems.append(Violation("provider type", name, node.lineno))
            qualified = self._resolved_name(node)
            if qualified in GRPC_CHANNEL_FACTORIES:
                problems.append(Violation("gRPC channel", qualified, node.lineno))
            if not isinstance(node, ast.Attribute):
                continue
            if name in GRPC_BINDINGS:
                problems.append(Violation("gRPC binding", name, node.lineno))
            if name == "wait" and self._known_handle(node.value, self.handles):
                problems.append(Violation("raw wait", name, node.lineno))
            if (name in RPC_MEMBERS or name in STUB_MEMBERS) and self._raw_rpc(node):
                problems.append(Violation("raw RPC", name, node.lineno))
        return problems


def test_only_nebius_package_dispatches_nebius_sdk_operations():
    problems: list[str] = []
    for path in sorted(PACKAGE_ROOT.rglob("*.py")):
        if path.is_relative_to(NEBIUS_DIR):
            continue
        relative = path.relative_to(PACKAGE_ROOT).as_posix()
        audit = SourceAudit(path.read_text(encoding="utf-8"), relative_path=relative)
        violations = audit.violations()
        problems.extend(
            f"{relative}:{violation.line}: {violation.kind} {violation.name}"
            for violation in violations
        )
    assert not problems, "SDK boundary violations:\n" + "\n".join(problems)


@pytest.mark.parametrize(
    ("source", "kind", "name"),
    [
        ("import nebius.sdk as vendor", "SDK import", "nebius.sdk"),
        ("import os, nebius", "SDK import", "nebius"),
        (
            "from nebius.api.nebius.iam.v1 import CreateGroupRequest as create",
            "SDK import",
            "nebius.api.nebius.iam.v1.CreateGroupRequest",
        ),
        (
            "from importlib import import_module as load\nload('nebius.' + 'sdk')",
            "SDK import",
            "nebius.sdk",
        ),
        ("import builtins as runtime\nruntime.__import__('nebius')", "SDK import", "nebius"),
        (
            "import importlib.util\nimportlib.import_module('nebius.sdk')",
            "SDK import",
            "nebius.sdk",
        ),
        ("from nebius.sdk import *", "SDK import", "nebius.sdk.*"),
        ("read_with(service, GetPoolByNameRequest)", "provider type", "GetPoolByNameRequest"),
        ("callback = api.CreateInstanceRequest", "provider type", "CreateInstanceRequest"),
        (
            "request = getattr(types, 'CreateAuthPublicKey' + 'Request')",
            "provider type",
            "CreateAuthPublicKeyRequest",
        ),
        (
            "builders = [ResourceMetadata, provider.AuthPublicKeySpec]",
            "provider type",
            "AuthPublicKeySpec",
        ),
        ("callback = service.operation_service", "raw RPC", "operation_service"),
        ("service.list_by_account(request)", "raw RPC", "list_by_account"),
        ("sdk.whoami()", "raw RPC", "whoami"),
        ("self.sdk.compute.instances.delete(request)", "raw RPC", "delete"),
        ("callback = raw_client.update", "raw RPC", "update"),
        ("def read(stub, req): return stub.Get(req)", "raw RPC", "Get"),
        ("self.compute_client.Get(req)", "raw RPC", "Get"),
        ("reader = getattr(stub, 'ListByAccount')", "raw RPC", "ListByAccount"),
        ("builder = api.InstanceServiceStub", "provider type", "InstanceServiceStub"),
        (
            "import grpc\nchannel = grpc.secure_channel(endpoint)",
            "gRPC channel",
            "grpc.secure_channel",
        ),
        (
            "import grpc.aio as async_grpc\nasync_grpc.insecure_channel(endpoint)",
            "gRPC channel",
            "grpc.aio.insecure_channel",
        ),
        ("from grpc import secure_channel as connect", "gRPC channel", "grpc.secure_channel"),
        (
            "import grpc as transport\nconnect = getattr(transport, 'secure' + '_channel')",
            "gRPC channel",
            "grpc.secure_channel",
        ),
        ("invoke = channel.unary_unary(method)", "gRPC binding", "unary_unary"),
        ("invoke = getattr(channel, 'unary' + '_stream')(method)", "gRPC binding", "unary_stream"),
        ("response = MUTATIONS[key].submit(sdk, request)\nresponse.wait()", "raw wait", "wait"),
        (
            "response = MUTATIONS[key].submit(sdk, request)\ngetattr(response, 'wait')()",
            "raw wait",
            "wait",
        ),
        ("operation = accepted_operation(submission)\noperation.wait()", "raw wait", "wait"),
        (
            "selected = allocation_service(sdk)\nother = selected\nother.get(request)",
            "raw RPC",
            "get",
        ),
        ("selected = MUTATIONS[key].service(sdk)\nselected.list(request)", "raw RPC", "list"),
        (
            "class Runner:\n"
            "    def __init__(self, sdk): self.records = allocation_service(sdk)\n"
            "    def run(self): self.records.delete(request)",
            "raw RPC",
            "delete",
        ),
        (
            "from builtins import getattr as member\nmember(raw, 'de' + 'lete')(request)",
            "raw RPC",
            "delete",
        ),
        ("invoke = getattr(client, action)\ninvoke(req)", "dynamic raw RPC", "client"),
        ("handle = client\nhandle.get(request)", "raw RPC", "get"),
        ("port = sdk\ninvoke = getattr(port, action)", "dynamic raw RPC", "port"),
        ("invoke = sdk.__getattribute__(action)\ninvoke(request)", "dynamic raw RPC", "sdk"),
        (
            "from operator import attrgetter as member\nmember('create')(client)",
            "raw RPC",
            "create",
        ),
    ],
)
def test_detects_sdk_boundary_violation_in_feature_code(source, kind, name):
    assert (kind, name) in {(item.kind, item.name) for item in SourceAudit(source).violations()}


@pytest.mark.parametrize(
    ("source", "kind", "name"),
    [
        ("Get(req)", "raw route call", "Get"),
        ("gateway.GetByName(req)", "raw route call", "GetByName"),
        ("gateway.List(req)", "raw route call", "List"),
        ("Create(req)", "raw route call", "Create"),
        ("Update(req)", "raw route call", "Update"),
        ("gateway.Delete(req)", "raw route call", "Delete"),
        ("localServiceStub(channel)", "raw route call", "localServiceStub"),
        ("secure_channel(endpoint)", "raw route call", "secure_channel"),
        ("transport.secure_channel(endpoint)", "raw route call", "secure_channel"),
        ("import route_pb2_grpc as generated", "generated gRPC import", "route_pb2_grpc"),
        ("from . import route_pb2_grpc as generated", "generated gRPC import", "route_pb2_grpc"),
        (
            "from generated.route_pb2_grpc import Stub as Selected",
            "generated gRPC import",
            "generated.route_pb2_grpc",
        ),
    ],
)
def test_detects_route_manager_raw_grpc_syntax(source, kind, name):
    audit = SourceAudit(source, relative_path=ROUTE_MANAGER_PATH)
    assert (kind, name) in {(item.kind, item.name) for item in audit.violations()}


def test_unqualified_get_outside_the_route_manager_requires_sdk_evidence():
    audit = SourceAudit("Get(req)", relative_path="deploy/example.py")
    assert audit.violations() == []


def test_package_wrappers_journal_descriptors_and_local_mappings_are_allowed():
    source = """
from ..nebius import sdk
from ..nebius.allocations import get_allocation
from nebius_vpngw.nebius.mutations import MUTATIONS
from grpc import StatusCode

assert StatusCode.UNAVAILABLE
non_sdk_object.Get('settings')
ssh_client.get_transport()
process.wait()
activity.wait()
record = {'request_type': 'CreateInstanceRequest'}
verb = record.get('request_type')
raw = {'value': 1}
value = raw.get('value')
client = sdk.build_operator_sdk_client(explicit_token=None)
allocation = get_allocation(client, allocation_id='allocation')
mutation = MUTATIONS[verb]
submit = mutation.bind(client)
operation = submit(request)
sdk.close_sdk(client)
"""
    assert SourceAudit(source).violations() == []


# --- SDK ownership: every owner outside the package is pinned ---------------------
#
# ``NebiusClient`` is the owner the package offers. The raw factories remain for
# owners not yet migrated. A new SDK owner anywhere outside ``nebius/`` must be
# added here deliberately, with its one-owner-per-thread/worker reasoning.
SDK_OWNER_REFERENCES = frozenset(
    {
        "build_credentials_file_sdk",
        "build_operator_sdk_client",
        "build_route_read_sdk",
        "for_gateway",
        "for_operator",
        "for_route_reads",
    }
)
PINNED_SDK_OWNERS = frozenset(
    {
        # NebiusClient owners.
        ("agent/ordinary_cloud_routes.py", "__init__", "for_gateway"),
        ("agent/vm_ha/runtime.py", "build_identity_bound_sdk", "for_gateway"),
        ("deploy/route_manager.py", "_open_read_client", "for_route_reads"),
        ("deploy/vm_manager.py", "_get_nebius_client", "for_operator"),
        ("support_bundle/worker.py", "cloud", "for_operator"),
        ("vpngw_sa.py", "_init_client", "for_operator"),
        # The gateway factory passed into NebiusClient.for_gateway by the controller.
        ("agent/vm_ha/runtime.py", "build_identity_bound_sdk", "build_credentials_file_sdk"),
        ("agent/vm_ha/runtime.py", "build_runtime_ports", "build_credentials_file_sdk"),
        # Scoped raw-factory owners that close in their own finally block.
        ("vm_ha_credentials.py", "preflight_vm_ha_credentials", "build_credentials_file_sdk"),
    }
)


def _sdk_owner_sites(source: str, relative: str) -> set[tuple[str, str, str]]:
    tree = ast.parse(source)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}

    def enclosing(node: ast.AST) -> str:
        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                return node.name
        return "<module>"

    sites: set[tuple[str, str, str]] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
            if _identifier(node) in SDK_OWNER_REFERENCES:
                sites.add((relative, enclosing(node), _identifier(node)))
        if isinstance(node, ast.Call) and _identifier(node.func) == "NebiusClient":
            sites.add((relative, enclosing(node), "NebiusClient"))
    return sites


def test_sdk_owners_outside_the_package_are_exactly_the_pinned_set():
    found: set[tuple[str, str, str]] = set()
    for path in sorted(PACKAGE_ROOT.rglob("*.py")):
        if path.is_relative_to(NEBIUS_DIR):
            continue
        relative = path.relative_to(PACKAGE_ROOT).as_posix()
        found |= _sdk_owner_sites(path.read_text(encoding="utf-8"), relative)
    assert found == PINNED_SDK_OWNERS


def test_sdk_owner_audit_detects_new_clients_and_factory_references():
    source = """
from .nebius.client import NebiusClient
from .nebius.sdk import build_route_read_sdk

def handler(token):
    owned = NebiusClient(lambda: build_route_read_sdk(explicit_token=token))
    return owned, NebiusClient.for_operator(explicit_token=token)

def annotated(client: NebiusClient) -> NebiusClient:
    return client
"""
    assert _sdk_owner_sites(source, "x.py") == {
        ("x.py", "handler", "NebiusClient"),
        ("x.py", "handler", "build_route_read_sdk"),
        ("x.py", "handler", "for_operator"),
    }


@pytest.mark.parametrize(
    "relative",
    [
        "deploy/credential_enrollment.py",
        "deploy/destroy.py",
        "deploy/enforced_destroy.py",
        "vm_ha_managed_credentials.py",
        "vpngw_sa.py",
    ],
)
def test_destroy_and_enrollment_use_typed_client_transport(relative):
    source = (PACKAGE_ROOT / relative).read_text(encoding="utf-8")
    tree = ast.parse(source)
    legacy_references = {
        "_get_client",
        "allocation_service",
        "authorized_key_service",
        "bind",
        "bind_service",
        "for_bound_request",
        "iam_services",
        "read_disk",
        "read_disk_by_name",
        "read_instance",
        "read_instance_by_name",
        "read_route",
        "sdk",
        "service",
        "submit_on",
    }
    # Journal fields named accepted_operation are allowed. Legacy dispatch is
    # forbidden on the typed feature paths, including a stored bound callback.
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _identifier(node.func)
            assert name != "accepted_operation", (
                f"{relative}:{node.lineno} uses legacy submission resolution"
            )
            if name == "getattr" and len(node.args) >= 2:
                assert _literal_text(node.args[1]) not in legacy_references, (
                    f"{relative}:{node.lineno} reads legacy transport"
                )
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            if node.attr == "submit":
                assert _dotted_name(node).endswith(".cloud.operations.submit"), (
                    f"{relative}:{node.lineno} binds submission outside the typed client"
                )
            assert node.attr not in legacy_references, (
                f"{relative}:{node.lineno} uses legacy member {node.attr}"
            )
        if isinstance(node, ast.ImportFrom):
            assert not {name.name for name in node.names} & (
                legacy_references | {"accepted_operation"}
            ), f"{relative}:{node.lineno} imports legacy transport"
