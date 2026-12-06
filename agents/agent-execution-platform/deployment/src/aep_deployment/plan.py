"""Pure resource ownership normalization for already resolved compiler inputs.

No rendering, target discovery, signature verification or apply authority lives
here. The full compiler supplies qualified scopes, selected instances and grants;
the apply owner must re-observe actual resources under its deployment lock.
"""

from collections.abc import Mapping
from math import isfinite
from types import MappingProxyType

RESOURCE_FIELDS = ("cluster_binding", "api_group", "kind", "namespace", "name")
OWNER_FIELDS = (
    "owner_instance_id",
    "owner_deployment_id",
    "owner_id",
    "owner_release_name",
    "owner_release_namespace",
)
INSTANCE_FIELDS = frozenset(
    {
        "instance_id",
        "unit_id",
        "mode",
        "cluster_binding",
        "namespace",
        "release_name",
        "owner_id",
        "ownership_evidence_ref",
        "release_manifest_digest",
        "artifact_bindings",
        "values_digest",
        "needs",
        "postcondition_ids",
        "site_binding_id",
        "configuration_digest",
        "build_id",
    }
)
OPERATOR_UNITS = frozenset({"cnpg", "barman", "certificates", "kafka-operator"})


def _record(value, fields=None):
    if not isinstance(value, Mapping) or (fields is not None and set(value) != set(fields)):
        raise ValueError("schema")
    return value


def _rows(value):
    if not isinstance(value, tuple) or len(value) > 100_000:
        raise ValueError("schema")
    return value


def _text(value, *, empty=False, maximum=512):
    if (
        not isinstance(value, str)
        or (not value and not empty)
        or len(value) > maximum
        or any(ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF for char in value)
    ):
        raise ValueError("schema")
    return value


def _key(row):
    return tuple(
        _text(
            row[field],
            empty=field in {"api_group", "namespace"},
            maximum=253 if field in {"api_group", "namespace"} else 512,
        )
        for field in RESOURCE_FIELDS
    )


def _bounded_render(value):
    """Bound the entire supplied render tree, including ignored object payloads."""
    nodes, size = 0, 0
    active = set()

    def visit(item, depth):
        nonlocal nodes, size
        nodes += 1
        if depth > 32 or nodes > 100_000:
            raise ValueError("json_limit")
        if isinstance(item, (Mapping, tuple)):
            if id(item) in active:
                raise ValueError("json_shape")
            active.add(id(item))
            if isinstance(item, Mapping):
                for key, child in item.items():
                    _text(key)
                    visit(key, depth + 1)
                    visit(child, depth + 1)
            else:
                for child in item:
                    visit(child, depth + 1)
            active.remove(id(item))
        elif isinstance(item, str):
            try:
                size += len(item.encode("utf-8"))
            except UnicodeError:
                raise ValueError("json_encoding") from None
        elif (
            item is not None
            and not isinstance(item, (bool, int, float))
            or isinstance(item, float)
            and not isfinite(item)
        ):
            raise ValueError("json_shape")
        if size > 1024 * 1024:
            raise ValueError("json_limit")

    visit(value, 0)


def _index(rows, field):
    result = {}
    for row in _rows(rows):
        key = _text(_record(row)[field])
        if key in result:
            raise ValueError("resource_identity")
        result[key] = row
    return result


def normalize_owned_resources(
    *, profile, deployment_id, instances, rendered, cluster_owners, observations
):
    """Return immutable sorted resource identities, or one fixed ValueError code.

    Input arrays are tuples and records implement Mapping. Full profile/catalog
    validation belongs to the compiler; this boundary checks consumed scope and
    ownership fields. A missing observation permits offline structure only.
    """
    try:
        return _normalize(profile, deployment_id, instances, rendered, cluster_owners, observations)
    except (KeyError, TypeError, IndexError):
        raise ValueError("schema") from None


