"""Pure chart grammar and bounded parsing; no Helm, signer, process or network."""

import dataclasses
import json
import threading

import pytest
import yaml

from ai_support import chart_dependency_contract as owner

BASE = {"apiVersion": "v2", "name": "parent", "version": "1.2.3"}
DEPENDENCY = {
    "name": "child",
    "version": "2.3.4",
    "repository": "https://charts.example.invalid/library/",
}


# Fixed output from an independent Go 1.27.5 standard-library encoder of Helm
# v3.19.0 Dependency/HashReq; its published alpine resolver control passed.
# Source: https://github.com/helm/helm/blob/v3.19.0/internal/resolver/resolver_test.go
# Vectors SHA256: 3229be9ee77803108e35a0d0ac09ef075f460bcbaa9f804cda7e3b91bb538864
# Encoder SHA256: d7a505b6292c2e2c5b59bd5ec681301ebdd89ee9a41b433db69fb525093f7310
# Expected bytes and digests are fixed; no product encoder or runtime tool is used.
VECTORS = [
    {
        "name": "upstream-http-control",
        "requested": [
            {"name": "alpine", "version": "0.1.0", "repository": "http://localhost:8879/charts"}
        ],
        "locked": [
            {"name": "alpine", "version": "0.1.0", "repository": "http://localhost:8879/charts"}
        ],
        "hash_input": '[[{"name":"alpine","version":"0.1.0","repository":"http://localhost:8879/charts"}],[{"name":"alpine","version":"0.1.0","repository":"http://localhost:8879/charts"}]]',
        "digest": "sha256:fb239e836325c5fa14b29d1540a13b7d3ba13151b67fe719f820e0ef6d66aaaf",
    },
    {
        "name": "leaf",
        "requested": [
            {
                "name": "leaf",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            }
        ],
        "locked": [
            {
                "name": "leaf",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            }
        ],
        "hash_input": '[[{"name":"leaf","version":"1.0.0","repository":"https://charts.example.invalid/stable"}],[{"name":"leaf","version":"1.0.0","repository":"https://charts.example.invalid/stable"}]]',
        "digest": "sha256:4b9ec1273c79993ca185e0275e596be2585ac7f4f3e89aac86cf01d514711ba3",
    },
    {
        "name": "middle",
        "requested": [
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            }
        ],
        "locked": [
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            }
        ],
        "hash_input": '[[{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable"}],[{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable"}]]',
        "digest": "sha256:ef1a33558888873ba04a683e874063b5dc665f761522066760e214532b18296a",
    },
    {
        "name": "aliases",
        "requested": [
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
                "alias": "left",
            },
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
                "alias": "right",
            },
        ],
        "locked": [
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            },
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            },
        ],
        "hash_input": '[[{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable","alias":"left"},{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable","alias":"right"}],[{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable"},{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable"}]]',
        "digest": "sha256:f8e652ba2cfd61d012eb9d284441cfc605c7431e7d551c522d8c0c44a7446fee",
    },
    {
        "name": "four-aliases",
        "requested": [
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
                "alias": "a",
            },
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
                "alias": "b",
            },
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
                "alias": "c",
            },
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
                "alias": "d",
            },
        ],
        "locked": [
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            },
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            },
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            },
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            },
        ],
        "hash_input": '[[{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable","alias":"a"},{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable","alias":"b"},{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable","alias":"c"},{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable","alias":"d"}],[{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable"},{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable"},{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable"},{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable"}]]',
        "digest": "sha256:d4c39bb0e185f5402ae583b9bc549632732f7dc71697b8fb7ce4b0ae110c343d",
    },
    {
        "name": "full-options",
        "requested": [
            {
                "name": "leaf",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
                "condition": "feature.enabled",
                "tags": ["one", "two"],
                "enabled": True,
                "import-values": ["plain", {"parent": "target", "child": "source<&>"}],
                "alias": "picked",
            }
        ],
        "locked": [
            {
                "name": "leaf",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            }
        ],
        "hash_input": '[[{"name":"leaf","version":"1.0.0","repository":"https://charts.example.invalid/stable","condition":"feature.enabled","tags":["one","two"],"enabled":true,"import-values":["plain",{"child":"source\\u003c\\u0026\\u003e","parent":"target"}],"alias":"picked"}],[{"name":"leaf","version":"1.0.0","repository":"https://charts.example.invalid/stable"}]]',
        "digest": "sha256:2a47fe6b5a4f6ea8838fce8454099ec57da7108b1938f5f7a0fa898b247e9c43",
    },
    {
        "name": "empty-options",
        "requested": [
            {
                "name": "leaf",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
                "condition": "",
                "tags": [],
                "enabled": False,
                "import-values": [],
                "alias": "",
            }
        ],
        "locked": [
            {
                "name": "leaf",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            }
        ],
        "hash_input": '[[{"name":"leaf","version":"1.0.0","repository":"https://charts.example.invalid/stable"}],[{"name":"leaf","version":"1.0.0","repository":"https://charts.example.invalid/stable"}]]',
        "digest": "sha256:4b9ec1273c79993ca185e0275e596be2585ac7f4f3e89aac86cf01d514711ba3",
    },
    {
        "name": "ordered-two",
        "requested": [
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            },
            {
                "name": "leaf",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            },
        ],
        "locked": [
            {
                "name": "middle",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            },
            {
                "name": "leaf",
                "version": "1.0.0",
                "repository": "https://charts.example.invalid/stable",
            },
        ],
        "hash_input": '[[{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable"},{"name":"leaf","version":"1.0.0","repository":"https://charts.example.invalid/stable"}],[{"name":"middle","version":"1.0.0","repository":"https://charts.example.invalid/stable"},{"name":"leaf","version":"1.0.0","repository":"https://charts.example.invalid/stable"}]]',
        "digest": "sha256:c28b88b0f3e39be396e85dcac0b68ea054e798b1bd1b18bd7612804b8d2b4ed3",
    },
    {
        "name": "oci-prerelease",
        "requested": [
            {
                "name": "leaf",
                "version": "1.2.3-rc.1+build.7",
                "repository": "oci://registry.example.invalid/public/charts",
            }
        ],
        "locked": [
            {
                "name": "leaf",
                "version": "1.2.3-rc.1+build.7",
                "repository": "oci://registry.example.invalid/public/charts",
            }
        ],
        "hash_input": '[[{"name":"leaf","version":"1.2.3-rc.1+build.7","repository":"oci://registry.example.invalid/public/charts"}],[{"name":"leaf","version":"1.2.3-rc.1+build.7","repository":"oci://registry.example.invalid/public/charts"}]]',
        "digest": "sha256:61af9b42b2ee9f53adde4c2f1bf3c1fe03b2fc6edfea19dcb3cfa0d3e91dde1b",
    },
]


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(owner.time, "monotonic", lambda: 10.0)


