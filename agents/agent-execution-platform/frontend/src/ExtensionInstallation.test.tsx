import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { ExtensionInstallation } from "./ExtensionInstallation";
import { createSessionClient } from "./lib/session";
import {
  modelSession,
  type ModelPermissions,
} from "./test/model-configuration-fixtures";
import type {
  ExtensionPackage,
  Installation,
} from "./lib/extension-installation";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";

const projectTarget = {
  kind: "project",
  tenant: "tenant-one",
  project: "project-one",
} as const;
const projectScope = { ...projectTarget, principal: "person-one" };
const base = "/v1/tenants/tenant-one/projects/project-one/tools";
const payload = new Uint8Array([80, 75, 1, 2, 3]);
const receipt = {
  artifact_id: "artifact-one",
  tenant_id: "tenant-one",
  application_project_id: "project-one",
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
const allRights: ModelPermissions = [
  "project.tools.read",
  "project.tools.install",
  "project.tools.manage",
];
function manifest(): ExtensionPackage {
  return {
    schema_version: 1,
    namespace: "project/project-one",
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
    application_project_id: "project-one",
    scope: "project",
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
    mandatory: false,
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
async function setup(fetcher: typeof fetch, rights = allRights) {
  const view = modelSession(rights),
    queries = new QueryClient();
  const client = createSessionClient(queries, (input, init) => {
    const path = String(input);
    if (path.startsWith("/v1/session")) return Promise.resolve(json(view));
    if (path === base + "/uploads") return Promise.resolve(json(receipt, 201));
    return fetcher(input, init);
  });
  clients.push(client);
  caches.push(queries);
  await client.bootstrap("project-one");
  if (rights.includes("project.tools.install")) {
    const zip = new File([payload], "extension.zip");
    Object.defineProperty(zip, "stream", {
      value: () => new Response(payload).body,
    });
    await client.extensionUpload.select(zip, projectTarget);
    await client.extensionUpload.submit(projectTarget);
  }
  return {
    client,
    view,
    queries,
    element: (
      <ExtensionInstallation
        client={client}
        session={view}
        target={projectTarget}
      />
    ),
  };
}
function defaultRead(input: RequestInfo | URL) {
  return String(input) === base + "/scope"
    ? json({
        tenant_id: "tenant-one",
        application_project_id: "project-one",
        scope_revision: 3,
      })
    : json({ items: [], next_cursor: null, scope_revision: 3 });
}
function validatedCandidate(): Installation {
  return {
    ...record("validated", 3, 6),
    package_digest: "b".repeat(64),
    component_ids: ["skill-one"],
    reason_code: "instruction_only_structure",
  };
}
function qualifiedCandidate(): Installation {
  return {
    ...validatedCandidate(),
    state: "ready_to_activate",
    revision: 5,
    scope_revision: 8,
    bundle_digest: source.digest,
    evidence_ids: ["evidence-one"],
    reason_code: "instruction_only_qualified",
  };
}
function qualification() {
  return {
    evidence_id: "evidence-one",
    tenant_id: "tenant-one",
    application_project_id: "project-one",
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
async function selectListedCandidate() {
  fireEvent.click(screen.getByRole("button", { name: "Refresh Tools" }));
  await screen.findByText("Tools metadata refreshed.");
  fireEvent.click(
    screen.getByRole("button", { name: /hostile metadata.*\(.*\)/ }),
  );
  await screen.findByText(/Candidate metadata refreshed/);
}
async function review() {
  fireEvent.click(screen.getByRole("button", { name: "Refresh Tools" }));
  await screen.findByText("Tools metadata refreshed.");
  fireEvent.change(
    screen.getByLabelText("External manifest JSON (maximum 1 MiB)"),
    { target: { files: [file()] } },
  );
  await screen.findByText(/Manifest parsed/);
  fireEvent.change(screen.getByLabelText("Agent-role intent IDs"), {
    target: { value: "agent-role-unverified" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Review candidate" }));
  await screen.findByRole("button", { name: "Admit candidate" });
}
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((c) => c.dispose());
  caches.splice(0).forEach((c) => c.clear());
  vi.useRealTimers();
});

it("explicitly tests the validated candidate, refreshes current state and reads scoped historical evidence", async () => {
  let current = validatedCandidate();
  const fetcher = vi.fn<typeof fetch>(async (input, init) => {
    const path = String(input);
    if (path.endsWith("/test") && init?.method === "POST") {
      const historical = {
        ...current,
        state: "testing",
        revision: 4,
        scope_revision: 7,
        reason_code: "instruction_only_testing",
      };
      current = qualifiedCandidate();
      return json(historical, 202, base + "/installation-one");
    }
    if (path.endsWith("/evidence/evidence-one")) return json(qualification());
    if (path === base + "/installation-one") return json(current);
    return json({
      items: [current],
      scope_revision: current.scope_revision,
      next_cursor: null,
    });
  });
  const { element, client } = await setup(fetcher);
  render(element);
  await selectListedCandidate();
  expect(fetcher.mock.calls.some(([, init]) => init?.method === "POST")).toBe(
    false,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Test instruction-only content" }),
  );
  await screen.findByText(/Instruction testing was admitted/);
  expect(client.extensionAttempt(projectScope)).toBeNull();
  const [, request] = fetcher.mock.calls.find(([path]) =>
    String(path).endsWith("/test"),
  )!;
  expect(JSON.parse(String(request!.body))).toEqual({
    expected_revision: 3,
    package_digest: "b".repeat(64),
    policy_revision: 1,
  });
  expect(
    screen.getByRole("button", { name: "Test instruction-only content" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Remove candidate" }),
  ).toBeDisabled();
  expect(
    screen.queryByRole("button", { name: "View qualification evidence" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Refresh candidate" }));
  await screen.findByText(/Instruction-only content qualification passed/);
  expect(
    fetcher.mock.calls.some(([path]) => String(path).includes("/evidence/")),
  ).toBe(false);
  fireEvent.click(
    screen.getByRole("button", { name: "View qualification evidence" }),
  );
  await screen.findByText("Instruction-only content verified");
  expect(screen.getByText(/Not applicable: MCP discovery/)).toBeVisible();
  expect(
    screen.getByText(/Historical evidence for candidate revision 5/),
  ).toBeVisible();
  expect(screen.queryByRole("button", { name: /^activate/i })).toBeNull();
  expect(
    fetcher.mock.calls.filter(([, init]) => init?.method === "POST"),
  ).toHaveLength(1);
});

it("keeps an uncertain test barrier across current-state refresh and retries only its original command", async () => {
  let current = validatedCandidate(),
    submissions = 0;
  const historical = {
    ...current,
    state: "testing",
    revision: 4,
    scope_revision: 7,
    reason_code: "instruction_only_testing",
  };
  const fetcher = vi.fn<typeof fetch>(async (input, init) => {
    if (init?.method === "POST") {
      current = qualifiedCandidate();
      return ++submissions === 1
        ? json(current, 202, base + "/installation-one")
        : json(historical, 202, base + "/installation-one");
    }
    if (String(input) === base + "/installation-one") return json(current);
    return json({
      items: [current],
      scope_revision: current.scope_revision,
      next_cursor: null,
    });
  });
  const { element, client } = await setup(fetcher);
  render(element);
  await selectListedCandidate();
  fireEvent.click(
    screen.getByRole("button", { name: "Test instruction-only content" }),
  );
  await screen.findByText(/response could not be attributed/);
  const original = client.extensionAttempt(projectScope)!;
  expect(original.action).toBe("test");
  fireEvent.click(screen.getByRole("button", { name: "Refresh candidate" }));
  await screen.findByText(/Instruction-only content qualification passed/);
  expect(client.extensionAttempt(projectScope)).toBe(original);
  expect(
    screen.getByRole("button", { name: "Remove candidate" }),
  ).toBeDisabled();
  expect(submissions).toBe(1);
  fireEvent.click(
    screen.getByRole("button", { name: "Retry original Tools command" }),
  );
  await screen.findByText(/Instruction testing was admitted/);
  const posts = fetcher.mock.calls.filter(
    ([, init]) => init?.method === "POST",
  );
  expect(posts).toHaveLength(2);
  expect(posts[0]![0]).toBe(posts[1]![0]);
  expect(posts[0]![1]!.body).toBe(posts[1]![1]!.body);
  expect(new Headers(posts[1]![1]!.headers).get("Idempotency-Key")).toBe(
    original.operationKey,
  );
  expect(client.extensionAttempt(projectScope)).toBeNull();
});

it.each(["project.tools.read", "project.tools.manage"] as const)(
  "does not expose test authority to %s",
  async (permission) => {
    const current = qualifiedCandidate();
    const fetcher = vi.fn<typeof fetch>(async (input) =>
      String(input) === base + "/installation-one"
        ? json(current)
        : permission === "project.tools.read"
          ? json({ items: [current], next_cursor: null, scope_revision: 8 })
          : defaultRead(input),
    );
    const { element } = await setup(fetcher, [permission]);
    render(element);
    if (permission === "project.tools.read") {
      await selectListedCandidate();
      expect(
        screen.getByRole("button", { name: "View qualification evidence" }),
      ).toBeEnabled();
    }
    expect(
      screen.queryByRole("button", { name: "Test instruction-only content" }),
    ).toBeNull();
    expect(fetcher.mock.calls.some(([, init]) => init?.method === "POST")).toBe(
      false,
    );
  },
);

it("rejects foreign evidence without rendering its contents", async () => {
  const current = qualifiedCandidate();
  const fetcher = vi.fn<typeof fetch>(async (input) =>
    String(input).includes("/evidence/")
      ? json({
          ...qualification(),
          application_project_id: "foreign-project",
          created_at: "2099-01-01T00:00:00Z",
        })
      : String(input) === base + "/installation-one"
        ? json(current)
        : json({ items: [current], scope_revision: 8, next_cursor: null }),
  );
  const { element } = await setup(fetcher);
  render(element);
  await selectListedCandidate();
  fireEvent.click(
    screen.getByRole("button", { name: "View qualification evidence" }),
  );
  await screen.findByText(/Qualification evidence could not be verified/);
  expect(
    screen.queryByLabelText("Instruction-only qualification evidence"),
  ).toBeNull();
  expect(screen.queryByText("2099-01-01T00:00:00Z")).toBeNull();
});

it("discards late evidence after read permission is removed", async () => {
  const current = qualifiedCandidate();
  let complete!: (response: Response) => void;
  const late = new Promise<Response>((resolve) => {
    complete = resolve;
  });
  const fetcher = vi.fn<typeof fetch>(async (input) =>
    String(input).includes("/evidence/")
      ? late
      : String(input) === base + "/installation-one"
        ? json(current)
        : json({ items: [current], scope_revision: 8, next_cursor: null }),
  );
  const { element, view, client } = await setup(fetcher);
  render(element);
  await selectListedCandidate();
  fireEvent.click(
    screen.getByRole("button", { name: "View qualification evidence" }),
  );
  await waitFor(() =>
    expect(
      fetcher.mock.calls.some(([path]) => String(path).includes("/evidence/")),
    ).toBe(true),
  );
  await act(async () => {
    view.project_permissions!.permissions = ["project.tools.install"];
    view.project_permissions!.authorization_revision++;
    await client.bootstrap("project-one");
    complete(json(qualification()));
    await late;
  });
  expect(
    screen.queryByLabelText("Instruction-only qualification evidence"),
  ).toBeNull();
  expect(screen.queryByText("Instruction-only content verified")).toBeNull();
  expect(
    screen.queryByRole("button", { name: "View qualification evidence" }),
  ).toBeNull();
});

it("requires explicit admission and completes structural validation, detail, disable and removal", async () => {
  let current: Installation | null = null;
  const fetcher = vi.fn<typeof fetch>(async (input, init) => {
    const path = String(input);
    if (init?.method !== "POST")
      return path === base + "/installation-one"
        ? json(current)
        : defaultRead(input);
    if (path === base) {
      current = record();
      return json(current, 201, base + "/installation-one");
    }
    if (path.endsWith("/validate")) {
      const admission = record("validating", 2, 5);
      current = {
        ...record("validated", 3, 6),
        package_digest: "b".repeat(64),
        component_ids: ["skill-one"],
        reason_code: "instruction_only_structure",
      };
      return json(admission, 202, base + "/installation-one");
    }
    current = {
      ...current!,
      state: path.endsWith("/disable") ? "disabled" : "removed",
      revision: current!.revision + 1,
      scope_revision: current!.scope_revision + 1,
      reason_code: null,
    };
    return json(current, 202, base + "/installation-one");
  });
  const { client, queries, element } = await setup(fetcher);
  render(element);
  expect(fetcher).not.toHaveBeenCalled();
  await review();
  expect(
    fetcher.mock.calls.filter(([, init]) => init?.method === "POST"),
  ).toHaveLength(0);
  expect(document.querySelector("script")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
  await screen.findByText("The candidate command was confirmed.");
  expect(
    screen
      .getByRole("list", { name: "Extension installation steps" })
      .querySelector("[aria-current=step]"),
  ).toHaveTextContent("Test");
  const [, admission] = fetcher.mock.calls.find(
    ([, init]) => init?.method === "POST",
  )!;
  expect(JSON.parse(String(admission!.body))).toMatchObject({
    expected_scope_revision: 3,
    source,
    external_manifest: manifest(),
    access: { eligible_role_ids: ["agent-role-unverified"] },
  });
  const headers = new Headers(admission!.headers);
  expect(headers.get("X-CSRF-Token")).toBe("fixture-csrf");
  expect(headers.get("X-AEP-Contract-Identity")).toMatch(/^[a-f0-9]{64}$/);
  expect(client.extensionAttempt(projectScope)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Validate candidate" }));
  await screen.findByText(/Validation was admitted/);
  expect(
    screen.getByRole("button", { name: "Validate candidate" }),
  ).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Refresh candidate" }));
  await screen.findByText(/Structural validation passed/);
  fireEvent.click(screen.getByRole("button", { name: "Disable candidate" }));
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Disable candidate" }),
    ).toBeDisabled(),
  );
  fireEvent.click(screen.getByRole("button", { name: "Remove candidate" }));
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Remove candidate" }),
    ).toBeDisabled(),
  );
  expect(
    JSON.stringify(
      queries
        .getQueryCache()
        .getAll()
        .map((q) => q.state.data),
    ),
  ).not.toContain("private-manifest-marker");
  expect(queries.getMutationCache().getAll()).toHaveLength(0);
  expect(
    fetcher.mock.calls.some(([path]) => /roles|activate/.test(String(path))),
  ).toBe(false);
});

it.each([
  ["project.tools.read", true, false],
  ["project.tools.install", false, true],
  ["project.tools.manage", false, false],
] as const)(
  "honors independent %s without implied permissions",
  async (right, list, install) => {
    const fetcher = vi.fn<typeof fetch>(async (input) => defaultRead(input));
    const { element } = await setup(fetcher, [right]);
    render(element);
    expect(
      screen.queryByLabelText("External manifest JSON (maximum 1 MiB)") !==
        null,
    ).toBe(install);
    fireEvent.click(screen.getByRole("button", { name: "Refresh Tools" }));
    await screen.findByText("Tools metadata refreshed.");
    expect(fetcher.mock.calls[0]![0]).toBe(base + (list ? "" : "/scope"));
    expect(
      screen.queryByRole("button", { name: "Disable candidate" }),
    ).toBeNull();
  },
);

it("allows install-only admission and validation from its own receipt without inventory reads", async () => {
  const fetcher = vi.fn<typeof fetch>(async (input, init) =>
    init?.method === "POST"
      ? json(
          record(
            String(input).endsWith("/validate") ? "validating" : "uploaded",
            String(input).endsWith("/validate") ? 2 : 1,
            String(input).endsWith("/validate") ? 5 : 4,
          ),
          String(input).endsWith("/validate") ? 202 : 201,
          base + "/installation-one",
        )
      : defaultRead(input),
  );
  const { element } = await setup(fetcher, ["project.tools.install"]);
  render(element);
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
  await screen.findByText("The candidate command was confirmed.");
  expect(
    screen.queryByRole("button", { name: "Refresh candidate" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Validate candidate" }));
  await screen.findByText(/Validation was admitted/);
  expect(
    fetcher.mock.calls
      .filter(([, init]) => init?.method !== "POST")
      .map(([path]) => path),
  ).toEqual([base + "/scope"]);
});

it("retries only the exact original immutable request, never automatically", async () => {
  let submissions = 0;
  const fetcher = vi.fn<typeof fetch>(async (input, init) =>
    init?.method === "POST"
      ? ++submissions === 1
        ? json({}, 503)
        : json(record(), 201, base + "/installation-one")
      : defaultRead(input),
  );
  const { element, client } = await setup(fetcher);
  render(element);
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
  await screen.findByText(/original command's outcome remains unknown/);
  expect(submissions).toBe(1);
  const marker = client.extensionAttempt(projectScope)!;
  expect(JSON.stringify(marker)).not.toContain("private-manifest-marker");
  expect(screen.getByLabelText("Agent-role intent IDs")).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "Retry original Tools command" }),
  );
  await screen.findByText("The candidate command was confirmed.");
  const calls = fetcher.mock.calls.filter(
    ([, init]) => init?.method === "POST",
  );
  expect(calls).toHaveLength(2);
  expect(calls[0]![0]).toBe(calls[1]![0]);
  expect(calls[0]![1]!.body).toBe(calls[1]![1]!.body);
  expect(new Headers(calls[1]![1]!.headers).get("Idempotency-Key")).toBe(
    marker.operationKey,
  );
  expect(client.extensionAttempt(projectScope)).toBeNull();
});

it("keeps an unknown outcome after a rejected retry, including navigation and GET", async () => {
  let submissions = 0;
  const fetcher = vi.fn<typeof fetch>(async (input, init) =>
    init?.method === "POST"
      ? json({}, ++submissions === 1 ? 503 : 409)
      : defaultRead(input),
  );
  const { element, client } = await setup(fetcher);
  const mounted = render(element);
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
  await screen.findByText(/original command's outcome remains unknown/);
  const marker = client.extensionAttempt(projectScope);
  fireEvent.click(
    screen.getByRole("button", { name: "Retry original Tools command" }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Retry original Tools command" }),
    ).toBeDisabled(),
  );
  expect(client.extensionAttempt(projectScope)).toBe(marker);
  mounted.unmount();
  render(element);
  expect(
    screen.getByText(/original request body is no longer available/),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Refresh Tools" }));
  await screen.findByText("Tools metadata refreshed.");
  expect(client.extensionAttempt(projectScope)).toBe(marker);
  expect(
    screen.getByLabelText("External manifest JSON (maximum 1 MiB)"),
  ).toBeDisabled();
  expect(submissions).toBe(2);
});

it.each(["foreign Location", "wrong revision", "wrong status"])(
  "keeps the barrier for %s",
  async (mismatch) => {
    const fetcher = vi.fn<typeof fetch>(async (input, init) =>
      init?.method === "POST"
        ? json(
            mismatch === "wrong revision"
              ? { ...record(), revision: 2 }
              : record(),
            mismatch === "wrong status" ? 202 : 201,
            mismatch === "foreign Location"
              ? "/v1/foreign"
              : base + "/installation-one",
          )
        : defaultRead(input),
    );
    const { element, client } = await setup(fetcher);
    render(element);
    await review();
    fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
    await screen.findByText(/response could not be attributed/);
    expect(client.extensionAttempt(projectScope)).not.toBeNull();
  },
);

it("a late verified receipt settles its symbol after navigation without installing stale UI", async () => {
  let settle!: (response: Response) => void;
  const fetcher = vi.fn<typeof fetch>((input, init) =>
    init?.method === "POST"
      ? new Promise((resolve) => {
          settle = resolve;
        })
      : Promise.resolve(defaultRead(input)),
  );
  const { element, client } = await setup(fetcher);
  const mounted = render(element);
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
  await waitFor(() =>
    expect(client.extensionAttempt(projectScope)).not.toBeNull(),
  );
  mounted.unmount();
  render(element);
  await act(async () => {
    settle(json(record(), 201, base + "/installation-one"));
  });
  await waitFor(() => expect(client.extensionAttempt(projectScope)).toBeNull());
  expect(screen.queryByLabelText("Selected extension candidate")).toBeNull();
});

it("visibility invalidation prevents an in-flight unknown result from restoring retry authority", async () => {
  let settle!: (response: Response) => void;
  const fetcher = vi.fn<typeof fetch>((input, init) =>
    init?.method === "POST"
      ? new Promise((resolve) => {
          settle = resolve;
        })
      : Promise.resolve(defaultRead(input)),
  );
  const { element, client } = await setup(fetcher);
  render(element);
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
  fireEvent(window, new Event("pagehide"));
  await act(async () => {
    settle(json({}, 503));
  });
  expect(
    screen.getByRole("button", { name: "Retry original Tools command" }),
  ).toBeDisabled();
  expect(client.extensionAttempt(projectScope)).not.toBeNull();
});

it("an initial definitive rejection resolves only that attempt and requires refreshed scope", async () => {
  const fetcher = vi.fn<typeof fetch>(async (input, init) =>
    init?.method === "POST" ? json({}, 422) : defaultRead(input),
  );
  const { element, client } = await setup(fetcher);
  render(element);
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
  await screen.findByText(/command was rejected/);
  expect(client.extensionAttempt(projectScope)).toBeNull();
  expect(
    screen.getByRole("button", { name: "Review candidate" }),
  ).toBeDisabled();
});

it("rejects decoded duplicate manifest fields before any submission", async () => {
  const fetcher = vi.fn<typeof fetch>(async (input) => defaultRead(input));
  const { element } = await setup(fetcher);
  render(element);
  fireEvent.change(
    screen.getByLabelText("External manifest JSON (maximum 1 MiB)"),
    { target: { files: [file('{"name":"first","\\u006eame":"second"}')] } },
  );
  await screen.findByText(/Choose a valid UTF-8 JSON manifest/);
  expect(fetcher).not.toHaveBeenCalled();
  expect(screen.queryByLabelText("Unverified manifest preview")).toBeNull();
});

it("discards a late detail when permissions and project scope change", async () => {
  let settle!: (response: Response) => void;
  const fetcher = vi.fn<typeof fetch>(
    () =>
      new Promise((resolve) => {
        settle = resolve;
      }),
  );
  const { element, client } = await setup(fetcher, ["project.tools.read"]);
  const mounted = render(element);
  fireEvent.click(screen.getByRole("button", { name: "Refresh Tools" }));
  mounted.rerender(
    <ExtensionInstallation
      client={client}
      session={modelSession(["project.tools.read"], "project-two")}
      target={{ ...projectTarget, project: "project-two" }}
    />,
  );
  await act(async () => {
    settle(json({ items: [record()], next_cursor: null, scope_revision: 4 }));
  });
  expect(screen.queryByText(manifest().name)).toBeNull();
});

it("clears a reviewed body when session authority is invalidated, even before parent props change", async () => {
  const fetcher = vi.fn<typeof fetch>(async (input) => defaultRead(input));
  const { element, client } = await setup(fetcher);
  render(element);
  await review();
  act(() => client.clearAccess());
  expect(screen.queryByRole("button", { name: "Admit candidate" })).toBeNull();
  expect(screen.queryByLabelText("Unverified manifest preview")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Refresh Tools" }));
  expect(
    fetcher.mock.calls.filter(([, init]) => init?.method === "POST"),
  ).toHaveLength(0);
});

it("does not retry an unknown transport outcome without an advertised window", async () => {
  const fetcher = vi.fn<typeof fetch>(async (input, init) => {
    if (init?.method === "POST") throw new TypeError("network unavailable");
    return defaultRead(input);
  });
  const { element, client } = await setup(fetcher);
  render(element);
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
  await screen.findByText(/original command's outcome remains unknown/);
  expect(
    screen.getByRole("button", { name: "Retry original Tools command" }),
  ).toBeDisabled();
  expect(client.extensionAttempt(projectScope)).not.toBeNull();
  expect(
    fetcher.mock.calls.filter(([, init]) => init?.method === "POST"),
  ).toHaveLength(1);
});

it("rejects an expired advertised retry window", async () => {
  const fetcher = vi.fn<typeof fetch>(async (input, init) => {
    if (init?.method !== "POST") return defaultRead(input);
    const response = json({}, 503);
    response.headers.set(
      "Idempotency-Key-Expires-At",
      new Date(Date.now() - 1000).toISOString(),
    );
    return response;
  });
  const { element } = await setup(fetcher);
  render(element);
  await review();
  fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
  await screen.findByText(/original command's outcome remains unknown/);
  expect(
    screen.getByRole("button", { name: "Retry original Tools command" }),
  ).toBeDisabled();
});

it.each([410, 429])(
  "resolves a definite initial %s rejection without a permanent barrier",
  async (status) => {
    const fetcher = vi.fn<typeof fetch>(async (input, init) =>
      init?.method === "POST" ? json({}, status) : defaultRead(input),
    );
    const { element, client } = await setup(fetcher);
    render(element);
    await review();
    fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
    await screen.findByText(/command was rejected/);
    expect(client.extensionAttempt(projectScope)).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Retry original Tools command" }),
    ).toBeNull();
    expect(
      screen.getByRole("button", { name: "Review candidate" }),
    ).toBeDisabled();
  },
);

it.each([410, 429])(
  "retains an earlier unknown outcome after a %s retry rejection",
  async (status) => {
    let submissions = 0;
    const fetcher = vi.fn<typeof fetch>(async (input, init) =>
      init?.method === "POST"
        ? json({}, ++submissions === 1 ? 503 : status)
        : defaultRead(input),
    );
    const { element, client } = await setup(fetcher);
    render(element);
    await review();
    fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
    await screen.findByText(/original command's outcome remains unknown/);
    const marker = client.extensionAttempt(projectScope);
    fireEvent.click(
      screen.getByRole("button", { name: "Retry original Tools command" }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Retry original Tools command" }),
      ).toBeDisabled(),
    );
    expect(client.extensionAttempt(projectScope)).toBe(marker);
  },
);

it("resets a full inventory page and stale cursor after each confirmed mutation", async () => {
  let current: Installation | null = null,
    admissions = 0;
  const fetcher = vi.fn<typeof fetch>(async (input, init) => {
    if (init?.method !== "POST")
      return json({
        items: Array.from({ length: 100 }, (_, i) => ({
          ...record(),
          scope_revision: 3,
          installation_id: `old-${i}`,
        })),
        next_cursor: "old-snapshot-cursor",
        scope_revision: 3,
      });
    if (String(input) === base) {
      const body = JSON.parse(String(init.body));
      current = {
        ...record(),
        installation_id: `new-${++admissions}`,
        scope_revision: body.expected_scope_revision + 1,
      };
      return json(current, 201, base + "/" + current.installation_id);
    }
    current = {
      ...current!,
      state: "removed",
      revision: current!.revision + 1,
      scope_revision: current!.scope_revision + 1,
    };
    return json(current, 202, base + "/" + current.installation_id);
  });
  const { element } = await setup(fetcher);
  render(element);
  await review();
  expect(
    screen.getByLabelText("Extension candidates").querySelectorAll("li"),
  ).toHaveLength(100);
  expect(screen.getByRole("button", { name: "Next candidates" })).toBeVisible();
  for (let i = 0; i < 3; i++) {
    if (i > 0)
      fireEvent.click(screen.getByRole("button", { name: "Review candidate" }));
    fireEvent.click(screen.getByRole("button", { name: "Admit candidate" }));
    await screen.findByText("The candidate command was confirmed.");
    expect(
      screen.getByLabelText("Extension candidates").querySelectorAll("li"),
    ).toHaveLength(1);
    expect(
      screen.queryByRole("button", { name: "Next candidates" }),
    ).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Remove candidate" }));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Remove candidate" }),
      ).toBeDisabled(),
    );
    expect(
      screen.getByLabelText("Extension candidates").querySelectorAll("li"),
    ).toHaveLength(1);
  }
});

it("shows the exact scope, version and access before admission and returns keyboard focus without sending", async () => {
  const fetcher = vi.fn<typeof fetch>(async (path) => defaultRead(path));
  const { element } = await setup(fetcher);
  render(element);
  await review();
  const region = screen.getByRole("region", {
    name: "Candidate admission review",
  });
  expect(
    screen.getByRole("heading", { name: "Review project candidate" }),
  ).toHaveFocus();
  expect(region).toHaveTextContent("tenant-one");
  expect(region).toHaveTextContent("project-one");
  expect(region).toHaveTextContent("1.0");
  expect(region).toHaveTextContent("artifact-one");
  expect(region).toHaveTextContent("agent-role-unverified");
  expect(region).toHaveTextContent("1 instruction-only skill");
  expect(region).toHaveTextContent("No active tools will change.");
  expect(region).not.toHaveTextContent("private-manifest-marker");
  expect(region.querySelector("script")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Edit candidate" }));
  expect(
    screen.getByRole("button", { name: "Review candidate" }),
  ).toHaveFocus();
  expect(screen.queryByRole("button", { name: "Admit candidate" })).toBeNull();
  expect(screen.getByLabelText("Agent-role intent IDs")).toHaveValue(
    "agent-role-unverified",
  );
  expect(fetcher.mock.calls.some(([, init]) => init?.method === "POST")).toBe(
    false,
  );
});

it("explains unavailable actions to a reader without offering write controls", async () => {
  const fetcher = vi.fn<typeof fetch>(async (path) => defaultRead(path));
  const { element } = await setup(fetcher, ["project.tools.read"]);
  render(element);
  expect(
    screen.getByText(/Installing and testing require Tools install access/),
  ).toBeVisible();
  expect(
    screen.getByText(/Disabling and removing require Tools manage access/),
  ).toBeVisible();
  expect(screen.queryByRole("button", { name: "Review candidate" })).toBeNull();
  expect(screen.queryByLabelText("Agent-role intent IDs")).toBeNull();
  expect(fetcher).not.toHaveBeenCalled();
});

it("identifies the review stage and explains the final installation hold", async () => {
  const { element } = await setup(async (path) => defaultRead(path));
  render(element);
  const steps = screen.getByRole("list", {
    name: "Extension installation steps",
  });
  expect(
    [...steps.querySelectorAll("li strong")].map((node) => node.textContent),
  ).toEqual(["Source", "Inspect", "Access", "Test", "Install"]);
  expect(steps.querySelector("[aria-current=step]")).toHaveTextContent(
    "Inspect",
  );
  await review();
  expect(steps.querySelector("[aria-current=step]")).toHaveTextContent(
    "Access",
  );
  expect(steps).toHaveTextContent("Activation is unavailable");
  expect(screen.queryByRole("button", { name: /activate/i })).toBeNull();
});
