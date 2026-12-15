"""Real isolated producer replay/drift checks; no alternate generator."""

import hashlib
import json
import os
import sys
from pathlib import Path

from common import (
    PROJECT,
    command,
    corpus,
    environment,
    evidence_root,
    exact_copy,
    facts,
    native_result,
    npm_setup,
)

BACKEND = ["src/ai_support/data/agent-templates.json"]
FRONTEND = [
    f"frontend/src/lib/generated/{name}"
    for name in ("api.ts", "runtime.schema.json", "identity.json")
]


def copied_sources(root):
    ignored = {root / "frontend/node_modules", root / "frontend/tools/openapi/node_modules"}
    result = []
    for directory, dirs, files in os.walk(root):
        path = Path(directory)
        dirs[:] = [name for name in dirs if path / name not in ignored]
        assert all(not (path / name).is_symlink() for name in dirs)
        for name in files:
            result.append(str((path / name).relative_to(root)))
    return facts(root, sorted(result))


def closure(copy, evidence):
    expected = corpus()
    domain = json.loads((copy / "docs/contracts/schemas/domain.schema.json").read_bytes())
    actual = json.loads((copy / FRONTEND[1]).read_bytes())
    names = set(expected["roots"])
    pending = list(names)
    while pending:
        definition = pending.pop()
        values = [domain["$defs"][definition]]
        while values:
            value = values.pop()
            if isinstance(value, dict):
                ref = value.get("$ref")
                if ref is not None:
                    assert ref.startswith("#/$defs/")
                    name = ref.removeprefix("#/$defs/")
                    if name not in names:
                        names.add(name)
                        pending.append(name)
                values.extend(value.values())
            elif isinstance(value, list):
                values.extend(value)
    repository_selection = {"RunRepositorySelection", "RepositorySourceRef", "RepositoryTargetRef"}
    assert len(expected["transitive_definitions"]) == 62
    assert repository_selection.isdisjoint(expected["transitive_definitions"])
    assert names == set(expected["transitive_definitions"]) | repository_selection
    # Review only the selected Run input amendment; the original contract is
    # reconstructed without it and remains digest-bound, never refreshed.
    run_create = json.loads(json.dumps(domain["$defs"]["RunCreate"]))

    def digest(value):
        return hashlib.sha256(
            json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

    assert digest(run_create) == "425a7dd2a22add6f2f579b50c4794deb6867175198cb9474adfdb97005a1b2ae"
    del run_create["properties"]["repositories"]
    assert digest(run_create) == "0e97047dc601f3069f4b4fcafa18f7797e519c472c81728bef583246ef452fe6"
    for name in names:
        assert actual["$defs"][name] == domain["$defs"][name]
    old = expected["previous_runtime_definitions"]
    # Bind each original definition and its reviewed successor independently.
    reviewed_runtime = {
        "ContractIdentity": (
            "c21cceeb94e9435335274bd66f6d607e6bdb165e4aed3c25fc4f102938d92938",
            "d68ab8bc5700538f3157a7f69ddfc8af338d4d6db7b2c9e765befff56a49f4b7",
        ),
        "SessionView": (
            "3ddd76bfcb0ef40f5750e0d6028bfecc174855ab1a5ca42455abb0b684287b83",
            "dcd21f95844fb64c8bece07836eb4d06692891faab67fbabc1676d01fcadcb4d",
        ),
        "PromptCacheOptionsView": (
            "044e571841bd415175a3d856011924664f84b186653b4c12ff867beadd6a9365",
            "34eddd3af54e39e0b623b2e98333403cdc553985f8c37fad843d13176375d10c",
        ),
    }
    assert set(reviewed_runtime) <= set(old)
    for name, definition in old.items():
        if name in reviewed_runtime:
            observed = tuple(
                hashlib.sha256(
                    json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest()
                for value in (definition, actual["$defs"][name])
            )
            assert observed == reviewed_runtime[name], "Reviewed runtime definition changed"
            assert actual["$defs"][name] == domain["$defs"][name]
        else:
            assert actual["$defs"][name] == definition
    # Preserve both original closures and the three model-draft consumer roots.
    model_roots = {"ModelConnectionPage", "ModelConnectionCreate", "ModelConnectionRevision"}
    assert model_roots.isdisjoint(names | set(old))
    for name in model_roots:
        assert actual["$defs"][name] == domain["$defs"][name]
    accepted = names | set(old) | model_roots
    # Independently reviewed extensions, including their exact transitive members.
    # The frozen S21 corpus and original member comparisons remain unchanged.
    extensions = (
        {
            "FederationConnection",
            "FederationConnectionPage",
            "FederationDraftCommand",
            "FederationCredentialSubmission",
            "FederationCredentialMetadata",
            "AccessRevisionCommand",
        },
        {
            "CloudWorkspace",
            "CloudWorkspaceCreate",
            "CloudWorkspacePage",
            "SpecificationHeadReference",
        },
        {
            "AgentAuthoringOptions",
            "AgentResourceOption",
            "AgentBudgetProfile",
            "ResourceQuantities",
        },
        {
            "ProjectModelConfiguration",
            "ProjectModelConfigurationPage",
            "ProjectModelConfigurationCreate",
            "ProjectModelConfigurationRevision",
            "ProjectModelSettings",
            "SupportedModelSettings",
        },
        {
            "UploadAdmissionCreate",
            "ExtensionUploadReceipt",
            "UploadAdmission",
            "UploadComplete",
            "WorkspaceRevisionCreate",
            "WorkspaceRevision",
            "WorkspaceFilePage",
            "ModelConnectionOperation",
            "ModelConnectionCommand",
            "ProjectModelCredentialSubmission",
            "WorkspaceFile",
            "WorkspaceManifest",
            "WorkspaceManifestEntry",
        },
    )
    extensions += (
        {
            "AccessGroup",
            "AccessGroupCreate",
            "AccessGroupUpdate",
            "AccessGroupPage",
            "AccessRole",
            "AccessRolePage",
            "AccessRoleAssignment",
            "AccessRoleAssignmentCreate",
            "AccessRoleAssignmentPage",
            "AccessMutationReceipt",
            "AccessScope",
        },
        {
            "AccessMembershipPage",
            "AccessMembershipCommand",
            "ProjectMemberCandidatePage",
            "AccessMembership",
            "ProjectMemberCandidate",
        },
        {
            "SpecificationRevisionCreate",
            "SpecificationRevision",
            "SpecificationRevisionPage",
        },
    )
    extensions += ({"FederationTestStart"},)
    extensions += (
        {
            "SpecificationReadinessPreview",
            "SpecificationReadinessAssessmentCreate",
            "SpecificationReadinessAssessment",
            "SpecificationAccept",
        },
    )
    extensions += ({"FederationActivate"},)
    extensions += ({"PlatformFederationActivate"},)
    extensions += (
        {
            "NativeIntegrationProfile",
            "NativeIntegrationProfileCreate",
            "NativeIntegrationProfileRevision",
            "NativeIntegrationProfilePage",
            "NativeEndpointPolicy",
            "ServiceTarget",
        },
    )
    case_definitions = {
        "CaseCreate",
        "Case",
        "CommandReceipt",
        "EventCursor",
        "WorkAuthorizationState",
        "WorkSteeringState",
    }
    case_closure = {"CaseCreate", "Case", "CommandReceipt"}
    pending = list(case_closure)
    while pending:
        values = [domain["$defs"][pending.pop()]]
        while values:
            value = values.pop()
            if isinstance(value, dict):
                ref = value.get("$ref")
                if ref is not None:
                    assert ref.startswith("#/$defs/")
                    name = ref.removeprefix("#/$defs/")
                    if name not in case_closure:
                        case_closure.add(name)
                        pending.append(name)
                values.extend(value.values())
            elif isinstance(value, list):
                values.extend(value)
    assert case_closure == case_definitions
    extensions += (case_definitions,)
    extensions += (
        {
            "IntegrationIdentityRequest",
            "IntegrationIdentity",
            "IntegrationIdentityPage",
            "ConnectionCreate",
            "CredentialConnection",
            "CredentialConnectionPage",
            "SecretRef",
            "SmtpAuthentication",
            "SmtpSubmissionProfile",
        },
    )
    extensions += ({"WorkspaceMembership", "WorkspaceCapabilitySelection"},)
    assert '"$ref"' not in json.dumps(domain["$defs"]["CaseMessage"])
    extensions += ({"CaseMessage"},)
    extensions += (
        {
            "RepositoryCheckout",
            "RepositoryIntegration",
            "RepositoryManifest",
            "RepositoryManifestEntry",
            "RepositoryResolveRequest",
            "RepositoryResolveResponse",
            "TaskAssignment",
        },
    )
    extensions += (
        {"AccessProjectLifecycleCommand"},
        {"AccessRoleCreate", "AccessRoleUpdate"},
        {"ProjectModelConfigurationCommand", "ProjectModelOperation"},
        {"NativeResourceCommand", "AdminOperation", "SmtpConnectionTestReceipt"},
        {"ConnectionCommand"},
        {"WorkspaceLifecycleCommand", "WorkOperation"},
        {"CaseControl", "CancellationReceipt"},
    )

    # Current tool setup, catalog observations and extension lifecycle have
    # independently reviewed closures; generated keys cannot enlarge them.
    def reviewed_closure(roots):
        found = set(roots)
        pending = list(roots)
        while pending:
            values = [domain["$defs"][pending.pop()]]
            while values:
                value = values.pop()
                if isinstance(value, dict):
                    ref = value.get("$ref")
                    if ref is not None:
                        assert ref.startswith("#/$defs/")
                        name = ref.removeprefix("#/$defs/")
                        if name not in found:
                            found.add(name)
                            pending.append(name)
                    values.extend(value.values())
                elif isinstance(value, list):
                    values.extend(value)
        return found

    tool_definitions = {
        "AgentToolInstallationReference",
        "AgentToolSetupContext",
        "AgentToolSetupRecord",
        "AgentToolSetupWrite",
    }
    catalog_definitions = {
        "ModelCatalogObservation",
        "ModelConnectionOperation",
        "ProjectModelCatalogCheck",
    }
    extension_definitions = {
        "CapabilityMetadata",
        "ExtensionAccess",
        "ExtensionInstallRequest",
        "ExtensionInstallation",
        "ExtensionInstallationPage",
        "ExtensionLifecycleCommand",
        "ExtensionPackage",
        "ExtensionQualificationEvidence",
        "ExtensionRevisionCommand",
        "ExtensionScopeView",
        "ExtensionSource",
        "FoundationInstallRequest",
        "HookManifest",
        "MCPServerDefinition",
        "SkillDefinition",
        "SkillFile",
    }
    assert reviewed_closure({"AgentToolSetupWrite", "AgentToolSetupRecord"}) == tool_definitions
    assert (
        reviewed_closure({"ProjectModelCatalogCheck", "ModelConnectionOperation"})
        == catalog_definitions
    )
    assert (
        reviewed_closure(
            {
                "ExtensionPackage",
                "ExtensionInstallRequest",
                "FoundationInstallRequest",
                "ExtensionInstallation",
                "ExtensionInstallationPage",
                "ExtensionScopeView",
                "ExtensionLifecycleCommand",
                "ExtensionRevisionCommand",
                "ExtensionQualificationEvidence",
            }
        )
        == extension_definitions
    )
    assert domain["$defs"]["ExtensionQualificationEvidence"]["properties"][
        "qualified_for_runtime"
    ] == {"const": False}
    extensions += (
        tool_definitions,
        {"ProjectModelCatalogCheck", "ModelCatalogObservation"},
        extension_definitions,
    )
    for extension in extensions:
        assert extension.isdisjoint(accepted)
        for name in extension:
            assert actual["$defs"][name] == domain["$defs"][name]
        accepted |= extension
    # Derive this closure from independently selected domain roots. Pin its
    # membership so a new transitive dependency requires an explicit review.
    current_roots = {
        "ActionTemplate",
        "AgentInvocationView",
        "CaseJiraCandidate",
        "CaseJiraOperation",
        "CaseJiraQualification",
        "CaseJiraQualificationHead",
        "DeploymentProfile",
        "MandatoryDutyAssignmentCommand",
        "MandatoryDutyAssignmentReceipt",
        "MandatoryDutyPolicyCommand",
        "MandatoryDutyPolicyDefinition",
        "MandatoryDutyPolicyView",
    }
    current_members = reviewed_closure(current_roots) - accepted
    assert len(current_members) == 89 and digest(sorted(current_members)) == (
        "827ab44fe208482c089561c5072b2b54342d577503264513c39a2f717fe1185d"
    ), "Current runtime inventory changed"
    # Keep the complete control inventory at the server boundary. A browser
    # cannot follow deployment settings into private approval and source pins.
    packaged = json.loads((copy / "src/ai_support/data/schemas/domain.schema.json").read_bytes())
    for name in current_members:
        assert packaged["$defs"][name] == domain["$defs"][name], "Server projection changed"
    client_members = reviewed_closure(current_roots - {"DeploymentProfile"}) - accepted
    assert len(client_members) == 29 and digest(sorted(client_members)) == (
        "3d3b8f276158208869ed6499ffaf34ffb6908710175ef6b3eb1b86c90d02af94"
    ), "Browser control inventory changed"
    for name in client_members:
        assert actual["$defs"][name] == domain["$defs"][name], "Current runtime projection changed"
    accepted |= client_members
    work = reviewed_closure({"RunPage", "TaskGroupPage", "TaskViewPage"}) - accepted
    assert work == {
        "Run",
        "RunPage",
        "TaskGroup",
        "TaskGroupPage",
        "TaskView",
        "TaskViewPage",
    }, "Run work inventory changed"
    for name in work:
        expected = domain["$defs"][name]
        assert packaged["$defs"][name] == expected, "Server Run projection changed"
        assert actual["$defs"][name] == expected, "Browser Run projection changed"
    accepted |= work
    assert set(actual["$defs"]) == accepted
    parser = copy / "frontend/tools/openapi/node_modules/typescript/lib/typescript.js"
    script = r"""
const fs = require('node:fs');
const { createHash } = require('node:crypto');
const ts = require(process.argv[1]);
function declarations(path) {
  const source = ts.createSourceFile(path, fs.readFileSync(path, 'utf8'), ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
  if (source.parseDiagnostics.length) throw new Error('Generated TypeScript parse error');
  const result = Object.create(null);
  const wrappers = Object.create(null);
  function put(name, declaration) {
    if (!name || Object.hasOwn(result, name)) throw new Error('Ambiguous prior declaration');
    result[name] = declaration;
  }
  for (const node of source.statements) {
    if (node.name?.text === 'components') {
      for (const member of node.members) {
        const name = member.name.getText(source);
        if (name === 'schemas') {
          for (const schema of member.type.members)
            put('components.schemas.' + schema.name.getText(source), schema.getText(source));
        } else put('components.' + name, member.getText(source));
      }
    } else if (node.name?.text === 'paths' || node.name?.text === 'operations') {
      const name = node.name.text;
      if (!ts.isInterfaceDeclaration(node)) throw new Error('Prior interface wrapper changed: ' + name);
      if (Object.hasOwn(wrappers, name)) throw new Error('Duplicate interface wrapper: ' + name);
      wrappers[name] = {
        kind: node.kind,
        modifiers: (node.modifiers ?? []).map(value => value.getText(source)),
        typeParameters: (node.typeParameters ?? []).map(value => value.getText(source)),
        heritageClauses: (node.heritageClauses ?? []).map(value => value.getText(source)),
      };
      for (const member of node.members)
        put(node.name.text + '.' + member.name.getText(source), member.getText(source));
    } else {
      const name = node.name?.text ?? node.declarationList?.declarations?.map(n => n.name.getText(source)).join(',');
      put(name, node.getText(source));
    }
  }
  return {members: result, wrappers};
}
const priorSource = declarations(process.argv[2]);
const currentSource = declarations(process.argv[3]);
for (const name of ['paths', 'operations']) {
  if (!Object.hasOwn(priorSource.wrappers, name) || !Object.hasOwn(currentSource.wrappers, name) ||
      JSON.stringify(priorSource.wrappers[name]) !== JSON.stringify(currentSource.wrappers[name]))
    throw new Error('Prior interface wrapper changed: ' + name);
}
const prior = priorSource.members;
const current = currentSource.members;
// Accepted federation metadata, unavailable capability fields and workspace upload projection.
// Bind both sides; never refresh the original baseline or ignore arbitrary drift.
const approvedChanges = {
  // Activation receipts, duty identity, budget, resource coverage, integration and access contracts.
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/agents/{id}/activate"': [
    'e2fb6b4517fd1343fbb0676af7af5949e08cf602f791c32c30118526cb6b07b6',
    'c86dbc56e0bc3d728aa39eac7a5146884fa2536a9d4753023a463010c92f2b05',
  ],
  'paths."/internal/v1/resource-observations"': [
    'ee0ec86378634bf1d5fdced0ed1dbd89b3edf78a6bf0afc04e000519b784e313',
    '162219619cf6d049ab9346c24f3b886d496d7bac52d2e7769217a6c3e3fec207',
  ],
  'components.schemas.Budget': [
    'c39e109e19c48b147da3476fea13d8b7a837a9119a95b7c346f721805b4f0d90',
    '530872c4cecc1cf5994d360f5509a6c05c4d2d3293e28a393e9cd8833aab403f',
  ],
  'components.schemas.ContractIdentity': [
    'ef5a2c8009666f6d591330db8c56125683af32eaa8691142338d27cf71e3ed80',
    '341b15ec5474a5767b9b7d74291caba36de46f1fc047c1bdb85f5119af9d7230',
  ],
  'components.schemas.IntegrationProfile': [
    '4332351cc451717698fe3f9844166d47d69d75af4b1dc4c7d8555c292325f13c',
    '039f84ceb61c665dbf5a18c7a7f11eb06d4da81be036e20c5ef75e490e52e848',
  ],
  'components.schemas.ServiceBinding': [
    '14c9bd518161a27580f7ff338342d01c76c71bdf4cce23ac1960c429477afa83',
    'a2778682318f13ed4bda39863f4dadb074622a67b468c6a9350fac835d003cfa',
  ],
  'components.schemas.AccessRole': [
    '7f36c5d290931eb20fe385caa5e7e948e0d32fdcf8bccbe926542a410e6b7287',
    'e305277356ffa25d790b4ef9f3f32890ce2ea3490397da5728a173ffc3a1cc49',
  ],
  'components.schemas.AccessRoleCreate': [
    '0591e041a86102a40c5f937b1b958947b4258840ca8989782d3213160bd68b70',
    'a2fa65e2a26528506329069389bbbc148424c178cb3479fa4510aa16f0d88675',
  ],
  'components.schemas.AccessRoleUpdate': [
    '3421f010c77df534305a61a4b34fe73251030c075b141ebeda65a8ce388fb93f',
    '16a0c2c7a02b320ac0a0079da62c182ee6f7ef0abbca495f5f6306c9fa8bdfba',
  ],
  'components.schemas.ResourceObservationBatch': [
    '3a8dba623870ab465e6fa41038f6644c7aa6a77c24a7179b60b58631d29f9523',
    '27543b2ef0a6331fdcfe42eec04990050c6fe675fa1de64fe14b5798144e2fe3',
  ],
  'operations.activate_project_agent': [
    '1a0b265956f9b7cb8a6ed0f332d9856f6056b1227b392b2dcdad0ee5b3d3814a',
    '75d66f7538dcf36ac44a453a902e55ba2b4335d5198efb6c7f849d41ba45af5d',
  ],
  'operations.get_project_agent_defaults': [
    '5c658d5baec078964623fbd0cc6aec65c825362bccf080399257c2799986effd',
    'b407280d413806b0e6bf4f58354d1e50d23f9374712a8305f3476ab8b1ccd238',
  ],
  'components.schemas.CredentialConnection': [
    'a3e69741cc87042c7ce989fccd6ea72952f960a9f0f05ab78c1ce3b6d70e7580',
    'b34f500da14d807a05dd4390e284fa3c9c29071e04220c9afe103c03742956ab',
  ],
  'components.schemas.AccessAuditEvent': [
    'ac0f3908f6d3f1896fb29b2d1fc440ff0b632f3463463a5a76169e3a23ca24e5',
    'b667ea4c140dd96d058cb0f321e8eb506b4a22cb8fa28befa84ed887deca4686',
  ],
  // Selected repository input and checkout joins; preserve the original members.
  'components.schemas.RunCreate': [
    'e3281f0bb7fa03108059cd597c226e503975a6ea1d4ad0c663fd3b78aa4a8378',
    '7b87a56adb0622bff82ccb47320d81d4e6fe23acc6893cffd7aa0ac8fdbcf4bd',
  ],
  'components.schemas.RepositoryTaskResult': [
    'fe27666e519d423905a6313978ef97e59c676a3157d62a41db1a2c34512e83b2',
    '63264bac198e9b1ea715218624750896cc7436ae8bdcdcbb000679ec270cfc33',
  ],
  // Case conversation permits a null Run; keep the original member bound.
  'components.schemas.ConversationMessage': [
    'e790decf0df6e4303ec1137fbb460103261d8c678c79592b56a929c2c2006c1a',
    '3eae3fc05dd674897b0f8e1fbffb82f5a9f1c896d1c3c99083ed8e5bd6e2290d',
  ],
  'operations.platform_activate_federation': [
    'f599a696fcc1036cf33b41b2941748ce9deab40976532a7e8bc109b5fc0ef44b',
    '80936bc53c4234b50e2d43446128ac43cc33d1022c7b9c987d93e20b24f17f1a',
  ],
  'operations.activate_federation': ['2676d1012c0857d28eaf3718246fb7ab0319da01c2a24f2797d61ec10fb2dbcd', '3712cbc6b98bda09c2d2d62316d0da48cc95369ce8dc5f4ec334dc59f41fb0cf'],
  'components.schemas.SpecificationAccept': [
    '8b23553e0d15dde472d78e2ec68a9f54bf365536409b99944f2b302632ab7667',
    '9ffddfd281cf548af9dab183e25b8c8ad1a6aa98e64f4cf6919e82a5f01ce21a',
  ],
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/specifications/{id}/accept"': [
    'ab02acd4da37c1aed5fdee7fbf61b1f28c1971a9bb84bb49912a3f7eccb2a5c6',
    '4d38c5f3f781897ee1b6e086673667cf0e94e0400cd19f50e5198b8868eb6ae7',
  ],
  'components.schemas.SessionView': [
    'fd81ee927c867e29a63cad373c5aa24410164474a6970aa8b9e0fd67a56d5a68',
    '93223cdf1082413c1e3dc3eb023f32087152671942d7b6a0afb15f18d1f18c1d',
  ],
  'operations.create_specification_revision': [
    'f7d1c0165de959153acd1e696223efab9900fa0853ebe6a9aaf4d62fcf1dc7d8',
    'e8435b67e66b2d1dfafa850e6cd89012bb3d12c294c5f8c87dad83d776b7c8b1',
  ],
  'operations.create_tenant_role_assignment': [
    'a690a4c8c3f7fac6af8be97026280e4945190b6f5a8578f19131da1f5c8b131f',
    '907dc3f831ac908c3622a1ee0b96dc110cef46c7c9143ecbad0077fb060bd2b0',
  ],
  'operations.revoke_tenant_role_assignment': [
    '6f4672758c9f3e07ebd8761e7060b22f473231adc90f20691a44dd3d9949391b',
    'f11ab9e217573efe23b25932014e003122b11abcd03571acc52bd96cca0849fc',
  ],
  'operations.create_accessgroup': [
    '76d955747d2a8821c29f99baa957aa21c35f95291b4ffcc013b665307ff3020f',
    '7c826a3c52abb2d2fe80c98fdf231cbba4d2048ada998e8f673385fee3a510e9',
  ],
  'operations.update_accessgroup': [
    'f2dc92c680a8031f425c13c63bcfaf0f4f825f32ee01801402e75ef4c3fdb6fa',
    '2944b47b866d542b51166abefa51137799019ca9843161bfbdc801923475c93f',
  ],
  'components.schemas.AccessMembership': [
    '03bab986fdeab75d1fb2de0ef16173a196dbce80f82ea4c2ec7ad4ad910f101f',
    'd5988fc35ed4264134b51913c0373f51dac599b0d3736166db3dfacf47797703',
  ],
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/model-connections/{id}/credentials"': [
    'fd1a4d30d3e21c58ab795a5b7c111a6c16b3fc5e6fe43e533fb0e903b9cdfa72',
    'fecd7dd46cabd5460bdb5851697eff215d16068d044ce2ec2b40e7fb6e967f7f',
  ],
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/model-connections/operations/{id}"': [
    '04c76a87da8de098beed3b4645ebf7ef1a351d6fb5a961c75d3e440b80be87da',
    'd179e5ebb9c593610498e2983578aceb65e4fa72f8a079cff5eb2b19dc59bf0c',
  ],
  'paths."/v1/tenants/{tenant_id}/model-connections/{id}/credentials"': [
    '21ea2e2d7f6bbac3bd23609658a33ff95b4010005c96eccb84b15cd877dd1a1b',
    '5440d8b6c8958cb4134429d7cc25cce71101ccc791d5b379a443b183dfbff665',
  ],
  'paths."/v1/tenants/{tenant_id}/model-connections/operations/{id}"': [
    '8de2cb361f6defea091ee831e2a8fffc0f3042633ab31a6b1d035c3c4a93006a',
    '8481d6d6881b29561d02701eefe0f51fe805ec81552dffe7cd5938af7c08da53',
  ],
  'components.schemas.ProjectModelCredentialSubmission': [
    '9ab7cbf519603a51eab8c335003d7a961cbe1fb0e35adc7cbd4d23e2b4c3a202',
    '0c7f437465fb2c080834b93f8fa8f323d491d328ac4f989f5de2d4e5e4bb5bae',
  ],
  'components.schemas.ModelConnectionOperation': [
    '8e44f998b4deb3a54cccce3b63f671190fcd676f3c8cfa331c2145fba1c8ef88',
    '905e6a2c106160197d81b17b6500bfdea72392430ddb3fff6c4aecc51f27dc79',
  ],
  'operations.credentials_project_model_connection': [
    'd0c3fdc5934538c9eadd84545a6ddbce57eded6b2f14b74c0524f7361c3d3bf2',
    '0491f0425931c58fe51d57fef2f8c1d9e786248e2f4aa298a9fe0b5d888f0b00',
  ],
  'operations.credentials_tenant_model_connection': [
    '238a1fa48274acbbe806cda5147d2d8a4eb053fe210554eea79abfaff0cdaa4c',
    '55987a144b1cf8a5308269cfd5957aadc8e2df8381ea263ffa522b893a9fb0d3',
  ],
  'components.schemas.UploadAdmission': [
    '71d525b7d0fea344de247566aefb4bc6faebbefdd85b89f035b186824fc6cc26',
    'b3cc34e695280d904c44049db47d33548fd43667fc7dd80b5682c8a0de8935cf',
  ],
  'components.schemas.WorkspaceRevision': [
    '08ab28574a2c9d4e7f35603f7de25d8dae33706ce24aa855a6482ed4c1ad2cac',
    '7c000ca513c6bf4420e12813e520e1d43effa5f1f2477c3ef909396b2d973aef',
  ],
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/revisions"': [
    '8b4948c6efff528eda26ee4ab690af2c23bc06be96bec0aef9b9d2ee91a9d33c',
    '9972e42db35c0b43aef426f687c407b63b92f7f856ef51426606d65cbd32a430',
  ],
  'components.schemas.PromptCacheOptionsView': [
    '9a0b4c49d03a94f627ee58d804d3162fb667286630e37b607a1fe94d1eac4813',
    '795f08860cb21bbad75a6b7bc91b4b17d4a146740e9c0801cc65227470b587e6',
  ],
  'components.schemas.SupportedModelSettings': [
    '0c83b5d071ca568ca28a04cc1a4a85cc621c77238a3fde37a57cf17996c4fea6',
    '3817c94d858aede75d334f57e96f05e3f28642421babf1cdbb2b0de0615d57b5',
  ],
  'paths."/v1/tenants/{tenant_id}/access/identity-providers/{id}/credentials"': [
    '36acefa9575cc473ff828c7bfce183e8ecbe6038b891e7b4f99dbaa4e268f975',
    '6212b1fcccf76b935be9a62868f755362c015df7cc9442b7dc0840e211575ecc',
  ],
  'operations.get_federation_connection': [
    'c391a3b8a6705882dc383e2d2c0a0d9c7d46daf5721506e600b4be88ff238d06',
    '887f438feeb6fb73b31b32b2e86b670dbaf991ed27fe8415043772d698005689',
  ],
  'operations.stage_federation_credential': [
    '004ab6e3a4181e4cd25cb88a3c69d7886555ca904c312160a8bf8468d6819896',
    '9343405d143677cb8020157c4288eb1ade55a348d7642901794ef784915446cb',
  ],
  // Accepted ASA/AEP contract delta 5453845dae278d462b6a19ece94712e9db960fd9499d9896476e5eb9f4b58d73:
  // ticket-only intake, nullable Case-owned receipts, exact investigation joins,
  // and separate browser/ASA authentication on the same Run handlers.
  // OpenAPI 95a0eab52a360b77d83ff91fbcf5cbda44973fa0862cad663ae3134dde8591a6;
  // domain schema a5d0fef2bc169d18a395523e810a0928b8a323a8db2b76d2c33ee84d56ff0724.
  'paths."/v1/cases"': [
    '8cc0c042b1fa43921bc8a715536b8576a2e4a76ba94d2059081a58a763d9c0b1',
    'e5d3a65606a9a80914ba75bc24bfe4d9e864e2db87bcfcf1379a670d16b23c45',
  ],
  'paths."/v1/cases/{id}/messages"': [
    'c945bdd12e5092ee76f01f94c46ea0d23bb949e97524896e18e185c476c02d1e',
    '2ec15e4efa45dd0ecf157fe1ab3e01e9dc3f2752f780d3bb8a697f507c82394c',
  ],
  'paths."/v1/cases/{id}/reopen"': [
    'c754169c0cc348accf5b0262eab1fc4ecd41f7b012f8b8759816f58cba8040e2',
    '8b1ad119448955ff108f62d2d5a4f1b748abb8113a983bbb11304306d3164280',
  ],
  'paths."/v1/cases/{id}/steer"': [
    '45cd20dfc81ce0f7cc1b65eb3954fb46173a4459600e6b317c966f3670b41501',
    '3a60c5fc9364888988dd6adf2855f55f87db6a56b52f535ca64c4f3b92af0029',
  ],
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/runs"': [
    '858f4164d34a94627d3acb35d0a6a94a9b54c9804075837055d2978db3ed2e0b',
    '95cb48845a68f9f0bf543e424d9201a5323007b4c8ee0a8c22474114f8728d04',
  ],
  'components.schemas.CommandReceipt': [
    '187d2fbb409dcade9fd6f92ea9ff32d25a19567bb16e2de97de552844cd2e40b',
    'c302bba54721cced79d4884506d3344097145cd9689ef54b4182235e96bc0ab7',
  ],
  'components.schemas.Case': [
    '3bd48d643d4335e594c6a390be203b86d01405d2e3ac57f93fc264e1e8f0a722',
    '23e0928003bc212924f0d0dabec849f8403a696aa702f2e1bb16c2384c115a97',
  ],
  'components.schemas.SupportCaseReference': [
    '88baf6fb97ca252703121ec79a99748486ec63f0901728299c888101d42ddc6f',
    '2d61ddc3ccaeca66f2f5cb98ee872efcafa88ae57df10ca7ec597387fe193060',
  ],
  'operations.create_project_run': [
    'c76afafb44cfa88f8ba889006c3147e8cd0603350e94c95b2128eab3dc7cb086',
    'c846278f67af1af2d9f8dfc3f1b6fa7593c7fb3df1ad7269d689c254a9df0cc6',
  ],
  'operations.steer_project_run': [
    '19333f4375447021a201bf701ef8557a41ae1f46a5cd9be81cc5b98a52f47bbe',
    'fe5c9cd8cf68fe774431690e47ecaef6d264d09ebb9ced3f9331f479acbafc7a',
  ],
  'operations.cancel_project_run': [
    'f237831f84937aae800cd15ea698ace21ff54f891505a2861cf5b7750c325962',
    '7a19e46eaa6ef11c9672fecc8c3811cc15cc608164132ffe4874b16a93e6bd13',
  ],
  'operations.submit_run_input': [
    '5fd4a22bd94b580b5507849e8a083ebfcfff1bbc7147965f68a18b4b522aa5ef',
    '6b18696938956396a18da17865d5cfc2320dd9c6f9e56e28e9b412a2c60de65b',
  ],
  // Separate accepted federation producer delta 8ca946dc0ff4326d51a5542115eb15caa4d0cd939c745e8fd351939bd9949afd.
  // Header-generation result 96915f8d7992ee47e77864c4a4ec236d4fbdff83a09fe05bc5c8cfd6a4189e95
  // declares the already-emitted canonical Location on HTTP 200, not a new 201 response.
  'operations.start_federation_test': [
    '4cdca34923032434b5d6300d2bc7ab3a4cec2b03c707aa426e23cb065522278a',
    'e80516eef17eeb41f217cefdf604f9d42817f8aaa2de44d9ecf910ce6e11272f',
  ],
  // Reviewed installation qualification and tenant foundation contracts.
  "paths.\"/v1/tenants/{tenant_id}/foundation/{id}/test\"": ["c7b593429a5ff35c5b5878cec9c1a59da2f5feff46cf70f221a7a9a4e65358e3", "fd685b5607ca4d9860d7ce23c3855baed0a1d6930d546baecf601fe415e7e15b"],
  "paths.\"/v1/tenants/{tenant_id}/projects/{application_project_id}/tools/{id}/test\"": ["05c9fd1756a6331c22e94572974c3670818b5c2666a03b35851649f147681666", "4f191594067c55c9bf3b38dfedc648bc80657ccf209c53285540ce62874d21a4"],
  "components.schemas.ExtensionInstallation": ["55927abbc0cc26bd03aa8cdf791bcfaee8570355f6f176a6abdd3f5b75e590b4", "c6b8ccb57b24cb44db6ad1546a69695185f80d58b647f9c9276f3a336f6584d2"],
  "components.schemas.ExtensionInstallationPage": ["b9468e7de50f9ab14bdc7ce59ee20f40c6093426c8a9680e6096c94fffdb8406", "fcf7c2e42783f511f9c02e0433a31dad202149bf9e352c02946f5fe871e90052"],
  "components.schemas.FoundationInstallRequest": ["ee5df6af738bfb5a3de48693d2f0643055de176a93ca86c57bd9cdbd8660a0ca", "1e531f12b05912d4611a44e8d661a8d5baa3ce84c4a8138946a7de4e5cbe89ff"],
  "components.schemas.ExtensionInstallRequest": ["7f25b23304ee7348a0b24d764cbd01fe108d0b5ef09d6c19deabc6452406348f", "affa05c3cb527f05d4807320d1b183ac773a108f994328dd4e703f810f731452"],
  "operations.test_tenant_extension": ["7b2ee6074c70346a5abba2d2535171c97b99de158e8c01b7edc7381b17cf0f49", "66ca20af5fe6d037c5e04d6fc18f41abdb517a6d068af0ccf18a925469e57ba4"],
  "operations.test_project_extension": ["37eb778fc9b9beb21dd788e82464467e5b462474c852327cdf1a01a3623ae1ee", "6994ff0b36beaff1992c0ae3970c37ba1378be6ac4bfaf452b0872c677b6ac46"],
};
// Compare both names and declarations for the current projection.
const currentAdditions = [
  'CaseJiraJSONValue',
  'components.schemas.ActionTemplate',
  'components.schemas.AgentInvocationPublicHead',
  'components.schemas.AgentInvocationReceipt',
  'components.schemas.AgentInvocationView',
  'components.schemas.CaseJiraAuthoritySnapshot',
  'components.schemas.CaseJiraCandidate',
  'components.schemas.CaseJiraCapability',
  'components.schemas.CaseJiraCost',
  'components.schemas.CaseJiraDestination',
  'components.schemas.CaseJiraExecution',
  'components.schemas.CaseJiraJSONValue',
  'components.schemas.CaseJiraLimits',
  'components.schemas.CaseJiraMapping',
  'components.schemas.CaseJiraOperation',
  'components.schemas.CaseJiraOperationBinding',
  'components.schemas.CaseJiraPath',
  'components.schemas.CaseJiraPayload',
  'components.schemas.CaseJiraQualification',
  'components.schemas.CaseJiraQualificationHead',
  'components.schemas.CaseJiraReviewedField',
  'components.schemas.CaseJiraScope',
  'components.schemas.ConditionCoverage',
  'components.schemas.MandatoryDutyAgentReference',
  'components.schemas.MandatoryDutyAssignmentCommand',
  'components.schemas.MandatoryDutyAssignmentReceipt',
  'components.schemas.MandatoryDutyAuthoredReference',
  'components.schemas.MandatoryDutyPolicyCommand',
  'components.schemas.MandatoryDutyPolicyView',
  'components.schemas.MetricCoverage',
  'components.schemas.PolicyPublicationReceipt',
  'operations.get_agent_activation_invocation',
  'operations.get_mandatory_duty_policy',
  'operations.write_mandatory_duty_assignment',
  'operations.write_mandatory_duty_policy',
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/agent-administration/mandatory-duty-policy"',
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/agents/{agent_definition_id}/mandatory-duty-assignments"',
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/agents/{id}/activation-invocations/{invocation_id}"',
];
const additions = [
  ...currentAdditions,
  "components.schemas.ExtensionPackage",
  "components.schemas.ExtensionQualificationEvidence",
  "components.schemas.ExtensionScopeView",
  "components.schemas.HookManifest",
  "components.schemas.ModelCatalogObservation",
  "components.schemas.ProjectModelCatalogCheck",
  "operations.check_project_model_catalog",
  "operations.get_project_extension_qualification_evidence",
  "operations.get_project_extension_scope",
  "operations.get_project_model_catalog_operation",
  "operations.get_tenant_extension_qualification_evidence",
  "operations.get_tenant_extension_scope",
  "paths.\"/v1/tenants/{tenant_id}/foundation/scope\"",
  "paths.\"/v1/tenants/{tenant_id}/foundation/{id}/evidence/{evidence_id}\"",
  "paths.\"/v1/tenants/{tenant_id}/projects/{application_project_id}/model-connections/{id}/credentials/catalog-checks\"",
  "paths.\"/v1/tenants/{tenant_id}/projects/{application_project_id}/model-connections/{id}/credentials/catalog-checks/{operation_key}\"",
  "paths.\"/v1/tenants/{tenant_id}/projects/{application_project_id}/tools/scope\"",
  "paths.\"/v1/tenants/{tenant_id}/projects/{application_project_id}/tools/{id}/evidence/{evidence_id}\"",
  'components.schemas.RepositoryCheckout',
  'components.schemas.RepositoryIntegration',
  'components.schemas.RepositoryManifest',
  'components.schemas.RepositoryManifestEntry',
  'components.schemas.RepositoryResolveRequest',
  'components.schemas.RepositoryResolveResponse',
  'components.schemas.RepositorySourceRef',
  'components.schemas.RepositoryTargetRef',
  'components.schemas.RunRepositorySelection',
  'components.schemas.TaskAssignment',
  'operations.resolve_repository',
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/repositories/{repository_id}/resolve"',
  'components.schemas.PlatformFederationActivate',
  'components.schemas.SpecificationReadinessPreview',
  'components.schemas.SpecificationReadinessAssessmentCreate',
  'components.schemas.SpecificationReadinessAssessment',
  'operations.get_specification_readiness_preview',
  'operations.create_specification_readiness_assessment',
  'operations.get_specification_readiness_assessment',
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/specifications/{id}/readiness-preview"',
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/specifications/{id}/readiness-assessment"',
  'paths."/v1/tenants/{tenant_id}/access/member-candidates"',
  'operations.list_tenant_member_candidates',
  'paths."/v1/tenants/{tenant_id}/model-connections/{id}/credentials/operations/{operation_key}"',
  'paths."/v1/tenants/{tenant_id}/model-connections/operations/{id}/reconcile"',
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/model-connections/{id}/credentials/operations/{operation_key}"',
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/model-connections/operations/{id}/reconcile"',
  'operations.get_tenant_model_credential_operation',
  'operations.reconcile_tenant_model_connection_operation',
  'operations.get_project_model_credential_operation',
  'operations.reconcile_project_model_connection_operation',
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/revisions/{revision_id}"',
  'operations.get_workspace_revision',
  'paths."/v1/tenants/{tenant_id}/access/identity-providers/{id}/credentials/{credential_generation}/reconcile"',
  'paths."/v1/tenants/{tenant_id}/access/identity-providers/{id}/credentials/operations/{operation_key}"',
  'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/agent-authoring-options"',
  'operations.reconcile_federation_credential',
  'operations.get_federation_credential_operation',
  'operations.get_agent_authoring_options',
  'components.schemas.DecisionTaskResult',
  'components.schemas.TroubleshootingTaskResult',
  'components.schemas.JudgeTaskResult',
  'components.schemas.ResourceQuantities',
  'components.schemas.AgentResourceOption',
  'components.schemas.AgentBudgetProfile',
  'components.schemas.AgentAuthoringOptions',
].sort();
if (Object.keys(prior).length !== 1218) throw new Error('Original API inventory changed');
const sha256 = (value) => createHash('sha256').update(value).digest('hex');
for (const [name, declaration] of Object.entries(prior)) {
  if (!Object.hasOwn(current, name)) throw new Error('Prior generated member missing: ' + name);
  if (Object.hasOwn(approvedChanges, name)) {
    const [before, after] = approvedChanges[name];
    if (sha256(declaration) !== before || sha256(current[name]) !== after)
      throw new Error('Approved member binding changed: ' + name);
  } else if (current[name] !== declaration) {
    throw new Error('Prior generated member changed: ' + name);
  }
}
if (!Object.keys(approvedChanges).every(name => Object.hasOwn(prior, name)))
  throw new Error('Missing reviewed original member');
const added = Object.keys(current).filter(name => !Object.hasOwn(prior, name)).sort();
if (JSON.stringify(added) !== JSON.stringify(additions)) throw new Error('Unexpected API additions');
if (sha256(JSON.stringify(currentAdditions.map(name => [name, current[name]]))) !==
    'fb24de93be7599e0d96f13b28f6554fefccd1aa595c7faedd1a338184f3b09f6')
  throw new Error('Current API declaration binding changed');
if (sha256(current['components.schemas.PlatformFederationActivate']) !==
    '7df1ee046fd346ccc13ab029e811592e3b9d70446d251132a3a5c5cf7238e44d')
  throw new Error('Approved added member binding changed: components.schemas.PlatformFederationActivate');
const priorCount = Object.keys(prior).length;
const reviewed = Object.keys(approvedChanges).length;
console.log(JSON.stringify({prior_members: priorCount, unchanged: priorCount - reviewed,
  reviewed_changes: reviewed, additions: added.length, preserved: true}));
"""
    command(
        [
            "node",
            "-e",
            script,
            str(parser),
            str(copy / "tests/slice021/previous-api.txt"),
            str(copy / FRONTEND[0]),
        ],
        cwd=copy,
        evidence=evidence,
        label="prior-api-members",
        env=environment(source=False),
    )


def main():
    assert sys.argv[1:] in (["backend"], ["frontend"])
    lane = sys.argv[1]
    evidence = evidence_root(f"generator-{lane}")
    vectors = corpus()["vectors"]
    outputs = BACKEND if lane == "backend" else FRONTEND
    dependencies = (
        ("frontend/node_modules/", "frontend/tools/openapi/node_modules/")
        if lane == "frontend"
        else ()
    )
    with exact_copy(
        f"generator-{lane}", evidence, mutable_outputs=outputs, outputs=dependencies
    ) as (copy, inputs):
        if lane == "frontend":
            npm_setup(copy, evidence)
            cwd, argv = copy / "frontend", ["node", "tools/openapi/generate.mjs"]
        else:
            cwd, argv = (
                copy,
                [str(PROJECT / ".venv/bin/python"), "-B", "tools/specialist-contracts/generate.py"],
            )
        unchanged = {name: value for name, value in inputs.items() if name not in outputs}
        command(
            argv, cwd=cwd, evidence=evidence, label="generate-first", env=environment(source=False)
        )
        first = facts(copy, outputs)
        command(
            argv, cwd=cwd, evidence=evidence, label="generate-second", env=environment(source=False)
        )
        assert facts(copy, outputs) == first
        assert copied_sources(copy) == {**unchanged, **first}
        baseline = copied_sources(copy)
        command(
            [*argv, "--check"],
            cwd=cwd,
            evidence=evidence,
            label="check-clean",
            env=environment(source=False),
        )
        assert copied_sources(copy) == baseline
        if lane == "frontend":
            closure(copy, evidence)
        path = copy / outputs[0]
        original = path.read_bytes()
        marker = original.find(b"\n ")
        assert marker >= 0
        offset = marker + 1
        path.write_bytes(original[:offset] + b"\t" + original[offset + 1 :])
        assert len(path.read_bytes()) == len(original)
        drift = copied_sources(copy)
        row, stdout, _ = command(
            [*argv, "--check"],
            cwd=cwd,
            evidence=evidence,
            label="check-drift",
            env=environment(source=False),
            expected=None,
        )
        assert row["exit_code"] > 0
        if lane == "frontend":
            report = json.loads(stdout.read_bytes())
            assert report["status"] == "stale"
            assert report["mismatched"] == [Path(outputs[0]).name]
        assert copied_sources(copy) == drift
        # Restore only this independent fixture stimulus after recording that
        # the producer left it untouched. The exact positive control must
        # return, without imposing a new backend diagnostic wire format.
        path.write_bytes(original)
        command(
            [*argv, "--check"],
            cwd=cwd,
            evidence=evidence,
            label="check-restored",
            env=environment(source=False),
        )
        assert copied_sources(copy) == baseline
        indices = [272, 274, 276] if lane == "backend" else [273, 275, 277, 278, 279]
        native_result(evidence, indices, {vectors[i]["id"]: True for i in indices})


if __name__ == "__main__":
    main()