def wire(document):
    # JSON is a YAML subset; this keeps scalar types and quoted timestamps exact.
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode()


def parse(chart=None, lock=None, **kwargs):
    return owner.parse_chart_dependency_contract(
        raw_chart_yaml=wire(BASE if chart is None else chart),
        raw_chart_lock=None if lock is None else wire(lock),
        cancel_event=kwargs.pop("cancel_event", threading.Event()),
        deadline=kwargs.pop("deadline", 20.0),
        **kwargs,
    )


def rejected(chart, *, lock=None, code="chart_dependency_format"):
    with pytest.raises(owner.ChartDependencyError, match="^" + code + "$") as error:
        parse(chart, lock)
    assert error.value.__cause__ is None


def lock_document(rows=None, **changes):
    return {
        "generated": "2026-12-12T01:23:45.123456789Z",
        "digest": "sha256:" + "0" * 64,
        "dependencies": [DEPENDENCY] if rows is None else rows,
        **changes,
    }


@pytest.mark.parametrize("dependencies", [None, []])
def test_no_dependencies_has_no_lock_or_invented_hash(dependencies):
    chart = dict(BASE)
    if dependencies is not None:
        chart["dependencies"] = dependencies
    result = parse(chart)
    assert result.format_id == "helm-v3.19.0-v2-exact-packaged-v1"
    assert result.chart_name == "parent" and result.chart_version == "1.2.3"
    assert result.dependencies == ()
    assert result.chart_lock_sha256 is result.lock_digest is result.hash_input is None
    assert len(result.chart_yaml_sha256) == 64
    assert not hasattr(result, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.chart_name = "other"
    with pytest.raises((TypeError, ValueError)):
        dataclasses.replace(result, format_id="other")


@pytest.mark.parametrize("name", ["a", "chart-name", "A.B_2", "-chart"])
@pytest.mark.parametrize(
    "version", ["0.0.0", "1.2.3", "1.2.3-0", "1.2.3-rc.1+build.001", "1.2.3-01a+001"]
)
def test_exact_supported_parent_names_and_semver(name, version):
    value = parse({**BASE, "name": name, "version": version})
    assert value.chart_name == name and value.chart_version == version


@pytest.mark.parametrize(
    "version",
    [
        "v1.2.3",
        "1",
        "1.2",
        "01.2.3",
        "1.02.3",
        "1.2.03",
        "1.2.3-01",
        "1.2.3-a.01",
        ">=1.2.3",
        "*",
        "1.2.3 ",
        " 1.2.3",
        "1.2.3-",
        "1.2.3+",
        "1.2.3-a..b",
        "1.2.3+é",
        "1.2.3\n",
        True,
        1,
        None,
    ],
)
def test_versions_are_never_coerced(version):
    rejected({**BASE, "version": version})
    rejected({**BASE, "dependencies": [{**DEPENDENCY, "version": version}]})


@pytest.mark.parametrize(
    "name",
    ["", ".", "..", ".hidden", "_hidden", "a/b", "a\\b", "a b", "é", "a\x00b", "a" * 513, 1, None],
)
def test_names_are_safe_bounded_ascii_basenames(name):
    rejected({**BASE, "name": name})
    rejected({**BASE, "dependencies": [{**DEPENDENCY, "name": name}]})


@pytest.mark.parametrize(
    "chart",
    [
        {"name": "parent", "version": "1.2.3"},
        {**BASE, "apiVersion": "v1"},
        {**BASE, "dependencies": None},
        {**BASE, "dependencies": {}},
        {**BASE, "dependencies": [None]},
        {**BASE, "dependencies": ["child"]},
    ],
)
def test_required_chart_and_dependency_shapes(chart):
    rejected(chart)


@pytest.mark.parametrize("key", ["name", "version", "repository"])
def test_dependency_requires_every_identity_field(key):
    row = dict(DEPENDENCY)
    row.pop(key)
    rejected({**BASE, "dependencies": [row]})


@pytest.mark.parametrize(
    "changes",
    [
        {"extra": True},
        {"condition": None},
        {"condition": True},
        {"condition": "a\tb"},
        {"tags": None},
        {"tags": "tag"},
        {"tags": [True]},
        {"tags": ["same", "same"]},
        {"enabled": None},
        {"enabled": 1},
        {"enabled": "true"},
        {"import-values": None},
        {"import-values": {}},
        {"import-values": [None]},
        {"import-values": [{"child": "x"}]},
        {"import-values": [{"child": "x", "parent": "y", "extra": "z"}]},
        {"import-values": [{"child": False, "parent": "y"}]},
        {"import-values": ["é"]},
        {"alias": None},
        {"alias": "a.b"},
        {"alias": "a/b"},
        {"alias": "a b"},
    ],
)
def test_closed_optional_fields_and_printable_ascii(changes):
    rejected({**BASE, "dependencies": [{**DEPENDENCY, **changes}]})


@pytest.mark.parametrize(
    "repository",
    [
        "",
        "file:///charts",
        "http://charts.example.invalid",
        "@charts",
        "alias:charts",
        "plugin://host/chart",
        "https://user@host/chart",
        "https://user:secret@host/chart",
        "https://host/chart?",
        "https://host/chart#",
        "https://host/%2e",
        "https://host/./chart",
        "https://host/../chart",
        "https://host//chart",
        "https://host/chart//",
        "https://host/a b",
        "https://host/a\\b",
        "https://host/é",
        "https://é/chart",
        "https://[::1]/chart",
        "https://host:0/chart",
        "https://host:65536/chart",
        "https://host:/chart",
        "https://host:+443/chart",
        "https://host:443:443/chart",
        "https://-host/chart",
        "https://host_/chart",
        "https://a..b/chart",
        "https://127.00.0.1/chart",
        "https://256.1.1.1/chart",
        "HTTPS://host/chart",
    ],
)
def test_unsupported_repository_is_rejected_without_normalization(repository):
    rejected({**BASE, "dependencies": [{**DEPENDENCY, "repository": repository}]})


@pytest.mark.parametrize(
    "rows",
    [
        [DEPENDENCY, DEPENDENCY],
        [{**DEPENDENCY, "alias": "same"}, {**DEPENDENCY, "alias": "same"}],
        [DEPENDENCY, {**DEPENDENCY, "name": "another", "alias": "child"}],
    ],
)
def test_effective_dependency_names_are_unique(rows):
    rejected({**BASE, "dependencies": rows})


def test_nonempty_dependencies_require_lock_and_empty_dependencies_forbid_it():
    rejected({**BASE, "dependencies": [DEPENDENCY]}, code="chart_dependency_lock")
    rejected(BASE, lock=lock_document(), code="chart_dependency_lock")
    rejected({**BASE, "dependencies": []}, lock={}, code="chart_dependency_lock")


@pytest.mark.parametrize(
    "changes",
    [
        {"extra": 1},
        {"digest": "sha256:" + "F" * 64},
        {"digest": "0" * 64},
        {"digest": True},
        {"dependencies": []},
        {"dependencies": None},
        {"dependencies": [DEPENDENCY, DEPENDENCY]},
        {"dependencies": [{**DEPENDENCY, "alias": "child"}]},
        {"dependencies": [{**DEPENDENCY, "version": "2.3.5"}]},
        {"dependencies": [{**DEPENDENCY, "repository": DEPENDENCY["repository"].rstrip("/")}]},
        {"dependencies": [{**DEPENDENCY, "name": "other"}]},
    ],
)
def test_lock_is_closed_and_matches_literals_positionally(changes):
    rejected(
        {**BASE, "dependencies": [DEPENDENCY]},
        lock=lock_document(**changes),
        code="chart_dependency_lock",
    )


@pytest.mark.parametrize(
    "generated",
    [
        "2026-02-29T00:00:00Z",
        "2026-12-12T24:00:00Z",
        "2026-12-12T00:60:00Z",
        "2026-12-12T00:00:60Z",
        "2026-12-12T00:00:00.1234567890Z",
        "2026-12-12T00:00:00+24:00",
        "2026-12-12T00:00:00+00:60",
        "2026-12-12T00:00:00",
        "2026-12-12 00:00:00Z",
        "invalid",
    ],
)
def test_generated_timestamp_is_strict_and_not_freshness_authority(generated):
    rejected(
        {**BASE, "dependencies": [DEPENDENCY]},
        lock=lock_document(generated=generated),
        code="chart_dependency_lock",
    )


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"[]",
        b"null",
        b"apiVersion: v2\napiVersion: v2\nname: parent\nversion: 1.2.3\n",
        b"apiVersion: v2\nname: &name parent\nversion: 1.2.3\nunused: *name\n",
        b"apiVersion: v2\nname: parent\nversion: 1.2.3\nunused: !!python/object:object {}\n",
        b"apiVersion: v2\nname: parent\nversion: 1.2.3\nunused: 2026-12-12\n",
        b"apiVersion: v2\nname: parent\nversion: 1.2.3\nunused: .nan\n",
        b"apiVersion: v2\nname: parent\nversion: 1.2.3\n<<: {}\n",
        b"apiVersion: v2\nname: parent\nversion: 1.2.3\n---\n{}\n",
        b"\xff",
    ],
)
def test_yaml_policy_applies_to_the_whole_document(raw):
    with pytest.raises(owner.ChartDependencyError, match="^chart_dependency_format$"):
        owner.parse_chart_dependency_contract(
            raw_chart_yaml=raw, raw_chart_lock=None, cancel_event=threading.Event(), deadline=20.0
        )


