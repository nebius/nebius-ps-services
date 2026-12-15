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
import { ModelCredentials } from "./ModelCredentials";
import type { SessionView } from "./lib/contracts";
import type { ModelConnectionContracts } from "./lib/model-connections";
import {
  modelCredentialOperationPath,
  modelCredentialPath,
} from "./lib/model-connections";
import { createSessionClient } from "./lib/session";
import {
  federationJson as json,
  federationSession,
} from "./test/federation-fixtures";

type Connection = ModelConnectionContracts["ModelConnection"];
type Operation = ModelConnectionContracts["ModelConnectionOperation"];
type Write = { path: string; body: Record<string, unknown>; headers: Headers };
const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
function record(owner: "tenant" | "project" = "project"): Connection {
  return {
    connection_id: "connection-one",
    tenant_id: "tenant-one",
    owner_scope: owner,
    application_project_id: owner === "project" ? "project-one" : null,
    revision: 7,
    candidate_digest:
      "b993dd4a8a6e15fa0a299c69a2c4b0520e9318a9fe798289e2fc5d835c05de58",
    settings: {
      name: "Saved model",
      environment_id: "environment-one",
      provider_profile_id: "profile-one",
      provider_metadata: {
        kind: "self_hosted",
        locality: "locality-one",
        budget_owner_ref: "budget-one",
      },
    },
    credential_connection_id: "credential-reference",
    credential_generation: 2,
    active_revision: 4,
    state: "draft",
    blocking_codes: ["provider_not_qualified"],
  };
}
function outcome(
  connection: Connection,
  state: Operation["state"] = "accepted",
): Operation {
  return {
    operation_id: "operation-one",
    tenant_id: connection.tenant_id,
    application_project_id: connection.application_project_id,
    owner_scope: connection.owner_scope,
    connection_id: connection.connection_id,
    revision: 7,
    kind: "credentials",
    state,
    blocking_codes: [],
    created_at: "2026-12-04T00:00:00Z",
  };
}
function view(): SessionView {
  return {
    ...federationSession(["tenant.models.manage", "tenant.credentials.manage"]),
    project_permissions: {
      application_project_id: "project-one",
      authorization_revision: 1,
      permissions: ["project.models.read", "project.credentials.manage"],
    },
  };
}
async function setup(
  options: {
    owner?: "tenant" | "project";
    session?: SessionView;
    write?: (write: Write) => Promise<Response>;
    read?: (path: string) => Promise<Response>;
  } = {},
) {
  let session = options.session ?? view();
  const connection = record(options.owner);
  const writes: Write[] = [],
    reads: string[] = [];
  const queries = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(queries);
  const client = createSessionClient(queries, async (input, init) => {
    const path = String(input);
    if (path.startsWith("/v1/session")) return json(session);
    if (path === "/auth/logout") return json({});
    if (init?.method === "POST") {
      const write = {
        path,
        body: JSON.parse(String(init.body)) as Record<string, unknown>,
        headers: new Headers(init.headers),
      };
      writes.push(write);
      const field = screen.queryByLabelText("Model API key");
      if (field) expect(field).toHaveValue("");
      return options.write
        ? options.write(write)
        : json(
            outcome(connection),
            202,
            modelCredentialOperationPath(connection, "operation-one"),
          );
    }
    reads.push(path);
    return options.read
      ? options.read(path)
      : json(
          outcome(connection),
          200,
          modelCredentialOperationPath(connection, "operation-one"),
        );
  });
  clients.push(client);
  const project = session.project_permissions?.application_project_id;
  let current = await client.bootstrap(project);
  const refreshAccess = vi.fn(async () => {
    current = await client.bootstrap(project);
  });
  function component(value = connection, disabled = false) {
    return (
      <ModelCredentials
        client={client}
        session={current}
        connection={value}
        disabled={disabled}
        refreshAccess={refreshAccess}
      />
    );
  }
  const rendered = render(component());
  return {
    client,
    queries,
    connection,
    writes,
    reads,
    rendered,
    component,
    async refresh(next = session) {
      session = next;
      await act(async () => {
        await refreshAccess();
      });
      rendered.rerender(component());
    },
  };
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
});
function enter(value = ["unit", "only", "material"].join(" ")) {
  fireEvent.change(screen.getByLabelText("Model API key"), {
    target: { value },
  });
  return value;
}
function submit() {
  fireEvent.click(
    screen.getByRole("button", { name: "Stage model credential" }),
  );
}

