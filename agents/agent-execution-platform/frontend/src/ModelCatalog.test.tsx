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
import { ModelCatalog } from "./ModelCatalog";
import type { ModelConnectionContracts } from "./lib/model-connections";
import {
  modelCatalogPath,
  modelCredentialOperationPath,
} from "./lib/model-connections";
import { createSessionClient } from "./lib/session";
import {
  federationJson as json,
  federationSession,
} from "./test/federation-fixtures";

type Connection = ModelConnectionContracts["ModelConnection"];
type Operation = ModelConnectionContracts["ModelConnectionOperation"];
const clients: ReturnType<typeof createSessionClient>[] = [],
  caches: QueryClient[] = [];
function connection(): Connection {
  return {
    connection_id: "connection-one",
    tenant_id: "tenant-one",
    owner_scope: "project",
    application_project_id: "project-one",
    revision: 7,
    candidate_digest:
      "793dfe973d18fc9b4dfa9788102260cb60b11704107ead28593182e092117d9b",
    settings: {
      name: "Saved model",
      environment_id: "environment",
      provider_profile_id: "provider",
      provider_metadata: {
        kind: "self_hosted",
        locality: "local",
        budget_owner_ref: "budget",
      },
    },
    credential_connection_id: "credential-reference",
    credential_generation: null,
    active_revision: null,
    state: "draft",
    blocking_codes: ["provider_not_qualified"],
  };
}
function outcome(
  record: Connection,
  state: Operation["state"] = "accepted",
): Operation {
  return {
    operation_id: "catalog-one",
    tenant_id: record.tenant_id,
    owner_scope: "project",
    application_project_id: record.application_project_id,
    connection_id: record.connection_id,
    revision: record.revision,
    kind: "catalog_check",
    state,
    blocking_codes: ["provider_not_qualified"],
    created_at: "2026-12-06T00:00:00Z",
    catalog_source_operation_id: "staging-one",
    staged_credential_generation: 1,
    catalog_observation:
      state === "succeeded"
        ? {
            outcome: "observed",
            attempted_sends: 1,
            http_status: 200,
            model_ids: ["provider/model"],
            credential_access: "unverified",
            identity_and_billing: "unverified",
            runtime_qualification: "required",
            credential_promotion: "not_performed",
          }
        : null,
  };
}
async function setup(
  options: {
    permissions?: string[];
    write?: (value: Operation) => Promise<Response>;
    read?: (value: Operation) => Promise<Response>;
    credentialRevision?: number;
  } = {},
) {
  const record = connection(),
    session = {
      ...federationSession([]),
      project_permissions: {
        application_project_id: "project-one",
        authorization_revision: 1,
        permissions: options.permissions ?? [
          "project.models.manage",
          "project.credentials.manage",
        ],
      },
    };
  const writes: { path: string; body: unknown; key: string | null }[] = [],
    reads: string[] = [];
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  caches.push(cache);
  const location = modelCredentialOperationPath(record, "catalog-one");
  const client = createSessionClient(cache, async (input, init) => {
    const path = String(input);
    if (path.startsWith("/v1/session")) return json(session);
    if (init?.method === "POST") {
      writes.push({
        path,
        body: JSON.parse(String(init.body)),
        key: new Headers(init.headers).get("Idempotency-Key"),
      });
      return options.write
        ? options.write(outcome(record))
        : json(outcome(record), 202, location);
    }
    reads.push(path);
    return options.read
      ? options.read(outcome(record, "succeeded"))
      : json(outcome(record, "succeeded"), 200, location);
  });
  clients.push(client);
  let current = await client.bootstrap("project-one");
  function component() {
    return (
      <ModelCatalog
        client={client}
        session={current}
        connection={record}
        credentialOperationId="staging-one"
        credentialRevision={options.credentialRevision ?? 7}
        disabled={false}
      />
    );
  }
  const rendered = render(component());
  return {
    client,
    writes,
    reads,
    rendered,
    component,
    record,
    location,
    session,
    async refresh() {
      await act(async () => {
        current = await client.bootstrap("project-one");
      });
      rendered.rerender(component());
    },
  };
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((x) => x.dispose());
  caches.splice(0).forEach((x) => x.clear());
  vi.restoreAllMocks();
});

it("requires both current project management permissions and never checks on render", async () => {
  const setupOne = await setup({
    permissions: ["project.models.read", "project.credentials.manage"],
  });
  expect(
    screen.queryByRole("region", { name: "Provider model catalog" }),
  ).toBeNull();
  expect(setupOne.writes).toHaveLength(0);
  setupOne.session.project_permissions.permissions.push(
    "project.models.manage",
  );
  await setupOne.refresh();
  expect(
    screen.getByRole("button", { name: "Check provider catalog" }),
  ).toBeEnabled();
  expect(setupOne.writes).toHaveLength(0);
  setupOne.session.project_permissions.permissions = ["project.models.manage"];
  await setupOne.refresh();
  expect(
    screen.queryByRole("button", { name: "Check provider catalog" }),
  ).toBeNull();
});

it("submits exact saved pins once and reads catalog observations without activating models", async () => {
  const state = await setup();
  fireEvent.click(
    screen.getByRole("button", { name: "Check provider catalog" }),
  );
  await screen.findByText("Catalog check is pending.");
  expect(state.writes).toHaveLength(1);
  expect(state.writes[0]!.path).toBe(modelCatalogPath(state.record));
  expect(state.writes[0]!.body).toEqual({
    expected_revision: 7,
    candidate_digest:
      "793dfe973d18fc9b4dfa9788102260cb60b11704107ead28593182e092117d9b",
    credential_operation_id: "staging-one",
  });
  expect(
    screen.queryByRole("button", { name: "Check provider catalog" }),
  ).toBeNull();
  expect(state.reads).toHaveLength(0);
  fireEvent.click(
    screen.getByRole("button", { name: "Check catalog request status" }),
  );
  await screen.findByText("provider/model");
  expect(state.reads).toEqual([state.location]);
  expect(state.writes).toHaveLength(1);
  expect(
    screen.getByText(/does not verify inference access/),
  ).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /activate/i })).toBeNull();
});