@pytest.mark.parametrize(
    "raw",
    [b" " * (1024**2 + 1), b"x: " + b"[" * 33 + b"0" + b"]" * 33, b"x: [" + b"0," * 100_001 + b"]"],
)
def test_yaml_bounds_precede_construction(raw, monkeypatch):
    def forbidden(self, node):
        pytest.fail("unbounded YAML reached construction")

    monkeypatch.setattr(owner._ChartLoader, "construct_document", forbidden)
    with pytest.raises(owner.ChartDependencyError, match="^chart_dependency_limit$"):
        owner.parse_chart_dependency_contract(
            raw_chart_yaml=raw, raw_chart_lock=None, cancel_event=threading.Event(), deadline=20.0
        )


@pytest.mark.parametrize("deadline", [True, 20, float("inf"), float("nan"), "20", None])
def test_deadline_is_an_explicit_finite_float(deadline):
    with pytest.raises(owner.ChartDependencyError, match="^chart_dependency_format$"):
        parse(deadline=deadline)


def test_expired_deadline_and_exact_cancellation_are_distinct():
    with pytest.raises(owner.ChartDependencyError, match="^chart_dependency_deadline$"):
        parse(deadline=10.0)
    event = threading.Event()
    event.set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        parse(cancel_event=event)
    with pytest.raises(owner.ChartDependencyError, match="^chart_dependency_format$"):
        parse(cancel_event=object())