it.each(["tenant", "project"] as const)(
  "stages once for %s with independent credential authority and no promotion",
  async (owner) => {
    const app = await setup({ owner });
    const value = enter(" \tα" + String.fromCodePoint(0x1f30d) + " ");
    expect(screen.getByLabelText("Model API key")).toHaveAttribute(
      "type",
      "password",
    );
    expect(screen.getByLabelText("Model API key")).not.toHaveAttribute(
      "maxlength",
    );
    submit();
    await screen.findByText(
      "Credential staging accepted; confirmation is pending.",
    );
    expect(app.writes).toHaveLength(1);
    expect(app.writes[0]?.path).toBe(modelCredentialPath(app.connection));
    expect(app.writes[0]?.body).toEqual({
      expected_revision: 7,
      candidate_digest:
        "b993dd4a8a6e15fa0a299c69a2c4b0520e9318a9fe798289e2fc5d835c05de58",
      expected_credential_generation: 2,
      secret_value: value,
    });
    expect(app.writes[0]?.headers.get("Idempotency-Key")).toMatch(
      /^[A-Za-z0-9_-]{16,128}$/,
    );
    expect(app.writes[0]?.headers.get("X-CSRF-Token")).toBe("fixture-csrf");
    expect(app.writes[0]?.headers.get("X-AEP-Contract-Identity")).toMatch(
      /^[a-f0-9]{64}$/,
    );
    expect(app.connection).toMatchObject({
      active_revision: 4,
      credential_generation: 2,
      state: "draft",
      blocking_codes: ["provider_not_qualified"],
    });
    expect(JSON.stringify(app.queries.getQueryCache().getAll())).not.toContain(
      value,
    );
    expect(document.body.textContent).not.toContain(value);
    expect(localStorage.length + sessionStorage.length).toBe(0);
  },
);
it.each([
  { permissions: ["project.models.read"] as const },
  { permissions: ["project.credentials.manage"] as const },
  { permissions: ["project.models.manage"] as const },
  { permissions: [] as const },
])(
  "hides staging without both existing visibility and credential permission %#",
  async ({ permissions }) => {
    const session = view();
    session.project_permissions!.permissions = [...permissions];
    const app = await setup({ session });
    expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
    expect(app.writes).toEqual([]);
    expect(app.reads).toEqual([]);
  },
);
it.each(["paste", "drop"])(
  "rejects multiline %s before password normalization",
  async (event) => {
    const app = await setup();
    enter();
    const data = { getData: () => "first\r\nsecond" };
    const field = screen.getByLabelText("Model API key");
    const admitted =
      event === "paste"
        ? fireEvent.paste(field, { clipboardData: data })
        : fireEvent.drop(field, { dataTransfer: data });
    expect(admitted).toBe(false);
    expect(field).toHaveValue("");
    expect(
      screen.getByText(/Multiline paste or drop was rejected/),
    ).toBeInTheDocument();
    expect(app.writes).toEqual([]);
  },
);
it("clears invalid material without creating an attempt or sending a request", async () => {
  const app = await setup();
  enter("x".repeat(65537));
  submit();
  await screen.findByText(/Enter 1–65,536 Unicode characters/);
  expect(screen.getByLabelText("Model API key")).toHaveValue("");
  expect(app.writes).toEqual([]);
  expect(
    app.client.modelCredentialAttempt({
      owner: "project",
      projectId: "project-one",
      connectionId: "connection-one",
    }),
  ).toBeNull();
});
it("keeps lost ingress locked across navigation/access refresh and recovers only by its original key", async () => {
  const app = await setup({
    write: async () => {
      throw new Error("Lost response");
    },
  });
  const value = enter();
  submit();
  await screen.findByText(/The credential outcome could not be confirmed/);
  app.rendered.rerender(<div />);
  app.rendered.rerender(app.component());
  await app.refresh();
  expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "Check credential submission" }),
  );
  await screen.findByText(
    "Credential staging accepted; confirmation is pending.",
  );
  expect(app.reads).toEqual([
    `${modelCredentialPath(app.connection)}/operations/${app.writes[0]?.headers.get("Idempotency-Key")}`,
  ]);
  expect(app.writes).toHaveLength(1);
  expect(JSON.stringify(app.queries.getQueryCache().getAll())).not.toContain(
    value,
  );
});
it.each([404, 409, 500])(
  "does not treat lookup %s as permission to resend",
  async (status) => {
    const app = await setup({
      write: async () => {
        throw new Error("Lost response");
      },
      read: async () => json({}, status),
    });
    enter();
    submit();
    await screen.findByText(/The credential outcome could not be confirmed/);
    fireEvent.click(
      screen.getByRole("button", { name: "Check credential submission" }),
    );
    await waitFor(() => expect(app.reads).toHaveLength(1));
    expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
    expect(app.writes).toHaveLength(1);
  },
);
it.each([null, "/v1/tenants/other/model-connections/operations/operation-one"])(
  "retains uncertainty for missing/foreign ingress Location %#",
  async (location) => {
    const app = await setup({
      write: async () => json(outcome(record()), 202, location ?? undefined),
    });
    enter();
    submit();
    await screen.findByText(/The credential outcome could not be confirmed/);
    expect(
      screen.queryByText(/Submission: operation-one/),
    ).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
    expect(app.writes).toHaveLength(1);
  },
);
it("reconciles an original revision using independently refreshed current candidate CAS", async () => {
  const app = await setup({
    read: async () =>
      json({
        ...record(),
        revision: 9,
        settings: { ...record().settings, name: "Current model" },
        candidate_digest:
          "03b340b77c83c2d6346adc329d8d5f3306b220e43822ee30e50385819e00f8f8",
      }),
    write: async (write) =>
      json(
        outcome(
          record(),
          write.path.endsWith("/reconcile") ? "succeeded" : "accepted",
        ),
        write.path.endsWith("/reconcile") ? 200 : 202,
        modelCredentialOperationPath(record(), "operation-one"),
      ),
  });
  enter();
  submit();
  await screen.findByText(
    "Credential staging accepted; confirmation is pending.",
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh and reconcile credential" }),
  );
  await screen.findByText(
    "Credential staged. Provider qualification and model activation are unchanged.",
  );
  expect(app.writes).toHaveLength(2);
  expect(app.writes[1]?.body).toEqual({
    expected_revision: 9,
    candidate_digest:
      "03b340b77c83c2d6346adc329d8d5f3306b220e43822ee30e50385819e00f8f8",
  });
  expect(app.writes[1]?.headers.get("Idempotency-Key")).not.toBe(
    app.writes[0]?.headers.get("Idempotency-Key"),
  );
  expect(app.connection.revision).toBe(7);
  expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
});
it.each(["succeeded", "failed"] as const)(
  "retains the barrier after terminal %s",
  async (state) => {
    const app = await setup({
      write: async () =>
        json(
          outcome(record(), state),
          202,
          modelCredentialOperationPath(record(), "operation-one"),
        ),
    });
    enter();
    submit();
    await screen.findByText(
      state === "succeeded"
        ? /Credential staged\./
        : /Credential staging failed\./,
    );
    await app.refresh();
    expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
    expect(
      screen.getByText(/does not prove custody was released/),
    ).toBeInTheDocument();
    expect(app.writes).toHaveLength(1);
  },
);
it("clears the field on permission revocation and retains uncertainty if access returns", async () => {
  const app = await setup({
    write: async () => {
      throw new Error("Lost response");
    },
  });
  enter();
  const denied = view();
  denied.project_permissions!.permissions = ["project.models.read"];
  await app.refresh(denied);
  expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
  await app.refresh(view());
  expect(screen.getByLabelText("Model API key")).toHaveValue("");
  enter();
  submit();
  await screen.findByText(/The credential outcome could not be confirmed/);
  await app.refresh(denied);
  await app.refresh(view());
  expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
  expect(app.writes).toHaveLength(1);
});
it("fences a late response after access refresh without erasing the original attempt", async () => {
  let release: (response: Response) => void = () => undefined;
  const app = await setup({
    write: () =>
      new Promise((resolve) => {
        release = resolve;
      }),
  });
  enter();
  submit();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  await app.refresh();
  await act(async () =>
    release(
      json(
        outcome(record(), "succeeded"),
        202,
        modelCredentialOperationPath(record(), "operation-one"),
      ),
    ),
  );
  expect(screen.queryByText(/Credential staged\./)).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
});
it("clears unsent material when parent draft editing becomes unavailable", async () => {
  const app = await setup();
  enter();
  app.rendered.rerender(app.component(app.connection, true));
  expect(screen.getByLabelText("Model API key")).toHaveValue("");
  expect(
    screen.getByRole("button", { name: "Stage model credential" }),
  ).toBeDisabled();
  expect(app.writes).toEqual([]);
});

