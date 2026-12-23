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
import { createSessionClient } from "./lib/session";
import type { ModelConfiguration } from "./lib/model-configurations";
import {
  modelBase,
  modelRecord,
  modelScope,
  modelSession,
} from "./test/model-configuration-fixtures";

const caches: QueryClient[] = [];
const clients: ReturnType<typeof createSessionClient>[] = [];
type Write = { body: unknown; key: string | null; path: string };
const expiry = "2099-01-01T00:00:00Z";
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
async function setup(
  mutate?: (
    write: Write,
    index: number,
    success: () => Response,
  ) => Promise<Response>,
  candidate = modelRecord(),
  read?: (
    path: string,
    current: ModelConfiguration,
  ) => Promise<Response> | undefined,
) {
  const session = modelSession();
  let current = structuredClone(candidate);
  const writes: Write[] = [];
  const reads: string[] = [];
  const operation = {
    operation_id: "disable-operation",
    tenant_id: candidate.tenant_id,
    application_project_id: candidate.application_project_id,
    configuration_id: candidate.configuration_id,
    revision: candidate.revision,
    candidate_digest: candidate.candidate_digest,
    kind: "disable",
    state: "succeeded",
    blocking_codes: [],
    created_at: "2026-01-01T00:00:00Z",
  };
  const location = modelBase + "/operations/disable-operation";
  const success = () => {
    current = {
      ...current,
      state: "disabled",
      blocking_codes: ["configuration_disabled"],
    };
    return reply(operation, 202, location);
  };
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
      return mutate ? mutate(write, writes.length, success) : success();
    }
    reads.push(url.pathname);
    if (url.pathname === location) return reply(operation);
    if (url.pathname === modelBase)
      return reply({ items: [current], next_cursor: null });
    return (await read?.(url.pathname, current)) ?? reply(current);
  };
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const client = createSessionClient(cache, fetcher);
  clients.push(client);
  await client.bootstrap(modelScope.project);
  const ui = () => (
    <ModelConfigurationDrafts
      client={client}
      session={session}
      projectId={modelScope.project}
      refreshAccess={vi.fn(async () => undefined)}
    />
  );
  let view = render(ui());
  const select = async () => {
    fireEvent.click(
      await screen.findByRole("button", { name: /· revision 1/ }),
    );
    await screen.findByRole("button", { name: "Review draft disablement" });
  };
  await select();
  return {
    client,
    writes,
    reads,
    operation,
    location,
    select,
    setCurrent: (record: ModelConfiguration) => {
      current = record;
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
  clients.splice(0).forEach((c) => c.dispose());
  caches.splice(0).forEach((c) => c.clear());
  vi.useRealTimers();
});
const review = () =>
  fireEvent.click(
    screen.getByRole("button", { name: "Review draft disablement" }),
  );
const confirm = () =>
  fireEvent.click(
    screen.getByRole("button", { name: "Confirm draft disablement" }),
  );

it("reviews only saved revision/digest, confirms the fence and refreshes operation without resending", async () => {
  const app = await setup();
  fireEvent.change(screen.getByLabelText("Requested output token limit"), {
    target: { value: "777" },
  });
  review();
  expect(app.writes).toHaveLength(0);
  expect(
    screen.getByRole("region", { name: "Review model draft disablement" }),
  ).toHaveTextContent(modelRecord().candidate_digest);
  confirm();
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Review draft disablement" }),
    ).toBeDisabled(),
  );
  await screen.findByText(/Draft disablement confirmed/);
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Refresh disablement operation" }),
    ).toBeEnabled(),
  );
  expect(app.writes[0].body).toEqual({
    expected_revision: 1,
    candidate_digest: modelRecord().candidate_digest,
  });
  expect(app.writes[0].path).toBe(
    modelBase + "/" + modelRecord().configuration_id + "/disable",
  );
  expect(
    screen.getByRole("button", { name: "Review model configuration" }),
  ).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh disablement operation" }),
  );
  await screen.findByText(/Saved disablement operation verified/);
  expect(app.writes).toHaveLength(1);
  expect(app.reads).toContain(app.location);
});

it.each(["active", "disabled", "revoked"] as const)(
  "refuses fresh disable of %s",
  async (state) => {
    const candidate = {
      ...modelRecord(),
      state,
      active_revision: state === "active" ? 1 : null,
    };
    const app = await setup(undefined, candidate);
    expect(
      screen.getByRole("button", { name: "Review draft disablement" }),
    ).toBeDisabled();
    expect(app.writes).toHaveLength(0);
  },
);

