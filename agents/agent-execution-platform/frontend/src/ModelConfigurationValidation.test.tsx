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
import { ModelConfigurationDrafts } from "./ModelConfigurationDrafts";
import { ModelConfigurationOperations } from "./ModelConfigurationOperations";
import { FirstCommitAction } from "./test/first-commit-action";
import type { SessionView } from "./lib/contracts";
import type { ModelConfiguration } from "./lib/model-configurations";
import { createSessionClient } from "./lib/session";
import {
  modelBase,
  modelRecord,
  modelSession,
} from "./test/model-configuration-fixtures";

const clients: ReturnType<typeof createSessionClient>[] = [];
const caches: QueryClient[] = [];
const expires = "2099-01-01T00:00:00Z";
type Write = { path: string; body: unknown; key: string | null };
const reply = (
  value: unknown,
  status = 200,
  location?: string,
  expiry: string | null = expires,
) =>
  new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: new Date().toUTCString(),
      ...(expiry ? { "Idempotency-Key-Expires-At": expiry } : {}),
      ...(location ? { Location: location } : {}),
    },
  });
const validate = () =>
  fireEvent.click(
    screen.getByRole("button", { name: "Validate saved model configuration" }),
  );
const retry = () =>
  fireEvent.click(
    screen.getByRole("button", {
      name: "Retry original configuration validation",
    }),
  );
const refreshStatus = () =>
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh validation operation" }),
  );

async function setup(
  options: {
    mutate?: (
      write: Write,
      index: number,
      success: () => Response,
    ) => Promise<Response>;
    operation?: (record: object) => Response;
    detail?: (head: ModelConfiguration) => Promise<Response>;
    candidate?: ModelConfiguration;
    session?: SessionView;
    select?: boolean;
  } = {},
) {
  let session = options.session ?? modelSession();
  let head = structuredClone(options.candidate ?? modelRecord());
  const operation = {
    operation_id: "validation-operation",
    tenant_id: head.tenant_id,
    application_project_id: head.application_project_id,
    configuration_id: head.configuration_id,
    revision: head.revision,
    candidate_digest: head.candidate_digest,
    kind: "validate",
    state: "succeeded",
    blocking_codes: [],
    created_at: "2026-01-01T00:00:00Z",
  };
  const location = modelBase + "/operations/validation-operation";
  const success = () => reply(operation, 202, location);
  const writes: Write[] = [];
  const reads: string[] = [];
  const fetcher: typeof fetch = async (input, init) => {
    const url = new URL(String(input), "https://example.invalid");
    if (url.pathname === "/v1/session") return reply(session);
    if (init?.method === "POST") {
      const write = {
        path: url.pathname,
        body: JSON.parse(String(init.body)),
        key: new Headers(init.headers).get("Idempotency-Key"),
      };
      writes.push(write);
      return options.mutate
        ? options.mutate(write, writes.length, success)
        : success();
    }
    reads.push(url.pathname);
    if (url.pathname === location)
      return options.operation
        ? options.operation(operation)
        : reply(operation);
    if (url.pathname === modelBase)
      return reply({ items: [head], next_cursor: null });
    return options.detail ? options.detail(head) : reply(head);
  };
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const client = createSessionClient(cache, fetcher);
  clients.push(client);
  await client.bootstrap(session.project_permissions!.application_project_id);
  const ui = () => (
    <ModelConfigurationDrafts
      client={client}
      session={session}
      projectId={session.project_permissions!.application_project_id}
      refreshAccess={vi.fn(async () => undefined)}
    />
  );
  let view = render(ui());
  const select = async () => {
    fireEvent.click(await screen.findByRole("button", { name: /· revision/ }));
    await screen.findByRole("button", {
      name: "Validate saved model configuration",
    });
  };
  if (options.select !== false) await select();
  return {
    writes,
    reads,
    client,
    operation,
    location,
    select,
    setHead: (value: ModelConfiguration) => {
      head = value;
    },
    refresh: async (next: SessionView) => {
      session = next;
      await client.bootstrap(next.project_permissions!.application_project_id);
      view.rerender(ui());
    },
    remount: async () => {
      view.unmount();
      view = render(ui());
      await select();
    },
  };
}

afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.restoreAllMocks();
});

