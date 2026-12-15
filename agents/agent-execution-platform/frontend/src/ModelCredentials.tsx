import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { ModelCatalog } from "./ModelCatalog";
import type { SessionView } from "./lib/contracts";
import {
  checkedModelCredentialLocation,
  checkedModelCredentialOperation,
  currentModelCredentialConnection,
  modelConnectionPath,
  modelCredentialLookupPath,
  modelCredentialOperationPath,
  modelCredentialPath,
  modelCredentialSubmission,
  validateModelConnection,
} from "./lib/model-connections";
import type { ModelConnectionContracts } from "./lib/model-connections";
import { ContractMismatchError } from "./lib/session";
import type { createSessionClient, ModelCredentialTarget } from "./lib/session";

type Connection = ModelConnectionContracts["ModelConnection"];
type Props = {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  connection: Connection;
  disabled: boolean;
  mutationsDisabled?: boolean;
  refreshAccess: () => Promise<void>;
};

export function ModelCredentials(props: Props) {
  const { session, connection } = props;
  const project = session.project_permissions;
  const permissions: readonly string[] =
    connection.owner_scope === "tenant"
      ? session.governance_permissions
      : (project?.permissions ?? []);
  if (
    session.access_state !== "active" ||
    session.tenant_id !== connection.tenant_id ||
    (connection.owner_scope === "project" &&
      project?.application_project_id !== connection.application_project_id) ||
    !permissions.includes(`${connection.owner_scope}.credentials.manage`) ||
    !permissions.includes(
      connection.owner_scope === "tenant"
        ? "tenant.models.manage"
        : "project.models.read",
    )
  )
    return null;
  return (
    <CredentialPanel
      {...props}
      key={JSON.stringify([
        session.principal_id,
        session.tenant_id,
        session.authorization_revision,
        project?.authorization_revision,
        connection.owner_scope,
        connection.application_project_id,
        connection.connection_id,
        connection.revision,
      ])}
    />
  );
}

