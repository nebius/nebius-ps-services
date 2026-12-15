import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import {
  checkedModelCatalogOperation,
  checkedModelCredentialLocation,
  modelCatalogLookupPath,
  modelCatalogPath,
  modelCredentialOperationPath,
  validateModelConnection,
} from "./lib/model-connections";
import type { ModelConnectionContracts } from "./lib/model-connections";
import type { createSessionClient, ModelCredentialTarget } from "./lib/session";

type Props = {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  connection: ModelConnectionContracts["ModelConnection"];
  credentialOperationId: string;
  credentialRevision: number;
  disabled: boolean;
};

export function ModelCatalog(props: Props) {
  const { session, connection } = props;
  const project = session.project_permissions;
  if (
    session.access_state !== "active" ||
    connection.owner_scope !== "project" ||
    session.tenant_id !== connection.tenant_id ||
    project?.application_project_id !== connection.application_project_id ||
    !project.permissions.includes("project.models.manage") ||
    !project.permissions.includes("project.credentials.manage")
  )
    return null;
  return (
    <CatalogPanel
      {...props}
      key={JSON.stringify([
        session.principal_id,
        session.tenant_id,
        project.application_project_id,
        session.authorization_revision,
        project.authorization_revision,
        connection.connection_id,
        connection.revision,
      ])}
    />
  );
}

function CatalogPanel({
  client,
  session,
  connection,
  credentialOperationId,
  credentialRevision,
  disabled,
}: Props) {
  const target: ModelCredentialTarget = {
    owner: "project",
    projectId: connection.application_project_id!,
    connectionId: connection.connection_id,
  };
  const attempt = useSyncExternalStore(
    client.subscribeModelCatalogAttempts,
    () => client.modelCatalogAttempt(target),
  );
  const epoch = useRef(0),
    working = useRef(false);
  const [busy, setBusy] = useState(false),
    [unavailable, setUnavailable] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => {
    const detach = client.registerTeardown(() => {
      ++epoch.current;
      working.current = false;
      setBusy(false);
      setUnavailable(true);
      setMessage("Access changed. Refresh access before checking the catalog.");
    });
    return () => {
      ++epoch.current;
      detach();
    };
  }, [client, session]);
  const terminal = attempt && ["succeeded", "failed"].includes(attempt.state);
  const currentCredential = credentialRevision === connection.revision;
  const blocked = disabled || busy || unavailable;

  async function perform(status: boolean) {
    if (
      working.current ||
      disabled ||
      unavailable ||
      (status && !attempt) ||
      (!status && attempt && !terminal) ||
      (!status &&
        (!currentCredential ||
          ["disabled", "revoked"].includes(connection.state)))
    )
      return;
    const admitted = epoch.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    try {
      const marker = status
        ? attempt!
        : client.beginModelCatalogAttempt(
            target,
            crypto.randomUUID(),
            connection.revision,
            credentialOperationId,
          );
      const result = status
        ? await client.query(
            [
              "model-catalog-status",
              connection.connection_id,
              crypto.randomUUID(),
            ],
            marker.operationId
              ? modelCredentialOperationPath(connection, marker.operationId)
              : modelCatalogLookupPath(connection, marker.operationKey),
          )
        : await client.mutate(
            modelCatalogPath(connection),
            validateModelConnection("ProjectModelCatalogCheck", {
              expected_revision: marker.revision,
              candidate_digest: connection.candidate_digest,
              credential_operation_id: marker.credentialOperationId,
            }),
            marker.operationKey,
          );
      if (admitted !== epoch.current) return;
      if (result.status !== (status ? 200 : 202))
        throw new Error("Catalog response unconfirmed");
      const operation = checkedModelCatalogOperation(
        result.value,
        connection,
        marker.revision,
        marker.credentialOperationId,
        marker.operationId ?? undefined,
      );
      if (!status || !marker.operationId || result.actions.location !== null)
        checkedModelCredentialLocation(
          result.actions.location,
          connection,
          operation.operation_id,
        );
      client.recordModelCatalogOperation(target, marker.operation, {
        operationId: operation.operation_id,
        stagedGeneration: operation.staged_credential_generation!,
        state: operation.state,
        observation: operation.catalog_observation ?? null,
      });
    } catch {
      if (admitted === epoch.current)
        setMessage(
          "The catalog-check outcome is unconfirmed. Check the original request status; it will not be sent again automatically.",
        );
    } finally {
      if (admitted === epoch.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  return (
    <section aria-label="Provider model catalog">
      <h5>Provider model catalog</h5>
      <p>
        Use the staged credential to request the approved provider’s model
        catalog. This does not verify inference access, billing identity or
        model compatibility, or activate a model.
      </p>
      {message && <p role="status">{message}</p>}
      {!currentCredential && (
        <p>
          The staged credential belongs to an older connection revision. Its
          existing request status remains available.
        </p>
      )}
      {attempt && (
        <p role="status">
          {attempt.state === "succeeded"
            ? "Catalog received."
            : attempt.state === "failed"
              ? "Catalog check did not succeed."
              : attempt.state === "reconciliation_required"
                ? "Catalog outcome is uncertain. Operator recovery is required before another check."
                : attempt.state === "unconfirmed"
                  ? "Catalog request is unconfirmed."
                  : "Catalog check is pending."}
        </p>
      )}
      {attempt?.observation?.outcome === "observed" && (
        <>
          <p>
            {attempt.observation.model_ids.length} model IDs returned. These are
            observations, not configured models.
          </p>
          <ul aria-label="Discovered model IDs">
            {attempt.observation.model_ids.map((id) => (
              <li key={id}>{id}</li>
            ))}
          </ul>
        </>
      )}
      {(!attempt || terminal) && (
        <button
          type="button"
          disabled={
            blocked ||
            !currentCredential ||
            ["disabled", "revoked"].includes(connection.state)
          }
          onClick={() => void perform(false)}
        >
          {attempt ? "Request a new catalog check" : "Check provider catalog"}
        </button>
      )}
      {attempt && (
        <button
          type="button"
          disabled={blocked}
          onClick={() => void perform(true)}
        >
          Check catalog request status
        </button>
      )}
      <p>
        Request metadata stays available during navigation in this session.
        After a full page reload, use the saved operation reference for
        recovery.
      </p>
      {attempt?.operationId && <p>Catalog request: {attempt.operationId}</p>}
    </section>
  );
}
