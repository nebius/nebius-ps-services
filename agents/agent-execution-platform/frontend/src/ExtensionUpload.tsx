import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import type { createSessionClient } from "./lib/session";
import {
  extensionScope,
  extensionScopeKey,
  type ExtensionTarget,
} from "./lib/extension-scope";

type Props = {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  target: ExtensionTarget;
};

export function ExtensionUpload({ client, session, target }: Props) {
  const owner = client.extensionUpload;
  const saved = useSyncExternalStore(owner.subscribe, () =>
    owner.snapshot(target),
  );
  const [message, setMessage] = useState("");
  const version = useRef(0);
  const scope = extensionScope(session, target, "install");
  const identity = JSON.stringify([
    session.principal_id,
    session.tenant_id,
    target,
    session.authorization_revision,
    target.kind === "project"
      ? session.project_permissions?.authorization_revision
      : null,
  ]);
  useEffect(() => {
    version.current++;
    setMessage("");
    return () => {
      version.current++;
    };
  }, [identity, client]);
  if (!scope) return null;
  const attempt =
    saved && extensionScopeKey(saved.scope) === extensionScopeKey(scope)
      ? saved
      : null;
  const busy = attempt?.phase === "selecting" || attempt?.phase === "uploading";
  const unknown = attempt?.phase === "unconfirmed";
  async function select(file: File | undefined) {
    if (!file) return;
    const admitted = version.current;
    setMessage("");
    try {
      await owner.select(file, target);
    } catch (error) {
      if (version.current === admitted)
        setMessage(
          error instanceof Error
            ? error.message
            : "File selection is unavailable.",
        );
    }
  }
  async function submit() {
    const admitted = version.current;
    setMessage("");
    try {
      await owner.submit(target);
    } catch {
      if (version.current === admitted)
        setMessage(
          "Current upload access or the original file is unavailable.",
        );
    }
  }
  return (
    <section className="extension-upload" aria-label="Extension ZIP uploads">
      <h3>Upload an extension ZIP</h3>
      <p>
        Uploads are held in quarantine. Use{" "}
        {target.kind === "tenant" ? "Tenant Foundation" : "Project Tools"} and a
        separate external manifest to admit a candidate for instruction-only
        structural validation. Uploading does not activate or execute an
        extension.
      </p>
      <label>
        {unknown ? "Reselect the original ZIP" : "Choose a ZIP file"}
        <input
          type="file"
          accept=".zip,application/zip"
          disabled={busy || (unknown && attempt.fileAvailable)}
          onChange={(event) => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            void select(file);
          }}
        />
      </label>
      <p>
        Maximum size: 50 MiB. ZIP contents are not run or extracted by this
        upload.
      </p>
      {attempt && (
        <p>
          Selected: {attempt.name} ({attempt.size.toLocaleString()} bytes)
        </p>
      )}
      <button
        type="button"
        disabled={
          busy || !attempt?.fileAvailable || attempt.phase === "quarantined"
        }
        onClick={() => {
          void submit();
        }}
      >
        {unknown ? "Retry original upload" : "Upload ZIP"}
      </button>
      {busy && <p role="status">{attempt.message}</p>}
      {!busy && attempt && <p role="status">{attempt.message}</p>}
      {unknown && !attempt.fileAvailable && (
        <p>
          Choose the same file to reconcile this upload. A different file cannot
          replace an uncertain upload.
        </p>
      )}
      {message && <p role="alert">{message}</p>}
      {attempt?.receipt && (
        <div aria-label="Quarantine upload receipt">
          <h4>Quarantine receipt</h4>
          <dl>
            <dt>Artifact</dt>
            <dd>{attempt.receipt.artifact_id}</dd>
            <dt>SHA-256</dt>
            <dd>
              <code>{attempt.receipt.sha256}</code>
            </dd>
            <dt>Size</dt>
            <dd>{attempt.receipt.size_bytes.toLocaleString()} bytes</dd>
            <dt>Original expiry</dt>
            <dd>{attempt.receipt.expires_at}</dd>
          </dl>
          <p>
            This records the upload outcome. It does not confirm current
            availability after expiry.
          </p>
        </div>
      )}
    </section>
  );
}