def test_cancellation_during_event_scan_is_not_reclassified(monkeypatch):
    event = threading.Event()
    original = yaml.parse

    def cancelling(*args, **kwargs):
        for item in original(*args, **kwargs):
            event.set()
            yield item

    monkeypatch.setattr(owner.yaml, "parse", cancelling)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        parse(cancel_event=event)


def test_deadline_rechecked_after_construction(monkeypatch):
    original = owner._ChartLoader.construct_document

    def construct(self, node):
        value = original(self, node)
        monkeypatch.setattr(owner.time, "monotonic", lambda: 21.0)
        return value

    monkeypatch.setattr(owner._ChartLoader, "construct_document", construct)
    with pytest.raises(owner.ChartDependencyError, match="^chart_dependency_deadline$"):
        parse()


def test_errors_never_echo_arbitrary_values():
    for value in ("private-input", None, [], True):
        assert str(owner.ChartDependencyError(value)) == "chart_dependency_format"
    for code in ("format", "lock", "inventory", "graph", "limit", "deadline"):
        assert (
            str(owner.ChartDependencyError("chart_dependency_" + code))
            == "chart_dependency_" + code
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"dependencies": []},
        {"chart_yaml_sha256": "bad"},
        {"chart_lock_sha256": "f" * 64},
        {"lock_digest": "sha256:" + "f" * 64},
        {"hash_input": b"[]"},
    ],
)
def test_empty_result_cannot_gain_unvalidated_lock_metadata(changes):
    with pytest.raises(owner.ChartDependencyError):
        dataclasses.replace(parse(), **changes)


