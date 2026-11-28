"""Validate inventory coverage against independently compiled custody policy."""

from ._common import require, strings
from ._policy import CLASS_POLICY, COMPONENT_CLASSES, LOCATIONS


def inspect_inventory(request):
    def valid(condition):
        require(condition, "INVENTORY", "inventory")

    def rows(value, fields, key):
        valid(isinstance(value, list))
        result = {}
        for row in value:
            valid(isinstance(row, dict) and set(row) == fields)
            valid(isinstance(row[key], str) and row[key] not in result)
            result[row[key]] = row
        return result

    catalog = request["catalog"]
    valid(
        isinstance(catalog, dict)
        and set(catalog)
        == {
            "schema_version",
            "status",
            "boundaries",
            "locations",
            "private_environment_roots",
            "dev_data_policy",
            "information_classes",
            "component_coverage",
        }
    )
    valid(type(catalog["schema_version"]) is int and catalog["schema_version"] == 2)
    valid(catalog["status"] == "design-only")
    boundaries = rows(catalog["boundaries"], {"id", "responsibility"}, "id")
    valid(set(boundaries) == set(LOCATIONS.values()))
    valid(
        all(
            isinstance(row["responsibility"], str) and row["responsibility"].strip()
            for row in boundaries.values()
        )
    )
    valid(catalog["locations"] == LOCATIONS)
    valid(catalog["private_environment_roots"] == {"dev": "clusters/dev", "prod": "clusters/prod"})
    valid(
        catalog["dev_data_policy"]
        == "synthetic-by-default; reviewed real-data imports; no content-based real-customer classifier"
    )
    valid(
        strings(request["component_ids"])
        and set(request["component_ids"]) == set(COMPONENT_CLASSES)
    )
    valid(strings(request["acceptance_ids"]))
    gates = set(request["acceptance_ids"])
    classes = rows(
        catalog["information_classes"],
        {
            "id",
            "authoritative_owner",
            "allowed_locations",
            "prohibited_locations",
            "permitted_git_form",
            "environment_scope",
            "acceptance_ids",
            "contract_ref",
            "contents",
        },
        "id",
    )
    valid(set(classes) == set(CLASS_POLICY))
    for name, row in classes.items():
        for field in ("authoritative_owner", "contents"):
            valid(isinstance(row[field], str) and bool(row[field].strip()))
        for field, expected in CLASS_POLICY[name].items():
            if isinstance(expected, list):
                valid(
                    strings(row[field], nonempty=bool(expected))
                    and set(row[field]) == set(expected)
                )
            else:
                valid(row[field] == expected)
        valid(set(row["acceptance_ids"]) <= gates)
    coverage = rows(
        catalog["component_coverage"], {"component_id", "information_class_ids"}, "component_id"
    )
    valid(set(coverage) == set(COMPONENT_CLASSES))
    for name, row in coverage.items():
        valid(
            strings(row["information_class_ids"])
            and set(row["information_class_ids"]) == set(COMPONENT_CLASSES[name])
        )
