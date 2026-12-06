import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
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

export function modelCredentialBase(connection: Connection): string {
  validateModelConnection("ModelConnection", connection);
  const ids = [connection.tenant_id, connection.connection_id];
  if (connection.application_project_id !== null)
    ids.push(connection.application_project_id);
  if (
    !ids.every(safeIdentity) ||
    !Number.isSafeInteger(connection.revision) ||
    (connection.credential_generation !== null &&
      !Number.isSafeInteger(connection.credential_generation))
  )
    throw new Error("Invalid model credential scope");
  return `/v1/tenants/${encodeURIComponent(connection.tenant_id)}${
    connection.owner_scope === "project"
      ? `/projects/${encodeURIComponent(connection.application_project_id!)}`
      : ""
  }/model-connections`;
}

export function modelCredentialPath(connection: Connection): string {
  return `${modelCredentialBase(connection)}/${encodeURIComponent(connection.connection_id)}/credentials`;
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
  return `${modelCredentialBase(connection)}/operations/${encodeURIComponent(id)}`;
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
    current.revision < previous.revision
  )
    throw new Error("Stale or foreign model connection");
  return current;
}
