import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { TenantFoundation } from "./TenantFoundation";
import type { WorkspaceContext } from "./ProductLanding";
import { createSessionClient } from "./lib/session";
import { modelSession } from "./test/model-configuration-fixtures";
import type {
  ExtensionPackage,
  Installation,
} from "./lib/extension-installation";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";

const target = { kind: "tenant", tenant: "tenant-one" } as const;
const scope = { ...target, principal: "person-one", project: null };
const base = "/v1/tenants/tenant-one/foundation";
const payload = new Uint8Array([80, 75, 1, 2, 3]);
const receipt = {
  artifact_id: "artifact-one",
  tenant_id: "tenant-one",
  application_project_id: null,
  sha256: bytesToHex(sha256(payload)),
  size_bytes: payload.length,
  expires_at: "2099-01-01T00:00:00Z",
};
const source = {
  kind: "upload" as const,
  reference: receipt.artifact_id,
  digest: receipt.sha256,
  commit: null,
};
function manifest(): ExtensionPackage {
  return {
    schema_version: 1,
    namespace: "tenant/tenant-one",
    name: "<script>hostile metadata</script>",
    version: "1.0",
    source: { ...source },
    artifact_digest: receipt.sha256,
    provenance_artifact_id: "private-manifest-marker",
    dependency_inventory_artifact_id: "inventory",
    components: [
      {
        skill_id: "skill-one",
        version: "1.0",
        metadata: {
          owner: "author",
          source_commit: null,
          license: "MIT",
          provenance_ref: "provenance",
          compatibility_evidence_ids: ["unverified"],
          evaluation_evidence_ids: ["unverified"],
          revocation_key: "revoke",
        },
        artifact_id: receipt.artifact_id,
        artifact_digest: receipt.sha256,
        entrypoint: "SKILL.md",
        files: [{ path: "SKILL.md", sha256: "b".repeat(64) }],
        depends_on_skill_ids: [],
        required_tool_profile_ids: [],
        allow_implicit_invocation: false,
        content_kind: "instruction_only",
      },
    ],
  };
}
function record(
  state: Installation["state"] = "uploaded",
  revision = 1,
  scopeRevision = 4,
): Installation {
  return {
    installation_id: "installation-one",
    tenant_id: "tenant-one",
    application_project_id: null,
    scope: "tenant",
    kind: "skill",
    revision,
    scope_revision: scopeRevision,
    state,
    package_digest: null,
    bundle_digest: null,
    policy_revision: 1,
    source: { ...source },
    access: {
      eligible_role_ids: ["agent-role-unverified"],
      destination_binding_ids: [],
      credential_connection_ids: [],
      execution_profile_id: "instruction-only-v1",
    },
    mandatory: true,
    evidence_ids: [],
    reason_code: null,
    created_at: "2026-12-08T00:00:00Z",
    updated_at: "2026-12-08T00:00:00Z",
    display_name: manifest().name,
    version: "1.0",
    component_ids: [],
  };
}
function json(value: unknown, status = 200, location?: string) {
  const now = new Date();
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
      Date: now.toUTCString(),
      "Idempotency-Key-Expires-At": new Date(
        now.getTime() + 60000,
      ).toISOString(),
      ...(location ? { Location: location } : {}),
    },
  });
}
function file(content = JSON.stringify(manifest())) {
  const bytes = new TextEncoder().encode(content);
  const result = new File([bytes], "external.json", {
    type: "application/json",
  });
  Object.defineProperty(result, "stream", {
    value: () => new Response(bytes).body,
  });
  return result;
}
const clients: ReturnType<typeof createSessionClient>[] = [],
  caches: QueryClient[] = [];
