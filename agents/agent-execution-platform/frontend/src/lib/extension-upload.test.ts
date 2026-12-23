import { expect, it, vi } from "vitest";
import { createExtensionUploadOwner } from "./extension-upload";
import type { ExtensionUploadTransport } from "./extension-upload";
import type { ExtensionTarget } from "./extension-scope";
import { modelSession } from "../test/model-configuration-fixtures";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import type { SessionView } from "./contracts";
import type { ResponseResult } from "./session";

function projectTarget(view: SessionView | null): ExtensionTarget {
  return {
    kind: "project",
    tenant: view!.tenant_id!,
    project: view!.project_permissions!.application_project_id,
  };
}
const payload = new Uint8Array([80, 75, 1, 2, 3]);
function zip(bytes = payload) {
  const file = new File([bytes], "extension.zip");
  Object.defineProperty(file, "stream", {
    value: () =>
      new ReadableStream({
        start(controller) {
          controller.enqueue(bytes);
          controller.close();
        },
      }),
  });
  return file;
}
function confirmed(): ResponseResult<unknown> {
  return {
    status: 201,
    value: {
      artifact_id: "artifact-one",
      tenant_id: "tenant-one",
      application_project_id: "project-one",
      sha256: bytesToHex(sha256(payload)),
      size_bytes: payload.length,
      expires_at: "2099-01-01T00:00:00Z",
    },
    retryWindow: null,
    actions: { location: null },
  };
}

it("retains one exact file and key for explicit reconciliation after a lost reply", async () => {
  const view = modelSession(["project.view", "project.tools.install"]);
  const bytes = new Uint8Array([80, 75, 1, 2, 3]);
  const file = new File([bytes], "extension.zip");
  Object.defineProperty(file, "stream", {
    value: () =>
      new ReadableStream({
        start(controller) {
          controller.enqueue(bytes);
          controller.close();
        },
      }),
  });
  const transport = vi.fn<ExtensionUploadTransport>(async () => {
    throw new Error("declared lost reply");
  });
  const owner = createExtensionUploadOwner(() => view, transport);
  await owner.select(file, projectTarget(view));
  const selected = owner.snapshot(projectTarget(view))!;
  await owner.submit(projectTarget(view));
  expect(owner.snapshot(projectTarget(view))?.phase).toBe("unconfirmed");
  expect(transport).toHaveBeenCalledTimes(1);
  await owner.submit(projectTarget(view));
  expect(transport).toHaveBeenCalledTimes(2);
  expect(transport.mock.calls[0]!.slice(0, 4)).toEqual(
    transport.mock.calls[1]!.slice(0, 4),
  );
  expect(owner.snapshot(projectTarget(view))?.operationKey).toBe(
    selected.operationKey,
  );
  owner.dispose();
});

it("settles a complete matching receipt and releases the retained file", async () => {
  const view = modelSession(["project.tools.install"]);
  const transport = vi.fn<ExtensionUploadTransport>(async () => confirmed());
  const owner = createExtensionUploadOwner(() => view, transport);
  await owner.select(zip(), projectTarget(view));
  const operation = owner.snapshot(projectTarget(view))!.operation;
  await owner.submit(projectTarget(view));
  expect(owner.snapshot(projectTarget(view))).toMatchObject({
    operation,
    phase: "quarantined",
    fileAvailable: false,
    receipt: confirmed().value,
  });
  expect(Object.isFrozen(owner.snapshot(projectTarget(view)))).toBe(true);
  await expect(owner.submit(projectTarget(view))).rejects.toThrow();
  expect(transport).toHaveBeenCalledTimes(1);
  await owner.select(zip(), projectTarget(view));
  expect(owner.snapshot(projectTarget(view))!.operation).not.toBe(operation);
  owner.dispose();
});