def _normalize(profile, deployment_id, instances, rendered, cluster_owners, observations):
    spec = _record(_record(profile)["spec"])
    metadata = _record(profile["metadata"])
    if _text(deployment_id) != _text(metadata["name"]):
        raise ValueError("resource_ownership")
    deployment_owner = _text(metadata["owner"])
    cluster = _text(spec["cluster_binding"])
    namespaces = _record(spec["namespace_bindings"])
    static_namespaces = {_text(name, maximum=253) for name in namespaces.values()}
    if not static_namespaces or len(static_namespaces) != len(namespaces):
        raise ValueError("resource_scope")
    dynamic_prefix = _text(_record(spec["project_execution"])["namespace_prefix"])
    installation = _record(spec["installation"])
    operators = _index(installation["operators"], "unit_id")
    sites = _index(installation["kubernetes_sites"], "site_binding_id")
    if set(operators) - OPERATOR_UNITS:
        raise ValueError("resource_ownership")
    owners = _index(instances, "instance_id")
    for owner in owners.values():
        _record(owner, INSTANCE_FIELDS)
        for field in ("unit_id", "cluster_binding", "owner_id"):
            _text(owner[field])
        for field in ("namespace", "release_name"):
            _text(owner[field], empty=True)
        if owner["mode"] not in {"install", "reuse", "reference"}:
            raise ValueError("schema")

    def authorized(owner):
        if owner["mode"] == "reference":
            raise ValueError("resource_ownership")
        # The project controller reserves this range on the installation cluster.
        # A remote site's explicit namespace belongs to that separate target.
        if owner["cluster_binding"] == cluster and (
            owner["namespace"] == dynamic_prefix
            or owner["namespace"].startswith(dynamic_prefix + "-")
        ):
            raise ValueError("resource_scope")
        unit, site = owner["unit_id"], owner["site_binding_id"]
        if site is not None:
            _text(site)
            binding = sites.get(site)
            if (
                unit != "site-connector"
                or binding is None
                or any(
                    owner[field] != binding[field]
                    for field in ("cluster_binding", "namespace", "release_name")
                )
            ):
                raise ValueError("resource_scope")
        elif unit == "site-connector" or owner["cluster_binding"] != cluster:
            raise ValueError("resource_scope")
        elif unit in OPERATOR_UNITS:
            binding = operators.get(unit)
            if binding is None or any(
                owner[field] != binding[field]
                for field in ("mode", "namespace", "release_name", "owner_id")
            ):
                raise ValueError("resource_ownership")
            return
        elif owner["namespace"] not in static_namespaces:
            raise ValueError("resource_scope")
        if owner["owner_id"] != deployment_owner:
            raise ValueError("resource_ownership")
        if unit == "foundation" and owner["namespace"] != namespaces["control"]:
            raise ValueError("resource_scope")

    grants = _record(cluster_owners)
    for key, owner_id in grants.items():
        if not isinstance(key, tuple) or len(key) != len(RESOURCE_FIELDS):
            raise ValueError("schema")
        _key(dict(zip(RESOURCE_FIELDS, key, strict=True)))
        owner = owners[_text(owner_id)]
        authorized(owner)
        if (
            key[3]
            or key[0] != owner["cluster_binding"]
            or owner["unit_id"] not in OPERATOR_UNITS | {"foundation"}
        ):
            raise ValueError("resource_ownership")
        if key[1:3] == ("", "Namespace"):
            allowed = (
                static_namespaces if owner["unit_id"] == "foundation" else {owner["namespace"]}
            )
            if (
                key[4] not in allowed
                or key[4] == dynamic_prefix
                or key[4].startswith(dynamic_prefix + "-")
            ):
                raise ValueError("resource_scope")

    rendered = _record(rendered, {"objects", "kind_scopes"})
    scopes = _record(rendered["kind_scopes"])
    for gvk, scope in scopes.items():
        if not isinstance(gvk, tuple) or len(gvk) != 3:
            raise ValueError("schema")
        for index, value in enumerate(gvk):
            _text(value, empty=index == 0)
        if scope not in {"Namespaced", "Cluster"}:
            raise ValueError("resource_scope")
    _bounded_render(rendered["objects"])
    resources = {}

    def add(obj, owner_id):
        obj = _record(obj)
        api_version, kind = _text(obj["apiVersion"]), _text(obj["kind"])
        if api_version == "v1" and kind == "List":
            for item in _rows(obj["items"]):
                add(item, owner_id)
            return
        parts = api_version.split("/")
        if len(parts) not in (1, 2) or not all(parts):
            raise ValueError("schema")
        group, version = ("", parts[0]) if len(parts) == 1 else parts
        owner = owners[owner_id]
        authorized(owner)
        meta = _record(obj["metadata"])
        key = _key(
            {
                "cluster_binding": owner["cluster_binding"],
                "api_group": group,
                "kind": kind,
                "namespace": meta.get("namespace", ""),
                "name": meta["name"],
            }
        )
        scope = scopes.get((group, version, kind))
        if scope == "Namespaced":
            allowed = (
                static_namespaces if owner["unit_id"] == "foundation" else {owner["namespace"]}
            )
            if not key[3] or key[3] not in allowed:
                raise ValueError("resource_scope")
            if owner["cluster_binding"] == cluster and (
                key[3] == dynamic_prefix or key[3].startswith(dynamic_prefix + "-")
            ):
                raise ValueError("resource_scope")
        elif scope == "Cluster":
            if key[3]:
                raise ValueError("resource_scope")
            if grants.get(key) != owner_id:
                raise ValueError("resource_ownership")
        else:
            raise ValueError("resource_scope")
        if key in resources:
            raise ValueError("resource_identity")
        resources[key] = owner_id

    for row in _rows(rendered["objects"]):
        _record(row, {"owner_instance_id", "object"})
        owner_id = _text(row["owner_instance_id"])
        authorized(owners[owner_id])
        add(row["object"], owner_id)

    if observations is not None:
        observations = _record(
            observations,
            {
                "cluster_binding",
                "observed_resources",
                "api_capabilities",
                "schema_digests",
            },
        )
        target = _text(observations["cluster_binding"])
        if any(key[0] != target for key in resources):
            raise ValueError("resource_scope")
        # The full compiler interprets capability/schema evidence. This kernel
        # bounds it without inventing an element schema or claiming qualification.
        for field in ("api_capabilities", "schema_digests"):
            _bounded_render(_rows(observations[field]))
        observed_keys = set()
        for row in _rows(observations["observed_resources"]):
            _record(row, {*RESOURCE_FIELDS, *OWNER_FIELDS, "resource_uid"})
            key = _key(row)
            _text(row["resource_uid"])
            for field in OWNER_FIELDS:
                _text(row[field], empty=field in {"owner_release_name", "owner_release_namespace"})
            if key[0] != target:
                raise ValueError("resource_scope")
            if key in observed_keys:
                raise ValueError("resource_identity")
            observed_keys.add(key)
            if key in resources:
                owner = owners[resources[key]]
                expected = (
                    owner["instance_id"],
                    deployment_id,
                    owner["owner_id"],
                    owner["release_name"],
                    owner["namespace"],
                )
                if tuple(row[field] for field in OWNER_FIELDS) != expected:
                    raise ValueError("resource_ownership")
    return tuple(
        MappingProxyType(
            {**dict(zip(RESOURCE_FIELDS, key, strict=True)), "owner_instance_id": resources[key]}
        )
        for key in sorted(resources)
    )