def vector(name):
    return json.loads(wire(next(item for item in VECTORS if item["name"] == name)))


def vector_documents(value):
    return (
        {**BASE, "dependencies": value["requested"]},
        lock_document(rows=value["locked"], digest=value["digest"]),
    )


@pytest.mark.parametrize(
    "case", [item["name"] for item in VECTORS if item["name"] != "upstream-http-control"]
)
def test_independent_go_vectors_prove_exact_hash_bytes_and_result(case):
    expected = vector(case)
    chart, lock = vector_documents(expected)
    original_chart, original_lock = wire(chart), wire(lock)
    result = parse(chart, lock)
    assert result.hash_input == expected["hash_input"].encode("ascii")
    assert result.lock_digest == expected["digest"]
    assert result.format_id == owner.FORMAT_ID
    assert result.chart_lock_sha256 is not None
    assert len(result.dependencies) == len(expected["requested"])
    assert "hash_input" not in repr(result)
    for index, (actual, row) in enumerate(
        zip(result.dependencies, expected["requested"], strict=True)
    ):
        assert actual.declaration_index == index
        assert (actual.name, actual.version, actual.repository) == (
            row["name"],
            row["version"],
            row["repository"],
        )
        assert actual.alias == (row.get("alias") or None)
        assert actual.effective_name == (row.get("alias") or row["name"])
        assert not hasattr(actual, "__dict__")
        with pytest.raises(dataclasses.FrozenInstanceError):
            actual.name = "other"
    assert wire(chart) == original_chart and wire(lock) == original_lock


def test_upstream_http_control_does_not_widen_accepted_repository_format():
    chart, lock = vector_documents(vector("upstream-http-control"))
    rejected(chart, lock=lock)


def test_empty_option_omission_keeps_the_dependency_and_never_invents_a_lock_row():
    omitted = parse(*vector_documents(vector("leaf")))
    explicit_empty = parse(*vector_documents(vector("empty-options")))
    assert explicit_empty.hash_input == omitted.hash_input
    assert explicit_empty.lock_digest == omitted.lock_digest
    assert explicit_empty.dependencies == omitted.dependencies
    assert len(explicit_empty.dependencies) == 1
    assert explicit_empty.dependencies[0].alias is None