async function setup(fetcher: typeof fetch) {
  const view = modelSession([]);
  view.project_permissions = null;
  view.governance_permissions = ["tenant.tools.manage"];
  const queries = new QueryClient();
  const client = createSessionClient(queries, (input, init) =>
    String(input).startsWith("/v1/session")
      ? Promise.resolve(json(view))
      : fetcher(input, init),
  );
  clients.push(client);
  caches.push(queries);
  await client.bootstrap();
  const context: WorkspaceContext = {
    client,
    session: view,
    projects: [],
    selected: "",
    refreshAccess: async () => {},
    refreshTenantAccess: async () => {},
    captureFederationHandoff: () => () => {},
  };
  render(
    <MemoryRouter initialEntries={["/t/tenant-one/settings/foundation"]}>
      <Routes>
        <Route element={<Outlet context={context} />}>
          <Route
            path="/t/:tenantId/settings/foundation"
            element={<TenantFoundation />}
          />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  return { client, queries };
}
function qualified(): Installation {
  return {
    ...record("ready_to_activate", 5, 8),
    package_digest: "b".repeat(64),
    bundle_digest: source.digest,
    component_ids: ["skill-one"],
    evidence_ids: ["evidence-one"],
    reason_code: "instruction_only_qualified",
  };
}
function evidence() {
  return {
    evidence_id: "evidence-one",
    tenant_id: "tenant-one",
    application_project_id: null,
    installation_id: "installation-one",
    validated_revision: 3,
    testing_revision: 4,
    qualified_revision: 5,
    package_digest: "b".repeat(64),
    bundle_digest: source.digest,
    inventory_digest: "c".repeat(64),
    order_digest: "d".repeat(64),
    file_count: 2,
    skill_count: 1,
    policy_revision: 1,
    profile: "instruction-only-v1",
    scope: "instruction-only-content-qualification",
    qualified_for_runtime: false,
    checks: [
      "carrier_custody",
      "archive_structure",
      "complete_inventory",
      "instruction_text",
      "entrypoints",
      "dependency_order",
    ],
    not_applicable_checks: ["mcp_discovery", "script_execution", "hook_events"],
    created_at: "2026-12-08T00:00:01Z",
  };
}
async function selectCandidate() {
  fireEvent.click(screen.getByRole("button", { name: "Refresh Foundation" }));
  await screen.findByText("Foundation metadata refreshed.");
  fireEvent.click(
    screen.getByRole("button", { name: /hostile metadata.*\(.*\)/ }),
  );
  await screen.findByText(/Candidate metadata refreshed/);
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.dispose());
  caches.splice(0).forEach((cache) => cache.clear());
  vi.useRealTimers();
});

