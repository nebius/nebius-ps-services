import { expect, it } from "vitest";
import {
  ticketIdentity,
  ticketPath,
  receiptPath,
  supportPath,
  validateTicketBody,
  validateTicket,
  validateTicketAdmission,
  validateTicketReceipt,
  ticketMessageBody,
  validateTicketMessageAdmission,
  validateTicketMessageReceipt,
} from "./support-tickets";

const receipt = {
  schema_version: 1,
  command_id: "command-1",
  case_id: "case-1",
  generation: 1,
  sequence: 1,
  status: "received",
  projection_version: 0,
  workflow_binding_id: "binding-1",
  run_id: null,
};
const ticket = {
  case_id: "case-1",
  generation: 1,
  objective_revision: 1,
  phase: "received",
  execution_health: "healthy",
  projection_version: 0,
  updated_at: "2026-12-04T00:00:00Z",
  delivery_status: "not_requested",
  cleanup_pending: false,
  events_cursor: "cursor_0123456789",
  steering: null,
  authorization: null,
  application_project_id: "project",
  run_id: null,
  investigation_command_id: null,
};
const origin = "https://app.example";
it("builds only literal message and loaded ticket fences", () => {
  expect(
    ticketMessageBody("  Details\n😀  ", {
      generation: 2,
      objective_revision: 3,
    }),
  ).toEqual({
    message: "  Details\n😀  ",
    generation: 2,
    expected_objective_revision: 3,
  });
  expect(ticketMessageBody("😀".repeat(16000), ticket).message).toHaveLength(
    32000,
  );
});
it.each(["", "x".repeat(16001), "\u0000", "\ud800", "\udc00"])(
  "rejects invalid contribution text %s",
  (message) => {
    expect(() => ticketMessageBody(message, ticket)).toThrow();
  },
);
it.each([
  { generation: 0 },
  { objective_revision: 0 },
  { generation: 1.5 },
  { objective_revision: Number.MAX_SAFE_INTEGER + 1 },
])("rejects invalid loaded message fences %j", (patch) => {
  expect(() => ticketMessageBody("Details", { ...ticket, ...patch })).toThrow();
});
it.each([null, "run-correlation"])(
  "accepts schema-valid nullable message Run correlation %s",
  (run_id) => {
    for (const location of [
      "/v1/commands/command-1",
      origin + "/v1/commands/command-1",
    ])
      expect(
        validateTicketMessageAdmission(
          202,
          { ...receipt, run_id },
          location,
          origin,
          ticket,
        ).run_id,
      ).toBe(run_id);
  },
);
it.each([
  { case_id: "other" },
  { case_id: null },
  { generation: 2 },
  { generation: null },
  { sequence: 0 },
  { sequence: Number.MAX_SAFE_INTEGER + 1 },
  { command_id: "../command" },
  { run_id: 1 },
  { extra: true },
])("fences message receipt identity and sequence %j", (patch) => {
  expect(() =>
    validateTicketMessageAdmission(
      202,
      { ...receipt, ...patch },
      "/v1/commands/command-1",
      origin,
      ticket,
    ),
  ).toThrow();
});
it.each([200, 201, 204])(
  "refuses wrong message success status %i",
  (status) => {
    expect(() =>
      validateTicketMessageAdmission(
        status,
        receipt,
        "/v1/commands/command-1",
        origin,
        ticket,
      ),
    ).toThrow();
  },
);
it.each([
  null,
  "//app.example/v1/commands/command-1",
  "https://other.example/v1/commands/command-1",
  "/v1/commands/command-1?x=1",
  "/v1/commands/command-1#x",
  "/v1/commands/other",
  "/v1/commands/%63ommand-1",
])("refuses wrong message Location %s", (location) => {
  expect(() =>
    validateTicketMessageAdmission(202, receipt, location, origin, ticket),
  ).toThrow();
});
it.each([
  { command_id: "other" },
  { case_id: "other" },
  { generation: 2 },
  { sequence: 2 },
  { workflow_binding_id: "other" },
  { run_id: "other" },
  { projection_version: 0 },
])("correlates explicit message receipt refresh %j", (patch) => {
  const previous = validateTicketMessageReceipt(
    { ...receipt, projection_version: 1 },
    ticket,
  );
  expect(() =>
    validateTicketMessageReceipt({ ...previous, ...patch }, ticket, previous),
  ).toThrow();
});
it("validates literal manual and source-present contracts without changing input", () => {
  for (const body of [
    { message: "  Error\n😀  ", application_project_id: "project" },
    {
      message: "Source ticket",
      application_project_id: "project",
      source_binding_id: "source-1",
    },
  ]) {
    const before = structuredClone(body);
    expect(validateTicketBody(body, "project")).toBe(body);
    expect(body).toEqual(before);
  }
  expect(
    validateTicketBody(
      { message: "😀".repeat(16000), application_project_id: "project" },
      "project",
    ).message,
  ).toHaveLength(32000);
});
it.each(["", "x".repeat(16001), "\u0000", "\ud800", "\udc00"])(
  "rejects invalid message %s",
  (message) => {
    expect(() =>
      validateTicketBody(
        { message, application_project_id: "project" },
        "project",
      ),
    ).toThrow();
  },
);
it.each([
  { application_project_id: "foreign" },
  { agent_id: "agent" },
  { source_binding_id: null },
  { message: 1 },
])("rejects invalid intake fields %j", (patch) => {
  expect(() =>
    validateTicketBody(
      { message: "help", application_project_id: "project", ...patch },
      "project",
    ),
  ).toThrow();
});
it("accepts exact relative or same-origin admission Location and expired historical status", () => {
  for (const location of [
    "/v1/commands/command-1",
    origin + "/v1/commands/command-1",
  ])
    expect(
      validateTicketAdmission(
        202,
        { ...receipt, status: "expired" },
        location,
        origin,
      ).status,
    ).toBe("expired");
});
it.each([200, 201, 204])("refuses wrong success status %i", (status) => {
  expect(() =>
    validateTicketAdmission(status, receipt, "/v1/commands/command-1", origin),
  ).toThrow();
});
it.each([
  null,
  "//app.example/v1/commands/command-1",
  "https://other.example/v1/commands/command-1",
  "https://user@app.example/v1/commands/command-1",
  "/v1/commands/command-1?x=1",
  "/v1/commands/command-1#x",
  "/v1/commands/other",
  "/v1/commands/%63ommand-1",
  " /v1/commands/command-1",
])("refuses uncorrelated Location %s", (location) => {
  expect(() =>
    validateTicketAdmission(202, receipt, location, origin),
  ).toThrow();
});
it.each([
  { case_id: null, generation: null, run_id: "run" },
  { run_id: "run" },
  { command_id: "../command" },
  { sequence: Number.MAX_SAFE_INTEGER + 1 },
  { extra: true },
])("refuses invalid intake receipt %j", (patch) => {
  expect(() =>
    validateTicketAdmission(
      202,
      { ...receipt, ...patch },
      "/v1/commands/command-1",
      origin,
    ),
  ).toThrow();
});
it.each([
  { command_id: "other" },
  { case_id: "other" },
  { generation: 2 },
  { sequence: 2 },
  { workflow_binding_id: "other" },
  { projection_version: 0 },
])("fences receipt refresh identity/version %j", (patch) => {
  const previous = validateTicketReceipt({ ...receipt, projection_version: 1 });
  expect(() =>
    validateTicketReceipt({ ...previous, ...patch }, previous),
  ).toThrow();
});
it("allows current command status and a complete ticket with no Run", () => {
  const initial = validateTicketReceipt(receipt);
  expect(
    validateTicketReceipt(
      { ...receipt, status: "applied", projection_version: 1 },
      initial,
    ).status,
  ).toBe("applied");
  expect(validateTicket(ticket, "case-1", "project")).toBe(ticket);
});
it.each([
  { case_id: "foreign" },
  { application_project_id: "foreign" },
  { generation: 0 },
  { projection_version: 1.5 },
  { updated_at: "not-time" },
  { message: "not-a-projection" },
  { run_id: "run" },
])("rejects foreign or malformed detail %j", (patch) => {
  expect(() =>
    validateTicket({ ...ticket, ...patch }, "case-1", "project"),
  ).toThrow();
});
it("rejects a stale detail and allows an explicit investigation reference without a Run", () => {
  const previous = validateTicket(
    { ...ticket, projection_version: 2 },
    "case-1",
    "project",
  );
  expect(() => validateTicket(ticket, "case-1", "project", previous)).toThrow();
  expect(
    validateTicket(
      { ...ticket, investigation_command_id: "investigate" },
      "case-1",
      "project",
    ).run_id,
  ).toBeNull();
});
it.each(["../x", "x/y", "x?y", "x%2fy", "😀", "", "x".repeat(513)])(
  "rejects non-routeable identity %s",
  (id) => {
    expect(ticketIdentity(id)).toBe(false);
    expect(() => ticketPath(id)).toThrow();
    expect(() => receiptPath(id)).toThrow();
  },
);
it("encodes scoped navigation but keeps Case and command route identities exact", () => {
  expect(supportPath({ tenant: "tenant é", project: "项目" }, "case-1")).toBe(
    "/t/tenant%20%C3%A9/p/%E9%A1%B9%E7%9B%AE/support/cases/case-1",
  );
  expect(ticketPath("case_1")).toBe("/v1/cases/case_1");
  expect(receiptPath("command-1")).toBe("/v1/commands/command-1");
});
