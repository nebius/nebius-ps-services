"""Ratchet: only ``nebius_vpngw/nebius/`` names VPC read requests, plus a shrinking list.

Every reference to a ``Get``/``List`` VPC request type (network, subnet, route
table, route, pool, including ``*ByName`` and ``*ByNetwork``) outside the
``nebius`` package is found from the AST: a construction, a request type passed
to a helper, an aliased ``from ... import``, and ``getattr(module, "<name>")``
with a literal. Reading a type from a name built at run time (a computed
``getattr`` argument or string concatenation) is not detected; the pagination
audit still pins every SDK list call. A file that refers to one must be on
``ALLOWED``, each entry naming the stage that removes it. The test fails for a
file that does so without being listed, and for a listed file that no longer
does, so the list can only shrink.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import nebius_vpngw

PACKAGE_ROOT = Path(nebius_vpngw.__file__).resolve().parent
NEBIUS_DIR = PACKAGE_ROOT / "nebius"
REQUEST = re.compile(
    r"^(Get|List)(Network|Subnet|RouteTable|Route|Pool)s?(ByName|ByNetwork)?Request$"
)

# relative path -> (stage that removes it, reason)
ALLOWED: dict[str, tuple[str, str]] = {
    "cli.py": (
        "stage 5",
        "workstation preparation reads gateway subnet by name and a route table by id, and "
        "the status route listing (_list_status_routes(route_client, ListRoutesRequest, ...))",
    ),
    "deploy/security_groups.py": (
        "stage 5",
        "preparation read of a NIC's subnet by id to find its security group scope",
    ),
    "deploy/provisioning_inventory.py": (
        "stage 6",
        "resource_types() is the kind registry (kind -> request type, client) that "
        "provisioning_journal validates against; its reads already go through nebius/, "
        "the registry moves with the journal",
    ),
    "deploy/vm_manager.py": (
        "stage 6",
        "preparation reads (pool, subnet and route table lookups, subnets by network, routes) "
        "move in stage 5, but post-write verification reads (verified pool/subnet) stay to stage 6",
    ),
    "deploy/route_manager.py": (
        "stage 6",
        "gRPC-stub network and pool CIDR reads, route-table route listing and the enforced "
        "subnet read sit inside write/apply paths",
    ),
    "deploy/destroy.py": ("stage 6", "destroy re-reads routes before and after deleting them"),
    "deploy/enforced_destroy.py": (
        "stage 6",
        "enforced-routing teardown reads subnet, table and route to prove what it deletes",
    ),
    "deploy/enforced_predecessors.py": (
        "stage 6",
        "journal recovery reads a recorded route's current state",
    ),
    "deploy/ha_enforced_tables.py": (
        "stage 6",
        "enforced table writes verify subnet, route and table identity around each mutation",
    ),
    "deploy/repair_routes.py": ("stage 6", "repair reads a journaled route by id"),
    "deploy/replacement_routes.py": (
        "stage 6",
        "replacement reads/lists route tables and routes to repoint them",
    ),
    "support_bundle/worker.py": (
        "permanent",
        "REQ-041: the bundle records single-page route evidence as-is, not a paginated observation",
    ),
}


def _matches(name: object) -> bool:
    return isinstance(name, str) and REQUEST.fullmatch(name) is not None


def vpc_request_names(source: str) -> set[str]:
    """Names of every matching request type that ``source`` refers to in any way.

    A construction (``vpc.GetPoolRequest(...)``), a request type passed to a
    helper (``_list(client, ListRoutesRequest, ...)``), an aliased import
    (``from ...v1 import ListSubnetsRequest as L``) and ``getattr(vpc,
    "GetSubnetRequest")`` all count. Only reads of a name count; assigning to
    one does not.
    """

    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if _matches(node.id):
                found.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            if _matches(node.attr):
                found.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            found.update(alias.name for alias in node.names if _matches(alias.name))
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and _matches(node.args[1].value)
        ):
            found.add(str(node.args[1].value))
    return found


def _builders() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in sorted(PACKAGE_ROOT.rglob("*.py")):
        if path.is_relative_to(NEBIUS_DIR):
            continue
        names = vpc_request_names(path.read_text(encoding="utf-8"))
        if names:
            found[path.relative_to(PACKAGE_ROOT).as_posix()] = names
    return found


def test_only_allowlisted_files_build_vpc_read_requests():
    unlisted = sorted(set(_builders()) - set(ALLOWED))

    assert unlisted == [], (
        "These files build VPC read requests outside nebius/; read through "
        f"nebius.vpc instead (or justify an ALLOWED entry): {unlisted}"
    )


def test_an_allowlisted_file_that_stopped_building_requests_leaves_the_list():
    stale = sorted(set(ALLOWED) - set(_builders()))

    assert stale == [], f"Remove these files from ALLOWED, the ratchet only shrinks: {stale}"


def test_every_allowlist_entry_names_a_stage_and_a_reason():
    for path, (stage, reason) in ALLOWED.items():
        assert (PACKAGE_ROOT / path).is_file(), path
        assert re.fullmatch(r"stage \d+|permanent", stage), (path, stage)
        assert reason.strip(), path


def test_the_audit_sees_plain_attribute_and_by_name_requests():
    source = (
        "from nebius.api.nebius.vpc import v1 as vpc\n"
        "from nebius.api.nebius.vpc.v1 import GetPoolRequest\n"
        "def read(client):\n"
        "    client.get(GetPoolRequest(id='p'))\n"
        "    client.get(vpc.GetSubnetByNameRequest(name='n'))\n"
        "    client.list(vpc.ListSubnetsByNetworkRequest(network_id='n'))\n"
        "    client.list(vpc.ListRoutesRequest(parent_id='t'))\n"
        "    client.get(vpc.GetRouteTableRequest(id='t'))\n"
        "    client.list(vpc.ListNetworksRequest(parent_id='p'))\n"
        "    client.get(vpc.GetInstanceRequest(id='i'))\n"
    )

    assert vpc_request_names(source) == {
        "GetPoolRequest",
        "GetSubnetByNameRequest",
        "ListSubnetsByNetworkRequest",
        "ListRoutesRequest",
        "GetRouteTableRequest",
        "ListNetworksRequest",
    }


def test_the_audit_sees_a_request_type_passed_as_a_helper_argument():
    # The stage 3 review found HEAD's ordinary discovery handing the request
    # type to a helper (``_list(client, ListSubnetsRequest, ...)``) without
    # ever calling it; a call-only scan missed that.
    source = (
        "def observe(client, vpc):\n"
        "    _list(client, vpc.ListSubnetsRequest, 'p')\n"
        "    _list(client, ListNetworksRequest, 'p')\n"
        "    return {'route': vpc.GetRouteRequest}\n"
    )

    assert vpc_request_names(source) == {
        "ListSubnetsRequest",
        "ListNetworksRequest",
        "GetRouteRequest",
    }


def test_the_audit_sees_an_aliased_import():
    source = (
        "from nebius.api.nebius.vpc.v1 import ListRoutesRequest as Lister\n"
        "from nebius.api.nebius.vpc.v1 import GetInstanceRequest as Other\n"
        "def read(client):\n"
        "    return client.list(Lister(parent_id='t'))\n"
    )

    assert vpc_request_names(source) == {"ListRoutesRequest"}


def test_the_audit_sees_a_getattr_with_a_literal_name():
    source = (
        "def read(vpc):\n"
        "    request_type = getattr(vpc, 'GetSubnetRequest')\n"
        "    other = getattr(vpc, 'GetInstanceRequest')\n"
        "    return request_type, other\n"
    )

    assert vpc_request_names(source) == {"GetSubnetRequest"}


def test_the_audit_ignores_other_services_and_unrelated_names():
    source = (
        "def read(client, vpc):\n"
        "    client.get(vpc.GetInstanceRequest(id='i'))\n"
        "    client.get(vpc.GetAllocationRequest(id='a'))\n"
        "    GetNetworkRequest = None\n"
        "    return vpc.GetNetworkResponse, getattr(vpc, 'Network')\n"
    )

    assert vpc_request_names(source) == set()