it("qualifies a tenant candidate with no project, retaining historical evidence after disable and removal", async () => {
  let current: Installation | null = null;
  const fetcher = vi.fn<typeof fetch>(async (input, init) => {
    const path = String(input);
    if (path === base + "/uploads") return json(receipt, 201);
    if (init?.method !== "POST") {
      if (path === base)
        return json({ items: [], next_cursor: null, scope_revision: 3 });
      if (path === base + "/installation-one") return json(current);
      if (path === base + "/installation-one/evidence/evidence-one")
        return json(evidence());
      throw new Error("Undeclared read");
    }
    if (path === base) {
      current = record();
      return json(current, 201, base + "/installation-one");
    }
    if (path.endsWith("/validate")) {
      current = {
        ...record("validated", 3, 6),
        package_digest: "b".repeat(64),
        component_ids: ["skill-one"],
        reason_code: "instruction_only_structure",
      };
      return json(record("validating", 2, 5), 202, base + "/installation-one");
    }
    if (path.endsWith("/test")) {
      const admitted = {
        ...current!,
        state: "testing",
        revision: 4,
        scope_revision: 7,
        reason_code: "instruction_only_testing",
      };
      current = qualified();
      return json(admitted, 202, base + "/installation-one");
    }
    if (!path.endsWith("/disable") && !path.endsWith("/remove"))
      throw new Error("Undeclared command");
    current = {
      ...current!,
      state: path.endsWith("/disable") ? "disabled" : "removed",
      revision: current!.revision + 1,
      scope_revision: current!.scope_revision + 1,
      reason_code: null,
    };
    return json(current, 202, base + "/installation-one");
  });
  const { client, queries } = await setup(fetcher);
  expect(
    screen.getByRole("heading", { name: "Tenant Foundation" }),
  ).toBeVisible();
  expect(fetcher).not.toHaveBeenCalled();
  const zip = new File([payload], "extension.zip");
  Object.defineProperty(zip, "stream", {
    value: () => new Response(payload).body,
  });
  fireEvent.change(screen.getByLabelText("Choose a ZIP file"), {
    target: { files: [zip] },
  });
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Upload ZIP" })).toBeEnabled(),
  );
  fireEvent.click(screen.getByRole("button", { name: "Upload ZIP" }));
  await screen.findByRole("heading", { name: "Quarantine receipt" });
  fireEvent.click(screen.getByRole("button", { name: "Refresh Foundation" }));
  await screen.findByText("Foundation metadata refreshed.");
  fireEvent.change(screen.getByLabelText(/External manifest JSON/), {
    target: { files: [file()] },
  });
  await screen.findByText(/Manifest parsed/);
  fireEvent.change(screen.getByLabelText("Agent-role intent IDs"), {
    target: { value: "agent-role-unverified" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Review candidate" }));
  await screen.findByLabelText("Candidate admission review");
  const review = screen.getByRole("region", {
    name: "Candidate admission review",
  });
  expect(
    screen.getByRole("heading", { name: "Review tenant candidate" }),
  ).toHaveFocus();
  expect(review).toHaveTextContent("tenant-one");
  expect(review).toHaveTextContent("Tenant Foundation");
  expect(review).not.toHaveTextContent("project-one");
  expect(
    fetcher.mock.calls.filter(([, init]) => init?.method === "POST"),
  ).toHaveLength(1);
  expect(document.querySelector("script")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
  await screen.findByText("The candidate command was confirmed.");
  const admission = fetcher.mock.calls.find(
    ([path, init]) => path === base && init?.method === "POST",
  )![1]!;
  expect(JSON.parse(String(admission.body))).toMatchObject({
    expected_scope_revision: 3,
    source,
    external_manifest: manifest(),
    access: { eligible_role_ids: ["agent-role-unverified"] },
  });
  expect(client.extensionAttempt(scope)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Validate candidate" }));
  await screen.findByText(/Validation was admitted/);
  expect(
    screen.getByRole("button", { name: "Test instruction-only content" }),
  ).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Refresh candidate" }));
  await screen.findByText(/Structural validation passed/);
  fireEvent.click(
    screen.getByRole("button", { name: "Test instruction-only content" }),
  );
  await screen.findByText(/Instruction testing was admitted/);
  fireEvent.click(screen.getByRole("button", { name: "Refresh candidate" }));
  await screen.findByText(/Instruction-only content qualification passed/);
  fireEvent.click(
    screen.getByRole("button", { name: "View qualification evidence" }),
  );
  await screen.findByText("Instruction-only content verified");
  expect(
    screen.getByText(/Historical evidence for candidate revision 5/),
  ).toBeVisible();
  for (const [action, state] of [
    ["Disable", "disabled"],
    ["Remove", "removed"],
  ]) {
    fireEvent.click(
      screen.getByRole("button", { name: action + " candidate" }),
    );
    await waitFor(() =>
      expect(
        screen.getByLabelText("Selected extension candidate"),
      ).toHaveTextContent(state!),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "View qualification evidence" }),
    );
    await screen.findByText("Instruction-only content verified");
  }
  expect(screen.queryByRole("button", { name: /^activate/i })).toBeNull();
  expect(
    fetcher.mock.calls.every(([path]) => String(path).startsWith(base)),
  ).toBe(true);
  expect(
    fetcher.mock.calls.filter(([, init]) => init?.method === "POST"),
  ).toHaveLength(6);
  expect(client.extensionAttempt(scope)).toBeNull();
  expect(
    JSON.stringify(
      queries
        .getQueryCache()
        .getAll()
        .map((q) => q.state.data),
    ),
  ).not.toContain("private-manifest-marker");
  expect(queries.getMutationCache().getAll()).toHaveLength(0);
});

it.each([
  { tenant_id: "foreign-tenant" },
  { application_project_id: "project-one" },
  { scope: "project" },
  { mandatory: false },
])(
  "rejects substituted Foundation inventory before rendering: %j",
  async (substitution) => {
    const fetcher = vi.fn<typeof fetch>(async () =>
      json({
        items: [{ ...record(), ...substitution }],
        next_cursor: null,
        scope_revision: 4,
      }),
    );
    await setup(fetcher);
    fireEvent.click(screen.getByRole("button", { name: "Refresh Foundation" }));
    await screen.findByText(/Foundation could not be refreshed/);
    expect(
      screen.queryByRole("button", { name: /hostile metadata/ }),
    ).toBeNull();
    expect(fetcher).toHaveBeenCalledTimes(1);
  },
);

it.each(["record", "location", "evidence"] as const)(
  "refuses a project substitution in the tenant %s response",
  async (substitution) => {
    const candidate = qualified();
    const fetcher = vi.fn<typeof fetch>(async (input, init) => {
      const path = String(input);
      if (init?.method === "POST")
        return json(
          {
            ...candidate,
            state: "disabled",
            revision: 6,
            scope_revision: 9,
            reason_code: null,
            ...(substitution === "record"
              ? {
                  scope: "project",
                  application_project_id: "project-one",
                  mandatory: false,
                }
              : {}),
          },
          202,
          substitution === "location"
            ? "/v1/tenants/tenant-one/projects/project-one/tools/installation-one"
            : base + "/installation-one",
        );
      if (path.endsWith("/evidence/evidence-one"))
        return json({ ...evidence(), application_project_id: "project-one" });
      if (path === base + "/installation-one") return json(candidate);
      return json({ items: [candidate], next_cursor: null, scope_revision: 8 });
    });
    const { client } = await setup(fetcher);
    await selectCandidate();
    if (substitution === "evidence") {
      fireEvent.click(
        screen.getByRole("button", { name: "View qualification evidence" }),
      );
      await screen.findByText(/Qualification evidence could not be verified/);
      expect(
        screen.queryByText("Instruction-only content verified"),
      ).toBeNull();
    } else {
      fireEvent.click(
        screen.getByRole("button", { name: "Disable candidate" }),
      );
      await screen.findByText(/response could not be attributed/);
      expect(client.extensionAttempt(scope)).not.toBeNull();
      expect(
        screen.getByRole("button", {
          name: "Retry original Foundation command",
        }),
      ).toBeEnabled();
      expect(
        screen.getByRole("button", { name: "Remove candidate" }),
      ).toBeDisabled();
    }
    expect(
      fetcher.mock.calls.every(([path]) => String(path).startsWith(base)),
    ).toBe(true);
  },
);
