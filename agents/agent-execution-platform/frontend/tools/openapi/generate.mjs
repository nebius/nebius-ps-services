import { readFile, writeFile, mkdir } from "node:fs/promises";
import { createHash } from "node:crypto";
import openapiTS, { astToString } from "openapi-typescript";
import { format } from "prettier";
import ts from "typescript";

const arguments_ = process.argv.slice(2);
if (
  arguments_.length > 1 ||
  (arguments_.length === 1 && arguments_[0] !== "--check")
) {
  throw new Error("Usage: node tools/openapi/generate.mjs [--check]");
}
const check = arguments_[0] === "--check";
const invocationNames = [
  "AgentInvocationReceipt",
  "AgentInvocationPublicHead",
  "AgentInvocationView",
];
const caseJiraNames = [
  "CaseJiraQualification",
  "CaseJiraQualificationHead",
  "CaseJiraAuthoritySnapshot",
  "CaseJiraPayload",
  "CaseJiraOperationBinding",
  "CaseJiraCandidate",
  "CaseJiraOperation",
];
const cacheNames = [
  "CacheWriteUsage",
  "ModelUsage",
  "PromptCacheCapabilities",
  "PromptCacheChoice",
  "PromptCacheOption",
  "PromptCacheOptionsView",
  "PromptCachePolicy",
  "ResolvedPromptCache",
  "ServiceModelBinding",
  "ServiceModelCacheAdmission",
];
const specialistNames = [
  "MandatoryDutyPolicyDefinition",
  "MandatoryDutyPolicyCommand",
  "PolicyPublicationReceipt",
  "MandatoryDutyPolicyView",
  "MandatoryDutyAgentReference",
  "MandatoryDutyAuthoredReference",
  "MandatoryDutyAssignmentCommand",
  "MandatoryDutyAssignmentReceipt",

  "AgentSettings",
  "AgentDefinitionCreate",
  "AgentDefinitionRevision",
  "AgentDefinitionCommand",
  "AgentDefinition",
  "AgentDefinitionPage",
  "AgentToolSetupWrite",
  "AgentToolSetupRecord",
  "AgentProfileReference",
  "AgentProfile",
  "AgentProfilePage",
  "RequestedModelBinding",
  "ResolvedModelBinding",
  "ModelBindingReference",
  "SpecialistAssessment",
  "DecisionTaskInput",
  "DecisionTaskResult",
  "TroubleshootingTaskInput",
  "TroubleshootingTaskResult",
  "JudgeTaskInput",
  "JudgeTaskResult",
  "WorkspaceAgentAttachmentCreate",
  "WorkspaceAgentAttachmentUpdate",
  "WorkspaceAgentAttachment",
  "WorkspaceAgentAttachmentPage",
  "RunCreate",
  "RunExecutionSnapshot",
  "TaskLaunch",
  "TaskResult",
];
const repositoryNames = [
  "RepositoryResolveRequest",
  "RepositoryResolveResponse",
  "RunRepositorySelection",
  "RepositoryManifest",
  "RepositoryCheckout",
  "TaskAssignment",
  "RepositoryTaskResult",
  "RepositoryIntegration",
];

