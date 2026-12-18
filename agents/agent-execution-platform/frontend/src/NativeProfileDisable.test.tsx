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
import { NativeProfileDrafts } from "./NativeProfileDrafts";
import { NativeProfileDisable } from "./NativeProfileDisable";
import { FirstCommitAction } from "./test/first-commit-action";
import { createSessionClient } from "./lib/session";
import type { NativeProfile } from "./lib/native-profiles";
import {
  nativeBase,
  nativeRecord,
  nativeScope,
  nativeSession,
} from "./test/native-profile-fixtures";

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
  candidate = nativeRecord(),
  read?: (
    path: string,
    current: NativeProfile,
  ) => Promise<Response> | undefined,
) {
  const session = nativeSession();
  let current = structuredClone(candidate);
  const writes: Write[] = [];
  const reads: string[] = [];
  const operation = {
    operation_id: "disable-operation",
    tenant_id: candidate.tenant_id,
    application_project_id: candidate.application_project_id,
    resource_id: candidate.profile_id,
    environment_id: candidate.environment_id,
    native_resource_kind: "native_integration_profile",
    expected_revision: candidate.revision,
    kind: "disable_native_resource",
    state: "succeeded",
    blocking_codes: [],
    created_at: "2026-01-01T00:00:00Z",
  };
  const location = `/v1/tenants/${candidate.tenant_id}/agent-administration/administration-operations/disable-operation`;
  const success = () => {
    current = {
      ...current,
      state: "disabled",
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
    if (url.pathname === nativeBase)
      return reply({ items: [current], next_cursor: null });
    return (await read?.(url.pathname, current)) ?? reply(current);
  };
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const client = createSessionClient(cache, fetcher);
  clients.push(client);
  await client.bootstrap(nativeScope.project);
  const ui = () => (
    <NativeProfileDrafts
      client={client}
      session={session}
      projectId={nativeScope.project}
      refreshAccess={vi.fn(async () => undefined)}
    />
  );
  let view = render(ui());
  const select = async () => {
    fireEvent.click(
      await screen.findByRole("button", { name: /· revision 1/ }),
    );
    await screen.findByRole("button", {
      name: "Review native draft disablement",
    });
  };
  await select();
  return {
    client,
    writes,
    reads,
    operation,
    location,
    select,
    setCurrent: (record: NativeProfile) => {
      current = record;
    },
    remount: async () => {
      view.unmount();
      view = render(ui());
      await select();
    },
  };
}
it("keeps the first native profile disablement review open", async () => {
  const fixture = nativeSession();
  const cache = new QueryClient();
  caches.push(cache);
  const client = createSessionClient(cache, async () => reply(fixture));
  clients.push(client);
  const current = await client.bootstrap(nativeScope.project);
  render(
    <FirstCommitAction button="Review native draft disablement">
      <NativeProfileDisable
        session={current}
        client={client}
        candidate={nativeRecord()}
        blocked={false}
        onConfirmed={vi.fn(async () => undefined)}
      />
    </FirstCommitAction>,
  );
  expect(
    screen.getByRole("button", { name: "Confirm native draft disablement" }),
  ).toBeEnabled();
});

afterEach(() => {
  cleanup();
  clients.splice(0).forEach((c) => c.dispose());
  caches.splice(0).forEach((c) => c.clear());
  vi.useRealTimers();
});
const review = async () => {
  const button = await waitFor(() => {
    const current = screen.getByRole("button", {
      name: "Review native draft disablement",
    });
    expect(current).toBeEnabled();
    return current;
  });
  fireEvent.click(button);
  await screen.findByRole("button", {
    name: "Confirm native draft disablement",
  });
};
const confirm = () =>
  fireEvent.click(
    screen.getByRole("button", { name: "Confirm native draft disablement" }),
  );

it("reviews only saved revision/digest, confirms the fence and refreshes operation without resending", async () => {
  const app = await setup();
  fireEvent.change(screen.getByLabelText("Requested maximum concurrency"), {
    target: { value: "777" },
  });
  await review();
  expect(app.writes).toHaveLength(0);
  expect(
    screen.getByRole("region", { name: "Review native draft disablement" }),
  ).toHaveTextContent(nativeRecord().configuration_digest);
  confirm();
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Review native draft disablement" }),
    ).toBeDisabled(),
  );
  await screen.findByText(/Draft disablement confirmed/);
  await waitFor(() =>
    expect(
      screen.getByRole("button", {
        name: "Refresh native disablement operation",
      }),
    ).toBeEnabled(),
  );
  expect(app.writes[0].body).toEqual({
    expected_revision: 1,
  });
  expect(app.writes[0].path).toBe(
    nativeBase + "/" + nativeRecord().profile_id + "/disable",
  );
  expect(
    screen.getByRole("button", { name: "Review native integration profile" }),
  ).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", {
      name: "Refresh native disablement operation",
    }),
  );
  await screen.findByText(/Saved disablement operation verified/);
  expect(app.writes).toHaveLength(1);
  expect(app.reads).toContain(app.location);
});