it.each([
  "tenant_id",
  "application_project_id",
  "sha256",
  "size_bytes",
  "artifact_id",
  "expires_at",
  "extra",
])("retains uncertainty for a malformed %s receipt", async (field) => {
  const view = modelSession(["project.tools.install"]);
  const result = confirmed();
  (result.value as Record<string, unknown>)[field] =
    field === "size_bytes"
      ? 9000
      : field === "artifact_id"
        ? "../invalid"
        : "invalid";
  const transport = vi.fn<ExtensionUploadTransport>(async () => result);
  const owner = createExtensionUploadOwner(() => view, transport);
  await owner.select(zip(), projectTarget(view));
  await owner.submit(projectTarget(view));
  expect(owner.snapshot(projectTarget(view))).toMatchObject({
    phase: "unconfirmed",
    fileAvailable: true,
    receipt: null,
  });
  expect(transport).toHaveBeenCalledTimes(1);
  owner.dispose();
});

it("clears bytes on access refresh and accepts only exact original reselection", async () => {
  const view = modelSession(["project.tools.install"]);
  const transport = vi.fn<ExtensionUploadTransport>(async () => {
    throw new Error("lost");
  });
  const owner = createExtensionUploadOwner(() => view, transport);
  await owner.select(zip(), projectTarget(view));
  await owner.submit(projectTarget(view));
  const original = owner.snapshot(projectTarget(view))!;
  owner.invalidate();
  await expect(owner.submit(projectTarget(view))).rejects.toThrow();
  expect(owner.snapshot(projectTarget(view))).toMatchObject({
    operationKey: original.operationKey,
    sha256: original.sha256,
    fileAvailable: false,
  });
  await expect(
    owner.select(zip(new Uint8Array([1, 2, 3, 4, 5])), projectTarget(view)),
  ).rejects.toThrow("original ZIP");
  expect(owner.snapshot(projectTarget(view))!.operationKey).toBe(
    original.operationKey,
  );
  await owner.select(zip(), projectTarget(view));
  expect(owner.snapshot(projectTarget(view))).toMatchObject({
    operationKey: original.operationKey,
    phase: "unconfirmed",
    fileAvailable: true,
  });
  await owner.submit(projectTarget(view));
  expect(transport.mock.calls.map((row) => row[3])).toEqual([
    original.operationKey,
    original.operationKey,
  ]);
  owner.dispose();
});

it("rejects late acknowledgement after actor or project changes without transferring custody", async () => {
  const original = modelSession(["project.tools.install"]);
  let view: SessionView | null = original;
  let settle!: (value: ResponseResult<unknown>) => void;
  const transport = vi.fn<ExtensionUploadTransport>(
    () =>
      new Promise((resolve) => {
        settle = resolve;
      }),
  );
  const owner = createExtensionUploadOwner(() => view, transport);
  await owner.select(zip(), projectTarget(view));
  const pending = owner.submit(projectTarget(view));
  owner.invalidate();
  view = { ...original, principal_id: "another-person" };
  expect(owner.snapshot(projectTarget(view))).toBeNull();
  settle(confirmed());
  await pending;
  expect(owner.snapshot(projectTarget(view))).toBeNull();
  view = original;
  expect(owner.snapshot(projectTarget(view))).toMatchObject({
    phase: "unconfirmed",
    receipt: null,
    fileAvailable: false,
  });
  owner.dispose();
});

it("fences simultaneous dispatch before awaiting the transport", async () => {
  const view = modelSession(["project.tools.install"]);
  let settle!: (value: ResponseResult<unknown>) => void;
  const transport = vi.fn<ExtensionUploadTransport>(
    () =>
      new Promise((resolve) => {
        settle = resolve;
      }),
  );
  const owner = createExtensionUploadOwner(() => view, transport);
  await owner.select(zip(), projectTarget(view));
  const pending = owner.submit(projectTarget(view));
  await expect(owner.submit(projectTarget(view))).rejects.toThrow();
  await expect(owner.select(zip(), projectTarget(view))).rejects.toThrow();
  expect(transport).toHaveBeenCalledTimes(1);
  settle(confirmed());
  await pending;
  owner.dispose();
});

