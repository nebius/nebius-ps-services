import { QueryClient } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorkspaceSuspend } from "./WorkspaceSuspend";
import { FirstCommitAction } from "./test/first-commit-action";
import { WorkspaceMetadata } from "./WorkspaceMetadata";
import { createSessionClient } from "./lib/session";
import {
  validateWorkspaceSuspended,
  workOperationPath,
} from "./lib/workspaces";
import type { CloudWorkspace, WorkspaceScope } from "./lib/workspaces";
import type { SessionView } from "./lib/contracts";

const scope: WorkspaceScope = {
  tenant: "tenant-one",
  project: "project-one",
  principal: "person-one",
};
const base = "/v1/tenants/tenant-one/projects/project-one/workspaces";
const expiry = "2099-01-01T00:00:00Z";
const saved: CloudWorkspace = {
  tenant_id: scope.tenant,
  application_project_id: scope.project,
  owner_principal_id: scope.principal,
  cloud_workspace_id: "workspace-one",
  name: "Empty research",
  visibility: "private",
  state: "active",
  head_revision_id: null,
  accepted_specification_head: null,
  capability_selection_revision: 1,
  lifecycle_revision: 0,
  created_at: "2026-12-03T12:00:00Z",
};
const operation = {
  tenant_id: scope.tenant,
  application_project_id: scope.project,
  operation_id: "suspend-one",
  kind: "workspace_lifecycle",
  target_id: saved.cloud_workspace_id,
  originating_operation_id: "change_workspace_lifecycle",
  originating_principal_id: scope.principal,
  state: "succeeded",
  result_artifact_id: null,
  reason_code: null,
  created_at: "2026-12-06T12:00:00Z",
  updated_at: "2026-12-06T12:00:00Z",
};
function session(): SessionView {
  return {
    principal_display_name: "Owner",
    tenant_display_name: "Tenant",
    tenant_slug: "tenant",
    csrf_token: "fixture-csrf",
    expires_at: expiry,
    principal_id: scope.principal,
    tenant_id: scope.tenant,
    principal_type: "tenant_user",
    authentication_method: "oidc",
    authorization_revision: 1,
    identity_validated_at: "2026-12-03T12:00:00Z",
    reauthentication_due_at: expiry,
    access_state: "active",
    identity_provider_id: "issuer",
    governance_permissions: [],
    project_permissions: {
      application_project_id: scope.project,
      authorization_revision: 1,
      permissions: [
        "project.view",
        "project.workspaces.read",
        "project.workspaces.write",
        "project.workspaces.manage",
        "project.specifications.write",
      ],
    },
    contract_identity: {
      release_id: "fixture",
      api_schema_digest: "a".repeat(64),
      runtime_event_schema_digest: "b".repeat(64),
      ui_contract_digest: "c".repeat(64),
      mandatory_duty_policy_sha256:
        "89b525464d0debead9152a400810bd639c2d41717aa887cf3870fef41b0c0a7e",
    },
  };
}
const reply = (value: unknown, status = 200, location?: string) =>
  new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      "Idempotency-Key-Expires-At": expiry,
      ...(location ? { Location: location } : {}),
    },
  });
const caches: QueryClient[] = [],
  clients: ReturnType<typeof createSessionClient>[] = [];
