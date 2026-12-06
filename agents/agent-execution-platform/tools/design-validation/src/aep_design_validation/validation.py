"""Offline structure, schema, fixture, ownership and navigation checks."""

from __future__ import annotations

import csv
import hashlib
import importlib
import importlib.metadata
import inspect
import io
import json
import re
import sys
import tomllib
from collections import Counter
from contextlib import suppress
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

import yaml
from jsonschema import Draft202012Validator, FormatChecker
from jsonschema_path import SchemaPath
from openapi_spec_validator import OpenAPIV31SpecValidator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from .family_runners import SUPPORTED
from .snapshot import DEPLOYMENT_MODULES, InvalidInput, pointer

CONTRACTS = "docs/contracts/"
REGISTRY = "tools/design-validation/src/aep_design_validation/fixture-registry.json"
MODULES = {
    "agent-authoring": ("authoring", "validate_authoring"),
    "native-delivery": ("native_delivery", "validate_native_delivery"),
    "platform": ("platform", "validate_platform"),
    "prompt-caching": ("prompt_cache", "validate_prompt_cache"),
    "resources": ("resource", "validate_resources"),
    "runtime": ("runtime", "validate_runtime"),
    "tenancy": ("tenancy", "validate_tenancy"),
    "web-ui": ("web_ui", "validate_web_ui"),
    "workload-identity": ("workload_identity", "validate_workload_identity"),
    "administration": ("administration", "validate_administration"),
    "human-access": ("human_access", "validate_human_access"),
    "iam": ("iam", "validate_iam"),
    "public-web": ("public_web", "validate_public_web"),
    "task-permissions": ("task_permissions", "validate_task_permissions"),
    "distributed": ("distributed", "validate_distributed_contracts"),
    "deployment": ("deployment", "validate_deployment"),
    "memory": ("memory", "validate_memory"),
    "context": ("context", "validate_context"),
    "capabilities": ("capability", "validate_capabilities"),
    "packaging": ("packaging", "validate_packaging"),
    "information-boundaries": ("information_boundaries", "validate_information_boundaries"),
}


def walk(value, path=""):
    yield path, value
    if isinstance(value, dict):
        for key, child in value.items():
            yield from walk(child, path + "/" + key.replace("~", "~0").replace("/", "~1"))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from walk(child, path + "/" + str(index))


def families(value, path=""):
    """Find declared case collections; never descend into a case's input payload."""
    if isinstance(value, dict):
        for key, child in value.items():
            location = path + "/" + key.replace("~", "~0").replace("/", "~1")
            if isinstance(child, list) and (
                key
                in {
                    "fixtures",
                    "schemas",
                    "http_fixtures",
                    "cases",
                    "snapshots",
                    "native_mappings",
                    "semantic_test_plans",
                }
                or key.endswith(("_cases", "_fixtures"))
                or any(
                    isinstance(row, dict)
                    and ("name" in row or "id" in row)
                    and (
                        any(k.startswith("expected") for k in row)
                        or "valid" in row
                        or "definition" in row
                    )
                    for row in child
                )
            ):
                yield location, child
            else:
                yield from families(child, location)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from families(child, path + "/" + str(index))


def fixture_inventory(snapshot):
    inventory = {}
    for name, value in snapshot.json.items():
        if not name.startswith(CONTRACTS + "fixtures/"):
            continue
        groups = {}
        for location, rows in families(value):
            identities = [row.get("name", row.get("id")) for row in rows]
            if any(not isinstance(i, str) for i in identities) or len(set(identities)) != len(rows):
                raise InvalidInput(f"Invalid or duplicate fixture identity: {name}#{location}")
            if location.endswith("/semantic_test_plans"):
                kind = "runtime-plan-not-run"
            elif all("definition" in row and "value" in row for row in rows):
                kind = "schema"
            elif all("method" in row and "media_type" in row for row in rows):
                kind = "http-schema"
            else:
                kind = "synthetic-predicate-or-hybrid"
            stem = Path(name).stem
            runner = (
                "schema"
                if kind in {"schema", "http-schema"}
                else "runtime-plan"
                if kind == "runtime-plan-not-run"
                else stem
            )
            groups[location] = {"classification": kind, "runner": runner, "case_ids": identities}
        inventory[name] = groups
    return inventory


