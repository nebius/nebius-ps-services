"""Fixed Vec4 successor of the immutable enrollment-guarded budget functions.

Exact, counted substitutions retain the historical locking, replay and enrollment
guards. They are source composition, never a choice between old and new requests.
"""

from .enrollment_migration import BUDGET_FUNCTIONS as PREDECESSOR_FUNCTIONS


def _replace(body, before, after, count=1):
    if body.count(before) != count:
        raise ValueError("domain_model_call_source_delta")
    return body.replace(before, after)


def _lock(body):
    for subject, marker in (
        ("allocation", " SELECT * INTO project"),
        ("project", " SELECT * INTO target"),
        ("ancestor", " END LOOP;"),
    ):
        # target is reread twice; insert only at the first read.
        check = f" IF {subject}.model_calls_limit IS NULL THEN RAISE EXCEPTION 'domain_model_calls_unavailable'; END IF;\n"
        if subject == "project":
            before = " IF NOT FOUND THEN RAISE EXCEPTION 'domain_budget_project'; END IF;\n"
            body = _replace(body, before, before + check)
        else:
            body = _replace(body, marker, check + marker)
    return body


def _immutable(body):
    for counter, count in (("partitioned", 4), ("held", 2), ("children", 2)):
        before = f"'cost_microunits_{counter}'"
        body = _replace(body, before, before + f",'model_calls_{counter}'", count)
    for counter, count in (("partitioned", 2), ("children", 1)):
        before = f"OR NEW.cost_microunits_{counter}<OLD.cost_microunits_{counter}"
        extra = (
            f" OR NEW.model_calls_{counter}<OLD.model_calls_{counter}"
            f" OR (NEW.model_calls_{counter} IS NULL) IS DISTINCT FROM (OLD.model_calls_{counter} IS NULL)"
        )
        if counter == "children":
            extra += (
                " OR NEW.model_calls_held<OLD.model_calls_held"
                " OR (NEW.model_calls_held IS NULL) IS DISTINCT FROM (OLD.model_calls_held IS NULL)"
            )
        body = _replace(body, before, before + extra, count)
    return body


def _partition(body):
    body = _replace(
        body,
        "OR NEW.cost_microunits_partitioned<>0",
        "OR NEW.cost_microunits_partitioned<>0 OR NEW.model_calls_limit IS NULL OR NEW.model_calls_partitioned IS DISTINCT FROM 0",
        2,
    )
    body = _replace(
        body,
        "OR NEW.cost_microunits_children<>0",
        "OR NEW.cost_microunits_children<>0 OR NEW.model_calls_limit IS NULL OR NEW.model_calls_held IS DISTINCT FROM 0 OR NEW.model_calls_children IS DISTINCT FROM 0",
    )
    body = _replace(
        body,
        "IF NOT FOUND OR allocation.closed",
        "IF NOT FOUND OR allocation.model_calls_limit IS NULL OR allocation.closed",
    )
    body = _replace(
        body,
        "PERFORM 1 FROM aep.budget_projects WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id FOR UPDATE;",
        "PERFORM 1 FROM aep.budget_projects WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND model_calls_limit IS NOT NULL FOR UPDATE;",
    )
    for counter, count in (("partitioned", 2), ("children", 1)):
        before = f"cost_microunits_{counter}=cost_microunits_{counter}+NEW.cost_microunits_limit"
        body = _replace(
            body,
            before,
            before + f",model_calls_{counter}=model_calls_{counter}+NEW.model_calls_limit",
            count,
        )
    return body


def _reserve(body):
    for before, after in (
        ("cost_amount bigint;", "cost_amount bigint; model_amount bigint;"),
        (
            "ARRAY['cost_microunits','tokens','tool_calls']",
            "ARRAY['cost_microunits','model_calls','tokens','tool_calls']",
        ),
        (
            "ARRAY['tokens','tool_calls','cost_microunits']",
            "ARRAY['tokens','tool_calls','model_calls','cost_microunits']",
        ),
        (
            " IF token_amount=0 AND call_amount=0 AND cost_amount=0",
            " model_amount:=(request#>>'{amounts,model_calls}')::bigint;\n IF token_amount=0 AND call_amount=0 AND cost_amount=0 AND model_amount=0",
        ),
        (
            "cost_microunits_held=cost_microunits_held+cost_amount",
            "cost_microunits_held=cost_microunits_held+cost_amount,model_calls_held=model_calls_held+model_amount",
        ),
    ):
        body = _replace(body, before, after)
    return body


FUNCTIONS = {
    name: (*PREDECESSOR_FUNCTIONS[name][:-1], change(PREDECESSOR_FUNCTIONS[name][-1]))
    for name, change in (
        ("budget_lock", _lock),
        ("budget_immutable", _immutable),
        ("budget_partition", _partition),
        ("budget_reserve", _reserve),
    )
}
