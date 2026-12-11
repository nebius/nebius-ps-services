"""Auditable delivery accounting; structural coverage never awards acceptance."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict

from jsonschema import Draft202012Validator

from .delivery_units import document_units
from .snapshot import InvalidInput, markdown_prose, markdown_sections, pointer

MAP = "docs/contracts/delivery-map.json"
REPORT = "docs/development/delivery-map.md"
SCHEMA = "docs/contracts/schemas/delivery-map.schema.json"
PROGRAM = "docs/planning/recovered-program.json"
PROGRAM_SHA256 = "4233837d119e16687c10eadb0221c5bfd77f0a1b01091e4a79efda06eee30f85"
SOURCE_ITEMS = "docs/contracts/design-extractions/b6ed575d6bf760ccf2f2a54c5ac0dd2ed4a9aedfe71bf9be65acda13a52c756c/source-items.json"
DERIVED = {
    MAP,
    REPORT,
    "docs/reports/design-closure-2026-11-25/provenance.json",
}
MISSING = {f"SLICE-{i:03d}" for i in (1, 2, 3, 4, 5, 9, 10, 11, 12, 20)}


def digest(value):
    """Hash portable JSON values, independent of presentation whitespace."""
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode("utf-8")
    ).hexdigest()


def document_binding(name, data):
    """Commit to the complete ordered unit inventory without copying every leaf.

    Three derived documents are bound by the enclosing validation result to
    avoid self-hashing cycles. They receive no implicit semantic or runtime credit.
    """
    if name in DERIVED:
        return {
            "binding": "validation-snapshot",
            "sha256": None,
            "unit_count": None,
            "unit_manifest_sha256": None,
        }
    units = document_units(name, data)
    return {
        "binding": "frozen",
        "sha256": hashlib.sha256(data).hexdigest(),
        "unit_count": len(units),
        "unit_manifest_sha256": digest(units),
    }


def original_index(program):
    """Keep absent original definitions absent, independent of later contributions."""
    result = {}
    for row in program["slices"]:
        result[row["id"]] = {"definition_status": "recovered", "definition": row}
    for row in program["historical_completions"]:
        result[row["id"]] = {
            "definition_status": "unavailable",
            "definition": None,
            "historical_completion": row,
        }
    return dict(sorted(result.items()))


def source_criteria(program):
    """Preserve every retained source-to-criterion edge, including broad edges."""
    result = defaultdict(set)
    for identity, row in program["criteria"].items():
        for source in row["sources"]:
            result[source["path"]].add(identity)
    return {name: sorted(ids) for name, ids in result.items()}


def current_obligations(snapshot, program):
    """Exact current identities, source locations, definitions and ownership joins."""
    result = defaultdict(dict)
    primary = defaultdict(list)
    for row in program["slices"]:
        for criterion in row["criteria"]:
            primary[criterion].append(row["id"])

    def add(kind, identity, source, locator, value, first_packages=(), legacy=None):
        if identity in result[kind]:
            raise InvalidInput(f"Duplicate delivery identity: {kind}:{identity}")
        old = program["criteria"].get(legacy or identity, {}).get("direct_definition")
        result[kind][identity] = {
            "source": source,
            "locator": locator,
            "definition_sha256": digest(value),
            "first_packages": sorted(first_packages),
            "original_primary_slices": sorted(primary.get(legacy or identity, [])),
            "original_definition_relation": (
                "unchanged"
                if old and old["definition"] == value
                else "changed"
                if old
                else "no-retained-direct-definition"
            ),
        }

    for kind, name, prefix in (
        ("requirements", "requirements", "REQ"),
        ("features", "design", "FEAT"),
    ):
        source = f"docs/{name}.md"
        text = snapshot.documents[source].decode()
        lines = text.splitlines(keepends=True)
        for section in markdown_sections(text):
            title = lines[section["line_start"] - 1]
            match = re.match(r"^### (" + prefix + r"-\d{3}):", title)
            if match:
                body = "".join(lines[section["line_start"] - 1 : section["line_end"]])
                add(kind, match[1], source, "#" + section["anchor"], body)

    impl = snapshot.json["docs/contracts/implementation.json"]
    first = defaultdict(list)
    for index, package in enumerate(impl["packages"]):
        source = "docs/contracts/implementation.json"
        add("packages", package["id"], source, f"/packages/{index}", package)
        for identity in package["conformance_obligations"]:
            first[identity].append(package["id"])
        for offset, check in enumerate(package["completion_checks"]):
            add(
                "checks",
                check["id"],
                source,
                f"/packages/{index}/completion_checks/{offset}",
                check,
                [package["id"]],
            )
    for kind, filename, key in (
        ("acceptance", "acceptance", "tests"),
        ("gates", "compatibility", "gates"),
        ("readiness", "design-readiness", "qualification_inputs"),
        ("protocols", "protocols", "protocols"),
    ):
        source = f"docs/contracts/{filename}.json"
        for index, row in enumerate(snapshot.json[source][key]):
            owners = (
                first[row["id"]]
                if kind == "acceptance"
                else ([row["delivery_package"]] if "delivery_package" in row else [])
            )
            add(kind, row["id"], source, f"/{key}/{index}", row, owners)
    source = "docs/contracts/schemas/domain.schema.json"
    for identity, definition in snapshot.json[source]["$defs"].items():
        add(
            "definitions",
            identity,
            source,
            "/$defs/" + identity.replace("~", "~0").replace("/", "~1"),
            definition,
            legacy="SchemaDefinition:" + identity,
        )
    source = "docs/contracts/openapi.json"
    for path, item in snapshot.json[source]["paths"].items():
        for method, operation in item.items():
            if isinstance(operation, dict) and "operationId" in operation:
                add(
                    "operations",
                    operation["operationId"],
                    source,
                    "/paths/" + path.replace("~", "~0").replace("/", "~1") + "/" + method,
                    operation,
                    legacy="AccessOperation:" + operation["operationId"],
                )
    # Runtime fixture plans remain specifications. Their full bytes are also
    # covered by each document's structural-unit commitment.
    from .validation import fixture_inventory

    for source, groups in fixture_inventory(snapshot).items():
        for locator, group in groups.items():
            definitions = {
                row.get("name", row.get("id")): (index, row)
                for index, row in enumerate(pointer(snapshot.json[source], locator))
            }
            for identity in group["case_ids"]:
                key = source + "#" + locator + ":" + identity
                index, definition = definitions[identity]
                add("fixture_cases", key, source, locator + "/" + str(index), definition)
    return {kind: dict(sorted(rows.items())) for kind, rows in sorted(result.items())}


def phase_index(program):
    result = [
        {
            "id": "Phase-0",
            "depends_on": [],
            "slice_ids": [],
            "exit_criteria": [],
            "boundary": "operator-supplied prerequisite outside product implementation",
        }
    ]
    for phase in program["phases"]:
        ids = [row["id"] for row in program["slices"] if row["phase"] == phase["id"]]
        ids += [
            row["id"] for row in program["historical_completions"] if row["phase"] == phase["id"]
        ]
        result.append(
            {
                **phase,
                "slice_ids": sorted(ids),
                "boundary": "recorded planning dependency; acceptance not reverified",
            }
        )
    return result


def coverage_summary(mapping):
    sources = mapping["sources"]
    routes = mapping.get("unit_routes", {})
    return {
        "documents": len(sources),
        "frozen_structural_units": sum(row["unit_count"] or 0 for row in sources.values()),
        "snapshot_bound_documents": sum(
            row["binding"] == "validation-snapshot" for row in sources.values()
        ),
        "original_slices": len(mapping["slices"]),
        "recovered_slice_definitions": sum(
            row["definition_status"] == "recovered" for row in mapping["slices"].values()
        ),
        "missing_slice_definitions": sum(
            row["definition_status"] == "unavailable" for row in mapping["slices"].values()
        ),
        "current_catalogs": {kind: len(rows) for kind, rows in mapping["current"].items()},
        "source_roles": dict(sorted(Counter(row["role"] for row in sources.values()).items())),
        "open_gaps": len(mapping["gaps"]),
        "inventory_status": "complete",
        "semantic_status": "document-and-catalog-routing-with-open-gaps"
        if mapping["gaps"]
        else "mapped",
        "product_acceptance": "not-reverified",
        "new_full_slice_credit": 0,
        "unit_routed_documents": len(routes),
        "unit_routed_structural_units": sum(sources[name]["unit_count"] or 0 for name in routes),
        "unresolved_unit_routes": sum(
            row["disposition"] == "unresolved" for doc in routes.values() for row in doc["routes"]
        ),
    }


def route_unit_counts(units, routes):
    """Resolve exact structural prefixes in linear work per locator depth.

    JSON/CSV selectors use pointer token boundaries. Markdown selectors use
    complete heading anchors ending in slash, or an exact block locator. Empty
    selectors match only a scalar root, never an implicit catch-all document.
    """
    selectors = [row["selector"] for row in routes]
    if len(selectors) != len(set(selectors)):
        raise InvalidInput("Duplicate structural route selector")
    lookup = {selector: index for index, selector in enumerate(selectors)}
    counts = [0] * len(routes)
    missing = []
    for unit in units:
        locator = unit["locator"]
        candidates = [locator]
        if locator.startswith("#"):
            candidates.append(locator.rpartition("/")[0] + "/")
        elif locator.startswith("/"):
            parts = locator.split("/")
            candidates.extend("/".join(parts[:end]) for end in range(len(parts) - 1, 1, -1))
        match = next((lookup[value] for value in candidates if value in lookup), None)
        if match is None:
            missing.append(locator)
        else:
            counts[match] += 1
    return counts, missing


def validate_unit_routes(snapshot, mapping, check):
    catalogs = mapping["current"]
    known_criteria = set(snapshot.json[PROGRAM]["criteria"])
    known_criteria.update(identity for rows in catalogs.values() for identity in rows)
    known_criteria.update("SchemaDefinition:" + identity for identity in catalogs["definitions"])
    known_criteria.update("AccessOperation:" + identity for identity in catalogs["operations"])
    gap_ids = {row["id"] for row in mapping["gaps"]}
    for name, document in mapping.get("unit_routes", {}).items():
        check(
            name in snapshot.documents and name in mapping["sources"],
            "Unit route source missing: " + name,
        )
        if name not in snapshot.documents or name not in mapping["sources"]:
            continue
        check(
            document["source_sha256"] == hashlib.sha256(snapshot.documents[name]).hexdigest(),
            "Unit route source changed: " + name,
        )
        routes = document["routes"]
        units = document_units(name, snapshot.documents[name])
        counts, missing = route_unit_counts(units, routes)
        check(not missing, "Unrouted structural units: " + name + ": " + repr(missing[:3]))
        check(all(counts), "Unused structural route selector: " + name)
        for row in routes:
            for field in ("requirements", "features", "checks", "packages", "gates"):
                check(
                    set(row.get(field, [])) <= set(catalogs[field]),
                    "Unknown unit route " + field + ": " + name,
                )
            check(set(row["criteria"]) <= known_criteria, "Unknown unit route criterion: " + name)
            check(row["gap"] is None or row["gap"] in gap_ids, "Unknown unit route gap: " + name)
            check(
                row["disposition"] != "unresolved" or row["gap"] in gap_ids,
                "Unresolved unit route lacks gap: " + name,
            )
            if row["disposition"] not in {
                "contract-metadata",
                "historical-evidence",
                "navigation",
                "unresolved",
            }:
                check(
                    any(row[field] for field in ("requirements", "features", "criteria", "checks")),
                    "Unit route lacks an ownership target: " + name,
                )
    for name, row in mapping["sources"].items():
        check(
            row["semantic_status"] != "mapped-at-unit-scope"
            or name in mapping.get("unit_routes", {}),
            "Unit-mapped document has no routes: " + name,
        )


def validate_requirement_joins(snapshot, mapping, check):
    """Check readiness-domain ownership without promoting it to clause equivalence."""
    if "requirement_owner_joins" not in mapping:
        return  # Shape validation requires this field in the maintained real map.
    joins = mapping["requirement_owner_joins"]
    identities = [row["requirement"] for row in joins]
    check(
        len(identities) == len(set(identities))
        and set(identities) == set(mapping["current"]["requirements"]),
        "Requirement readiness-domain join inventory differs",
    )
    readiness = snapshot.json["docs/contracts/design-readiness.json"]
    gates = {row["id"]: row for row in snapshot.json["docs/contracts/compatibility.json"]["gates"]}
    checks = {
        row["id"]: row
        for package in snapshot.json["docs/contracts/implementation.json"]["packages"]
        for row in package["completion_checks"]
    }
    acceptance_rows = {
        row["id"]: row for row in snapshot.json["docs/contracts/acceptance.json"]["tests"]
    }
    text = snapshot.documents["docs/requirements.md"].decode()
    lines = text.splitlines(keepends=True)
    prose = markdown_prose(text).splitlines(keepends=True)
    canonical = {}
    for section in markdown_sections(text):
        identity = re.match(r"^### (REQ-\d{3}):", lines[section["line_start"] - 1])
        if identity:
            body = "".join(prose[section["line_start"] - 1 : section["line_end"]])
            references = re.findall(r"(?<![!\\])\[owning reference\]\(([^)]+)\)", body)
            check(
                len(references) == 1,
                "Canonical requirement owning reference differs: " + identity[1],
            )
            if len(references) == 1:
                canonical[identity[1]] = snapshot.resolve("docs/requirements.md", references[0])[0]
    for row in joins:
        check(
            row["feature"] == row["requirement"].replace("REQ-", "FEAT-")
            and row["feature"] in mapping["current"]["features"],
            "Requirement/feature join differs",
        )
        check(row["contract"] in snapshot.documents, "Requirement owning contract missing")
        check(
            row["contract"] == canonical.get(row["requirement"]),
            "Requirement canonical contract association differs: " + row["requirement"],
        )
        scopes = [pointer(readiness, selector) for selector in row["scope_selectors"]]
        check(
            all(
                snapshot.resolve("docs/contracts/design-readiness.json", scope["contract"])[0]
                == row["contract"]
                for scope in scopes
            ),
            "Requirement readiness contract association differs: " + row["requirement"],
        )
        check(
            bool(scopes) and set(row["packages"]) == {s["delivery_package"] for s in scopes},
            "Requirement readiness package join differs: " + row["requirement"],
        )
        expected_gates = {gate for scope in scopes for gate in scope["gates"]}
        check(
            set(row["gates"]) == expected_gates,
            "Requirement readiness gate join differs: " + row["requirement"],
        )
        gate_acceptance = {
            identity for gate in expected_gates for identity in gates[gate]["acceptance_ids"]
        }
        check(
            set(row["gate_acceptance"]) == gate_acceptance,
            "Requirement declared gate acceptance differs: " + row["requirement"],
        )
        supplemental = set(row["source_acceptance"])
        check(
            supplemental <= set(acceptance_rows) and not (supplemental & gate_acceptance),
            "Requirement supplemental source acceptance differs: " + row["requirement"],
        )
        for identity in supplemental & set(acceptance_rows):
            target, _ = snapshot.resolve(
                "docs/contracts/acceptance.json", acceptance_rows[identity]["contract"]
            )
            check(
                target == row["contract"],
                "Supplemental acceptance owning contract differs: " + identity,
            )
        acceptance = gate_acceptance | supplemental
        check(
            set(row["acceptance"]) == acceptance,
            "Requirement gate acceptance join differs: " + row["requirement"],
        )
        expected_checks = {
            identity
            for identity, definition in checks.items()
            if set(definition.get("acceptance_ids", [])) & acceptance
        }
        check(
            set(row["checks"]) == expected_checks,
            "Requirement scoped-check association differs: " + row["requirement"],
        )


def render_report(mapping):
    """Human view of the same map; never independently maintained acceptance."""
    summary = mapping["summary"]
    lines = [
        "# Design and delivery map",
        "",
        "This map accounts for the complete documentation tree and preserves the original 190 slice IDs.",
        "It records current ownership and evidence limits; it does not certify complete implementation.",
        "The [machine map](../contracts/delivery-map.json) contains every source binding and relationship.",
        "The [recovered projection](../planning/recovered-program.json) retains original criteria and dependencies.",
        "",
        "## Coverage and proof boundaries",
        "",
        f"- Documents: **{summary['documents']}**, with **{summary['frozen_structural_units']:,}** frozen structural units.",
        f"- Derived documents bound by the enclosing validation result: **{summary['snapshot_bound_documents']}**.",
        "- Original slices: **190**; recovered definitions: **180**; unavailable definitions: **10**.",
        "- Component evidence: **84** native contributions plus **1** separately unallocated delivered commit.",
        "- New full-slice acceptance credit from this map: **0**. Current product acceptance is **not reverified**.",
        f"- Open accounting and qualification gaps: **{summary['open_gaps']}**; see their owners and actions below.",
        f"- Reviewed structural routing: **{summary['unit_routed_documents']}** documents / **{summary['unit_routed_structural_units']:,}** units; **{summary['unresolved_unit_routes']}** explicitly unresolved routes.",
        "",
        mapping["basis"]["historical_checkpoint"],
        "",
        "A file's structural units inherit its declared document-scope route unless explicit unit routes refine it. This catches missing or changed",
        "blocks, leaves and rows; it does not prove independent semantic ownership or implementation of every clause.",
        "Current catalog identities retain exact source pointers, definition hashes, first implementation packages",
        "and original final-acceptance slice owners. Reviewed overlays are current relations, not recovered history.",
        "Historical material, research, fixtures and component evidence remain distinct from current authority.",
        "",
        "## Current obligation catalogs",
        "",
        "| Catalog | Items |",
        "| --- | ---: |",
    ]
    lines += [f"| {kind} | {count} |" for kind, count in summary["current_catalogs"].items()]
    lines += [
        "",
        "## Phases and exits",
        "",
        "Phase 0 is an external infrastructure prerequisite. W-08 retains separate 8A candidate and 8B production exits.",
        "Recorded planning order does not authorize or restart the retired workflow engine.",
        "",
        "| Phase | Slices | Recorded predecessor | Exit criteria |",
        "| --- | ---: | --- | ---: |",
    ]
    for phase in mapping["phases"]:
        lines.append(
            f"| {phase['id']} | {len(phase['slice_ids'])} | {', '.join(phase['depends_on']) or 'none'} | {len(phase['exit_criteria'])} |"
        )
    lines += [
        "",
        "## Original slice inventory",
        "",
        "Criteria counts refer to retained original definitions. Component links are candidates unless explicitly",
        "documented; neither kind awards whole-slice credit. Missing definitions have no invented check assignment.",
        "",
        "| Slice | Phase | Original criteria | Recorded dependencies | Component evidence |",
        "| --- | --- | --- | --- | --- |",
    ]
    for identity, row in mapping["slices"].items():
        definition = row["definition"]
        links = [r["id"] for r in mapping["contributions"] if identity in r["candidate_slices"]]
        criteria = (
            (
                ", ".join(definition["criteria"])
                if len(definition["criteria"]) <= 2
                else f"{len(definition['criteria'])} (machine map)"
            )
            if definition
            else "unavailable"
        )
        phase = definition["phase"] if definition else row["historical_completion"]["phase"]
        depends = ", ".join(definition["depends_on"]) or "none" if definition else "unavailable"
        lines.append(
            f"| {identity} | {phase} | {criteria} | {depends} | {', '.join(links) or 'unjoined'} |"
        )
    lines += [
        "",
        "## Requirement and feature coverage",
        "",
        "Every current requirement/feature pair appears below. Document routes and original slice links can be",
        "broad; use the exact catalog pointers and reviewed overlays before allocating an implementation task.",
        "Readiness-domain associations below do not replace each acceptance case's first implementation owner",
        "or establish per-clause completion-check equivalence.",
        "",
        "| Requirement / feature | Source documents | Readiness packages | Gates | Check associations |",
        "| --- | ---: | --- | --- | ---: |",
    ]
    joins = {row["requirement"]: row for row in mapping.get("requirement_owner_joins", [])}
    for identity, row in mapping["current"]["requirements"].items():
        feature = identity.replace("REQ-", "FEAT-")
        documents = [r for r in mapping["sources"].values() if identity in r["requirements"]]
        joined = joins.get(identity, {"packages": [], "gates": [], "checks": []})
        lines.append(
            f"| [{identity}](../requirements.md{row['locator']}) / {feature} | {len(documents)} | {', '.join(joined['packages'])} | {', '.join(joined['gates'])} | {len(joined['checks'])} |"
        )
    lines += [
        "",
        "## Reviewed current overlays",
        "",
        "These additions and refinements retain existing package and acceptance ownership. They do not add slice credit.",
        "",
        "| Group | Checks | Added definitions / operations / fixture cases | Meaning |",
        "| --- | --- | --- | --- |",
    ]
    for row in mapping["overlays"]:
        lines.append(
            f"| {row['id']} | {', '.join(row['checks'])} | {len(row['definitions'])} / {len(row['operations'])} / {len(row['fixture_cases'])} | {row['rationale'].replace('|', '/')} |"
        )
    lines += [
        "",
        "## Component evidence index",
        "",
        "Evidence is tied to the recorded implementation revision. Source, installed-package, local, deployed",
        "and production proof are not interchangeable. The machine map retains remaining obligations and source paths.",
        "",
        "| Contribution | Commit | Relationship | Candidate slices | Guide |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in mapping["contributions"]:
        guide = row["guides"][0] if row["guides"] else None
        link = f"[guide](../{guide.removeprefix('docs/')})" if guide else "unjoined"
        lines.append(
            f"| {row['id']} | `{row['commit'][:12]}` | {row['mapping_basis']} | {', '.join(row['candidate_slices']) or 'unresolved'} | {link} |"
        )
    lines += [
        "",
        "## Complete document inventory",
        "",
        "The machine map binds each file and the complete ordered structural-unit manifest. All paths below are",
        "accounted for, including historical extractions. A review-needed route remains an explicit semantic gap.",
        "",
        "| Document | Authority | Semantic routing | Units |",
        "| --- | --- | --- | ---: |",
    ]
    for name, row in mapping["sources"].items():
        units = row["unit_count"] if row["unit_count"] is not None else "snapshot"
        lines.append(
            f"| [{name.removeprefix('docs/')}](../{name.removeprefix('docs/')}) | {row['authority']} | {row['semantic_status']} | {units} |"
        )
    lines += ["", "## Explicit supersessions", ""]
    for row in mapping["supersessions"]:
        lines += [
            f"- **{row['id']}**: {row['effect']}",
            f"  Original: `{row['original']}`. Current: `{row['current']}`.",
        ]
    lines += ["", "## Open gaps and next actions", ""]
    for row in mapping["gaps"]:
        lines += [
            f"- **{row['id']}** — {row['scope']}",
            f"  Owner: {row['owner']}. Action: {row['action']}",
            f"  Blocked claim: {row['blocked_claim']}",
        ]
    lines += [
        "",
        "## Maintaining the map",
        "",
        "Review changed source intent and clause ownership before refreshing bindings. Preserve historical identities",
        "and evidence revisions; record refinements as current overlays or explicit supersessions. Recompute current",
        "catalogs, document/unit bindings and this human view with the functions in `delivery_coverage.py`.",
        "Publish canonical requirement/design changes through their existing owner, then refresh provenance and run",
        "`make check-design`. Validation rejects omitted files/identities, changed definitions and overstated summary",
        "claims. Passing the accounting check with open gaps is not a claim of semantic or product completion.",
        "",
    ]
    return "\n".join(lines)


def validate_delivery(snapshot, check, counts):
    """Validate maintained relationships and surface gaps without changing status."""
    mapping = snapshot.json[MAP]
    schema = snapshot.json[SCHEMA]
    errors = list(Draft202012Validator(schema).iter_errors(mapping))
    for error in errors:
        check(False, "Delivery map shape: " + error.json_path + ": " + error.message)
    if errors:
        return
    program = snapshot.json[PROGRAM]
    check(
        hashlib.sha256(snapshot.data[PROGRAM]).hexdigest() == PROGRAM_SHA256,
        "Recovered program projection changed",
    )
    check(
        mapping["basis"]["projection_sha256"] == PROGRAM_SHA256
        and mapping["basis"]["original_program_sha256"]
        == program["origin"]["original_program_sha256"],
        "Delivery historical source basis differs",
    )
    check(
        mapping["basis"]["implementation_revision"] == "24398725385f575d02019ee25b779131fe79c90e",
        "Delivery component evidence baseline differs",
    )
    expected_ids = {f"SLICE-{i:03d}" for i in range(1, 191)}
    check(set(mapping["slices"]) == expected_ids, "Delivery map slice identity set differs")
    check(
        mapping["slices"] == original_index(program),
        "Delivery map original slice definitions differ",
    )
    check(mapping["phases"] == phase_index(program), "Delivery map phase boundaries differ")
    check(
        {row["id"] for row in program["historical_completions"]} == MISSING,
        "Missing historical definition set differs",
    )
    check(
        mapping["current"] == current_obligations(snapshot, program),
        "Delivery map current obligation definitions or ownership differ",
    )
    check(
        set(mapping["sources"]) == set(snapshot.documents),
        "Delivery map document inventory differs",
    )
    requirements, features = (
        set(mapping["current"]["requirements"]),
        set(mapping["current"]["features"]),
    )
    packages = set(mapping["current"]["packages"])
    criteria = set(program["criteria"])
    gap_ids = {row["id"] for row in mapping["gaps"]}
    original_sources = source_criteria(program)
    active_authorities = {
        row["source"]
        for kind, catalog in mapping["current"].items()
        if kind != "fixture_cases"
        for row in catalog.values()
    }
    check(len(gap_ids) == len(mapping["gaps"]), "Duplicate delivery gap ID")
    check(
        {"historical-definitions", "semantic-clause-review", "runtime-requalification"} <= gap_ids,
        "Delivery map omits known unresolved evidence gaps",
    )
    for name, row in mapping["sources"].items():
        if name not in snapshot.documents:
            continue
        for field, value in document_binding(name, snapshot.documents[name]).items():
            check(
                row[field] == value,
                "Delivery map stale document/unit binding: " + name + ":" + field,
            )
        check(
            set(row["requirements"]) <= requirements and set(row["features"]) <= features,
            "Unknown delivery document requirement/feature: " + name,
        )
        check(
            set(row["packages"]) <= packages and set(row["slices"]) <= expected_ids,
            "Unknown delivery document package/slice: " + name,
        )
        check(set(row["criteria"]) <= criteria, "Unknown recovered document criterion: " + name)
        check(
            row["criteria"] == original_sources.get(name, []),
            "Retained document criterion edges differ: " + name,
        )
        check(set(row["gaps"]) <= gap_ids, "Unknown document gap: " + name)
        check(
            row["semantic_status"] != "review-needed" or bool(row["gaps"]),
            "Unowned semantic document gap: " + name,
        )
        check(
            row["semantic_status"] != "mapped-at-document-scope"
            or any(
                row[field]
                for field in ("requirements", "features", "packages", "slices", "criteria")
            ),
            "Mapped document has no ownership route: " + name,
        )
        if "/design-extractions/" in name or name == PROGRAM:
            check(
                row["authority"] == "historical",
                "Historical document promoted to current authority: " + name,
            )
        if name in active_authorities or name.startswith("docs/contracts/behavior/"):
            check(
                row["authority"] in {"current", "mixed"},
                "Active document demoted to historical/evidence authority: " + name,
            )
    check(
        len({row["id"] for row in mapping["overlays"]}) == len(mapping["overlays"]),
        "Duplicate current overlay ID",
    )
    for overlay in mapping["overlays"]:
        check(
            set(overlay["requirements"]) <= requirements and set(overlay["features"]) <= features,
            "Unknown overlay requirement/feature: " + overlay["id"],
        )
        for kind in ("checks", "acceptance", "gates", "definitions", "operations", "fixture_cases"):
            check(
                set(overlay[kind]) <= set(mapping["current"][kind]),
                "Unknown overlay " + kind + ": " + overlay["id"],
            )
        check(
            overlay["basis"] == "reviewed-current-relation",
            "Overlay presented as recovered history",
        )
    source_items = json.loads(snapshot.documents[SOURCE_ITEMS])["items"]
    original_operations = {
        row["original_id"] for row in source_items if row["classification"] == "api-operation"
    }
    for kind in ("definitions", "operations"):
        prefix = "SchemaDefinition:" if kind == "definitions" else "AccessOperation:"
        added = {
            identity
            for identity in mapping["current"][kind]
            if (
                prefix + identity not in criteria
                if kind == "definitions"
                else identity not in original_operations
            )
        }
        covered = {identity for row in mapping["overlays"] for identity in row[kind]}
        check(added <= covered, "Current additions lack semantic overlay: " + kind)
    original_fixtures = {
        row["source_path"] + "#" + row["family_locator"] + ":" + row["original_id"]
        for row in source_items
        if row["classification"]
        in {"schema", "http-schema", "synthetic-predicate-or-hybrid", "runtime-plan-not-run"}
    }
    added_fixtures = set(mapping["current"]["fixture_cases"]) - original_fixtures
    check(
        added_fixtures
        <= {identity for row in mapping["overlays"] for identity in row["fixture_cases"]},
        "Current additions lack semantic overlay: fixture_cases",
    )
    supersessions = mapping["supersessions"]
    check(
        len({row["id"] for row in supersessions}) == len(supersessions), "Duplicate supersession ID"
    )
    fixture_edges = [row for row in supersessions if row["kind"] == "fixture"]
    check(
        {row["original"] for row in fixture_edges}
        == original_fixtures - set(mapping["current"]["fixture_cases"])
        and len({row["original"] for row in fixture_edges}) == len(fixture_edges),
        "Removed fixture supersession set differs",
    )
    for row in supersessions:
        check(row["authority"] in snapshot.documents, "Supersession authority source missing")
        if row["kind"] == "fixture":
            check(
                row["current"] in mapping["current"]["fixture_cases"],
                "Supersession fixture target missing",
            )
        else:
            check(
                row["original"] == "D-86" and row["current"] in snapshot.documents,
                "Supersession design decision target missing",
            )
        check(
            row["status"] != "candidate-unverified" or row["gap"] in gap_ids,
            "Unverified supersession lacks explicit gap",
        )
    for prefix, kind in (("REQ", "requirements"), ("FEAT", "features")):
        check(
            {f"{prefix}-011", f"{prefix}-032"}
            <= {identity for row in mapping["overlays"] for identity in row[kind]},
            "Current federation/security relations omitted",
        )
    commits = [row["commit"] for row in mapping["contributions"]]
    check(len(commits) == len(set(commits)), "Duplicate delivery contribution commit")
    check(
        len({row["id"] for row in mapping["contributions"]}) == len(mapping["contributions"]),
        "Duplicate delivery contribution ID",
    )
    check(
        Counter(row["provenance"] for row in mapping["contributions"])
        == {"native": 84, "unallocated": 1},
        "Delivery baseline contribution inventory differs",
    )
    for row in mapping["contributions"]:
        check(row["full_slice_credit"] is False, "Component evidence awarded full slice credit")
        check(set(row["candidate_slices"]) <= expected_ids, "Unknown contribution candidate slice")
        check(
            set(row["candidate_checks"]) <= set(mapping["current"]["checks"]),
            "Unknown contribution candidate completion check",
        )
        check(
            all(path in snapshot.documents for path in row["guides"]), "Missing contribution guide"
        )
    check(
        mapping["summary"] == coverage_summary(mapping),
        "Delivery summary differs or overstates proof",
    )
    validate_unit_routes(snapshot, mapping, check)
    validate_requirement_joins(snapshot, mapping, check)
    check(
        snapshot.documents[REPORT].decode() == render_report(mapping),
        "Delivery human report differs from the machine map",
    )
    counts.update(
        {
            "delivery_documents": len(mapping["sources"]),
            "delivery_original_slices": len(mapping["slices"]),
            "delivery_open_gaps": len(mapping["gaps"]),
            "delivery_structural_units": mapping["summary"]["frozen_structural_units"],
        }
    )