it("preserves the original unknown request key across navigation and only queries recovery", async () => {
  const state = await setup({
    write: async () => {
      throw new TypeError("Controlled lost response");
    },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Check provider catalog" }),
  );
  await screen.findByText(/outcome is unconfirmed/);
  expect(state.writes).toHaveLength(1);
  const original = state.writes[0]!.key;
  state.rendered.unmount();
  render(state.component());
  expect(
    screen.queryByRole("button", { name: "Check provider catalog" }),
  ).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "Check catalog request status" }),
  );
  await screen.findByText("Catalog received.");
  expect(state.reads).toEqual([
    `${modelCatalogPath(state.record)}/${original}`,
  ]);
  expect(state.writes).toHaveLength(1);
});

it.each(["source", "project", "location"])(
  "rejects an uncorrelated %s response and retains recovery metadata",
  async (kind) => {
    const state = await setup({
      write: async (value) => {
        if (kind === "source")
          value.catalog_source_operation_id = "other-stage";
        if (kind === "project") value.application_project_id = "other-project";
        return json(
          value,
          202,
          kind === "location"
            ? "https://other.invalid/operation"
            : modelCredentialOperationPath(connection(), "catalog-one"),
        );
      },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Check provider catalog" }),
    );
    await screen.findByText(/outcome is unconfirmed/);
    expect(
      screen.getByText("Catalog request is unconfirmed."),
    ).toBeInTheDocument();
    expect(state.writes).toHaveLength(1);
    expect(
      screen.queryByRole("button", { name: "Request a new catalog check" }),
    ).toBeNull();
  },
);

it("blocks a new check for an older staged revision", async () => {
  const state = await setup({ credentialRevision: 6 });
  expect(
    screen.getByRole("button", { name: "Check provider catalog" }),
  ).toBeDisabled();
  expect(state.writes).toHaveLength(0);
});

it.each(
  ["write", "status"].flatMap((phase) =>
    [
      "failed-unknown",
      "succeeded-empty",
      "running-observed",
      "uncertain-observed",
    ].map((contradiction) => ({ phase, contradiction })),
  ),
)(
  "keeps the original request pending after $phase $contradiction",
  async ({ phase, contradiction }) => {
    const contradictory = async () => {
      const value = outcome(connection(), "succeeded");
      if (contradiction === "failed-unknown") {
        value.state = "failed";
        value.catalog_observation = {
          ...value.catalog_observation!,
          outcome: "unknown",
          http_status: null,
          model_ids: [],
        };
      } else if (contradiction === "succeeded-empty") {
        value.catalog_observation = null;
      } else if (contradiction === "running-observed") {
        value.state = "running";
      } else {
        value.state = "reconciliation_required";
      }
      return json(
        value,
        phase === "write" ? 202 : 200,
        modelCredentialOperationPath(connection(), "catalog-one"),
      );
    };
    const state = await setup(
      phase === "write" ? { write: contradictory } : { read: contradictory },
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Check provider catalog" }),
    );
    if (phase === "status") {
      await screen.findByText("Catalog check is pending.");
      fireEvent.click(
        screen.getByRole("button", { name: "Check catalog request status" }),
      );
    }
    await screen.findByText(/outcome is unconfirmed/);
    expect(
      screen.getByText(
        phase === "write"
          ? "Catalog request is unconfirmed."
          : "Catalog check is pending.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Request a new catalog check" }),
    ).toBeNull();
    expect(
      screen.queryByRole("list", { name: "Discovered model IDs" }),
    ).toBeNull();
    expect(state.writes).toHaveLength(1);
  },
);

it("hides results after permission loss and does not retry on access refresh", async () => {
  const state = await setup();
  fireEvent.click(
    screen.getByRole("button", { name: "Check provider catalog" }),
  );
  await screen.findByText("Catalog check is pending.");
  fireEvent.click(
    screen.getByRole("button", { name: "Check catalog request status" }),
  );
  await screen.findByText("provider/model");
  state.session.project_permissions.permissions = [];
  await state.refresh();
  await waitFor(() => expect(screen.queryByText("provider/model")).toBeNull());
  expect(state.writes).toHaveLength(1);
});

it.each(["admission", "lookup", "status", "generation"] as const)(
  "does not accept a mismatched catalog %s or offer another request",
  async (stage) => {
    const location = modelCredentialOperationPath(connection(), "catalog-one");
    const app = await setup({
      write: async (op) => {
        if (stage === "lookup") throw new Error("Lost request");
        return json(op, stage === "admission" ? 200 : 202, location);
      },
      read: async (op) =>
        stage === "generation"
          ? json({ ...op, staged_credential_generation: 2 }, 200, location)
          : json(op, 202, location),
    });
    await act(async () => {
      fireEvent.click(
        screen.getByRole("button", { name: "Check provider catalog" }),
      );
    });
    if (stage !== "admission")
      await act(async () => {
        fireEvent.click(
          screen.getByRole("button", { name: "Check catalog request status" }),
        );
      });
    expect(
      screen.getByText(/catalog-check outcome is unconfirmed/),
    ).toBeVisible();
    expect(screen.queryByText("provider/model")).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Request a new catalog check" }),
    ).toBeNull();
    expect(app.writes).toHaveLength(1);
  },
);
