import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useOutletContext, useParams } from "react-router";
import type { WorkspaceContext } from "./ProductLanding";
import type { AccessRole } from "./lib/project-access";
import { rolesPath, tenantScope, validateRoles } from "./lib/tenant-membership";
import type { TenantScope } from "./lib/tenant-membership";
import {
  customPermissionChoices,
  matchesRoleIntent,
  roleCommand,
  roleCommandPath,
  roleIntent,
  validateRoleResult,
} from "./lib/tenant-roles";
import type { RoleCommand, RoleDraft } from "./lib/tenant-roles";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { RetryWindow, TenantRoleAttempt } from "./lib/session";

type Pending = {
  command: RoleCommand;
  attempt: TenantRoleAttempt;
  window: RetryWindow | null;
};
const empty: RoleDraft = { name: "", scope: "project", permissions: [] };

export function TenantRoles() {
  const context = useOutletContext<WorkspaceContext>();
  const { tenantId } = useParams();
  const scope = tenantScope(context.session);
  if (!scope || scope.tenant !== tenantId)
    return (
      <section className="panel">
        <h2>Tenant roles</h2>
        <p>These settings are unavailable for your current tenant access.</p>
      </section>
    );
  return (
    <RolePanel
      key={JSON.stringify([scope, context.session?.authorization_revision])}
      context={context}
      scope={scope}
    />
  );
}

