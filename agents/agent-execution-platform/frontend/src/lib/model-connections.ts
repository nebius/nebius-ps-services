import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { authoringDigest } from "./authoring-digest";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";

const names = [
  "ModelConnectionSettings",
  "ModelConnectionCreate",
  "ModelConnectionRevision",
  "ModelConnection",
  "ModelConnectionPage",
  "ModelConnectionOperation",
  "ModelConnectionCommand",
  "ProjectModelCredentialSubmission",
  "ProjectModelCatalogCheck",
] as const;
export type ModelConnectionContracts = Pick<
  components["schemas"],
  (typeof names)[number]
>;
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  allErrors: false,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const validators = new Map(
  names.map((name) => [
    name,
    ajv.compile({ ...schema, $ref: `#/$defs/${name}` }),
  ]),
);

export function validateModelConnection<
  Name extends keyof ModelConnectionContracts,
>(name: Name, value: unknown): ModelConnectionContracts[Name] {
  const validate = validators.get(name);
  if (!validate || !validate(value))
    throw new Error("Invalid model connection contract");
  return value as ModelConnectionContracts[Name];
}

type Connection = ModelConnectionContracts["ModelConnection"];

function safeIdentity(value: string): boolean {
  if (!value || value.length > 1024) return false;
  const characters = Array.from(value);
  return (
    characters.length <= 512 &&
    value !== "." &&
    value !== ".." &&
    !value.includes("/") &&
    !value.includes("\\") &&
    !characters.some((character) => {
      const code = character.codePointAt(0)!;
      return code < 32 || code === 127 || (code >= 0xd800 && code <= 0xdfff);
    })
  );
}