it.each([{ revision: 6 }, { connection_id: "foreign" }])(
  "refuses reconciliation after stale or foreign detail %#",
  async (change) => {
    const app = await setup({
      read: async () => json({ ...record(), ...change }),
    });
    enter();
    submit();
    await screen.findByText(
      "Credential staging accepted; confirmation is pending.",
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Refresh and reconcile credential" }),
    );
    await screen.findByText(/The credential outcome could not be confirmed/);
    expect(app.writes).toHaveLength(1);
  },
);

it("does not adopt a competing 409 operation hint as the original secret attempt", async () => {
  const app = await setup({
    write: async () =>
      json(
        {},
        409,
        modelCredentialOperationPath(record(), "competing-operation"),
      ),
    read: async () => json({}, 404),
  });
  enter();
  submit();
  await screen.findByText(/The credential outcome could not be confirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Check credential submission" }),
  );
  await waitFor(() => expect(app.reads).toHaveLength(1));
  expect(app.reads[0]).toContain(
    `/credentials/operations/${app.writes[0]?.headers.get("Idempotency-Key")}`,
  );
  expect(app.reads[0]).not.toContain("competing-operation");
  expect(app.writes).toHaveLength(1);
});

it.each([401, 403])(
  "fences credential actions after HTTP %s without erasing uncertainty",
  async (status) => {
    const app = await setup({ write: async () => json({}, status) });
    enter();
    submit();
    await screen.findByRole("button", { name: "Refresh credential access" });
    expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Check credential submission" }),
    ).not.toBeInTheDocument();
    await app.refresh();
    expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
    expect(app.writes).toHaveLength(1);
  },
);