def quality_inventory(snapshot):
    result = {}
    for name, data in snapshot.data.items():
        if name.endswith("/trigger-prompts.csv"):
            result[name] = [r["id"] for r in csv.DictReader(io.StringIO(data.decode()))]
        elif name.endswith("/evals/evals.json"):
            result[name] = [r["id"] for r in snapshot.json[name]["evals"]]
        elif name.endswith("/evals/troubleshooting-scenarios.json"):
            result[name] = [r["id"] for r in snapshot.json[name]["scenarios"]]
    return result


class Validator:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.counts = Counter()
        self.errors = []
        self.suites = []
        resources = {
            "https://local.invalid/" + name: Resource.from_contents(
                value, default_specification=DRAFT202012
            )
            for name, value in snapshot.json.items()
        }
        # Reserve physical identities before crawling aliases. Registry.crawl() otherwise
        # silently replaces resources when root or nested $id values collide.
        owners = {uri: (uri, id(resource.contents)) for uri, resource in resources.items()}

        def inspect_resource(resource, base, source):
            identity = resource.id()
            if identity is not None:
                base = urljoin(base, identity)
                owner = (source, id(resource.contents))
                if base in owners and owners[base] != owner:
                    raise InvalidInput(f"Schema URI collision: {base}")
                owners[base] = owner
            for child in resource.subresources():
                inspect_resource(child, base, source)

        for uri, resource in resources.items():
            inspect_resource(resource, uri, uri)
        self.registry = Registry().with_resources(resources.items()).crawl()
        self.domain = snapshot.load("schemas/domain.schema.json")
        self.api = snapshot.load("openapi.json")

    def check(self, condition, message):
        self.counts["assertions"] += 1
        if not condition:
            self.errors.append(message)

    def run_step(self, name, callback):
        before = self.counts["assertions"]
        failures = len(self.errors)
        try:
            callback()
        except Exception as exc:
            self.errors.append(f"{name}: {type(exc).__name__}: {str(exc)[:350]}")
        self.suites.append(
            {
                "name": name,
                "assertions": self.counts["assertions"] - before,
                "status": "pass" if failures == len(self.errors) else "fail",
            }
        )

    def schema_validator(self, schema, source):
        return Draft202012Validator(
            {"$id": "https://local.invalid/" + source, **schema},
            registry=self.registry,
            format_checker=FormatChecker(),
        )

    def structures(self):
        s = self.snapshot
        self.check(sys.version_info[:2] == (3, 12), "Validator requires Python 3.12")
        lock = tomllib.loads(s.data["tools/design-validation/uv.lock"].decode())
        deployment = [p for p in lock["package"] if p["name"] == "aep-deployment"]
        self.check(
            len(deployment) == 1 and deployment[0]["source"] == {"directory": "../../deployment"},
            "Required first-party deployment source differs from selected sibling",
        )
        locked = {
            p["name"]: p["version"]
            for p in lock["package"]
            if p["name"] not in {"aep-design-validation", "aep-deployment"}
        }
        self.environment_packages = {}
        # Dynamic first-party versions are not stored in uv's directory-source row.
        # Record the installed version; Snapshot and the CLI bind its actual code.
        with suppress(importlib.metadata.PackageNotFoundError):
            self.environment_packages["aep-deployment"] = importlib.metadata.version(
                "aep-deployment"
            )
        for name, version in locked.items():
            try:
                actual = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                continue  # Optional dev groups need not be installed for a normal run.
            self.environment_packages[name] = actual
            self.check(actual == version, "Installed dependency differs from lock: " + name)
        for name in (
            "aep-deployment",
            "jsonschema",
            "openapi-spec-validator",
            "pyyaml",
            "referencing",
        ):
            self.check(
                name in self.environment_packages, "Required validator dependency absent: " + name
            )
        for name, value in s.json.items():
            if "/schemas/" in name:
                Draft202012Validator.check_schema(value)
                self.counts["schemas"] += 1
            for _, node in walk(value):
                if isinstance(node, dict):
                    for keyword in ("$ref", "$dynamicRef"):
                        if keyword in node:
                            target, fragment = s.resolve(name, node[keyword])
                            pointer(s.json[target], fragment)
                            self.counts["json_refs"] += 1
            self.counts["json_files"] += 1
        for name, data in s.data.items():
            if name.endswith((".yaml", ".yml")):
                list(yaml.safe_load_all(data))
                self.counts["yaml_files"] += 1

        # Override every URL handler. OpenAPI resolution reads the same captured bytes.
        def retrieve(uri):
            prefix = "https://local.invalid/"
            if not uri.startswith(prefix) or uri[len(prefix) :] not in s.json:
                raise InvalidInput("OpenAPI attempted nonlocal retrieval")
            return s.json[uri[len(prefix) :]]

        api_path = SchemaPath.from_dict(
            self.api,
            base_uri="https://local.invalid/" + CONTRACTS + "openapi.json",
            handlers={key: retrieve for key in ("https", "http", "file", "<all_urls>")},
        )
        OpenAPIV31SpecValidator(api_path).validate()
        self.counts["openapi_documents"] = 1

    def fixtures(self):
        s = self.snapshot
        actual = fixture_inventory(s)
        declared = s.json[REGISTRY]["files"]
        self.check(
            actual == declared,
            "Fixture registry differs: missing, new, renamed, or unclassified fixture family/case",
        )
        roots = {name: sorted(s.json[name]) for name in actual}
        self.check(
            roots == s.json[REGISTRY]["fixture_roots"], "Unclassified fixture document fields"
        )
        self.coverage = actual
        for name, groups in actual.items():
            value = s.json[name]
            for location, group in groups.items():
                kind = group["classification"]
                rows = pointer(value, location)
                self.counts[kind + "_cases"] += len(rows)
                if kind == "runtime-plan-not-run":
                    self.check(
                        all(row["status"] == "not-run" for row in rows),
                        name + location + " runtime proof advanced",
                    )
                    acceptance = {row["id"] for row in s.load("acceptance.json")["tests"]}
                    protocols = {row["id"] for row in s.load("protocols.json")["protocols"]}
                    for row in rows:
                        refs = row.get(
                            "acceptance_ids",
                            [row["acceptance_id"]] if "acceptance_id" in row else [],
                        )
                        self.check(
                            bool(refs) and set(refs) <= acceptance,
                            "Unknown runtime-plan acceptance: " + name + location,
                        )
                        self.check(
                            ("owner" not in row or row["owner"] in protocols)
                            and (
                                bool(row.get("required_oracle"))
                                or bool(row.get("given"))
                                and bool(row.get("expected"))
                            ),
                            "Incomplete runtime-plan oracle/owner: " + name + location,
                        )
                    continue
                if kind not in {"schema", "http-schema"}:
                    self.check(
                        SUPPORTED.get(name, {}).get(location) == group["runner"],
                        "No fixture runner: " + name + location,
                    )
                    continue
                for row in rows:
                    if kind == "schema":
                        schema = {
                            "$defs": self.domain["$defs"],
                            "$ref": "#/$defs/" + row["definition"],
                        }
                        source = CONTRACTS + "schemas/domain.schema.json"
                    else:
                        op = self.api["paths"][row["path"]][row["method"]]
                        body = (
                            op["responses"][str(row["status"])]
                            if "status" in row
                            else op["requestBody"]
                        )
                        if "$ref" in body:
                            target, frag = s.resolve(CONTRACTS + "openapi.json", body["$ref"])
                            body = pointer(s.json[target], frag)
                        schema = body["content"][row["media_type"]]["schema"]
                        source = CONTRACTS + "openapi.json"
                    valid = self.schema_validator(schema, source).is_valid(row["value"])
                    self.check(
                        valid == row.get("expected_valid", row.get("valid")),
                        f"{name}#{location}/{row.get('name')}: unexpected schema outcome",
                    )

    def predicates(self):
        s = self.snapshot
        args = {
            "load": s.load,
            "domain": self.domain,
            "check": self.check,
            "contracts": s.path(CONTRACTS.rstrip("/")),
            "root": s.path("docs"),
            "components": s.load("components.json")["components"],
            "tests": {t["id"] for t in s.load("acceptance.json")["tests"]},
            "acceptance_ids": {t["id"] for t in s.load("acceptance.json")["tests"]},
        }
        for module, function in MODULES.values():
            fn = getattr(
                importlib.import_module(".predicates." + module + "_validation", __package__),
                function,
            )
            self.run_step(
                module, lambda fn=fn: fn(**{p: args[p] for p in inspect.signature(fn).parameters})
            )
        from .extras import validate_extras

        self.run_step(
            "domain-and-delivery", lambda: validate_extras(s.load, self.domain, self.check)
        )
        from .current import validate_current

        self.run_step(
            "current-contracts", lambda: validate_current(s.load, self.domain, self.check)
        )

    def catalogs(self):
        s, check = self.snapshot, self.check
        components = {c["key"] for c in s.load("components.json")["components"]}
        acceptance = s.load("acceptance.json")["tests"]
        ids = {t["id"] for t in acceptance}
        check(len(ids) == len(acceptance), "Duplicate acceptance ID")
        check(
            all(t["status"] == "not-run" for t in acceptance),
            "Runtime acceptance must remain not-run",
        )
        impl = s.load("implementation.json")
        check(
            all(p["delivery"] == "not-started" for p in impl["packages"]),
            "Application package status advanced",
        )
        owned = Counter(i for p in impl["packages"] for i in p["conformance_obligations"])
        check(
            set(owned) == ids and all(n == 1 for n in owned.values()),
            "Acceptance must have exactly one first package owner",
        )
        gates = {g["id"]: g for g in s.load("compatibility.json")["gates"]}
        for gate in gates.values():
            check(
                gate["owner"] in components and set(gate["acceptance_ids"]) <= ids,
                "Gate owner/acceptance: " + gate["id"],
            )
            check(gate["status"] == "not-run", "Gate runtime status advanced: " + gate["id"])
        for protocol in s.load("protocols.json")["protocols"]:
            check(
                protocol["owner"] in components and set(protocol["acceptance_ids"]) <= ids,
                "Protocol owner/acceptance: " + protocol["id"],
            )
        readiness = s.load("design-readiness.json")
        check(readiness["runtime_qualification"] == "not-run", "Readiness runtime proof advanced")
        for row in readiness["scope_contracts"] + readiness["qualification_inputs"]:
            check(
                row["owner"] in components and set(row["gates"]) <= gates.keys(),
                "Readiness owner/gates: " + row.get("id", row.get("contract", "")),
            )
            check(
                row["delivery_package"] in {p["id"] for p in impl["packages"]},
                "Unknown readiness delivery package",
            )
        check(
            all(r["status"] == "not-qualified" for r in readiness["qualification_inputs"]),
            "Qualification input status advanced",
        )
        coverage = s.json["docs/reports/design-closure-2026-11-25/coverage.json"]
        check(
            coverage["qualification_inputs"] == readiness["qualification_inputs"],
            "Readiness matrix drift",
        )
        findings = coverage["signoff_findings"]
        check(
            len(findings) == 9 and len({f["id"] for f in findings}) == 9,
            "Nine sign-off finding groups required",
        )
        for finding in findings:
            check(
                set(finding["acceptance_ids"]) <= ids
                and s.path(CONTRACTS + finding["contract"]).is_file(),
                "Sign-off contract/acceptance reference",
            )
            check(
                all(
                    g["id"] in gates and gates[g["id"]]["owner"] == g["owner"]
                    for g in finding["gates"]
                ),
                "Sign-off gate owner drift",
            )
            expected_owners = {
                a: p["id"]
                for p in impl["packages"]
                for a in p["conformance_obligations"]
                if a in finding["acceptance_ids"]
            }
            check(
                expected_owners == finding["first_package_by_acceptance"],
                "Sign-off package ownership drift",
            )
            check(finding["runtime_status"] == "not-run", "Sign-off runtime evidence advanced")
        behavior = {
            n[len(CONTRACTS) :]
            for n in s.data
            if n.startswith(CONTRACTS + "behavior/") and n.endswith(".md")
        }
        check(
            {r["contract"] for r in readiness["scope_contracts"]} == behavior,
            "Readiness omits behavior contract",
        )
        access = s.load("human-access.json")
        permissions = {p["key"] for p in access["permissions"]}
        mappings = {r["operation_id"]: r for r in access["api_operations"]}
        ops = {}
        for _path, item in self.api["paths"].items():
            for operation in item.values():
                if not isinstance(operation, dict) or "operationId" not in operation:
                    continue
                oid = operation["operationId"]
                check(oid not in ops, "Duplicate API operation: " + oid)
                ops[oid] = operation
                check(operation["x-owner"] in components, "Unknown API owner: " + oid)
                if "x-access-permissions" in operation:
                    check(
                        set(operation["x-access-permissions"]) <= permissions,
                        "Orphan API permission: " + oid,
                    )
                    check(
                        oid in mappings
                        and mappings[oid]["permissions"] == operation["x-access-permissions"]
                        and mappings[oid]["permission_match"] == operation["x-access-match"],
                        "API permission mapping drift: " + oid,
                    )
        check(set(mappings) <= ops.keys(), "Orphan human API mapping")
        for oid, operation in ops.items():
            if operation.get("x-status-operation"):
                check(operation["x-status-operation"] in ops, "Missing API status link: " + oid)
        for name in (
            "packaging",
            "deployment",
            "observability",
            "information-boundaries",
            "capabilities",
        ):
            schema = s.load("schemas/" + name + ".schema.json")
            check(
                self.schema_validator(
                    schema, CONTRACTS + "schemas/" + name + ".schema.json"
                ).is_valid(s.load(name + ".json")),
                "Catalog shape: " + name,
            )
        self.counts.update(
            acceptance_cases=len(ids),
            packages=len(impl["packages"]),
            gates=len(gates),
            qualification_inputs=len(readiness["qualification_inputs"]),
            permissions=len(permissions),
            api_operations=len(ops),
            definitions=len(self.domain["$defs"]),
        )

    def navigation(self):
        s = self.snapshot
        cache = {}

        def headings(name):
            if name in cache:
                return cache[name]
            content = s.data[name].decode()
            content = re.sub(r"```.*?```", "", content, flags=re.S)
            found, seen, ordered = (
                set(re.findall(r'(?:id|name)=["\']([^"\']+)', content)),
                Counter(),
                [],
            )
            for match in re.finditer(r"^(#{1,6})\s+(.+?)\s*#*$", content, re.M):
                label = re.sub(r"[`*_]", "", match[2])
                label = re.sub(r"<[^>]*>", "", label)
                slug = re.sub(r"[^\w\- ]", "", label.lower()).replace(" ", "-")
                number = seen[slug]
                seen[slug] += 1
                anchor = slug + (f"-{number}" if number else "")
                found.add(anchor)
                ordered.append((len(match[1]), anchor))
            cache[name] = found, ordered
            return cache[name]

        for name, data in s.data.items():
            if not name.endswith(".md"):
                continue
            self.counts["markdown_files"] += 1
            content = re.sub(r"```.*?```", "", data.decode(), flags=re.S)
            for match in re.finditer(r'(?<!!)\[[^\]]*\]\(([^\s)]+)(?:\s+"[^"]*")?\)', content):
                url = match[1].strip("<>")
                bits = urlsplit(url)
                if bits.scheme or url.startswith("//"):
                    continue
                # Archive pointers are navigational only, never validation inputs.
                target = (s.root / name).parent / unquote(bits.path) if bits.path else s.root / name
                target = target.resolve()
                self.check(target.is_relative_to(s.root), f"Link escapes project: {name} -> {url}")
                self.check(target.exists(), f"Broken link: {name} -> {url}")
                self.counts["local_links"] += 1
                relative = (
                    target.relative_to(s.root).as_posix() if target.is_relative_to(s.root) else ""
                )
                if relative in s.data and relative.endswith(".md") and bits.fragment:
                    self.check(
                        unquote(bits.fragment) in headings(relative)[0],
                        f"Broken anchor: {name} -> {url}",
                    )
                    self.counts["anchors"] += 1
            toc = re.search(
                r"^## (?:Table of [Cc]ontents|Contents)\s*\n(.*?)(?=^## |\Z)", content, re.M | re.S
            )
            if toc:
                linked = re.findall(r"\]\(#([^)]*)\)", toc[1])
                expected = [
                    anchor
                    for level, anchor in headings(name)[1]
                    if level > 1 and anchor not in {"table-of-contents", "contents"}
                ]
                self.check(
                    expected == linked,
                    "TOC differs from current headings: " + name,
                )
                self.counts["tocs"] += 1

    def quality_definitions(self):
        s = self.snapshot
        self.check(
            quality_inventory(s) == s.json[REGISTRY]["quality_files"],
            "Quality definition inventory differs: missing/new files or cases",
        )
        for name, data in s.data.items():
            if name.endswith("/trigger-prompts.csv"):
                reader = csv.DictReader(io.StringIO(data.decode()))
                self.check(
                    reader.fieldnames == ["id", "should_trigger", "prompt"],
                    "Trigger evaluation columns: " + name,
                )
                rows = list(reader)
                self.check(
                    len({r["id"] for r in rows}) == len(rows)
                    and all(r["prompt"] and r["should_trigger"] in {"true", "false"} for r in rows),
                    "Invalid trigger definitions: " + name,
                )
                self.counts["trigger_definitions"] += len(rows)
            elif name.endswith("/evals/evals.json"):
                value = s.json[name]
                rows = value["evals"]
                self.check(len({r["id"] for r in rows}) == len(rows), "Duplicate eval ID: " + name)
                for row in rows:
                    self.check(
                        bool(row.get("prompt"))
                        and bool(row.get("expected_output"))
                        and bool(row.get("assertions")),
                        "Incomplete evaluation: " + name,
                    )
                    for reference in row.get("files", []):
                        s.resolve(name, reference)
                self.counts["quality_definitions"] += len(rows)
        scenarios = s.load("support-agent-skills/evals/troubleshooting-scenarios.json")["scenarios"]
        self.check(
            all(r["runtime_status"] == "not-run" for r in scenarios),
            "Diagnostic runtime proof advanced",
        )
        self.check(
            len({r["id"] for r in scenarios}) == len(scenarios), "Duplicate diagnostic scenario IDs"
        )
        domains = {
            r["diagnostic_profile"]["domain"]
            for r in s.load("support-agent-skills/catalog.json")["roles"]
            if "diagnostic_profile" in r
        }
        for row in scenarios:
            self.check(
                row.get("expected_initial_domain") in domains
                and bool(row.get("synthetic_evidence"))
                and len(row.get("assertions", [])) >= 2
                and bool(row.get("trusted_harness_state"))
                and "source_grant" not in row["synthetic_evidence"],
                "Incomplete diagnostic evaluation: " + row["id"],
            )
        self.counts["diagnostic_plans_not_run"] = len(scenarios)

    def provenance(self):
        """Check maintained active mappings against the same captured bytes we validate."""
        s = self.snapshot
        provenance = s.json["docs/reports/design-closure-2026-11-25/provenance.json"]
        hashes = s.hashes()

        def verify(rows, expected, label):
            names = [name for name, _ in rows]
            self.check(
                len(names) == len(set(names)) and set(names) == expected,
                f"Incomplete or duplicate {label} provenance inventory",
            )
            for name, digest in rows:
                self.check(
                    name in hashes and digest == hashes[name],
                    f"Stale or missing {label} provenance: {name}",
                )
            self.counts["provenance_files"] += len(rows)

        verify(
            [
                ("docs/" + row["active"], row["active_sha256"])
                for row in provenance["files"] + provenance["alignment_additions"]
            ],
            {name for name in s.data if name.startswith(CONTRACTS)},
            "active contract",
        )
        verify(
            [(row["project_relative"], row["sha256"]) for row in provenance["tooling"]["files"]],
            {name for name in s.data if name.startswith("tools/design-validation/")}
            | set(DEPLOYMENT_MODULES),
            "tooling",
        )
        verify(
            list(provenance["canonical_pair"].items()),
            {"docs/requirements.md", "docs/design.md"},
            "canonical pair",
        )

    def run(self):
        for name, fn in [
            ("structures", self.structures),
            ("provenance", self.provenance),
            ("fixtures", self.fixtures),
            ("catalogs", self.catalogs),
            ("navigation", self.navigation),
            ("quality-definitions", self.quality_definitions),
            ("predicates", self.predicates),
        ]:
            self.run_step(name, fn)
        suite_names = {row["name"] for row in self.suites}
        for finding in self.snapshot.json["docs/reports/design-closure-2026-11-25/coverage.json"][
            "signoff_findings"
        ]:
            self.check(
                set(finding["static_suites"]) <= suite_names,
                "Sign-off refers to unexecuted suite: " + finding["id"],
            )
        self.snapshot.unchanged()
        hashes = self.snapshot.hashes()
        digest = hashlib.sha256(
            json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return {
            "schema_version": 1,
            "status": "pass" if not self.errors else "fail",
            "evidence_boundary": "Static structure, schema and synthetic predicates only. Runtime and quality acceptance remain not-run.",
            "input_manifest_sha256": digest,
            "inputs": hashes,
            "environment": {
                "python": sys.version.split()[0],
                "locked_installed_packages": getattr(self, "environment_packages", {}),
                "dependencies": {
                    n: importlib.metadata.version(n)
                    for n in (
                        "jsonschema",
                        "openapi-spec-validator",
                        "PyYAML",
                        "referencing",
                        "jsonschema-path",
                    )
                },
            },
            "counts": dict(sorted(self.counts.items())),
            "suites": self.suites,
            "fixture_coverage": getattr(self, "coverage", {}),
            "errors": self.errors,
            "unavailable_evidence": [
                "Historical shared-diagnosis-0.1.0.zip comparator is excluded from the active package; no baseline quality comparison was executed."
            ],
        }
