import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import {
  scope,
  cancellation,
  detail,
  json,
  admission,
  setup,
  messageAdmission,
  sendMessage,
} from "./test/support-ticket-fixtures";

it("reviews cancellation without chat permission and displays only its received fence", async () => {
  const test = await setup({
    path: scope + "/cases/case-1",
    permissions: ["case.read", "task.cancel"],
    post: async () => admission(202, cancellation, "/v1/commands/cancel-one"),
  });
  fireEvent.change(await screen.findByLabelText("Cancellation reason"), {
    target: { value: "Please stop work on this ticket" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Review ticket cancellation" }),
  );
  expect(test.writes).toHaveLength(0);
  const confirm = await screen.findByRole("button", {
    name: "Confirm ticket cancellation",
  });
  expect(
    screen.getByRole("group", { name: "Review ticket cancellation" }),
  ).toHaveTextContent("Please stop work on this ticket");
  fireEvent.click(confirm);
  await screen.findByText(/Cancellation admission confirmed/);
  expect(test.writes).toHaveLength(1);
  expect(test.writes[0].path).toBe("/v1/cases/case-1/cancel");
  expect(test.writes[0].body).toEqual({
    reason: "Please stop work on this ticket",
    generation: 1,
    expected_objective_revision: 1,
  });
  expect(
    screen.getByRole("region", { name: "Ticket cancellation" }),
  ).toHaveTextContent("Cleanup remains pending");
  expect(screen.getByText("Phase: received")).toBeInTheDocument();
  expect(test.client.caseCancellation("case-1", 1)?.state).toBe("received");
});
const cancellationPermissions = [
  "chat.use",
  "case.read",
  "case.contribute",
  "task.cancel",
];
async function cancellationSetup(options: Parameters<typeof setup>[0] = {}) {
  const h = await setup({
    path: scope + "/cases/case-1",
    permissions: cancellationPermissions,
    post: async () => admission(202, cancellation, "/v1/commands/cancel-one"),
    ...options,
  });
  await screen.findByRole("article", { name: "Ticket metadata" });
  return h;
}
async function reviewCancellation(reason = "  Stop this work\n😀  ") {
  fireEvent.change(screen.getByLabelText("Cancellation reason"), {
    target: { value: reason },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Review ticket cancellation" }),
  );
  return screen.findByRole("button", { name: "Confirm ticket cancellation" });
}
async function cancelTicket() {
  fireEvent.click(await reviewCancellation());
}
it.each([
  ["unavailable", 503, cancellation],
  [
    "foreign",
    202,
    { ...cancellation, command: { ...cancellation.command, case_id: "other" } },
  ],
  ["malformed", 202, { ...cancellation, cleanup_pending: false }],
] as const)(
  "keeps %s cancellation fenced until an explicit exact retry succeeds",
  async (_name, status, value) => {
    const h = await cancellationSetup({
      post: async (_write, count) =>
        count === 1
          ? admission(status, value, "/v1/commands/cancel-one")
          : admission(202, cancellation, "/v1/commands/cancel-one"),
    });
    await cancelTicket();
    await screen.findByText(/Cancellation remains unconfirmed/);
    expect(h.writes).toHaveLength(1);
    expect(screen.getByLabelText("New ticket message")).toBeDisabled();
    fireEvent.click(
      screen.getByRole("button", { name: "Refresh ticket metadata" }),
    );
    await waitFor(() =>
      expect(
        h.calls.filter((path) => path === "/v1/cases/case-1"),
      ).toHaveLength(2),
    );
    expect(h.client.caseCancellation("case-1", 1)?.state).toBe("unconfirmed");
    expect(h.writes).toHaveLength(1);
    fireEvent.click(
      screen.getByRole("button", {
        name: "Retry original cancellation request",
      }),
    );
    await screen.findByText(/Cancellation admission confirmed/);
    expect(h.writes).toHaveLength(2);
    expect(h.writes[1].body).toEqual(h.writes[0].body);
    expect(h.writes[1].key).toBe(h.writes[0].key);
    expect(h.writes[1].path).toBe(h.writes[0].path);
    expect(h.client.caseCancellation("case-1", 1)?.state).toBe("received");
    expect(screen.getByLabelText("New ticket message")).toBeDisabled();
  },
);
it("does not let a denied retry clear an earlier uncertain cancellation", async () => {
  const h = await cancellationSetup({
    post: async (_write, count) =>
      admission(count === 1 ? 503 : 409, {}, "/v1/commands/cancel-one"),
  });
  await cancelTicket();
  await screen.findByText(/Cancellation remains unconfirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Retry original cancellation request" }),
  );
  await waitFor(() => expect(h.writes).toHaveLength(2));
  await waitFor(() =>
    expect(
      screen.getByRole("button", {
        name: "Retry original cancellation request",
      }),
    ).toBeDisabled(),
  );
  expect(h.client.caseCancellation("case-1", 1)?.state).toBe("unconfirmed");
  expect(screen.getByLabelText("New ticket message")).toBeDisabled();
  expect(h.writes[1].key).toBe(h.writes[0].key);
});
it("releases only a definitely refused first cancellation request", async () => {
  const h = await cancellationSetup({ post: async () => admission(409, {}) });
  await cancelTicket();
  await screen.findByText(/Cancellation was refused/);
  expect(h.client.caseCancellation("case-1", 1)).toBeNull();
  expect(screen.getByLabelText("New ticket message")).toBeEnabled();
  expect(
    screen.queryByRole("button", { name: "Confirm ticket cancellation" }),
  ).not.toBeInTheDocument();
});
it("keeps only the cancellation marker across remount", async () => {
  const h = await cancellationSetup({ post: async () => admission(503, {}) });
  await cancelTicket();
  await screen.findByText(/Cancellation remains unconfirmed/);
  h.remount();
  await screen.findByText(
    /An earlier cancellation request remains unconfirmed/,
  );
  expect(screen.getByLabelText("New ticket message")).toBeDisabled();
  expect(
    screen.queryByLabelText("Cancellation reason"),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", {
      name: "Retry original cancellation request",
    }),
  ).not.toBeInTheDocument();
  expect(h.writes).toHaveLength(1);
});
it("keeps the barrier after cancellation permission loss and access refresh", async () => {
  const h = await cancellationSetup({ post: async () => admission(503, {}) });
  await cancelTicket();
  await screen.findByText(/Cancellation remains unconfirmed/);
  await h.change(["chat.use", "case.read", "case.contribute"]);
  await screen.findByRole("article", { name: "Ticket metadata" });
  expect(h.client.caseCancellation("case-1", 1)?.state).toBe("unconfirmed");
  expect(screen.getByLabelText("New ticket message")).toBeDisabled();
  expect(
    screen.queryByRole("button", {
      name: "Retry original cancellation request",
    }),
  ).not.toBeInTheDocument();
  expect(h.writes).toHaveLength(1);
});
it.each(["pagehide", "pageshow", "visibilitychange"])(
  "invalidates the original retry on %s without resolving uncertainty",
  async (event) => {
    const h = await cancellationSetup({ post: async () => admission(503, {}) });
    await cancelTicket();
    await screen.findByText(/Cancellation remains unconfirmed/);
    fireEvent(
      event === "visibilitychange" ? document : window,
      new Event(event),
    );
    expect(
      screen.getByRole("button", {
        name: "Retry original cancellation request",
      }),
    ).toBeDisabled();
    expect(h.client.caseCancellation("case-1", 1)?.state).toBe("unconfirmed");
  },
);
it("does not install a retry window from a response after page invalidation", async () => {
  let finish: ((r: Response) => void) | undefined;
  const h = await cancellationSetup({
    post: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await cancelTicket();
  await waitFor(() => expect(h.writes).toHaveLength(1));
  fireEvent(window, new Event("pagehide"));
  await act(async () => finish!(admission(503, {})));
  await screen.findByText(/Cancellation remains unconfirmed/);
  expect(
    screen.getByRole("button", { name: "Retry original cancellation request" }),
  ).toBeDisabled();
});
it("keeps cancellation unknown when access refresh aborts its transport before a late response", async () => {
  let finish: ((r: Response) => void) | undefined;
  const h = await cancellationSetup({
    post: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await cancelTicket();
  await waitFor(() => expect(h.writes).toHaveLength(1));
  await h.change(["chat.use", "case.read", "case.contribute"]);
  await act(async () =>
    finish!(admission(202, cancellation, "/v1/commands/cancel-one")),
  );
  await screen.findByRole("article", { name: "Ticket metadata" });
  expect(h.client.caseCancellation("case-1", 1)?.state).toBe("unconfirmed");
  expect(
    screen.queryByRole("article", { name: "Cancellation admission receipt" }),
  ).not.toBeInTheDocument();
  expect(screen.getByLabelText("New ticket message")).toBeDisabled();
});
it("settles an exact late acknowledgement after remount without restoring the original reason or receipt", async () => {
  let finish: ((r: Response) => void) | undefined;
  const h = await cancellationSetup({
    post: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  });
  await cancelTicket();
  await waitFor(() => expect(h.writes).toHaveLength(1));
  h.remount();
  await screen.findByText(
    /An earlier cancellation request remains unconfirmed/,
  );
  await act(async () =>
    finish!(admission(202, cancellation, "/v1/commands/cancel-one")),
  );
  await screen.findByText(/Cancellation admission is fenced/);
  expect(h.client.caseCancellation("case-1", 1)?.state).toBe("received");
  expect(
    screen.queryByRole("article", { name: "Cancellation admission receipt" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByLabelText("Cancellation reason"),
  ).not.toBeInTheDocument();
  expect(screen.getByLabelText("New ticket message")).toBeDisabled();
});
it("invalidates reviewed cancellation when the reason changes", async () => {
  const h = await cancellationSetup();
  await reviewCancellation();
  fireEvent.change(screen.getByLabelText("Cancellation reason"), {
    target: { value: "Changed intent" },
  });
  expect(
    screen.queryByRole("button", { name: "Confirm ticket cancellation" }),
  ).not.toBeInTheDocument();
  expect(h.writes).toHaveLength(0);
});
it("invalidates reviewed cancellation when the objective revision changes", async () => {
  let reads = 0;
  const h = await cancellationSetup({
    get: async () =>
      json({
        ...detail,
        objective_revision: ++reads,
        projection_version: reads - 1,
      }),
  });
  await reviewCancellation();
  fireEvent.click(
    screen.getByRole("button", { name: "Refresh ticket metadata" }),
  );
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: "Confirm ticket cancellation" }),
    ).not.toBeInTheDocument(),
  );
  expect(h.writes).toHaveLength(0);
});
it("keeps cancellation and a concurrent message's admission independent", async () => {
  let finishMessage: ((r: Response) => void) | undefined;
  const h = await cancellationSetup({
    post: async (write) =>
      write.path.endsWith("/messages")
        ? new Promise((resolve) => {
            finishMessage = resolve;
          })
        : admission(202, cancellation, "/v1/commands/cancel-one"),
  });
  await sendMessage();
  await waitFor(() => expect(h.writes).toHaveLength(1));
  await cancelTicket();
  await screen.findByText(/Cancellation admission confirmed/);
  expect(h.client.hasUnconfirmedCreate("case-message")).toBe(true);
  await act(async () => finishMessage!(messageAdmission()));
  await screen.findByRole("article", {
    name: "Ticket message admission receipt",
  });
  expect(h.client.hasUnconfirmedCreate("case-message")).toBe(false);
  expect(h.client.caseCancellation("case-1", 1)?.state).toBe("received");
  expect(screen.getByLabelText("New ticket message")).toBeDisabled();
  expect(h.writes).toHaveLength(2);
});
it("does not clear or retry an uncertain message when cancellation is confirmed", async () => {
  const h = await cancellationSetup({
    post: async (write) =>
      write.path.endsWith("/messages")
        ? messageAdmission(503)
        : admission(202, cancellation, "/v1/commands/cancel-one"),
  });
  await sendMessage();
  await screen.findByText(/Message admission could not be confirmed/);
  await cancelTicket();
  await screen.findByText(/Cancellation admission confirmed/);
  expect(h.client.hasUnconfirmedCreate("case-message")).toBe(true);
  expect(
    screen.getByRole("button", { name: "Retry original message request" }),
  ).toBeDisabled();
  expect(h.writes).toHaveLength(2);
});
it.each([null, "2000-01-01T00:00:00Z"])(
  "does not reconstruct a missing or expired cancellation retry window: %s",
  async (expiry) => {
    const h = await cancellationSetup({
      post: async () =>
        expiry === null
          ? json({}, 503)
          : admission(503, {}, "/v1/commands/cancel-one", expiry),
    });
    await cancelTicket();
    await screen.findByText(/Cancellation remains unconfirmed/);
    expect(
      screen.getByRole("button", {
        name: "Retry original cancellation request",
      }),
    ).toBeDisabled();
    expect(h.client.caseCancellation("case-1", 1)?.state).toBe("unconfirmed");
  },
);
it("does not extend the original cancellation window from later retry metadata", async () => {
  let monotonic = performance.now();
  vi.spyOn(performance, "now").mockImplementation(() => monotonic);
  const h = await cancellationSetup({
    post: async (_write, count) =>
      admission(
        503,
        {},
        "/v1/commands/cancel-one",
        count === 1
          ? new Date(Date.now() + 60_000).toISOString()
          : "2099-01-01T00:00:00Z",
      ),
  });
  await cancelTicket();
  await screen.findByText(/Cancellation remains unconfirmed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Retry original cancellation request" }),
  );
  await waitFor(() => expect(h.writes).toHaveLength(2));
  await waitFor(() =>
    expect(
      screen.getByRole("button", {
        name: "Retry original cancellation request",
      }),
    ).toBeEnabled(),
  );
  monotonic += 120_000;
  fireEvent.click(
    screen.getByRole("button", { name: "Retry original cancellation request" }),
  );
  expect(h.writes).toHaveLength(2);
  expect(h.client.caseCancellation("case-1", 1)?.state).toBe("unconfirmed");
});
it("preserves the maximum Unicode cancellation reason without trimming", async () => {
  const h = await cancellationSetup();
  const reason = "😀".repeat(16000);
  fireEvent.click(await reviewCancellation(reason));
  await screen.findByText(/Cancellation admission confirmed/);
  expect(h.writes[0].body).toEqual({
    reason,
    generation: 1,
    expected_objective_revision: 1,
  });
});
it.each([false, true])(
  "uses correlated status reads without inferring cleanup; foreign=%s",
  async (foreign) => {
    const h = await cancellationSetup({
      get: async (path) =>
        json(
          path.startsWith("/v1/commands/")
            ? {
                ...cancellation.command,
                status: "applied",
                projection_version: 1,
                command_id: foreign ? "other-command" : "cancel-one",
              }
            : detail,
        ),
    });
    await cancelTicket();
    await screen.findByText(/Cancellation admission confirmed/);
    fireEvent.click(
      screen.getByRole("button", { name: "Refresh cancellation receipt" }),
    );
    await screen.findByText(
      foreign
        ? /Cancellation receipt refresh is unavailable/
        : /Cancellation command receipt refreshed/,
    );
    expect(
      screen.getByRole("article", { name: "Cancellation admission receipt" }),
    ).toHaveTextContent(
      "Command receipt status: " + (foreign ? "received" : "applied"),
    );
    expect(
      screen.getByText(/Cancellation admission is fenced/),
    ).toHaveTextContent("Cleanup remains pending");
    expect(h.writes).toHaveLength(1);
    expect(h.calls.at(-1)).toBe("/v1/commands/cancel-one");
  },
);
it.each([["case.read"], ["chat.use", "case.read", "case.contribute"]])(
  "requires task.cancel independently of contribution: %j",
  async (...permissions) => {
    const h = await cancellationSetup({ permissions });
    expect(
      screen.queryByLabelText("Cancellation reason"),
    ).not.toBeInTheDocument();
    expect(h.writes).toHaveLength(0);
  },
);