it("does not require agent-read permission and does require current tool-install permission", async () => {
  const view = modelSession(["project.tools.install"]);
  const transport = vi.fn<ExtensionUploadTransport>(async () => confirmed());
  const owner = createExtensionUploadOwner(() => view, transport);
  await owner.select(zip(), projectTarget(view));
  view.project_permissions!.permissions = ["project.agents.read"];
  await expect(owner.submit(projectTarget(view))).rejects.toThrow();
  expect(transport).not.toHaveBeenCalled();
  owner.dispose();
});

it("bounds remembered unresolved scopes without evicting their identities", async () => {
  const view = modelSession(["project.tools.install"]);
  const transport = vi.fn<ExtensionUploadTransport>(async () => {
    throw new Error("lost");
  });
  const owner = createExtensionUploadOwner(() => view, transport);
  let first = "";
  for (let index = 0; index < 64; index++) {
    view.project_permissions!.application_project_id = `project-${index}`;
    await owner.select(zip(), projectTarget(view));
    if (index === 0) first = owner.snapshot(projectTarget(view))!.operationKey;
    await owner.submit(projectTarget(view));
    owner.invalidate();
  }
  view.project_permissions!.application_project_id = "project-overflow";
  await expect(owner.select(zip(), projectTarget(view))).rejects.toThrow(
    "earlier upload outcomes",
  );
  view.project_permissions!.application_project_id = "project-0";
  expect(owner.snapshot(projectTarget(view))?.operationKey).toBe(first);
  owner.dispose();
});

it.each(["invalidate", "dispose"] as const)(
  "cancels pending hashing on %s without restoring File custody",
  async (action) => {
    const view = modelSession(["project.tools.install"]);
    const transport = vi.fn<ExtensionUploadTransport>(async () => confirmed());
    const owner = createExtensionUploadOwner(() => view, transport);
    const value = new File([payload], "extension.zip");
    const canceled = vi.fn();
    Object.defineProperty(value, "stream", {
      value: () => new ReadableStream({ cancel: canceled }),
    });
    const pending = owner.select(value, projectTarget(view));
    const rejected = expect(pending).rejects.toThrow();
    owner[action]();
    await rejected;
    expect(canceled).toHaveBeenCalledOnce();
    expect(owner.snapshot(projectTarget(view))).toBeNull();
    await expect(owner.submit(projectTarget(view))).rejects.toThrow();
    expect(transport).not.toHaveBeenCalled();
    owner.dispose();
  },
);

it("rechecks upload permission after hashing before retaining the File", async () => {
  const view = modelSession(["project.tools.install"]);
  const transport = vi.fn<ExtensionUploadTransport>(async () => confirmed());
  const owner = createExtensionUploadOwner(() => view, transport);
  const value = new File([payload], "extension.zip");
  let stream!: ReadableStreamDefaultController<Uint8Array>;
  Object.defineProperty(value, "stream", {
    value: () =>
      new ReadableStream({
        start(controller) {
          stream = controller;
        },
      }),
  });
  const pending = owner.select(value, projectTarget(view));
  const rejected = expect(pending).rejects.toThrow();
  view.project_permissions!.permissions = [];
  stream.enqueue(payload);
  stream.close();
  await rejected;
  view.project_permissions!.permissions = ["project.tools.install"];
  expect(owner.snapshot(projectTarget(view))).toBeNull();
  await expect(owner.submit(projectTarget(view))).rejects.toThrow();
  expect(transport).not.toHaveBeenCalled();
  owner.dispose();
});

const tenantTarget = { kind: "tenant", tenant: "tenant-one" } as const;
function bothScopes(): SessionView {
  return {
    ...modelSession(["project.tools.install"]),
    governance_permissions: ["tenant.tools.manage"],
  };
}
function tenantConfirmed(): ResponseResult<unknown> {
  const result = confirmed();
  return {
    ...result,
    value: {
      ...(result.value as Record<string, unknown>),
      application_project_id: null,
    },
  };
}

