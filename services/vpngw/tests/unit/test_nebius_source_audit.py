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
from collections import Counter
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
RETIRED_HANDLES = frozenset({"sdk", "_sdk", "_require_sdk", "_provider", "over", "sdk_factory"})


RAW_CLASSIFIERS = frozenset(
    {
        "_request_status",
        "is_sdk_error",
        "is_transport_error",
        "nebius_request_error_code",
        "nebius_request_error_code_is",
        "is_nebius_request_error",
        "_cloud_error_code",
        "_cloud_error_cause",
        "_is_gateway_read_error",
    }
)


def _transport_helpers(root: Path) -> set[str]:
    """Track functions accepting an SDK or generated service, including nested modules."""
    helpers = set()
    for path in root.rglob("*.py"):
        relative = path.relative_to(root).with_suffix("")
        if relative.name == "__init__":
            relative = relative.parent
        module = ".".join(("nebius", *relative.parts))
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            args = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
            if any(arg.arg in {"sdk", "service", "endpoint"} for arg in args):
                helpers.add(f"{module}.{node.name}")
    return helpers


TRANSPORT_HELPERS = _transport_helpers(NEBIUS_DIR)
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
        "_get_client",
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
    if isinstance(node, ast.ImportFrom) and node.module:
        module = node.module
        if node.level:
            # Relative imports of our adapter must not be mistaken for the vendor SDK.
            if module != "nebius" and not module.startswith("nebius."):
                return []
            module = f"nebius_vpngw.{module}"
        return [(f"{module}.{item.name}", item.asname or item.name) for item in node.names]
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

    def _exception_receiver(self, receiver: ast.AST) -> bool:
        binding = _identifier(receiver)
        if binding in {"exc", "error", "err", "cause", "__cause__", "provider_error"}:
            return True
        while receiver in self.parents:
            receiver = self.parents[receiver]
            if isinstance(receiver, ast.ExceptHandler) and receiver.name == binding:
                return True
        return False

    def _raw_error_access(self, receiver: ast.AST, name: str | None) -> bool:
        if name in RAW_CLASSIFIERS or name == "service_errors":
            return True
        return name in {"status", "details"} and self._exception_receiver(receiver)

    def _reflected_member(self, receiver: ast.AST, member: ast.AST) -> list[tuple[str, str]]:
        name = _literal_text(member)
        if name and self._raw_error_access(receiver, name):
            return [("raw classifier", name)]
        if name in RETIRED_HANDLES:
            return [("raw handle", name)]
        if name and (name in PROTOBUF_TOKENS or PROVIDER_TYPE.fullmatch(name)):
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

    def _provider_wording(self, handler: ast.ExceptHandler) -> list[Violation]:
        """Check typed Nebius catches and direct submissions, leaving other transports alone."""
        if not handler.name:
            return []
        attempt = self.parents[handler]
        if not isinstance(attempt, ast.Try):
            return []
        typed = handler.type is not None and any(
            _identifier(node) in {"NebiusRequestError", "SubmissionRejected", "SubmissionUncertain"}
            for node in ast.walk(handler.type)
        )
        if not typed and not any(
            isinstance(node, ast.Call) and _dotted_name(node.func).endswith(".operations.submit")
            for statement in attempt.body
            for node in ast.walk(statement)
        ):
            return []

        messages: set[str] = set()

        def uses_message(expr: ast.AST) -> bool:
            return any(
                (isinstance(node, ast.Name) and node.id in messages)
                or (
                    isinstance(node, ast.Call)
                    and _identifier(node.func) == "str"
                    and node.args
                    and _identifier(node.args[0]) == handler.name
                )
                for node in ast.walk(expr)
            )

        problems = []
        for node in ast.walk(handler):
            if isinstance(node, ast.Assign) and uses_message(node.value):
                messages.update(t.id for t in node.targets if isinstance(t, ast.Name))
            if isinstance(node, ast.Compare) and uses_message(node):
                for value in (node.left, *node.comparators):
                    literal = _literal_text(value)
                    if literal:
                        problems.append(Violation("provider error wording", literal, node.lineno))
        return problems

    def violations(self) -> list[Violation]:
        problems = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ExceptHandler):
                problems.extend(self._provider_wording(node))
            if isinstance(node, ast.ImportFrom) and node.module:
                module = node.module.removeprefix("nebius_vpngw.")
                for alias in node.names:
                    if alias.name in RAW_CLASSIFIERS:
                        problems.append(Violation("raw classifier", alias.name, node.lineno))
                    if f"{module}.{alias.name}" in TRANSPORT_HELPERS:
                        problems.append(Violation("raw helper", alias.name, node.lineno))
            if isinstance(node, ast.arg) and node.arg in {"sdk", "sdk_factory"}:
                problems.append(Violation("raw handle", node.arg, node.lineno))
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
                if isinstance(node.func, ast.Attribute) and node.func.attr == "code":
                    if self._exception_receiver(node.func.value):
                        problems.append(Violation("raw classifier", "code", node.lineno))
                for kind, name in self._reflection(node):
                    problems.append(Violation(kind, name, node.lineno))
            if isinstance(node, ast.Subscript) and _identifier(node.value) == "__dict__":
                member = _literal_text(node.slice)
                if member in RETIRED_HANDLES:
                    problems.append(Violation("raw handle", member, node.lineno))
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
            if self._raw_error_access(node.value, name):
                problems.append(Violation("raw classifier", name, node.lineno))
            if name in RETIRED_HANDLES or (
                name == "cloud" and _identifier(node.value) in {"client", "_client"}
            ):
                problems.append(Violation("raw handle", name, node.lineno))
            if qualified.removeprefix("nebius_vpngw.") in TRANSPORT_HELPERS:
                problems.append(Violation("raw helper", name, node.lineno))
            if name in GRPC_BINDINGS:
                problems.append(Violation("gRPC binding", name, node.lineno))
            if name == "wait" and self._known_handle(node.value, self.handles):
                problems.append(Violation("raw wait", name, node.lineno))
            if (name in RPC_MEMBERS or name in STUB_MEMBERS) and self._raw_rpc(node):
                problems.append(Violation("raw RPC", name, node.lineno))
        return problems


