import { expect, it, vi } from "vitest";
import { createExtensionUploadOwner } from "./extension-upload";
import type { ExtensionUploadTransport } from "./extension-upload";
import { modelSession } from "../test/model-configuration-fixtures";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import type { SessionView } from "./contracts";
import type { ResponseResult } from "./session";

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
  await owner.select(file);
  const selected = owner.snapshot()!;
  await owner.submit();
  expect(owner.snapshot()?.phase).toBe("unconfirmed");
  expect(transport).toHaveBeenCalledTimes(1);
  await owner.submit();
  expect(transport).toHaveBeenCalledTimes(2);
  expect(transport.mock.calls[0]!.slice(0, 3)).toEqual(
    transport.mock.calls[1]!.slice(0, 3),
  );
  expect(owner.snapshot()?.operationKey).toBe(selected.operationKey);
  owner.dispose();
});

it("settles a complete matching receipt and releases the retained file", async () => {
  const view = modelSession(["project.tools.install"]);
  const transport = vi.fn<ExtensionUploadTransport>(async () => confirmed());
  const owner = createExtensionUploadOwner(() => view, transport);
  await owner.select(zip());
  const operation = owner.snapshot()!.operation;
  await owner.submit();
  expect(owner.snapshot()).toMatchObject({
    operation,
    phase: "quarantined",
    fileAvailable: false,
    receipt: confirmed().value,
  });
  expect(Object.isFrozen(owner.snapshot())).toBe(true);
  await expect(owner.submit()).rejects.toThrow();
  expect(transport).toHaveBeenCalledTimes(1);
  await owner.select(zip());
  expect(owner.snapshot()!.operation).not.toBe(operation);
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
  await owner.select(zip());
  await owner.submit();
  expect(owner.snapshot()).toMatchObject({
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
  await owner.select(zip());
  await owner.submit();
  const original = owner.snapshot()!;
  owner.invalidate();
  await expect(owner.submit()).rejects.toThrow();
  expect(owner.snapshot()).toMatchObject({
    operationKey: original.operationKey,
    sha256: original.sha256,
    fileAvailable: false,
  });
  await expect(
    owner.select(zip(new Uint8Array([1, 2, 3, 4, 5]))),
  ).rejects.toThrow("original ZIP");
  expect(owner.snapshot()!.operationKey).toBe(original.operationKey);
  await owner.select(zip());
  expect(owner.snapshot()).toMatchObject({
    operationKey: original.operationKey,
    phase: "unconfirmed",
    fileAvailable: true,
  });
  await owner.submit();
  expect(transport.mock.calls.map((row) => row[2])).toEqual([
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
  await owner.select(zip());
  const pending = owner.submit();
  owner.invalidate();
  view = { ...original, principal_id: "another-person" };
  expect(owner.snapshot()).toBeNull();
  settle(confirmed());
  await pending;
  expect(owner.snapshot()).toBeNull();
  view = original;
  expect(owner.snapshot()).toMatchObject({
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
  await owner.select(zip());
  const pending = owner.submit();
  await expect(owner.submit()).rejects.toThrow();
  await expect(owner.select(zip())).rejects.toThrow();
  expect(transport).toHaveBeenCalledTimes(1);
  settle(confirmed());
  await pending;
  owner.dispose();
});

it("does not require agent-read permission and does require current tool-install permission", async () => {
  const view = modelSession(["project.tools.install"]);
  const transport = vi.fn<ExtensionUploadTransport>(async () => confirmed());
  const owner = createExtensionUploadOwner(() => view, transport);
  await owner.select(zip());
  view.project_permissions!.permissions = ["project.agents.read"];
  await expect(owner.submit()).rejects.toThrow();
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
    await owner.select(zip());
    if (index === 0) first = owner.snapshot()!.operationKey;
    await owner.submit();
    owner.invalidate();
  }
  view.project_permissions!.application_project_id = "project-overflow";
  await expect(owner.select(zip())).rejects.toThrow("earlier upload outcomes");
  view.project_permissions!.application_project_id = "project-0";
  expect(owner.snapshot()?.operationKey).toBe(first);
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
    const pending = owner.select(value);
    const rejected = expect(pending).rejects.toThrow();
    owner[action]();
    await rejected;
    expect(canceled).toHaveBeenCalledOnce();
    expect(owner.snapshot()).toBeNull();
    await expect(owner.submit()).rejects.toThrow();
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
  const pending = owner.select(value);
  const rejected = expect(pending).rejects.toThrow();
  view.project_permissions!.permissions = [];
  stream.enqueue(payload);
  stream.close();
  await rejected;
  view.project_permissions!.permissions = ["project.tools.install"];
  expect(owner.snapshot()).toBeNull();
  await expect(owner.submit()).rejects.toThrow();
  expect(transport).not.toHaveBeenCalled();
  owner.dispose();
});