async function setup(
  write?: (index: number, success: () => Response) => Promise<Response>,
  whole = false,
  selected: CloudWorkspace = saved,
) {
  const currentSession = session();
  let current = structuredClone(selected);
  const writes: { path: string; body: unknown; key: string | null }[] = [],
    reads: string[] = [];
  const location = workOperationPath(scope, operation.operation_id);
  const success = () => {
    current = { ...selected, state: "suspended", lifecycle_revision: 1 };
    return reply(operation, 202, location);
  };
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const client = createSessionClient(cache, async (input, init) => {
    const path = new URL(String(input), "https://example.invalid").pathname;
    if (path === "/v1/session") return reply(currentSession);
    if (init?.method === "POST") {
      writes.push({
        path,
        body: JSON.parse(String(init.body)),
        key: new Headers(init.headers).get("Idempotency-Key"),
      });
      return write ? write(writes.length, success) : success();
    }
    reads.push(path);
    if (path === location) return reply(operation);
    if (path === base) return reply({ items: [current], next_cursor: null });
    if (path.endsWith("/files")) return reply({ items: [], next_cursor: null });
    return reply(current);
  });
  clients.push(client);
  await client.bootstrap(scope.project);
  const confirmed = vi.fn(async () => undefined);
  const view = render(
    whole ? (
      <WorkspaceMetadata
        client={client}
        session={currentSession}
        projectId={scope.project}
        refreshAccess={vi.fn(async () => undefined)}
      />
    ) : (
      <WorkspaceSuspend
        client={client}
        session={currentSession}
        scope={scope}
        workspace={selected}
        onConfirmed={confirmed}
      />
    ),
  );
  return {
    client,
    writes,
    reads,
    location,
    success,
    confirmed,
    view,
    currentSession,
    setCurrent: (value: CloudWorkspace) => {
      current = value;
    },
  };
}
async function confirm() {
  fireEvent.click(
    await screen.findByRole("button", { name: "Review workspace suspension" }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Confirm workspace suspension" }),
  );
}
it("keeps the first workspace suspension review open", async () => {
  const fixture = session();
  const cache = new QueryClient();
  caches.push(cache);
  const client = createSessionClient(cache, async () => reply(fixture));
  clients.push(client);
  const current = await client.bootstrap(scope.project);
  render(
    <FirstCommitAction button="Review workspace suspension">
      <WorkspaceSuspend
        session={current}
        client={client}
        scope={scope}
        workspace={saved}
        onConfirmed={vi.fn(async () => undefined)}
      />
    </FirstCommitAction>,
  );
  expect(
    screen.getByRole("button", { name: "Confirm workspace suspension" }),
  ).toBeEnabled();
});

afterEach(() => {
  cleanup();
  clients.splice(0).forEach((c) => c.dispose());
  caches.splice(0).forEach((c) => c.clear());
  vi.restoreAllMocks();
});

it("submits only the reviewed command, confirms retained metadata and reads status without resend", async () => {
  const test = await setup();
  await confirm();
  await screen.findByText(/Workspace suspension confirmed/);
  expect(test.writes).toHaveLength(1);
  expect(test.writes[0].body).toEqual({
    action: "suspend",
    expected_head_revision_id: null,
    expected_lifecycle_revision: 0,
    active_work_disposition: "reject_if_active",
  });
  expect(test.confirmed).toHaveBeenCalledWith(saved);
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh workspace suspension status" }),
  );
  await waitFor(() => expect(test.reads).toContain(test.location));
  expect(test.writes).toHaveLength(1);
  expect(test.client.workspaceLifecycle(saved.cloud_workspace_id)?.state).toBe(
    "suspended",
  );
});

it("reviews and preserves retained file and accepted specification heads", async () => {
  const retained: CloudWorkspace = {
    ...saved,
    head_revision_id: "files-retained",
    accepted_specification_head: {
      specification_id: "specification-retained",
      revision: 2,
      digest: "d".repeat(64),
    },
  };
  const test = await setup(undefined, false, retained);
  fireEvent.click(
    await screen.findByRole("button", { name: "Review workspace suspension" }),
  );
  const review = await screen.findByRole("group", {
    name: "Review workspace suspension",
  });
  expect(review).toHaveTextContent("file revision files-retained");
  expect(review).not.toHaveTextContent("no file revision");
  fireEvent.click(
    screen.getByRole("button", { name: "Confirm workspace suspension" }),
  );
  await screen.findByText(/Workspace suspension confirmed/);
  expect(test.writes).toHaveLength(1);
  expect(test.writes[0].body).toEqual({
    action: "suspend",
    expected_head_revision_id: "files-retained",
    expected_lifecycle_revision: 0,
    active_work_disposition: "reject_if_active",
  });
  expect(test.confirmed).toHaveBeenCalledWith(retained);
});

it("retains unknown outcomes and exact body/key across an explicit retry", async () => {
  const test = await setup(async (index, success) =>
    index === 1 ? reply({}, 503) : success(),
  );
  await confirm();
  await screen.findByText(/Suspension remains unconfirmed/);
  expect(() =>
    test.client.beginWorkspaceUpload(
      saved.cloud_workspace_id,
      crypto.randomUUID(),
      "a".repeat(64),
    ),
  ).toThrow();
  expect(() => test.client.beginCreate("workspace-specification")).toThrow();
  fireEvent.click(
    screen.getByRole("button", { name: "Retry exact workspace suspension" }),
  );
  await screen.findByText(/Workspace suspension confirmed/);
  expect(test.writes[1]).toEqual(test.writes[0]);
});

it("does not resolve unknown suspension from a denied retry", async () => {
  const test = await setup(async (index) => reply({}, index === 1 ? 503 : 409));
  await confirm();
  await screen.findByText(/Suspension remains unconfirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Retry exact workspace suspension" }),
  );
  await waitFor(() => expect(test.writes).toHaveLength(2));
  expect(test.client.workspaceLifecycle(saved.cloud_workspace_id)?.state).toBe(
    "unconfirmed",
  );
  expect(
    screen.getByRole("button", { name: "Retry exact workspace suspension" }),
  ).toBeDisabled();
});