@pytest.mark.parametrize(
    "call,expected", [("cloud.operations.submit(request)", True), ("ssh.run()", False)]
)
def test_error_wording_guard_is_scoped_to_nebius_submissions(call, expected):
    source = f"""try:
    {call}
except Exception as exc:
    text = str(exc).lower()
    if "duplicate" in text:
        recover()
"""
    assert (
        any(v.kind == "provider error wording" for v in SourceAudit(source).violations())
        is expected
    )


def test_typed_error_comparisons_allow_journal_codes():
    source = """try:
    read()
except NebiusRequestError as err:
    if failure_kind(err) is FailureKind.ALREADY_EXISTS:
        recover()
    if record["code"] == "ALREADY_EXISTS":
        inspect()
    if "already exists" in str(err):
        reject()
"""
    assert [v.name for v in SourceAudit(source).violations()] == ["already exists"]


def test_nested_transport_helpers_keep_their_full_module_path(tmp_path, monkeypatch):
    nested = tmp_path / "vpc" / "internal"
    nested.mkdir(parents=True)
    (nested / "__init__.py").write_text("def lookup(service): pass\n", encoding="utf-8")
    (nested / "reads.py").write_text("async def fetch(*, endpoint): pass\n", encoding="utf-8")
    monkeypatch.setitem(globals(), "TRANSPORT_HELPERS", _transport_helpers(tmp_path))

    audit = SourceAudit(
        "from nebius_vpngw.nebius.vpc.internal import lookup as call\n"
        "from ..nebius.vpc.internal import reads as readers\n"
        "readers.fetch()\n"
    )
    assert {(v.kind, v.name) for v in audit.violations()} == {
        ("raw helper", "lookup"),
        ("raw helper", "fetch"),
    }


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
        ('getattr(message, "HasField", None)', "provider type", "HasField"),
        ('client.__dict__["_sdk"]', "raw handle", "_sdk"),
        ('getattr(pkg.mutations, "MUTATIONS")', "provider type", "MUTATIONS"),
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
        (
            "from ..nebius.errors import nebius_request_error_code as status",
            "raw classifier",
            "nebius_request_error_code",
        ),
        ("codes = [errors._request_status]", "raw classifier", "_request_status"),
        ("return_value = exc.__cause__.status.code.name", "raw classifier", "status"),
        ("getattr(error, 'sta' + 'tus').message", "raw classifier", "status"),
        ("provider_error.code()", "raw classifier", "code"),
        ("status.service_errors", "raw classifier", "service_errors"),
        ("callback = service.operation_service", "raw RPC", "operation_service"),
        ("service.list_by_account(request)", "raw RPC", "list_by_account"),
        ("saved = owner.sdk", "raw handle", "sdk"),
        ("client.cloud.compute", "raw handle", "cloud"),
        ("getattr(owner, '_s' + 'dk')", "raw handle", "_sdk"),
        ("def inject(sdk: Any): pass", "raw handle", "sdk"),
        ("getattr(owner, '_require_sdk')()", "raw handle", "_require_sdk"),
        ("from ..nebius.services import CloudServices as C\nwrap = C.over", "raw handle", "over"),
        ("from ..nebius.vpc import get_route as read", "raw helper", "get_route"),
        (
            "from nebius_vpngw.nebius import compute as c\nreads = {'vm': c.get_instance}",
            "raw helper",
            "get_instance",
        ),
        (
            "try: call()\nexcept Exception as failure: failure.status.code",
            "raw classifier",
            "status",
        ),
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
from ..nebius.client import NebiusClient, CliProfile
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
client = NebiusClient.open(CliProfile())
allocation = client.vpc.get_allocation(allocation_id='allocation')
mutation = MUTATIONS[verb]
operation = client.operations.submit(request)
client.close()
"""
    assert SourceAudit(source).violations() == []


# --- SDK ownership: every owner outside the package is pinned ---------------------
#
# All SDKs are owned by ``NebiusClient``. Raw factories stay inside ``nebius/``.
# Each new construction site outside ``nebius/`` must be added here deliberately.
RAW_SDK_FACTORY_REFERENCES = frozenset(
    {
        "build_credentials_file_sdk",
        "build_operator_sdk_client",
        "build_route_read_sdk",
    }
)
PINNED_SDK_OWNERS = Counter(
    {
        ("agent/ordinary_cloud_routes.py", "__init__", "NebiusClient.open"): 1,
        # The no-boot-ID branch returns before the identity-bound branch.
        ("agent/vm_ha/runtime.py", "build_identity_bound_client", "NebiusClient.open"): 2,
        ("deploy/ordinary_route_rollback.py", "_operator_client", "NebiusClient.open"): 1,
        ("deploy/route_manager.py", "_open_read_client", "NebiusClient.open"): 1,
        ("deploy/vm_manager.py", "_get_client", "NebiusClient.open"): 1,
        ("support_bundle/worker.py", "cloud", "NebiusClient.open"): 1,
        ("vm_ha_credentials.py", "_preflight_one", "NebiusClient.open"): 1,
        ("vpngw_sa.py", "_init_client", "NebiusClient.open"): 1,
    }
)


def _sdk_owner_sites(source: str, relative: str) -> Counter[tuple[str, str, str]]:
    tree = ast.parse(source)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}

    def enclosing(node: ast.AST) -> str:
        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                return node.name
        return "<module>"

    client_names = {"NebiusClient"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "NebiusClient" and alias.asname:
                    client_names.add(alias.asname)

    sites: Counter[tuple[str, str, str]] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.alias) and node.name in RAW_SDK_FACTORY_REFERENCES:
            sites[relative, enclosing(node), node.name] += 1
        if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "open"
                and _identifier(node.value) in client_names
            ):
                sites[relative, enclosing(node), "NebiusClient.open"] += 1
            if _identifier(node) in RAW_SDK_FACTORY_REFERENCES:
                sites[relative, enclosing(node), _identifier(node)] += 1
        if isinstance(node, ast.Call) and _identifier(node.func) in client_names:
            sites[relative, enclosing(node), "NebiusClient"] += 1
    return sites


def test_sdk_owners_outside_the_package_are_exactly_the_pinned_set():
    found: Counter[tuple[str, str, str]] = Counter()
    for path in sorted(PACKAGE_ROOT.rglob("*.py")):
        if path.is_relative_to(NEBIUS_DIR):
            continue
        relative = path.relative_to(PACKAGE_ROOT).as_posix()
        found.update(_sdk_owner_sites(path.read_text(encoding="utf-8"), relative))
    assert found == PINNED_SDK_OWNERS


def test_sdk_owner_audit_detects_new_clients_and_factory_references():
    source = """