it("uploads for a tenant-only governor and rejects project receipts in that scope", async () => {
  const view = { ...bothScopes(), project_permissions: null };
  const transport = vi.fn<ExtensionUploadTransport>(async () => confirmed());
  const owner = createExtensionUploadOwner(() => view, transport);
  await owner.select(zip(), tenantTarget);
  await owner.submit(tenantTarget);
  expect(transport.mock.calls[0]![0]).toEqual({
    kind: "tenant",
    principal: view.principal_id,
    tenant: view.tenant_id,
    project: null,
  });
  expect(transport.mock.calls[0]![1]).toBe(
    "/v1/tenants/tenant-one/foundation/uploads",
  );
  expect(owner.snapshot(tenantTarget)?.phase).toBe("unconfirmed");
  const original = owner.snapshot(tenantTarget)!.operationKey;
  transport.mockResolvedValue(tenantConfirmed());
  await owner.submit(tenantTarget);
  expect(owner.snapshot(tenantTarget)).toMatchObject({
    phase: "quarantined",
    operationKey: original,
    fileAvailable: false,
  });
  owner.dispose();
});

it("requires the exact explicit upload target and shares one physical file across kinds", async () => {
  const view = bothScopes();
  const transport = vi.fn<ExtensionUploadTransport>(async () =>
    tenantConfirmed(),
  );
  const owner = createExtensionUploadOwner(() => view, transport);
  const target = projectTarget(view);
  await owner.select(zip(), target);
  await expect(owner.submit(tenantTarget)).rejects.toThrow();
  expect(owner.snapshot(tenantTarget)).toBeNull();
  expect(transport).not.toHaveBeenCalled();
  await owner.select(zip(), tenantTarget);
  expect(owner.snapshot(target)?.fileAvailable).toBe(false);
  await expect(owner.submit(target)).rejects.toThrow();
  await owner.submit(tenantTarget);
  expect(transport).toHaveBeenCalledOnce();
  expect(owner.snapshot(target)?.phase).toBe("ready");
  view.governance_permissions = ["tenant.access.manage"];
  await expect(owner.select(zip(), tenantTarget)).rejects.toThrow();
  owner.dispose();
});

it("keeps one physical transport owner across tenant/project scopes and rejects late receipts", async () => {
  let view = bothScopes();
  let settle!: (value: ResponseResult<unknown>) => void;
  const transport = vi.fn<ExtensionUploadTransport>(
    () =>
      new Promise((resolve) => {
        settle = resolve;
      }),
  );
  const owner = createExtensionUploadOwner(() => view, transport);
  await owner.select(zip(), tenantTarget);
  const original = owner.snapshot(tenantTarget)!;
  const pending = owner.submit(tenantTarget);
  owner.invalidate();
  await expect(owner.select(zip(), projectTarget(view))).rejects.toThrow(
    "current upload operation",
  );
  view = { ...bothScopes(), principal_id: "other" };
  settle(tenantConfirmed());
  await pending;
  expect(owner.snapshot(tenantTarget)).toBeNull();
  view = bothScopes();
  expect(owner.snapshot(tenantTarget)).toMatchObject({
    operation: original.operation,
    operationKey: original.operationKey,
    phase: "unconfirmed",
    fileAvailable: false,
  });
  owner.dispose();
});

it("shares the 64-scope upload limit between tenant and project uncertainty", async () => {
  let view = bothScopes();
  const transport = vi.fn<ExtensionUploadTransport>(async () => {
    throw new Error("declared lost response");
  });
  const owner = createExtensionUploadOwner(() => view, transport);
  await owner.select(zip(), tenantTarget);
  await owner.submit(tenantTarget);
  const original = owner.snapshot(tenantTarget)!.operationKey;
  owner.invalidate();
  for (let index = 1; index < 64; index++) {
    view.project_permissions!.application_project_id = `project-${index}`;
    await owner.select(zip(), projectTarget(view));
    await owner.submit(projectTarget(view));
    owner.invalidate();
  }
  view = { ...bothScopes(), tenant_id: "other-tenant" };
  await expect(
    owner.select(zip(), { kind: "tenant", tenant: "other-tenant" }),
  ).rejects.toThrow("earlier upload outcomes");
  view = bothScopes();
  expect(owner.snapshot(tenantTarget)?.operationKey).toBe(original);
  owner.dispose();
});