export const modelComponent = (value: string): string =>
  encodeURIComponent(value).replace(
    /[!'()*]/g,
    (character) => `%${character.charCodeAt(0).toString(16).toUpperCase()}`,
  );

export function modelCredentialBase(connection: Connection): string {
  validateModelConnection("ModelConnection", connection);
  const ids = [connection.tenant_id, connection.connection_id];
  if (connection.application_project_id !== null)
    ids.push(connection.application_project_id);
  if (
    !ids.every(safeIdentity) ||
    connection.candidate_digest !== authoringDigest(connection.settings) ||
    !Number.isSafeInteger(connection.revision) ||
    (connection.active_revision !== null &&
      (!Number.isSafeInteger(connection.active_revision) ||
        connection.active_revision > connection.revision)) ||
    (connection.credential_generation !== null &&
      !Number.isSafeInteger(connection.credential_generation))
  )
    throw new Error("Invalid model credential scope");
  return `/v1/tenants/${modelComponent(connection.tenant_id)}${
    connection.owner_scope === "project"
      ? `/projects/${modelComponent(connection.application_project_id!)}`
      : ""
  }/model-connections`;
}

export function modelCredentialPath(connection: Connection): string {
  return `${modelCredentialBase(connection)}/${modelComponent(connection.connection_id)}/credentials`;
}

export function modelCatalogPath(connection: Connection): string {
  if (connection.owner_scope !== "project")
    throw new Error("Project catalog scope required");
  return `${modelCredentialPath(connection)}/catalog-checks`;
}

export function modelCatalogLookupPath(
  connection: Connection,
  key: string,
): string {
  if (!/^[A-Za-z0-9_-]{16,128}$/.test(key))
    throw new Error("Invalid catalog operation key");
  return `${modelCatalogPath(connection)}/${key}`;
}

export function checkedModelCatalogOperation(
  value: unknown,
  connection: Connection,
  revision: number,
  credentialOperationId: string,
  operationId?: string,
) {
  modelCatalogPath(connection);
  const operation = validateModelConnection("ModelConnectionOperation", value);
  if (
    !Number.isSafeInteger(revision) ||
    revision <= 0 ||
    operation.kind !== "catalog_check" ||
    operation.owner_scope !== "project" ||
    operation.tenant_id !== connection.tenant_id ||
    operation.application_project_id !== connection.application_project_id ||
    operation.connection_id !== connection.connection_id ||
    operation.revision !== revision ||
    operation.catalog_source_operation_id !== credentialOperationId ||
    !Number.isSafeInteger(operation.staged_credential_generation) ||
    operation.staged_credential_generation! <= 0 ||
    !safeIdentity(operation.operation_id) ||
    (operationId !== undefined && operation.operation_id !== operationId)
  )
    throw new Error("Uncorrelated catalog operation");
  return operation;
}

export function modelCredentialLookupPath(
  connection: Connection,
  key: string,
): string {
  if (!/^[A-Za-z0-9_-]{16,128}$/.test(key))
    throw new Error("Invalid model credential operation key");
  return `${modelCredentialPath(connection)}/operations/${key}`;
}

export function modelCredentialOperationPath(
  connection: Connection,
  id: string,
): string {
  if (!safeIdentity(id))
    throw new Error("Invalid model credential operation identity");
  return `${modelCredentialBase(connection)}/operations/${modelComponent(id)}`;
}

export function checkedModelCredentialOperation(
  value: unknown,
  connection: Connection,
  originalRevision: number,
  operationId?: string,
) {
  modelCredentialBase(connection);
  const operation = validateModelConnection("ModelConnectionOperation", value);
  if (
    !Number.isSafeInteger(originalRevision) ||
    originalRevision <= 0 ||
    operation.tenant_id !== connection.tenant_id ||
    operation.owner_scope !== connection.owner_scope ||
    operation.application_project_id !== connection.application_project_id ||
    operation.connection_id !== connection.connection_id ||
    operation.kind !== "credentials" ||
    operation.state === "running" ||
    operation.revision !== originalRevision ||
    !safeIdentity(operation.operation_id) ||
    (operationId !== undefined && operation.operation_id !== operationId)
  )
    throw new Error("Uncorrelated model credential operation");
  return { ...operation, kind: operation.kind, state: operation.state };
}

export function checkedModelCredentialLocation(
  location: string | null,
  connection: Connection,
  operationId: string,
): void {
  if (location !== modelCredentialOperationPath(connection, operationId))
    throw new Error("Uncorrelated model credential location");
}

export function modelCredentialSubmission(
  connection: Connection,
  secret: string,
) {
  modelCredentialBase(connection);
  if (connection.state === "disabled" || connection.state === "revoked")
    throw new Error("Disabled connection cannot stage credentials");
  if (!secret || secret.length > 131072)
    throw new Error("Invalid model credential length");
  // JSON Schema counts Unicode code points; HTML maxLength counts UTF-16 units.
  // Reject lone surrogates instead of letting UTF-8 encoding replace material.
  const characters = Array.from(secret);
  if (
    characters.length > 65536 ||
    characters.some((character) => {
      const code = character.codePointAt(0)!;
      return code >= 0xd800 && code <= 0xdfff;
    }) ||
    new TextEncoder().encode(secret).byteLength > 262144
  )
    throw new Error("Invalid model credential length");
  return validateModelConnection("ProjectModelCredentialSubmission", {
    expected_revision: connection.revision,
    candidate_digest: connection.candidate_digest,
    expected_credential_generation: connection.credential_generation,
    secret_value: secret,
  });
}

export function currentModelCredentialConnection(
  value: unknown,
  previous: Connection,
) {
  const current = validateModelConnection("ModelConnection", value);
  modelCredentialBase(current);
  if (
    current.tenant_id !== previous.tenant_id ||
    current.owner_scope !== previous.owner_scope ||
    current.application_project_id !== previous.application_project_id ||
    current.connection_id !== previous.connection_id ||
    current.credential_connection_id !== previous.credential_connection_id ||
    (["disabled", "revoked"].includes(previous.state) &&
      current.state !== previous.state) ||
    (current.revision === previous.revision &&
      current.candidate_digest !== previous.candidate_digest) ||
    current.revision < previous.revision
  )
    throw new Error("Stale or foreign model connection");
  return current;
}

export function modelConnectionPath(connection: Connection): string {
  return `${modelCredentialBase(connection)}/${modelComponent(connection.connection_id)}`;
}
export function modelConnectionDisableCommand(candidate: Connection) {
  modelCredentialBase(candidate);
  if (
    candidate.owner_scope !== "project" ||
    candidate.state !== "draft" ||
    candidate.active_revision !== null ||
    candidate.credential_generation !== null ||
    JSON.stringify(candidate.blocking_codes) !==
      JSON.stringify(["provider_not_qualified"])
  )
    throw new Error(
      "Only never-active project connection drafts can be disabled",
    );
  const command = Object.freeze({
    expected_revision: candidate.revision,
    candidate_digest: candidate.candidate_digest,
  });
  validateModelConnection("ModelConnectionCommand", command);
  return command;
}
export function disabledModelConnection(candidate: Connection): Connection {
  return {
    ...structuredClone(candidate),
    state: "disabled",
    blocking_codes: ["connection_disabled"],
  };
}
export function validateModelConnectionDisableOperation(
  value: unknown,
  status: number,
  location: string | null,
  candidate: Connection,
  previous?: ModelConnectionContracts["ModelConnectionOperation"],
) {
  const operation = validateModelConnection("ModelConnectionOperation", value);
  if (
    status !== (previous ? 200 : 202) ||
    location !==
      modelCredentialOperationPath(candidate, operation.operation_id) ||
    operation.kind !== "disable" ||
    operation.state !== "succeeded" ||
    operation.blocking_codes.length !== 0 ||
    operation.owner_scope !== "project" ||
    operation.tenant_id !== candidate.tenant_id ||
    operation.application_project_id !== candidate.application_project_id ||
    operation.connection_id !== candidate.connection_id ||
    operation.revision !== candidate.revision ||
    (previous &&
      Object.keys(previous).some(
        (key) =>
          JSON.stringify(previous[key as keyof typeof previous]) !==
          JSON.stringify(operation[key as keyof typeof operation]),
      ))
  )
    throw new Error("Model connection disable operation binding differs");
  return operation;
}