from .nebius.client import CliProfile, NebiusClient as Client
from .nebius.sdk import build_credentials_file_sdk as raw_gateway
from .nebius.sdk import build_route_read_sdk

def handler(token):
    owned = Client(lambda: build_route_read_sdk(explicit_token=token))
    Client.open(CliProfile(explicit_token=token))
    return owned, Client.open(CliProfile(explicit_token=token))

def annotated(client: Client) -> Client:
    return client
"""
    assert _sdk_owner_sites(source, "x.py") == Counter(
        {
            ("x.py", "<module>", "build_credentials_file_sdk"): 1,
            ("x.py", "<module>", "build_route_read_sdk"): 1,
            ("x.py", "handler", "NebiusClient"): 1,
            ("x.py", "handler", "build_route_read_sdk"): 1,
            ("x.py", "handler", "NebiusClient.open"): 2,
        }
    )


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
        "_build_sdk_client",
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
                assert _dotted_name(node).endswith(".operations.submit"), (
                    f"{relative}:{node.lineno} binds submission outside the typed client"
                )
            assert node.attr not in legacy_references, (
                f"{relative}:{node.lineno} uses legacy member {node.attr}"
            )
        if isinstance(node, ast.ImportFrom):
            assert not {name.name for name in node.names} & (
                legacy_references | {"accepted_operation"}
            ), f"{relative}:{node.lineno} imports legacy transport"


# --- Provider message handling: features hold prepared requests and facts ------
#
# Generated messages are decoded, edited, cloned and serialized inside
# ``nebius/``. Every resource family has moved (#312 phase 03), so no feature
# module may name a provider message token: any new site fails this audit.
PROTOBUF_TOKENS = frozenset(
    {
        "ByteSize",
        "ClearField",
        "CopyFrom",
        "DESCRIPTOR",
        "HasField",
        "ListFields",
        "MergeFrom",
        "MUTATIONS",
        "MergeFromString",
        "MessageToDict",
        "ParseDict",
        "ProviderSource",
        "ParseFromString",
        "SerializeToString",
        "__pb2_message__",
        "_source",
        "clone_nebius_sdk_message",
        "message_bytes",
        "new_request",
        "source_message",
        "transitional_message",
    }
)
PINNED_PROTOBUF_SITES: Counter[tuple[str, str]] = Counter()


def _protobuf_sites(source: str, relative: str) -> Counter[tuple[str, str]]:
    found: Counter[tuple[str, str]] = Counter()
    for node in ast.walk(ast.parse(source)):
        name = None
        if isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.alias):
            # An alias must not hide the imported symbol, including a re-export.
            name = node.name
            if node.asname in PROTOBUF_TOKENS:
                found[relative, node.asname] += 1
        elif isinstance(node, ast.keyword):
            name = node.arg
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("google.protobuf"):
            found[relative, "google.protobuf"] += 1
        if name in PROTOBUF_TOKENS:
            found[relative, name] += 1
    return found


def test_provider_message_handling_outside_the_package_is_exactly_the_pinned_set():
    found: Counter[tuple[str, str]] = Counter()
    for path in sorted(PACKAGE_ROOT.rglob("*.py")):
        if path.is_relative_to(NEBIUS_DIR):
            continue
        relative = path.relative_to(PACKAGE_ROOT).as_posix()
        found.update(_protobuf_sites(path.read_text(encoding="utf-8"), relative))
    assert found == PINNED_PROTOBUF_SITES


@pytest.mark.parametrize(
    "source,token",
    [
        ("from google.protobuf.json_format import ParseDict", "google.protobuf"),
        ("request.__pb2_message__.ParseFromString(data)", "__pb2_message__"),
        ("copy = clone_nebius_sdk_message(instance.spec)", "clone_nebius_sdk_message"),
        ("raw = request.SerializeToString(deterministic=True)", "SerializeToString"),
        ("request = MUTATIONS[name].new_request(id=identifier)", "new_request"),
        ("from ..nebius.prepared import message as transitional_message", "transitional_message"),
        ("raw = allocation._source", "_source"),
        ("copy = replace(allocation, _source=other)", "_source"),
        ("from ..nebius.observations import source_message", "source_message"),
        (
            "from ..nebius.observations import source_message as read\nraw = read(observed)",
            "source_message",
        ),
        (
            "from ..nebius.operations import MUTATIONS as registry\nraw = registry[name].restore(encoded)",
            "MUTATIONS",
        ),
        ("ProviderSource(protobuf)", "ProviderSource"),
    ],
)
def test_provider_message_audit_detects_feature_side_codecs(source, token):
    assert _protobuf_sites(source, "deploy/example.py")["deploy/example.py", token] >= 1


# --- Mutation registry and prepared codecs: features see values and strings --
#
# The registry binds each request name to its SDK service, request class and
# decoder. Features select behaviour from ``request_method`` and
# ``request_resource`` strings and hold ``PreparedRequest`` values; they never
# import the registry or a codec, nor reach a binding indirectly through an
# accepted operation's ``.mutation``.
FEATURE_IMPORTS = {
    "mutations": frozenset({"AcceptedOperation", "request_method", "request_resource"}),
    "prepared": frozenset(
        {
            "PreparedRequest",
            "decode",
            "describe",
            "journal_summary",
            "plan_record",
            "readback_matches",
            "restore_summary",
            "review",
            "user_data",
        }
    ),
}
BINDING_MEMBERS = frozenset(
    {"check_service", "new_request", "request_class", "restore", "service", "service_name"}
)


REGISTRY_MODULES = frozenset({"mutations", "prepared"})
BINDING_SOURCES = frozenset({"mutation", "binding"})
DYNAMIC_IMPORTS = frozenset({"__import__", "builtins.__import__", "importlib.import_module"})


def _registry_module(dotted: str) -> str | None:
    """Name the registry module that an import path or package attribute denotes."""
    last = dotted.rsplit(".", 1)[-1]
    if last in REGISTRY_MODULES and (dotted == last or dotted.endswith(f"nebius.{last}")):
        return last
    return None


def _binding_source(value: ast.AST) -> bool:
    """Whether an expression yields a registry binding, not a string or a value."""
    if isinstance(value, ast.Attribute):
        return value.attr in BINDING_SOURCES
    if isinstance(value, ast.Subscript):
        return "MUTATIONS" in _dotted_name(value.value)
    if isinstance(value, ast.Call):
        callee = _dotted_name(value.func)
        return callee.endswith(("MUTATIONS.get", "mutation_for_class"))
    return False


def _registry_aliases(tree: ast.AST) -> tuple[dict[str, str], set[str]]:
    """Collect names bound to a registry module, and names holding a binding."""
    modules: dict[str, str] = {}
    bindings: set[str] = set()
    aliases: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            base = node.module or ""
            for alias in node.names:
                module = _registry_module(f"{base}.{alias.name}" if base else alias.name)
                if module is not None and (base.endswith("nebius") or base == ""):
                    modules[alias.asname or alias.name] = module
        elif isinstance(node, ast.Import):
            for alias in node.names:
                module = _registry_module(alias.name)
                if module is not None and alias.asname:
                    modules[alias.asname] = module
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if not isinstance(target, ast.Name):
                    continue
                if _binding_source(node.value):
                    bindings.add(target.id)
                elif isinstance(node.value, ast.Name):
                    aliases.setdefault(node.value.id, set()).add(target.id)
                elif isinstance(node.value, ast.Attribute):
                    module = _registry_module(_dotted_name(node.value))
                    if module is not None:
                        modules[target.id] = module

    # An import can follow a function definition. Resolve assignment chains
    # after collecting all direct imports and bindings, even across cycles.
    pending = list(modules.keys() | bindings)
    while pending:
        source = pending.pop()
        for target in aliases.get(source, ()):
            if source in modules and target not in modules:
                modules[target] = modules[source]
                pending.append(target)
            if source in bindings and target not in bindings:
                bindings.add(target)
                pending.append(target)
    return modules, bindings


def _registry_sites(source: str, relative: str) -> list[str]:
    found = []
    tree = ast.parse(source)
    modules, bindings = _registry_aliases(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            module = node.module.rsplit(".", 1)[-1]
            if node.module.endswith(("nebius.mutations", "nebius.prepared")) or (
                node.level and node.module in {"nebius.mutations", "nebius.prepared"}
            ):
                for alias in node.names:
                    if alias.name not in FEATURE_IMPORTS[module]:
                        found.append(f"{relative}:{node.lineno} imports {module}.{alias.name}")
        elif isinstance(node, ast.Call):
            callee = _dotted_name(node.func)
            if callee in DYNAMIC_IMPORTS or callee.endswith("import_module"):
                for argument in node.args:
                    text = _literal_text(argument) or ""
                    if "nebius.mutations" in text or "nebius.prepared" in text:
                        found.append(f"{relative}:{node.lineno} loads a registry module")
        elif isinstance(node, ast.Attribute):
            receiver = _dotted_name(node.value)
            last = receiver.rsplit(".", 1)[-1]
            module = modules.get(receiver) or (
                _registry_module(receiver) if "." in receiver else None
            )
            if module is not None and node.attr not in FEATURE_IMPORTS[module]:
                found.append(f"{relative}:{node.lineno} reaches {module}.{node.attr}")
            elif node.attr in {"request_class", "check_service", "service_name"}:
                found.append(f"{relative}:{node.lineno} reads binding member {node.attr}")
            elif node.attr in BINDING_MEMBERS:
                if last in BINDING_SOURCES or receiver in bindings or "MUTATIONS" in receiver:
                    found.append(f"{relative}:{node.lineno} reaches {receiver}.{node.attr}")
        elif isinstance(node, ast.Subscript) and _dotted_name(node.value).endswith("MUTATIONS"):
            found.append(f"{relative}:{node.lineno} indexes the mutation registry")
    return found


def test_features_reach_no_registry_binding_or_prepared_codec():
    found = []
    for path in sorted(PACKAGE_ROOT.rglob("*.py")):
        if path.is_relative_to(NEBIUS_DIR):
            continue
        relative = path.relative_to(PACKAGE_ROOT).as_posix()
        found.extend(_registry_sites(path.read_text(encoding="utf-8"), relative))
    assert found == []


@pytest.mark.parametrize(
    "source",
    [
        "from ..nebius.mutations import MUTATIONS",
        "from nebius_vpngw.nebius.mutations import mutation_for_class",
        "from ..nebius.mutations import MutationRequest",
        "from ..nebius.prepared import message",
        "from ..nebius.prepared import as_prepared",
        "request_class = accepted.mutation.request_class",
        "raw = accepted.mutation.restore(record['protobuf'])",
        "service = reference.mutation.service(sdk)",
        "raw = binding.restore(encoded)",
        "method = MUTATIONS[name].method",
        "name = operation.mutation.service_name",
        "from ..nebius import prepared as codec\nraw = codec.message(prepared_value)",
        "from .. import nebius\nraw = nebius.prepared.message(prepared_value)",
        "import nebius_vpngw.nebius.prepared as codec\nraw = codec.message(value)",
        "from ..nebius import mutations as registry\nbinding = registry.MUTATIONS['StopInstanceRequest']",
        "from ..nebius import mutations as registry\nregistry.mutation_for_class(kind)",
        "descriptor = accepted.mutation\nraw = descriptor.restore(encoded)",
        "descriptor = accepted.mutation\nsecond = descriptor\nraw = second.restore(encoded)",
        "from ..nebius import prepared as codec\nreader = codec\nraw = reader.message(request)",
        "import nebius_vpngw.nebius.prepared\n"
        "reader = nebius_vpngw.nebius.prepared\nraw = reader.message(request)",
        "import nebius_vpngw.nebius.mutations\n"
        "module = nebius_vpngw.nebius.mutations\nregistry = module\nregistry.mutation_for_class(kind)",
        "from ..nebius import prepared as codec\nreader: object = codec\nnext_reader = reader\nraw = next_reader.message(request)",
        "def read():\n    alias = module\n    return alias.message(req)\nfrom ..nebius import prepared as module",
        "descriptor = MUTATIONS.get(name)\nraw = descriptor.restore(encoded)",
        "binding = MUTATIONS[name]\nraw = binding.new_request()",
        "import importlib\nregistry = importlib.import_module('nebius_vpngw.nebius.mutations')",
        "__import__('nebius_vpngw.nebius.prepared')",
    ],
)
def test_registry_audit_detects_direct_and_indirect_binding_access(source):
    assert _registry_sites(source, "deploy/example.py")


def test_registry_audit_admits_strings_and_unrelated_restores():
    source = """