function CredentialPanel({
  client,
  session,
  connection,
  disabled,
  mutationsDisabled = false,
  refreshAccess,
}: Props) {
  const target: ModelCredentialTarget =
    connection.owner_scope === "tenant"
      ? { owner: "tenant", connectionId: connection.connection_id }
      : {
          owner: "project",
          projectId: connection.application_project_id!,
          connectionId: connection.connection_id,
        };
  const attempt = useSyncExternalStore(
    client.subscribeModelCredentialAttempts,
    () => client.modelCredentialAttempt(target),
  );
  const secret = useRef<HTMLInputElement>(null);
  const epoch = useRef(0);
  const working = useRef(false);
  const [busy, setBusy] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [message, setMessage] = useState("");
  const metadataUnknown = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate(`${connection.owner_scope}-model`),
  );
  const metadataBlocked = () =>
    mutationsDisabled ||
    client.hasUnconfirmedCreate(`${connection.owner_scope}-model`);
  const stagingBlocked =
    connection.state === "disabled" || connection.state === "revoked";

  useEffect(() => {
    ++epoch.current;
    const field = secret.current;
    if (field) field.value = "";
    working.current = false;
    setBusy(false);
    setUnavailable(false);
    setMessage("");
    const unregister = client.registerTeardown(() => {
      ++epoch.current;
      if (secret.current) secret.current.value = "";
      working.current = false;
      setBusy(false);
      setUnavailable(true);
      setMessage("Current access changed. Refresh access before continuing.");
    });
    return () => {
      ++epoch.current;
      if (field) field.value = "";
      if (secret.current) secret.current.value = "";
      unregister();
    };
  }, [client, session]);

  useEffect(() => {
    if (
      (disabled || mutationsDisabled || metadataUnknown || stagingBlocked) &&
      secret.current
    )
      secret.current.value = "";
  }, [disabled, mutationsDisabled, metadataUnknown, stagingBlocked]);

  function failure(error: unknown) {
    setMessage(
      error instanceof ContractMismatchError
        ? "The service changed. Refresh current access before continuing."
        : "The credential outcome could not be confirmed. The secret is cleared. Check the original submission status; do not resend it.",
    );
  }

  function rejectMultiline(value: string, prevent: () => void) {
    if (!/[\r\n]/.test(value)) return;
    prevent();
    if (secret.current) secret.current.value = "";
    setMessage(
      "This masked field supports single-line API keys. Multiline paste or drop was rejected; no credential was submitted.",
    );
  }

  async function submit() {
    let entered = secret.current?.value ?? "";
    if (secret.current) secret.current.value = "";
    if (
      working.current ||
      disabled ||
      unavailable ||
      attempt ||
      metadataBlocked() ||
      stagingBlocked
    )
      return;
    let body;
    try {
      body = modelCredentialSubmission(connection, entered);
    } catch {
      setMessage(
        "Enter 1–65,536 Unicode characters, at most 262,144 UTF-8 bytes. The value is preserved exactly.",
      );
      return;
    } finally {
      entered = "";
    }
    const admitted = epoch.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    try {
      const key = crypto.randomUUID();
      const marker = client.beginModelCredentialAttempt(
        target,
        key,
        connection.revision,
      );
      const result = await client.mutate(
        modelCredentialPath(connection),
        body,
        key,
      );
      if (admitted !== epoch.current) return;
      if (result.status !== 202)
        throw new Error("Credential admission unconfirmed");
      const operation = checkedModelCredentialOperation(
        result.value,
        connection,
        marker.revision,
      );
      checkedModelCredentialLocation(
        result.actions.location,
        connection,
        operation.operation_id,
      );
      client.recordModelCredentialOperation(target, marker.operation, {
        operationId: operation.operation_id,
        state: operation.state,
      });
    } catch (error) {
      if (admitted === epoch.current) failure(error);
    } finally {
      body = undefined;
      if (admitted === epoch.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  async function status() {
    if (!attempt || working.current || disabled || unavailable) return;
    const marker = attempt;
    const admitted = epoch.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    try {
      const result = await client.query(
        [
          "model-credential-status",
          target.owner,
          connection.connection_id,
          crypto.randomUUID(),
        ],
        marker.operationId
          ? modelCredentialOperationPath(connection, marker.operationId)
          : modelCredentialLookupPath(connection, marker.operationKey),
      );
      if (admitted !== epoch.current) return;
      if (result.status !== 200)
        throw new Error("Credential status unconfirmed");
      const operation = checkedModelCredentialOperation(
        result.value,
        connection,
        marker.revision,
        marker.operationId ?? undefined,
      );
      if (!marker.operationId || result.actions.location !== null)
        checkedModelCredentialLocation(
          result.actions.location,
          connection,
          operation.operation_id,
        );
      client.recordModelCredentialOperation(target, marker.operation, {
        operationId: operation.operation_id,
        state: operation.state,
      });
    } catch (error) {
      if (admitted === epoch.current) failure(error);
    } finally {
      if (admitted === epoch.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  async function reconcile() {
    if (
      !attempt?.operationId ||
      working.current ||
      disabled ||
      unavailable ||
      metadataBlocked()
    )
      return;
    const marker = attempt;
    const operationId = attempt.operationId;
    const admitted = epoch.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    try {
      const detail = await client.query(
        [
          "model-credential-current",
          target.owner,
          connection.connection_id,
          crypto.randomUUID(),
        ],
        modelConnectionPath(connection),
      );
      if (admitted !== epoch.current) return;
      if (detail.status !== 200)
        throw new Error("Incomplete connection detail");
      const current = currentModelCredentialConnection(
        detail.value,
        connection,
      );
      const command = validateModelConnection("ModelConnectionCommand", {
        expected_revision: current.revision,
        candidate_digest: current.candidate_digest,
      });
      if (metadataBlocked() || disabled || unavailable) return;
      const result = await client.mutate(
        `${modelCredentialOperationPath(connection, operationId)}/reconcile`,
        command,
        crypto.randomUUID(),
      );
      if (admitted !== epoch.current) return;
      if (result.status !== 200) throw new Error("Reconciliation unconfirmed");
      const operation = checkedModelCredentialOperation(
        result.value,
        connection,
        marker.revision,
        operationId,
      );
      checkedModelCredentialLocation(
        result.actions.location,
        connection,
        operationId,
      );
      client.recordModelCredentialOperation(target, marker.operation, {
        operationId,
        state: operation.state,
      });
    } catch (error) {
      if (admitted === epoch.current) failure(error);
    } finally {
      if (admitted === epoch.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  return (
    <section aria-label="Model credentials">
      <h5>Model credentials</h5>
      <p>
        Stage a model API key for this saved connection. Staging does not
        qualify a provider, activate a model or change its promoted credential
        generation.
      </p>
      {message && <p role="status">{message}</p>}
      {unavailable ? (
        <button type="button" onClick={() => void refreshAccess()}>
          Refresh credential access
        </button>
      ) : (
        <>
          {!attempt ? (
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void submit();
              }}
            >
              <fieldset
                disabled={
                  disabled ||
                  busy ||
                  mutationsDisabled ||
                  metadataUnknown ||
                  stagingBlocked
                }
              >
                <legend>Stage model API key</legend>
                <label htmlFor="model-credential-value">Model API key</label>
                <input
                  id="model-credential-value"
                  type="password"
                  ref={secret}
                  autoComplete="new-password"
                  spellCheck={false}
                  onPaste={(event) =>
                    rejectMultiline(event.clipboardData.getData("text"), () =>
                      event.preventDefault(),
                    )
                  }
                  onDrop={(event) =>
                    rejectMultiline(event.dataTransfer.getData("text"), () =>
                      event.preventDefault(),
                    )
                  }
                />
                <p>
                  This masked field accepts single-line API keys. Multiline
                  paste and drop are rejected without submission.
                </p>
                <p>
                  The value is cleared after one submission and is never retried
                  automatically.
                </p>
                <button type="submit">Stage model credential</button>
              </fieldset>
            </form>
          ) : (
            <>
              <p role="status">
                {attempt.state === "succeeded"
                  ? "Credential staged. Provider qualification and model activation are unchanged."
                  : attempt.state === "failed"
                    ? "Credential staging failed. Custody may still be retained."
                    : attempt.state === "accepted"
                      ? "Credential staging accepted; confirmation is pending."
                      : "Credential submission is unconfirmed and may require reconciliation."}
              </p>
              {attempt.operationId && <p>Submission: {attempt.operationId}</p>}
              {attempt.state === "succeeded" && attempt.operationId && (
                <ModelCatalog
                  client={client}
                  session={session}
                  connection={connection}
                  credentialOperationId={attempt.operationId}
                  credentialRevision={attempt.revision}
                  disabled={
                    disabled || busy || mutationsDisabled || metadataUnknown
                  }
                />
              )}
              <p>
                Another secret submission is paused. A terminal result or
                elapsed time does not prove custody was released. Operator
                recovery may be required.
              </p>
              <button
                type="button"
                disabled={disabled || busy}
                onClick={() => void status()}
              >
                Check credential submission
              </button>
              {attempt.operationId && (
                <button
                  type="button"
                  disabled={
                    disabled || busy || mutationsDisabled || metadataUnknown
                  }
                  onClick={() => void reconcile()}
                >
                  Refresh and reconcile credential
                </button>
              )}
            </>
          )}
          <p>
            Submission metadata survives navigation and access refresh in this
            session. After a full page reload, this screen cannot rediscover a
            lost submission; the service still enforces its retained-custody
            rules.
          </p>
        </>
      )}
    </section>
  );
}