const source = new URL("../../../docs/contracts/openapi.json", import.meta.url);
const schema = new URL(
  "../../../docs/contracts/schemas/domain.schema.json",
  import.meta.url,
);
const destination = new URL("../../src/lib/generated/", import.meta.url);
const bytes = await readFile(source);
const domain = await readFile(schema);
const permissionBytes = await readFile(
  new URL("../../../docs/contracts/human-access.json", import.meta.url),
);
const permissions = JSON.parse(permissionBytes.toString()).permissions;
const formatting = JSON.parse(
  await readFile(new URL("../../.prettierrc.json", import.meta.url), "utf8"),
);
const all = JSON.parse(domain.toString());
const names = new Set([
  ...invocationNames,
  ...caseJiraNames,
  "ActionTemplate",
  "RunEvent",
  "RunPage",
  "TaskGroupPage",
  "TaskViewPage",
  "SessionView",
  "AccessProject",
  "AccessProjectPage",
  "AccessProjectLifecycleCommand",
  "ProjectProvisioningReceipt",
  "ModelConnection",
  "ModelConnectionPage",
  "ModelConnectionCreate",
  "ModelConnectionRevision",
  "FederationConnection",
  "FederationConnectionPage",
  "FederationDraftCommand",
  "FederationCredentialSubmission",
  "FederationCredentialMetadata",
  "FederationTestStart",
  "FederationActivate",
  "PlatformFederationActivate",
  "AccessRevisionCommand",
  "AccessRoleCreate",
  "AccessRoleUpdate",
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
  "AccessMembershipPage",
  "AccessMembershipCommand",
  "ProjectMemberCandidatePage",
  "CloudWorkspace",
  "CloudWorkspaceCreate",
  "CloudWorkspacePage",
  "WorkspaceLifecycleCommand",
  "WorkOperation",
  "WorkspaceMembership",
  "WorkspaceCapabilitySelection",
  "UploadAdmissionCreate",
  "ExtensionUploadReceipt",
  "ExtensionPackage",
  "ExtensionInstallRequest",
  "FoundationInstallRequest",
  "ExtensionInstallation",
  "ExtensionInstallationPage",
  "ExtensionScopeView",
  "ExtensionLifecycleCommand",
  "ExtensionRevisionCommand",
  "ExtensionQualificationEvidence",
  "UploadAdmission",
  "UploadComplete",
  "WorkspaceRevisionCreate",
  "WorkspaceRevision",
  "WorkspaceFilePage",
  "SpecificationRevisionCreate",
  "SpecificationRevision",
  "SpecificationRevisionPage",
  "SpecificationReadinessPreview",
  "SpecificationReadinessAssessmentCreate",
  "SpecificationReadinessAssessment",
  "SpecificationAccept",
  "ModelConnectionOperation",
  "ModelConnectionCommand",
  "ProjectModelCredentialSubmission",
  "ProjectModelCatalogCheck",
  "AgentAuthoringOptions",
  "ProjectModelConfiguration",
  "ProjectModelConfigurationPage",
  "ProjectModelConfigurationCreate",
  "ProjectModelConfigurationRevision",
  "ProjectModelConfigurationCommand",
  "ProjectModelOperation",
  "NativeIntegrationProfile",
  "NativeIntegrationProfileCreate",
  "NativeIntegrationProfileRevision",
  "NativeIntegrationProfilePage",
  "NativeResourceCommand",
  "AdminOperation",
  "IntegrationIdentityRequest",
  "IntegrationIdentity",
  "IntegrationIdentityPage",
  "ConnectionCreate",
  "ConnectionCommand",
  "CredentialConnection",
  "CredentialConnectionPage",
  "CaseCreate",
  "CaseMessage",
  "CaseControl",
  "CancellationReceipt",
  "Case",
  "CommandReceipt",
  ...cacheNames,
  ...specialistNames,
  ...repositoryNames,
]);
const pending = [...names];
while (pending.length) {
  const name = pending.pop();
  const visit = (value) => {
    if (value === null || typeof value !== "object") return;
    if (typeof value.$ref === "string" && value.$ref.startsWith("#/$defs/")) {
      const referenced = value.$ref.slice(8);
      if (!names.has(referenced)) {
        names.add(referenced);
        pending.push(referenced);
      }
    }
    for (const child of Object.values(value)) visit(child);
  };
  if (!Object.hasOwn(all.$defs, name))
    throw new Error("Missing canonical definition");
  visit(all.$defs[name]);
}

// A new public reference must never pull the private deployment graph into a
// browser bundle. Keep the canonical server schemas whole and reject drift.
for (const name of [
  "ApplicationServiceDatabaseBinding",
  "DeploymentProfile",
  "ProjectModelPublication",
  "ProjectModelDraftSourcePins",
  "ConfigurationTrustPolicy",
  "ModelConfigurationDraftApproval",
  "ModelConfigurationDraftApprovals",
]) {
  if (names.has(name)) throw new Error("Private definition in browser schema");
}