function RolePanel({
  context,
  scope,
}: {
  context: WorkspaceContext;
  scope: TenantScope;
}) {
  const { client } = context;
  const currentContext = useRef(context);
  currentContext.current = context;
  const [page, setPage] = useState<ReturnType<typeof validateRoles> | null>(
    null,
  );
  const [selected, setSelected] = useState<AccessRole | null>(null);
  const [draft, setDraft] = useState<RoleDraft>(empty);
  const [review, setReview] = useState<RoleCommand | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const [reading, setReading] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [message, setMessage] = useState("");
  const generation = useRef(0),
    readGeneration = useRef(0),
    retryGeneration = useRef(0);
  const working = useRef(false),
    lifetime = useRef<AbortController | null>(null);
  const marker = useSyncExternalStore(
    client.subscribeTenantRoles,
    client.tenantRole,
  );
  const barrier = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("tenant-access"),
  );
  const identity = JSON.stringify(scope);

  async function load(after: string | null) {
    if (!lifetime.current) return;
    const epoch = generation.current,
      read = ++readGeneration.current;
    setReading(true);
    setPage(null);
    setSelected(null);
    setReview(null);
    setDraft(empty);
    try {
      const query = new URLSearchParams({ limit: "50" });
      if (after) query.set("cursor", after);
      const response = await client.query(
        ["tenant-roles", after],
        rolesPath(scope) + "?" + query,
        lifetime.current.signal,
      );
      if (epoch !== generation.current || read !== readGeneration.current)
        return;
      if (response.status !== 200)
        throw new Error("Invalid role catalog status");
      setPage(validateRoles(response.value, scope, after));
    } catch {
      if (epoch === generation.current && read === readGeneration.current)
        setMessage(
          "Current roles are unavailable. Refresh tenant access before continuing.",
        );
    } finally {
      if (epoch === generation.current && read === readGeneration.current)
        setReading(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    ++generation.current;
    const invalidateRetry = () => {
      ++retryGeneration.current;
      setPending((p) => (p ? { ...p, window: null } : null));
    };
    document.addEventListener("visibilitychange", invalidateRetry);
    window.addEventListener("pagehide", invalidateRetry);
    window.addEventListener("pageshow", invalidateRetry);
    void load(null);
    return () => {
      ++generation.current;
      ++readGeneration.current;
      controller.abort();
      lifetime.current = null;
      document.removeEventListener("visibilitychange", invalidateRetry);
      window.removeEventListener("pagehide", invalidateRetry);
      window.removeEventListener("pageshow", invalidateRetry);
    };
  }, [client, identity]);

  async function refresh() {
    if (working.current) return;
    const epoch = generation.current;
    setUnavailable(true);
    setSelected(null);
    setReview(null);
    setDraft(empty);
    setPage(null);
    try {
      await currentContext.current.refreshTenantAccess();
      if (epoch === generation.current && lifetime.current) {
        setUnavailable(false);
        await load(null);
      }
    } catch {
      if (epoch === generation.current)
        setMessage(
          "Current tenant access could not be refreshed. Changes remain paused.",
        );
    }
  }

  function choose(role: AccessRole | null) {
    setSelected(role);
    setReview(null);
    setDraft(
      role && role.scope !== "platform"
        ? {
            name: role.name,
            scope: role.scope,
            permissions: [...role.permissions],
          }
        : empty,
    );
  }
  function prepare(deleting = false) {
    try {
      setReview(roleCommand(scope, draft, selected, deleting));
      setMessage("");
    } catch {
      setMessage(
        "Choose a custom role, a nonempty name and valid permissions for its scope.",
      );
    }
  }

  async function submit(retry = false) {
    if (working.current || busy || unavailable || !lifetime.current) return;
    let request: Pending;
    if (retry) {
      if (
        !pending ||
        marker?.operation !== pending.attempt.operation ||
        !isRetryWindowOpen(pending.window) ||
        !matchesRoleIntent(scope, pending.command, pending.attempt)
      )
        return;
      request = pending;
    } else {
      if (!review || barrier || !page) return;
      try {
        request = {
          command: review,
          attempt: client.beginTenantRole({
            ...roleIntent(scope, review),
            operationKey: crypto.randomUUID(),
          }),
          window: null,
        };
      } catch {
        setMessage(
          "Resolve the previous tenant access command before making another change.",
        );
        return;
      }
    }
    const epoch = generation.current,
      retryEpoch = retryGeneration.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setMessage("");
    let confirmed = false;
    try {
      const response = await client.mutate(
        roleCommandPath(scope, request.command),
        request.command.body,
        request.attempt.operationKey,
      );
      if (epoch !== generation.current) return;
      request = {
        ...request,
        window:
          retryEpoch === retryGeneration.current ? response.retryWindow : null,
      };
      setPending(request);
      if (response.status !== 200)
        throw new Error("Unexpected role command status");
      validateRoleResult(
        response.value,
        response.actions.location,
        scope,
        request.command,
      );
      client.resolveTenantRole(request.attempt.operation);
      confirmed = true;
      setPending(null);
      setReview(null);
      setSelected(null);
      setDraft(empty);
      setPage(null);
      setUnavailable(true);
      setMessage("Role change confirmed. Refreshing current tenant access…");
      await currentContext.current.refreshTenantAccess();
      if (epoch === generation.current && lifetime.current) {
        setUnavailable(false);
        await load(null);
      }
    } catch (error) {
      if (confirmed) {
        if (epoch === generation.current)
          setMessage(
            "Role change confirmed, but current access could not be refreshed. Changes remain paused.",
          );
        return;
      }
      const rejected =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [400, 401, 403, 404, 409, 413, 422].includes(error.status ?? 0));
      if (!retry && rejected)
        client.resolveTenantRole(request.attempt.operation);
      if (epoch !== generation.current) return;
      if (!retry && rejected) {
        setPending(null);
        setReview(null);
        setUnavailable(true);
        setMessage(
          error instanceof RequestError && error.status === 409
            ? "The role changed or still has assignments. This change was refused. Refresh current access and review again; unassign the role before changing scope or deleting it."
            : "The role change was rejected. Refresh current tenant access before trying again.",
        );
        return;
      }
      if (error instanceof RequestError)
        request = {
          ...request,
          window:
            error.status !== null && error.status >= 400 && error.status < 500
              ? null
              : retryEpoch === retryGeneration.current
                ? error.retryWindow
                : null,
        };
      if (retryEpoch !== retryGeneration.current)
        request = { ...request, window: null };
      setPending(request);
      setMessage(
        "The earlier role change remains unconfirmed. Reading the current list cannot confirm that command. New tenant access changes are paused.",
      );
    } finally {
      working.current = false;
      if (epoch === generation.current) setBusy(false);
    }
  }

  const disabled =
    busy || unavailable || barrier || !page || selected?.kind === "builtin";
  return (
    <section className="panel tenant-roles" aria-label="Tenant roles">
      <h2>Tenant roles</h2>
      <p>
        Create tenant-owned roles from explicit permissions. Role administration
        does not grant those permissions to you.
      </p>
      <div className="button-row">
        <button type="button" onClick={() => void refresh()} disabled={busy}>
          Refresh tenant access
        </button>
        <button
          type="button"
          onClick={() => void load(null)}
          disabled={busy || reading}
        >
          Reload roles
        </button>
        <button
          type="button"
          onClick={() => void load(page!.next_cursor)}
          disabled={busy || reading || !page?.next_cursor}
        >
          Next roles
        </button>
      </div>
      {message && <p role="status">{message}</p>}
      {reading && <p role="status">Loading current roles…</p>}
      {barrier && (
        <p role="alert">
          A tenant access change is unconfirmed. New changes are paused.
          {marker && !pending
            ? " The original request body is no longer available in this editor; it cannot be reconstructed or resent."
            : ""}
        </p>
      )}
      {pending &&
        marker?.operation === pending.attempt.operation &&
        isRetryWindowOpen(pending.window) && (
          <button
            type="button"
            disabled={busy || unavailable}
            onClick={() => void submit(true)}
          >
            Retry original role change
          </button>
        )}
      {page && (
        <>
          <label>
            Current role
            <select
              value={selected?.role_id ?? ""}
              onChange={(e) =>
                choose(
                  page.items.find((r) => r.role_id === e.target.value) ?? null,
                )
              }
              disabled={busy}
            >
              <option value="">New custom role</option>
              {page.items.map((role) => (
                <option key={role.role_id} value={role.role_id}>
                  {role.name} · {role.scope} · {role.kind}
                </option>
              ))}
            </select>
          </label>
          {selected && (
            <details>
              <summary>Role identity</summary>
              <p>
                {selected.role_id} · revision {selected.revision}
              </p>
            </details>
          )}
          {selected?.kind === "builtin" && (
            <p>
              Builtin roles are immutable. Select New custom role to define
              another role.
            </p>
          )}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              prepare();
            }}
          >
            <fieldset disabled={disabled}>
              <legend>
                {selected ? "Edit custom role" : "New custom role"}
              </legend>
              <label>
                Role name
                <input
                  value={draft.name}
                  onChange={(e) => {
                    setDraft({ ...draft, name: e.target.value });
                    setReview(null);
                  }}
                  required
                  maxLength={512}
                />
              </label>
              <label>
                Role scope
                <select
                  value={draft.scope}
                  onChange={(e) => {
                    setDraft({
                      ...draft,
                      scope: e.target.value as RoleDraft["scope"],
                      permissions: [],
                    });
                    setReview(null);
                    setMessage(
                      "Scope changed. Select its permissions again. Assigned roles cannot change scope.",
                    );
                  }}
                >
                  <option value="project">Project</option>
                  <option value="tenant">Tenant</option>
                </select>
              </label>
              <fieldset>
                <legend>Permissions ({draft.permissions.length}/44)</legend>
                <p>
                  Read permissions must be selected explicitly. An empty role
                  grants no access.
                </p>
                {customPermissionChoices(draft.scope).map((permission) => (
                  <label key={permission} className="permission-choice">
                    <input
                      type="checkbox"
                      checked={draft.permissions.includes(permission)}
                      disabled={
                        !draft.permissions.includes(permission) &&
                        draft.permissions.length >= 44
                      }
                      onChange={(e) => {
                        setDraft({
                          ...draft,
                          permissions: e.target.checked
                            ? [...draft.permissions, permission]
                            : draft.permissions.filter((p) => p !== permission),
                        });
                        setReview(null);
                      }}
                    />
                    {permission}
                  </label>
                ))}
              </fieldset>
              <button type="submit">
                Review {selected ? "role changes" : "new role"}
              </button>
              {selected?.kind === "custom" && (
                <button type="button" onClick={() => prepare(true)}>
                  Review role deletion
                </button>
              )}
            </fieldset>
          </form>
        </>
      )}
      {review && !barrier && (
        <section aria-label="Review role change">
          <h3>
            {review.kind === "delete"
              ? "Delete custom role"
              : review.kind === "create"
                ? "Create custom role"
                : "Update custom role"}
          </h3>
          <p>{review.kind === "delete" ? selected?.name : review.body.name}</p>
          {review.kind !== "create" && (
            <p>Expected revision: {review.body.expected_revision}</p>
          )}
          {review.kind === "delete" ? (
            <p>
              Remove every assignment first. Deletion retains its audit history
              and prevents reuse of this role identity.
            </p>
          ) : (
            <>
              <p>Scope: {review.body.scope}</p>
              <p>
                Permissions:{" "}
                {review.body.permissions.length
                  ? review.body.permissions.join(", ")
                  : "None — this role grants no access."}
              </p>
              <p>
                Permission changes immediately affect all assignments. Scope
                changes require explicit unassignment first.
              </p>
            </>
          )}
          <button
            type="button"
            onClick={() => void submit()}
            disabled={busy || unavailable}
          >
            Confirm {review.kind === "delete" ? "role deletion" : "role change"}
          </button>
          <button type="button" onClick={() => setReview(null)} disabled={busy}>
            Cancel review
          </button>
        </section>
      )}
    </section>
  );
}
