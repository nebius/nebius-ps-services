"""Independent synthetic binding scenarios; no live assignment authority."""

from copy import deepcopy

PURPOSES = (
    "general",
    "code",
    "investigation",
    "decision",
    "troubleshooting",
    "judging",
    "review",
    "verification",
)


def profile_reference(profile):
    return {key: deepcopy(profile[key]) for key in ("profile_id", "revision", "digest")}


def base(corpus, catalog, helpers=1):
    spec = corpus["binding_specification"]
    models = deepcopy(spec["model_values"])
    scope = deepcopy(spec["context_scope"])
    profiles = {row["profile_id"]: row for row in catalog["profiles"]}
    requested, slots, expected = [], [], {}
    names = ["root", *[f"helper-{i + 1}" for i in range(helpers)], "reviewer", "verifier"]
    for name in names:
        role = "helper" if name.startswith("helper-") else name
        parent = None if role == "root" else "root"
        purpose = {
            "root": "general",
            "helper": "code",
            "reviewer": "review",
            "verifier": "verification",
        }[role]
        definition = deepcopy(corpus["baselines"]["AgentDefinition"])
        definition.update(
            agent_definition_id=f"s21-agent-{name}",
            **{k: scope[k] for k in ("tenant_id", "application_project_id")},
        )
        settings = definition["settings"]
        settings["model_selection"] = deepcopy(models["configured"])
        if role != "root":
            profile = profiles["coding" if role == "helper" else "judge"]
            settings.update(
                profile=profile_reference(profile),
                template_id=profile["template_id"],
                output_contract_id=profile["output_contract_id"],
            )
        attachment = None
        if role == "helper":
            attachment = deepcopy(corpus["baselines"]["WorkspaceAgentAttachment"])
            attachment.update(
                **scope,
                attachment_id=f"s21-attachment-{name}",
                agent_definition_id=definition["agent_definition_id"],
                agent_revision=1,
            )
        slots.append(
            dict(
                slot_id=name,
                role=role,
                parent_slot_id=parent,
                definition=definition,
                attachment=attachment,
                override_allowed=True,
            )
        )
        selection = deepcopy(models["explicit" if role == "helper" else "parent"])
        requested.append(
            dict(
                slot_id=name,
                role=role,
                parent_slot_id=parent,
                agent_definition_id=definition["agent_definition_id"],
                agent_revision=1,
                purpose=purpose,
                selection=selection,
            )
        )
        expected[name] = ("explicit", deepcopy(selection))
    result = dict(
        requested=requested,
        slots=slots,
        scope=scope,
        defaults={purpose: deepcopy(models["default"]) for purpose in PURPOSES},
        eligible=[(purpose, deepcopy(model)) for purpose in PURPOSES for model in models.values()],
        expected=expected,
        models=models,
        errors=None,
        after_context=None,
        after_result=None,
    )
    helper_closure(result)
    return result


def helper_closure(case):
    for parent in case["slots"]:
        parent["definition"]["settings"]["helpers"] = [
            dict(
                slot_id=row["slot_id"],
                agent_definition_id=row["definition"]["agent_definition_id"],
                agent_revision=row["definition"]["revision"],
                model_selection=None,
                safeguards=deepcopy(row["definition"]["settings"]["safeguards"]),
                max_model_calls=1,
                max_cost_microunits=1,
            )
            for row in case["slots"]
            if row["role"] == "helper" and row["parent_slot_id"] == parent["slot_id"]
        ]


