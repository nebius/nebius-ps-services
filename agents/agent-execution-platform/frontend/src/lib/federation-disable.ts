import {
  federationActivationResource,
  validateFederation,
  validateFederationConnection,
} from "./federation";
import type { FederationConnection, FederationContracts } from "./federation";

export function federationDisableCommand(candidate: FederationConnection) {
  validateFederationConnection(
    candidate,
    candidate.tenant_id,
    candidate.identity_provider_id,
  );
  federationActivationResource(
    candidate.tenant_id,
    candidate.identity_provider_id,
  );
  if (
    !candidate.client_id ||
    ["disabled", "retired"].includes(candidate.state) ||
    !Number.isSafeInteger(candidate.revision) ||
    candidate.revision < 0 ||
    candidate.revision >= Number.MAX_SAFE_INTEGER ||
    (candidate.active_revision !== null &&
      (!Number.isSafeInteger(candidate.active_revision) ||
        candidate.active_revision < 0))
  )
    throw new Error("No current disablement candidate");
  return Object.freeze(
    validateFederation("AccessRevisionCommand", {
      expected_revision: candidate.revision,
    }),
  );
}

export function freezeDisableCandidate(
  candidate: FederationConnection,
): FederationConnection {
  federationDisableCommand(candidate);
  const saved = structuredClone(candidate);
  Object.freeze(saved.scopes);
  Object.freeze(saved.credential);
  return Object.freeze(saved);
}

export function validateFederationDisableResult(
  value: unknown,
  status: number,
  location: string | null,
  candidate: FederationConnection,
): FederationConnection {
  federationDisableCommand(candidate);
  const result = validateFederationConnection(
    value,
    candidate.tenant_id,
    candidate.identity_provider_id,
  );
  const absent: FederationContracts["FederationCredentialMetadata"] = {
    credential_generation: 0,
    status: "absent",
    expires_at: null,
    method: "client_secret",
    expires_at_source: "unknown",
    certificate_sha256: null,
  };
  const changed = new Set([
    "revision",
    "state",
    "credential",
    "test_receipt_id",
  ]);
  if (
    status !== 200 ||
    location !==
      federationActivationResource(
        candidate.tenant_id,
        candidate.identity_provider_id,
      ) ||
    result.revision !== candidate.revision + 1 ||
    result.state !== "disabled" ||
    result.test_receipt_id !== null ||
    Object.entries(absent).some(
      ([key, expected]) =>
        result.credential[key as keyof typeof absent] !== expected,
    ) ||
    Object.keys(candidate).some(
      (key) =>
        !changed.has(key) &&
        JSON.stringify(result[key as keyof FederationConnection]) !==
          JSON.stringify(candidate[key as keyof FederationConnection]),
    )
  )
    throw new Error("Invalid disablement acknowledgement");
  return result;
}