it("invalidates the original retry window on page lifecycle interruption", async () => {
  const test = await setup(async () => reply({}, 503));
  await confirm();
  await screen.findByText(/Suspension remains unconfirmed/);
  act(() => window.dispatchEvent(new Event("pagehide")));
  expect(
    screen.getByRole("button", { name: "Retry exact workspace suspension" }),
  ).toBeDisabled();
  expect(test.writes).toHaveLength(1);
});

it("settles a late exact acknowledgement after unmount without reopening writers", async () => {
  let resolve!: (response: Response) => void;
  const test = await setup(
    async () =>
      new Promise<Response>((done) => {
        resolve = done;
      }),
  );
  await confirm();
  await waitFor(() => expect(test.writes).toHaveLength(1));
  test.view.unmount();
  await act(async () => resolve(test.success()));
  expect(test.client.workspaceLifecycle(saved.cloud_workspace_id)?.state).toBe(
    "suspended",
  );
  expect(test.confirmed).not.toHaveBeenCalled();
});

it("rejects a foreign acknowledgement and keeps the writer fence", async () => {
  const test = await setup(async () =>
    reply(
      { ...operation, target_id: "foreign" },
      202,
      workOperationPath(scope, operation.operation_id),
    ),
  );
  await confirm();
  await screen.findByText(/Suspension remains unconfirmed/);
  expect(test.client.workspaceLifecycle(saved.cloud_workspace_id)?.state).toBe(
    "unconfirmed",
  );
  expect(test.confirmed).not.toHaveBeenCalled();
});

it("uses canonical escaping for supported opaque operation scopes", () => {
  const selected = {
    tenant: "t'!",
    project: "p(*)",
    principal: scope.principal,
  };
  const value = {
    ...operation,
    tenant_id: selected.tenant,
    application_project_id: selected.project,
  };
  const location =
    "/v1/tenants/t%27%21/projects/p%28%2A%29/work-operations/suspend-one";
  expect(workOperationPath(selected, value.operation_id)).toBe(location);
  expect(validateWorkspaceSuspended(value, selected, saved, location)).toEqual(
    value,
  );
  expect(() =>
    validateWorkspaceSuspended(
      value,
      selected,
      saved,
      "/v1/tenants/t'!/projects/p(*)/work-operations/suspend-one",
    ),
  ).toThrow();
});

it("excludes existing custody and preserves barriers across manage permission loss", async () => {
  const test = await setup();
  let attempt!: ReturnType<typeof test.client.beginWorkspaceUpload>;
  act(() => {
    attempt = test.client.beginWorkspaceUpload(
      saved.cloud_workspace_id,
      crypto.randomUUID(),
      "a".repeat(64),
    );
  });
  expect(
    screen.getByRole("button", { name: "Review workspace suspension" }),
  ).toBeDisabled();
  expect(() =>
    test.client.beginWorkspaceLifecycle(
      saved.cloud_workspace_id,
      crypto.randomUUID(),
    ),
  ).toThrow();
  act(() =>
    test.client.resolveWorkspaceUpload(
      saved.cloud_workspace_id,
      attempt.operation,
      "rejected",
    ),
  );
  const marker = test.client.beginWorkspaceLifecycle(
    saved.cloud_workspace_id,
    crypto.randomUUID(),
  );
  test.currentSession.project_permissions!.permissions = [
    "project.view",
    "project.workspaces.read",
    "project.workspaces.write",
  ];
  await act(async () => {
    await test.client.bootstrap(scope.project);
  });
  expect(
    test.client.workspaceLifecycle(saved.cloud_workspace_id)?.operation,
  ).toBe(marker.operation);
  expect(() =>
    test.client.beginWorkspacePublication(
      saved.cloud_workspace_id,
      crypto.randomUUID(),
      null,
      "a".repeat(64),
    ),
  ).toThrow();
});

it("keeps the metadata consumer suspended after a stale active list refresh", async () => {
  const test = await setup(undefined, true);
  fireEvent.click(
    await screen.findByRole("button", { name: /Empty research/ }),
  );
  await confirm();
  await screen.findByText(/Workspace suspension confirmed/);
  expect(
    screen.queryByRole("button", { name: "Review workspace suspension" }),
  ).not.toBeInTheDocument();
  test.setCurrent(saved);
  const refresh = screen.getByRole("button", { name: "Refresh workspaces" });
  fireEvent.click(refresh);
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: "Review workspace suspension" }),
    ).not.toBeInTheDocument(),
  );
  expect(test.writes).toHaveLength(1);
});