it("clears access on contract mismatch and never replays the secret", async () => {
  const app = await setup({
    write: async () =>
      new Response(JSON.stringify({ status: 409, code: "contract_mismatch" }), {
        status: 409,
        headers: { "Content-Type": "application/problem+json" },
      }),
  });
  enter();
  submit();
  await screen.findByRole("button", { name: "Refresh credential access" });
  expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
  await app.refresh();
  expect(screen.queryByLabelText("Model API key")).not.toBeInTheDocument();
  expect(app.writes).toHaveLength(1);
});
it("preserves credential status reads while metadata writes are uncertain", async () => {
  const app = await setup();
  enter();
  submit();
  await screen.findByText(
    "Credential staging accepted; confirmation is pending.",
  );
  act(() => {
    app.client.beginCreate("project-model");
  });
  expect(
    screen.getByRole("button", { name: "Refresh and reconcile credential" }),
  ).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "Check credential submission" }),
  );
  await waitFor(() => expect(app.reads).toHaveLength(1));
  expect(app.writes).toHaveLength(1);
  expect(app.client.hasUnconfirmedCreate("project-model")).toBe(true);
});
it("does not reconcile when metadata becomes uncertain during the awaited detail read", async () => {
  let finish!: (value: Response) => void;
  const app = await setup({
    read: async () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  enter();
  submit();
  await screen.findByText(
    "Credential staging accepted; confirmation is pending.",
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh and reconcile credential" }),
  );
  await waitFor(() => expect(app.reads).toHaveLength(1));
  act(() => {
    app.client.beginCreate("project-model");
  });
  await act(async () => finish(json(record())));
  expect(app.writes).toHaveLength(1);
  expect(app.client.hasUnconfirmedCreate("project-model")).toBe(true);
});

it.each([
  "ingress",
  "lookup",
  "status",
  "detail",
  "digest",
  "binding",
  "reconcile",
] as const)(
  "keeps recovery scoped and never resends sensitive input on a bad %s response",
  async (stage) => {
    const c = record(),
      location = modelCredentialOperationPath(c, "operation-one");
    const app = await setup({
      write: async (w) => {
        if (stage === "lookup") throw new Error("Lost response");
        const reconcile = w.path.endsWith("/reconcile");
        return json(
          outcome(
            c,
            reconcile || stage === "ingress" ? "succeeded" : "accepted",
          ),
          reconcile ? 202 : stage === "ingress" ? 200 : 202,
          location,
        );
      },
      read: async () => {
        if (stage === "lookup" || stage === "status")
          return json(outcome(c, "succeeded"), 202, location);
        if (stage === "digest")
          return json({
            ...c,
            settings: { ...c.settings, name: "Substitution" },
          });
        if (stage === "binding")
          return json({
            ...c,
            revision: 8,
            credential_connection_id: "foreign",
          });
        return json(c, stage === "detail" ? 206 : 200);
      },
    });
    enter();
    await act(async () => {
      submit();
    });
    if (stage !== "ingress")
      await act(async () => {
        fireEvent.click(
          screen.getByRole("button", {
            name:
              stage === "lookup" || stage === "status"
                ? "Check credential submission"
                : "Refresh and reconcile credential",
          }),
        );
      });
    expect(screen.queryByText(/Credential staged\./)).toBeNull();
    expect(
      screen.getByText(/The credential outcome could not be confirmed/),
    ).toBeVisible();
    expect(screen.queryByLabelText("Model API key")).toBeNull();
    expect(app.writes.filter((w) => "secret_value" in w.body)).toHaveLength(1);
    expect(app.writes).toHaveLength(stage === "reconcile" ? 2 : 1);
  },
);