it("validates only the saved candidate and reads its durable result without changing model availability", async () => {
  const app = await setup();
  fireEvent.change(screen.getByLabelText("Requested output token limit"), {
    target: { value: "777" },
  });
  validate();
  await screen.findByText(/Saved configuration validated locally/);
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Refresh validation operation" }),
    ).toBeEnabled(),
  );
  expect(app.writes).toEqual([
    {
      path: modelBase + "/configuration-one/validate",
      body: {
        expected_revision: 1,
        candidate_digest: modelRecord().candidate_digest,
      },
      key: expect.any(String),
    },
  ]);
  expect(screen.getByText("Current revision: 1 · draft")).toBeVisible();
  expect(screen.getByText("Model settings: Not checked")).toBeVisible();
  expect(screen.getByText("Prompt caching: Not checked")).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Review model configuration" }),
  ).toBeEnabled();
  expect(
    screen.getByRole("button", { name: "Review draft disablement" }),
  ).toBeEnabled();
  expect(screen.queryByRole("button", { name: /activate|probe/i })).toBeNull();
  refreshStatus();
  await screen.findByText(/Saved validation operation verified/);
  expect(app.reads).toContain(app.location);
  expect(app.writes).toHaveLength(1);
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(false);
});

it("keeps the original validation receipt separate from a newer current revision", async () => {
  const app = await setup({
    mutate: async (_write, _index, success) => {
      app.setHead(modelRecord(2));
      return success();
    },
  });
  validate();
  await screen.findByText("Current revision: 2 · draft");
  expect(
    screen.getByText(
      /Validation operation: validation-operation.*Saved revision: 1/,
    ),
  ).toBeVisible();
  refreshStatus();
  await screen.findByText(/Saved validation operation verified/);
  expect(app.writes).toHaveLength(1);
  expect(screen.getByLabelText("Requested output token limit")).toBeEnabled();
});

it.each(["disabled", "revoked"] as const)(
  "does not validate a %s candidate",
  async (state) => {
    const app = await setup({ candidate: { ...modelRecord(), state } });
    expect(
      screen.getByRole("button", {
        name: "Validate saved model configuration",
      }),
    ).toBeDisabled();
    expect(app.writes).toHaveLength(0);
  },
);