from ..nebius.mutations import AcceptedOperation, request_method, request_resource
from ..nebius.prepared import PreparedRequest, restore_summary
method = request_method(recipe.type)
quarantine.restore(boot_protection=guard)
if pending.mutation.rollback is None:
    pass
descriptor = pending.mutation
label = descriptor.rollback
snapshot = archive.restore(encoded)
"""
    assert _registry_sites(source, "deploy/example.py") == []


def test_registry_audit_admits_allowed_aliases():
    source = """
import nebius_vpngw.nebius.prepared
from ..nebius import prepared as codec
from ..nebius import mutations as registry
reader = codec
summary = reader.journal_summary(request)
method = registry.request_method(name)
other = quarantine
other.restore(encoded)
module = nebius_vpngw.nebius.prepared
facts = module.describe(request)
external = unrelated.prepared
external.message(request)
"""
    assert _registry_sites(source, "deploy/example.py") == []


def test_observation_fields_need_no_provider_codec():
    source = """
allocation = services.vpc.get_allocation(allocation_id=identifier, policy=policy)
if allocation.interface is not None and allocation.state == "ASSIGNED":
    owner = (allocation.interface.instance_id, allocation.interface.name)
evidence = services.vpc.get_allocation(allocation_id=identifier, retain_source=True)
"""
    assert _protobuf_sites(source, "deploy/example.py") == Counter()


def test_prepared_request_facts_need_no_provider_codec():
    source = """
request = compute_requests.stop_instance(identifier)
if request.request_type == "StopInstanceRequest" and request.resource_id == identifier:
    cloud.mutate(label, request)
"""
    assert _protobuf_sites(source, "deploy/example.py") == Counter()