it("refuses fresh disable of an already disabled profile", async () => {
  const app = await setup(undefined, { ...nativeRecord(), state: "disabled" });
  expect(
    screen.getByRole("button", { name: "Review native draft disablement" }),
  ).toBeDisabled();
  expect(app.writes).toHaveLength(0);
});

it("retains unknown outcome across navigation and a disabled detail read", async () => {
  const app = await setup(async () =>
    reply(
      { ...nativeRecord(), kind: "disable" },
      202,
      nativeBase + "/operations/unknown",
    ),
  );
  await review();
  confirm();
  await screen.findByText(/Disablement remains unconfirmed/);
  expect(
    screen.getByRole("button", { name: "New native integration profile" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Review native integration profile" }),
  ).toBeDisabled();
  app.setCurrent({
    ...nativeRecord(),
    state: "disabled",
  });
  await app.remount();
  expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(true);
  expect(
    screen.queryByRole("button", {
      name: "Retry original native draft disablement",
    }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "New native integration profile" }),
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
    await review();
    confirm();
    await screen.findByText(/Disablement remains unconfirmed/);
    fireEvent.click(
      screen.getByRole("button", {
        name: "Retry original native draft disablement",
      }),
    );
    await waitFor(() => expect(app.writes).toHaveLength(2));
    expect(app.writes[1]).toEqual(app.writes[0]);
    if (status === 202) await screen.findByText(/Draft disablement confirmed/);
    else
      await waitFor(() =>
        expect(
          screen.getByRole("button", {
            name: "Retry original native draft disablement",
          }),
        ).toBeDisabled(),
      );
    expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(
      status !== 202,
    );
  },
);

it.each([400, 403, 409, 422])(
  "settles only its own fresh definite refusal %s",
  async (status) => {
    const app = await setup(async () => reply({}, status));
    await review();
    confirm();
    if (status === 403)
      await screen.findByRole("button", {
        name: "Refresh configuration access",
      });
    else await screen.findByText(/Disablement was refused/);
    expect(app.client.hasUnconfirmedCreate("native-profile")).toBe(false);
  },
);

it("does not install a late retry window after a page lifecycle event", async () => {
  let finish!: (value: Response) => void;
  const response = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  const app = await setup(async () => response);
  await review();
  confirm();
  await waitFor(() => expect(app.writes).toHaveLength(1));
  fireEvent(window, new Event("pagehide"));
  await act(async () => finish(reply({}, 503)));
  await screen.findByText(/Disablement remains unconfirmed/);
  expect(
    screen.getByRole("button", {
      name: "Retry original native draft disablement",
    }),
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
    nativeRecord(),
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
  await review();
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
    screen.getByRole("button", { name: "Review native integration profile" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Review native draft disablement" }),
  ).toBeDisabled();
  expect(
    app.reads.filter(
      (path) => path === nativeBase + "/" + nativeRecord().profile_id,
    ),
  ).toHaveLength(3);
  expect(app.writes).toHaveLength(1);
});