it("requires both current read and manage permissions without inferring credential authority", async () => {
  const app = await setup({
    session: modelSession(["project.view", "project.models.read"]),
  });
  expect(
    screen.getByRole("button", { name: "Validate saved model configuration" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(0);
  await act(async () =>
    app.refresh(modelSession(["project.view", "project.models.manage"])),
  );
  expect(
    screen.queryByRole("button", {
      name: "Validate saved model configuration",
    }),
  ).toBeNull();
  expect(app.writes).toHaveLength(0);
});

it.each([400, 404, 409, 422])(
  "retains a fresh validation refusal %s until a fresh saved detail is read",
  async (status) => {
    const app = await setup({ mutate: async () => reply({}, status) });
    await waitFor(() =>
      expect(
        screen.getByRole("button", {
          name: "Validate saved model configuration",
        }),
      ).toBeEnabled(),
    );
    validate();
    await screen.findByText(/Validation was refused/);
    expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(false);
    expect(
      screen.getByRole("button", {
        name: "Validate saved model configuration",
      }),
    ).toBeDisabled();
    app.setHead(modelRecord(2));
    fireEvent.click(
      screen.getByRole("button", { name: "Refresh current configuration" }),
    );
    await screen.findByText("Current revision: 2 · draft");
    await waitFor(() =>
      expect(
        screen.getByRole("button", {
          name: "Validate saved model configuration",
        }),
      ).toBeEnabled(),
    );
    expect(app.writes).toHaveLength(1);
  },
);

it.each([202, 409, 422])(
  "keeps exact validation replay identity and resolves only a valid retry %s",
  async (status) => {
    const app = await setup({
      mutate: async (_write, index, success) =>
        index === 1
          ? reply({}, 503)
          : status === 202
            ? success()
            : reply({}, status),
    });
    validate();
    await screen.findByText(/Validation remains unconfirmed/);
    expect(
      screen.getByRole("button", { name: "New model configuration" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Review model configuration" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Review draft disablement" }),
    ).toBeDisabled();
    retry();
    await waitFor(() => expect(app.writes).toHaveLength(2));
    expect(app.writes[1]).toEqual(app.writes[0]);
    if (status === 202) {
      await screen.findByText(/Saved configuration validated locally/);
      expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(
        false,
      );
    } else {
      await waitFor(() =>
        expect(
          screen.getByRole("button", {
            name: "Retry original configuration validation",
          }),
        ).toBeDisabled(),
      );
      expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
    }
  },
);

it("retains validation uncertainty through detail reads, navigation and access refresh", async () => {
  const app = await setup({ mutate: async () => reply({}, 503) });
  validate();
  await screen.findByText(/Validation remains unconfirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh current configuration" }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Refresh current configuration" }),
    ).toBeEnabled(),
  );
  await app.remount();
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
  expect(
    screen.queryByRole("button", {
      name: "Retry original configuration validation",
    }),
  ).toBeNull();
  expect(
    screen.getByRole("button", { name: "Validate saved model configuration" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Review draft disablement" }),
  ).toBeDisabled();
  const session = modelSession();
  session.authorization_revision = 2;
  await act(async () => app.refresh(session));
  await app.select();
  expect(
    screen.getByRole("button", { name: "Validate saved model configuration" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});

it.each(["pending", "retry"] as const)(
  "keeps the original validation %s when current detail wins the race",
  async (mode) => {
    let finish!: () => void;
    const app = await setup({
      mutate: async (_write, index, success) => {
        if (mode === "retry" && index === 1) return reply({}, 503);
        if (mode === "pending")
          await new Promise<void>((resolve) => {
            finish = resolve;
          });
        return success();
      },
    });
    validate();
    await waitFor(() => expect(app.writes).toHaveLength(1));
    if (mode === "retry")
      await screen.findByText(/Validation remains unconfirmed/);
    app.setHead(modelRecord(2));
    fireEvent.click(
      screen.getByRole("button", { name: "Refresh current configuration" }),
    );
    await screen.findByText("Current revision: 2 · draft");
    expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
    if (mode === "pending") await act(async () => finish());
    else {
      expect(
        screen.getByRole("button", {
          name: "Retry original configuration validation",
        }),
      ).toBeEnabled();
      retry();
    }
    await screen.findByText(
      /Validation operation: validation-operation.*Saved revision: 1/,
    );
    expect(screen.getByText("Current revision: 2 · draft")).toBeVisible();
    expect(app.writes).toHaveLength(mode === "pending" ? 1 : 2);
    if (mode === "retry") expect(app.writes[1]).toEqual(app.writes[0]);
    expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(false);
  },
);

it.each([503, 202])(
  "shortens a validation retry after HTTP %d without releasing uncertainty",
  async (status) => {
    const app = await setup({
      mutate: async (_write, index) =>
        reply(
          {},
          status,
          undefined,
          index === 1 ? expires : "2020-01-01T00:00:00Z",
        ),
    });
    validate();
    await screen.findByText(/Validation remains unconfirmed/);
    await act(async () => {
      retry();
    });
    expect(
      screen.getByRole("button", {
        name: "Retry original configuration validation",
      }),
    ).toBeDisabled();
    expect(app.writes).toHaveLength(2);
    expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
  },
);

it.each(["no-expiry", "expired", "pagehide"])(
  "does not resend validation after %s",
  async (mode) => {
    const app = await setup({
      mutate: async () =>
        reply({}, 503, undefined, mode === "no-expiry" ? null : expires),
    });
    validate();
    await screen.findByText(/Validation remains unconfirmed/);
    if (mode === "expired")
      vi.spyOn(Date, "now").mockReturnValue(Date.parse("2100-01-01T00:00:00Z"));
    if (mode === "pagehide") fireEvent(window, new Event("pagehide"));
    retry();
    expect(app.writes).toHaveLength(1);
    expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
  },
);

it("does not extend the original validation retry window on a failed retry", async () => {
  const initial = new Date(Date.now() + 60_000).toISOString();
  const app = await setup({
    mutate: async (_write, index) =>
      reply({}, 503, undefined, index === 1 ? initial : expires),
  });
  validate();
  await screen.findByText(/Validation remains unconfirmed/);
  retry();
  await waitFor(() => expect(app.writes).toHaveLength(2));
  await waitFor(() =>
    expect(
      screen.getByRole("button", {
        name: "Retry original configuration validation",
      }),
    ).toBeEnabled(),
  );
  vi.spyOn(Date, "now").mockReturnValue(Date.parse(initial) + 1);
  retry();
  expect(app.writes).toHaveLength(2);
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
});

it("reports an unconfirmed response to validation started on the first committed control", async () => {
  const session = modelSession();
  const cache = new QueryClient();
  caches.push(cache);
  let writes = 0;
  const client = createSessionClient(cache, async (_input, init) => {
    if (init?.method !== "POST") return reply(session);
    writes++;
    return reply({}, 200);
  });
  clients.push(client);
  await client.bootstrap(session.project_permissions!.application_project_id);
  render(
    <FirstCommitAction button="Validate saved model configuration">
      <ModelConfigurationOperations
        candidate={modelRecord()}
        session={session}
        client={client}
        blocked={false}
        onConfirmed={vi.fn(async () => undefined)}
      />
    </FirstCommitAction>,
  );
  await screen.findByText(/Validation remains unconfirmed/);
  expect(client.hasUnconfirmedCreate("model-configuration")).toBe(true);
  expect(writes).toBe(1);
});

it.each(["wrong-kind", "foreign-scope", "bad-location", "bad-status"])(
  "retains uncertainty for %s validation replies",
  async (change) => {
    const app = await setup({
      mutate: async (_write, _index, success) => {
        const response = success();
        const record = await response.json();
        if (change === "wrong-kind") record.kind = "disable";
        if (change === "foreign-scope") record.application_project_id = "other";
        return reply(
          record,
          change === "bad-status" ? 200 : 202,
          change === "bad-location"
            ? "https://foreign.example.invalid/status"
            : response.headers.get("Location")!,
        );
      },
    });
    validate();
    await screen.findByText(/Validation remains unconfirmed/);
    expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
    expect(
      screen.queryByRole("button", { name: "Refresh validation operation" }),
    ).toBeNull();
    expect(app.writes).toHaveLength(1);
  },
);

it("rejects a changed terminal status receipt without replaying validation", async () => {
  const app = await setup({
    operation: (record) =>
      reply({ ...record, created_at: "2026-01-02T00:00:00Z" }),
  });
  validate();
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Refresh validation operation" }),
    ).toBeEnabled(),
  );
  refreshStatus();
  await screen.findByText(/saved operation could not be verified/);
  expect(app.writes).toHaveLength(1);
  expect(
    screen.getByText(
      /Validation operation: validation-operation.*Saved revision: 1/,
    ),
  ).toBeVisible();
});

it("drops a late validation response after permission loss without granting new writes", async () => {
  let complete!: () => void;
  const app = await setup({
    mutate: async (_write, _index, success) => {
      await new Promise<void>((resolve) => {
        complete = resolve;
      });
      return success();
    },
  });
  validate();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  const session = modelSession(["project.view", "project.models.read"]);
  session.authorization_revision = 2;
  await act(async () => app.refresh(session));
  await app.select();
  await act(async () => complete());
  expect(
    screen.queryByText(/Saved configuration validated locally/),
  ).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Refresh validation operation" }),
  ).toBeNull();
  expect(
    screen.getByRole("button", { name: "Validate saved model configuration" }),
  ).toBeDisabled();
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
});

it("does not expose an old validation result after navigating to a foreign project", async () => {
  const app = await setup();
  validate();
  await screen.findByText(/Saved configuration validated locally/);
  await act(async () => app.refresh(modelSession(undefined, "other-project")));
  expect(
    screen.queryByRole("button", { name: "Refresh validation operation" }),
  ).toBeNull();
  expect(screen.queryByText(/Validation operation:/)).toBeNull();
  expect(app.writes).toHaveLength(1);
});

it("retains a lost revision save across navigation and blocks validation, disablement and fresh saves", async () => {
  const app = await setup({ mutate: async () => reply({}, 503) });
  fireEvent.change(screen.getByLabelText("Requested output token limit"), {
    target: { value: "777" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Review model configuration" }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Save model configuration draft" }),
  );
  await screen.findByText(/save could not be confirmed/);
  expect(app.writes[0].path).toBe(modelBase + "/configuration-one/revisions");
  app.setHead(modelRecord(2));
  await app.remount();
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
  expect(
    screen.getByRole("button", { name: "Validate saved model configuration" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Review draft disablement" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Review model configuration" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "New model configuration" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});