// Internal records need generated types without becoming public API routes.
// Augment only this in-memory document; source identity uses the original bytes.
const document = JSON.parse(bytes.toString());
document.components.schemas = {
  ...document.components.schemas,
  ...Object.fromEntries(
    [
      ...invocationNames,
      ...caseJiraNames,
      ...cacheNames,
      ...repositoryNames,
      "ActionTemplate",
      "DecisionTaskResult",
      "TroubleshootingTaskResult",
      "JudgeTaskResult",
    ].map((name) => [
      name,
      { $ref: `schemas/domain.schema.json#/$defs/${name}` },
    ]),
  ),
};
// A recursive JSON union needs a named alias. Recursive indexed access to the
// containing interface is rejected by TypeScript (TS2502). Keep the generated
// union from the canonical schema and replace only its two self references.
const recursiveName = "CaseJiraJSONValue";
let recursiveAlias;
const ast = await openapiTS(document, {
  cwd: source,
  postTransform(type, metadata) {
    if (metadata.path !== `#/components/schemas/${recursiveName}`) return;
    if (recursiveAlias) throw new Error("Duplicate recursive JSON definition");
    let references = 0;
    const result = ts.transform(type, [
      (context) => {
        const visit = (node) => {
          if (
            ts.isIndexedAccessTypeNode(node) &&
            ts.isLiteralTypeNode(node.indexType) &&
            ts.isStringLiteral(node.indexType.literal) &&
            node.indexType.literal.text === recursiveName &&
            ts.isIndexedAccessTypeNode(node.objectType) &&
            ts.isLiteralTypeNode(node.objectType.indexType) &&
            ts.isStringLiteral(node.objectType.indexType.literal) &&
            node.objectType.indexType.literal.text === "schemas" &&
            ts.isTypeReferenceNode(node.objectType.objectType) &&
            ts.isIdentifier(node.objectType.objectType.typeName) &&
            node.objectType.objectType.typeName.text === "components"
          ) {
            references += 1;
            return ts.factory.createTypeReferenceNode(recursiveName);
          }
          return ts.visitEachChild(node, visit, context);
        };
        return (node) => ts.visitNode(node, visit);
      },
    ]);
    if (references !== 2)
      throw new Error("Unexpected recursive JSON definition");
    recursiveAlias = ts.factory.createTypeAliasDeclaration(
      [ts.factory.createModifier(ts.SyntaxKind.ExportKeyword)],
      recursiveName,
      undefined,
      result.transformed[0],
    );
    result.dispose();
    return ts.factory.createTypeReferenceNode(recursiveName);
  },
});
if (!recursiveAlias) throw new Error("Missing recursive JSON definition");
ast.unshift(recursiveAlias);
const sha = (value) => createHash("sha256").update(value).digest("hex");
const json = (value) =>
  format(JSON.stringify(value), { ...formatting, parser: "json" });
const outputs = {
  "custom-role-permissions.json": await json({
    source_sha256: sha(permissionBytes),
    tenant: permissions
      .filter((p) => p.custom_assignable && p.scope === "tenant")
      .map((p) => p.key)
      .sort(),
    project: permissions
      .filter((p) => p.custom_assignable && p.scope === "project")
      .map((p) => p.key)
      .sort(),
  }),
  "api.ts": await format(astToString(ast), {
    ...formatting,
    parser: "typescript",
  }),
  "runtime.schema.json": await json({
    $schema: all.$schema,
    $defs: Object.fromEntries(
      [...names].sort().map((name) => [name, all.$defs[name]]),
    ),
  }),
  "identity.json": await json({
    openapi_sha256: sha(bytes),
    domain_schema_sha256: sha(domain),
    generator: "openapi-typescript@7.13.0",
    generator_typescript: "5.9.3",
  }),
};

if (check) {
  const mismatched = [];
  for (const name of Object.keys(outputs).sort()) {
    let current;
    try {
      current = await readFile(new URL(name, destination));
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
    }
    if (!current?.equals(Buffer.from(outputs[name]))) mismatched.push(name);
  }
  process.stdout.write(
    JSON.stringify({
      status: mismatched.length ? "stale" : "current",
      mismatched,
    }) + "\n",
  );
  process.exitCode = mismatched.length ? 1 : 0;
} else {
  await mkdir(destination, { recursive: true });
  for (const [name, contents] of Object.entries(outputs)) {
    await writeFile(new URL(name, destination), contents);
  }
}