def scenario(index, corpus, catalog):
    case = base(
        corpus, catalog, 0 if index == 133 else 6 if index == 134 else 7 if index == 136 else 1
    )
    requested, slots = case["requested"], case["slots"]
    models = case["models"]
    focus = next((row for row in requested if row["slot_id"] == "helper-1"), None)
    trusted = next((row for row in slots if row["slot_id"] == "helper-1"), None)

    def deny(*codes):
        case["errors"] = set(codes)

    def remove_tiers(count):
        if count >= 1:
            focus["selection"] = None
        if count >= 2:
            trusted["definition"]["settings"]["model_selection"] = None
        if count >= 3:
            case["defaults"][focus["purpose"]] = None

    def choose(source, model):
        case["expected"]["helper-1"] = source, deepcopy(model)

    if index in (122, 125, 133, 134, 191, 271):
        pass
    elif index in (123, 124):
        # Keep the settings template/output pair canonical while making its
        # profile inconsistent. This isolates the catalog identity join.
        settings = trusted["definition"]["settings"]
        profile = next(row for row in catalog["profiles"] if row["profile_id"] == "judge")
        if index == 123:
            settings["profile"] = profile_reference(profile)
        else:
            settings.update(template_id="judge", output_contract_id="judge-task-result")
        deny("identity")
    elif index == 135:
        case["requested"] = requested[:1] + requested[-2:-1]
        case["slots"] = slots[:1] + slots[-2:-1]
        slots[0]["definition"]["settings"]["helpers"] = []
        deny("graph")
    elif index == 136:
        assert (
            corpus["nested_fixture_provenance"]["kind"]
            == "synthetic_separately_admitted_onward_policy"
        )
        for rows in (requested, slots):
            next(row for row in rows if row["slot_id"] == "helper-7")["parent_slot_id"] = "helper-6"
        helper_closure(case)
        deny("graph")
    elif index == 137:
        requested.append(deepcopy(focus))
        deny("graph")
    elif index in (138, 140, 142):
        removed = {138: "root", 140: "reviewer", 142: "verifier"}[index]
        case["requested"] = [row for row in requested if row["slot_id"] != removed]
        case["slots"] = [row for row in slots if row["slot_id"] != removed]
        deny("graph")
    elif index in (139, 141, 143):
        role = {139: "root", 141: "reviewer", 143: "verifier"}[index]
        original = next(row for row in requested if row["role"] == role)
        original_trusted = next(row for row in slots if row["role"] == role)
        extra, extra_trusted = deepcopy(original), deepcopy(original_trusted)
        extra.update(slot_id=f"second-{role}", agent_definition_id=f"s21-second-{role}")
        extra_trusted["slot_id"] = extra["slot_id"]
        extra_trusted["definition"]["agent_definition_id"] = extra["agent_definition_id"]
        requested.append(extra)
        slots.append(extra_trusted)
        deny("graph")
    elif 144 <= index <= 147:
        name = "root" if index == 144 else "helper-1"
        parent = {144: "helper-1", 145: None, 146: "missing-parent", 147: "helper-1"}[index]
        for rows in (requested, slots):
            next(row for row in rows if row["slot_id"] == name)["parent_slot_id"] = parent
        deny("graph")
    elif 148 <= index <= 151:
        case = base(corpus, catalog, 2)
        requested, slots = case["requested"], case["slots"]
        for rows in (requested, slots):
            next(row for row in rows if row["slot_id"] == "helper-2")["parent_slot_id"] = "helper-1"
            if index == 148:
                next(row for row in rows if row["slot_id"] == "helper-1")["parent_slot_id"] = (
                    "helper-2"
                )
        helper_closure(case)
        if index == 148:
            case["errors"] = {"graph"}
        else:
            assert (
                corpus["nested_fixture_provenance"]["kind"]
                == "synthetic_separately_admitted_onward_policy"
            )
            requested[2]["selection"] = None
            slots[2]["definition"]["settings"]["model_selection"] = None
            case["defaults"]["code"] = None
            case["expected"]["helper-2"] = ("parent", deepcopy(models["explicit"]))
            order = (
                list(range(5))
                if index == 149
                else list(reversed(range(5)))
                if index == 150
                else [2, 3, 1, 4, 0]
            )
            case["requested"] = [requested[i] for i in order]
    elif index == 152:
        case = base(corpus, catalog, 2)
        case["requested"][2]["selection"] = deepcopy(models["configured"])
        case["expected"]["helper-2"] = ("explicit", deepcopy(models["configured"]))
    elif 153 <= index <= 159:
        if index == 153:
            focus["slot_id"] = "unpermitted"
        elif index == 154:
            requested.remove(focus)
        elif index == 155:
            slots.append(deepcopy(trusted))
        else:
            focus[
                {
                    156: "agent_definition_id",
                    157: "agent_revision",
                    158: "role",
                    159: "parent_slot_id",
                }[index]
            ] = {156: "foreign-agent", 157: 2, 158: "root", 159: "reviewer"}[index]
        deny("identity")
    elif index in (160, 161):
        slots[0]["definition"]["tenant_id" if index == 160 else "application_project_id"] = (
            "foreign-scope"
        )
        deny("scope")
    elif 162 <= index <= 168:
        definition = trusted["definition"]
        if index <= 165:
            definition["state"] = {162: "draft", 163: "validated", 164: "disabled", 165: "blocked"}[
                index
            ]
        elif index <= 167:
            definition["active_revision"] = None if index == 166 else 2
        else:
            definition["blocking_codes"] = ["MODEL_CONFIGURATION_UNAVAILABLE"]
        deny("inactive", "identity") if index in (166, 167) else deny("inactive")
    elif 169 <= index <= 175:
        field = {
            169: "tenant_id",
            170: "application_project_id",
            171: "cloud_workspace_id",
            172: "agent_definition_id",
            173: "agent_revision",
            174: "state",
            175: "state",
        }[index]
        trusted["attachment"][field] = (
            2
            if index == 173
            else "detached"
            if index == 174
            else "blocked"
            if index == 175
            else "foreign"
        )
        deny("scope" if index <= 171 else "identity" if index <= 173 else "inactive")
    elif 176 <= index <= 178:
        target = (
            focus
            if index == 176
            else next(
                row
                for row in requested
                if row["role"] == ("reviewer" if index == 177 else "verifier")
            )
        )
        target["purpose"] = "general" if index == 176 else "judging"
        deny("purpose") if index == 176 else deny("schema", "purpose")
    elif 179 <= index <= 188:
        profile_id = corpus["vectors"][index]["vector"]
        purpose = corpus["binding_specification"]["purpose_map"][profile_id]
        settings = trusted["definition"]["settings"]
        if profile_id == "custom":
            settings.update(
                template_id="managed-agent", output_contract_id="task-result", profile=None
            )
        else:
            profile = next(row for row in catalog["profiles"] if row["profile_id"] == profile_id)
            settings.update(
                template_id=profile["template_id"],
                output_contract_id=profile["output_contract_id"],
                profile=profile_reference(profile),
            )
        focus["purpose"] = purpose
        focus["selection"] = None
        settings["model_selection"] = None
        # Other defaults differ, so choosing a wrong purpose cannot pass by value.
        case["defaults"] = {p: deepcopy(models["configured"]) for p in PURPOSES}
        case["defaults"][purpose] = deepcopy(models["default"])
        choose("purpose_default", models["default"])
    elif index == 189:
        trusted["override_allowed"] = False
        deny("override")
    elif index == 190:
        judge = next(row for row in catalog["profiles"] if row["profile_id"] == "judge")
        trusted["definition"]["settings"].update(
            template_id=judge["template_id"],
            output_contract_id=judge["output_contract_id"],
            profile=profile_reference(judge),
        )
        focus["purpose"] = "judging"
        reviewer = next(row for row in requested if row["role"] == "reviewer")
        reviewer["agent_definition_id"] = trusted["definition"]["agent_definition_id"]
        reviewer["agent_revision"] = trusted["definition"]["revision"]
        deny("identity")
    elif index in (192, 193, 194):
        remove_tiers(index - 191)
        source, model = {
            192: ("configured", "configured"),
            193: ("purpose_default", "default"),
            194: ("parent", "parent"),
        }[index]
        choose(source, models[model])
    elif index == 195:
        requested[0]["selection"] = None
        slots[0]["definition"]["settings"]["model_selection"] = None
        case["defaults"]["general"] = None
        deny("selection")
    elif index == 196:
        focus["selection"] = {"configuration_id": "s21-incomplete"}
        deny("schema", "selection")
    elif 197 <= index <= 200:
        remove_tiers(index - 197)
        model = models[{197: "explicit", 198: "configured", 199: "default", 200: "parent"}[index]]
        case["eligible"] = [(p, m) for p, m in case["eligible"] if not (p == "code" and m == model)]
        deny("eligibility")
    elif 201 <= index <= 203:
        focus["selection"] = deepcopy(models["rich"])
        if index == 201:
            focus["selection"]["settings"]["temperature"] = 0.75
        elif index == 202:
            focus["selection"]["caching"]["option_id"] = "s21-other-cache"
        else:
            focus["selection"]["settings_capability_digest"] = "f" * 64
        deny("eligibility")
    elif index == 204:
        focus["selection"] = deepcopy(models["rich"])
        choose("explicit", models["rich"])
    elif index == 205:
        remove_tiers(1)
        slots[0]["definition"]["settings"]["helpers"][0]["model_selection"] = deepcopy(
            models["rich"]
        )
        choose("configured", models["configured"])
    elif index == 206:
        for row, slot in zip(requested, slots, strict=True):
            if row["role"] != "helper":
                row["selection"] = None
                slot["definition"]["settings"]["model_selection"] = None
                name = {"root": "parent", "reviewer": "configured", "verifier": "default"}[
                    row["role"]
                ]
                case["defaults"][row["purpose"]] = deepcopy(models[name])
                case["expected"][row["slot_id"]] = ("purpose_default", deepcopy(models[name]))
    elif index == 207:
        remove_tiers(2)
        case["defaults"]["code"] = deepcopy(models["rich"])
        choose("purpose_default", models["rich"])
        case["after_context"] = "mutate_originals"
    elif index == 208:
        focus["selection"] = deepcopy(models["rich"])
        choose("explicit", models["rich"])
        case["after_result"] = "mutate_returned"
    elif index == 209:
        case["requested"] = [row for row in requested if row is not focus] + [focus]
        case["eligible"] = [
            (p, m) for p, m in case["eligible"] if not (p == "code" and m == models["explicit"])
        ]
        deny("eligibility")
    elif index == 283:
        trusted["attachment"] = None
        deny()
    else:
        raise AssertionError(f"Unmapped binding vector: {index}")
    return case