def test_struct_order_and_import_map_sort_do_not_depend_on_yaml_key_order():
    expected = vector("full-options")
    row = dict(reversed(list(expected["requested"][0].items())))
    row["import-values"][1] = dict(reversed(list(row["import-values"][1].items())))
    chart, lock = vector_documents(expected)
    chart["dependencies"] = [row]
    result = parse(chart, lock)
    assert result.hash_input == expected["hash_input"].encode("ascii")
    assert b"source\\u003c\\u0026\\u003e" in result.hash_input
    assert b"source<&>" not in result.hash_input


@pytest.mark.parametrize("case", ["declarations", "locks", "both", "tags"])
def test_order_is_not_normalized_to_match_a_lock(case):
    value = vector("full-options" if case == "tags" else "ordered-two")
    chart, lock = vector_documents(value)
    if case in {"declarations", "both"}:
        chart["dependencies"].reverse()
    if case in {"locks", "both"}:
        lock["dependencies"].reverse()
    if case == "tags":
        chart["dependencies"][0]["tags"].reverse()
    rejected(chart, lock=lock, code="chart_dependency_lock")


@pytest.mark.parametrize(
    "generated",
    [
        "0001-01-01T00:00:00Z",
        "2000-02-29t23:59:59z",
        "9999-12-31T23:59:59.123456789+23:59",
        "2026-12-12T00:00:00-00:00",
        "2026-12-12T00:00:00.1-05:30",
    ],
)
def test_generated_date_zone_precision_is_validated_without_a_freshness_gate(generated):
    expected = vector("leaf")
    chart, lock = vector_documents(expected)
    lock["generated"] = generated
    assert parse(chart, lock).lock_digest == expected["digest"]


@pytest.mark.parametrize("prefix", [b"", b"!!str "])
def test_generated_timestamp_requires_quoted_yaml_scalar(prefix):
    expected = vector("leaf")
    chart, lock = vector_documents(expected)
    raw_lock = (
        b"generated: "
        + prefix
        + lock["generated"].encode()
        + b"\n"
        + b"digest: "
        + lock["digest"].encode()
        + b"\n"
        + b"dependencies: "
        + wire(lock["dependencies"])
        + b"\n"
    )
    with pytest.raises(owner.ChartDependencyError, match="^chart_dependency_lock$"):
        owner.parse_chart_dependency_contract(
            raw_chart_yaml=wire(chart),
            raw_chart_lock=raw_lock,
            cancel_event=threading.Event(),
            deadline=20.0,
        )


def test_hash_input_output_bound_accounts_for_go_html_expansion():
    rows = [
        {**DEPENDENCY, "name": "child-" + str(index), "condition": "<" * 512}
        for index in range(350)
    ]
    locked = [{key: row[key] for key in ("name", "version", "repository")} for row in rows]
    chart, lock = {**BASE, "dependencies": rows}, lock_document(rows=locked)
    assert len(wire(chart)) < 1024**2 and len(wire(lock)) < 1024**2
    rejected(chart, lock=lock, code="chart_dependency_limit")


@pytest.mark.parametrize(
    "repository",
    [
        "https://charts.example.invalid",
        "https://charts.example.invalid/",
        "https://Charts.Example.Invalid:0443/Chart/",
        "oci://127.0.0.1:65535/public/charts",
        "https://charts.example.invalid./a!$&'()*+,;=:@~_-",
    ],
)
def test_repository_literal_validation_does_not_rewrite_valid_spelling(repository):
    # No digest is invented: the absent lock proves these valid declarations
    # pass syntax and reach the independent lock requirement.
    rejected(
        {**BASE, "dependencies": [{**DEPENDENCY, "repository": repository}]},
        code="chart_dependency_lock",
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"declaration_index": True},
        {"declaration_index": -1},
        {"name": "../child"},
        {"version": "*"},
        {"repository": "file://chart"},
        {"alias": ""},
        {"alias": []},
    ],
)
def test_dependency_replacement_cannot_introduce_mutable_or_invalid_fields(changes):
    dependency = parse(*vector_documents(vector("leaf"))).dependencies[0]
    with pytest.raises(owner.ChartDependencyError):
        dataclasses.replace(dependency, **changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"hash_input": bytearray(b"[]")},
        {"hash_input": b"[]"},
        {"lock_digest": None},
        {"chart_lock_sha256": None},
        {"dependencies": ()},
    ],
)
def test_locked_result_replacement_preserves_immutable_consistent_shape(changes):
    result = parse(*vector_documents(vector("leaf")))
    with pytest.raises(owner.ChartDependencyError):
        dataclasses.replace(result, **changes)