it("retains unknown outcome across navigation and a disabled detail read", async () => {
  const app = await setup(async () =>
    reply(
      { ...modelRecord(), kind: "disable" },
      202,
      modelBase + "/operations/unknown",
    ),
  );
  review();
  confirm();
  await screen.findByText(/Disablement remains unconfirmed/);
  expect(
    screen.getByRole("button", { name: "Validate saved model configuration" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "New model configuration" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Review model configuration" }),
  ).toBeDisabled();
  app.setCurrent({
    ...modelRecord(),
    state: "disabled",
    blocking_codes: ["configuration_disabled"],
  });
  await app.remount();
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
  expect(
    screen.queryByRole("button", { name: "Retry original draft disablement" }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "New model configuration" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(1);
});

it.each([202, 409])(
  "retries the exact original command; retry %s has the correct outcome",
  async (status) => {
    const app = await setup(async (_write, index, success) =>
      index === 1
        ? reply({}, 503)
        : status === 202
          ? success()
          : reply({}, status),
    );
    review();
    confirm();
    await screen.findByText(/Disablement remains unconfirmed/);
    fireEvent.click(
      screen.getByRole("button", { name: "Retry original draft disablement" }),
    );
    await waitFor(() => expect(app.writes).toHaveLength(2));
    expect(app.writes[1]).toEqual(app.writes[0]);
    if (status === 202) await screen.findByText(/Draft disablement confirmed/);
    else
      await waitFor(() =>
        expect(
          screen.getByRole("button", {
            name: "Retry original draft disablement",
          }),
        ).toBeDisabled(),
      );
    expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(
      status !== 202,
    );
  },
);

it.each([400, 403, 409, 422])(
  "settles only its own fresh definite refusal %s",
  async (status) => {
    const app = await setup(async () => reply({}, status));
    review();
    confirm();
    if (status === 403)
      await screen.findByRole("button", {
        name: "Refresh configuration access",
      });
    else await screen.findByText(/Disablement was refused/);
    expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(false);
  },
);

it("does not install a late retry window after a page lifecycle event", async () => {
  let finish!: (value: Response) => void;
  const response = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  const app = await setup(async () => response);
  review();
  confirm();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  fireEvent(window, new Event("pagehide"));
  await act(async () => finish(reply({}, 503)));
  await screen.findByText(/Disablement remains unconfirmed/);
  expect(
    screen.getByRole("button", { name: "Retry original draft disablement" }),
  ).toBeDisabled();
});

it("fences a pre-disable detail refresh and obtains a new disabled head", async () => {
  let finishWrite!: () => void;
  let finishOldRead!: () => void;
  let hold = false;
  let held = false;
  const app = await setup(
    async (_write, _index, success) => {
      await new Promise<void>((resolve) => {
        finishWrite = resolve;
      });
      return success();
    },
    modelRecord(),
    async (_path, current) => {
      if (hold && !held) {
        held = true;
        const old = structuredClone(current);
        await new Promise<void>((resolve) => {
          finishOldRead = resolve;
        });
        return reply(old);
      }
      return reply(current);
    },
  );
  review();
  confirm();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  hold = true;
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh current configuration" }),
  );
  await waitFor(() => expect(held).toBe(true));
  await act(async () => {
    finishWrite();
  });
  await screen.findByText(/Draft disablement confirmed/);
  await act(async () => {
    finishOldRead();
  });
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Refresh current configuration" }),
    ).toBeEnabled(),
  );
  expect(
    screen.getByRole("button", { name: "Review model configuration" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Review draft disablement" }),
  ).toBeDisabled();
  expect(
    app.reads.filter(
      (path) => path === modelBase + "/" + modelRecord().configuration_id,
    ),
  ).toHaveLength(3);
  expect(app.writes).toHaveLength(1);
});

it("shortens a disablement retry without releasing uncertainty", async () => {
  const app = await setup(async (_write, index) => {
    const response = reply({}, 503);
    if (index > 1)
      response.headers.set(
        "Idempotency-Key-Expires-At",
        "2020-01-01T00:00:00Z",
      );
    return response;
  });
  review();
  confirm();
  await screen.findByText(/Disablement remains unconfirmed/);
  const button = screen.getByRole("button", {
    name: "Retry original draft disablement",
  });
  await act(async () => {
    fireEvent.click(button);
  });
  expect(button).toBeDisabled();
  expect(app.writes).toHaveLength(2);
  expect(app.client.hasUnconfirmedCreate("model-configuration")).toBe(true);
});
