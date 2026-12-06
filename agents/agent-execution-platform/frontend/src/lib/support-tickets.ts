import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { matchPath } from "react-router";
import type { components } from "./generated/api";
import schema from "./generated/runtime.schema.json";
import type { SessionView } from "./contracts";
import { opaqueIdentity } from "./session-outcomes";

type Contracts = Pick<
  components["schemas"],
  | "CaseCreate"
  | "CaseMessage"
  | "CaseControl"
  | "CancellationReceipt"
  | "Case"
  | "CommandReceipt"
>;
export type Ticket = Contracts["Case"];
export type TicketBody = Contracts["CaseCreate"];
export type TicketMessageBody = Contracts["CaseMessage"];
export type TicketCancellationBody = Contracts["CaseControl"];
export type TicketCancellationReceipt = Contracts["CancellationReceipt"];
export type TicketReceipt = Contracts["CommandReceipt"];
export type TicketMessageReceipt = TicketReceipt & {
  case_id: string;
  generation: number;
};
export type TicketScope = { tenant: string; project: string };
const ajv = new Ajv2020({
  strict: false,
  strictNumbers: true,
  ownProperties: true,
  coerceTypes: false,
  useDefaults: false,
  removeAdditional: false,
});
addFormats(ajv);
const validators = new Map(
  (
    [
      "CaseCreate",
      "CaseMessage",
      "CaseControl",
      "CancellationReceipt",
      "Case",
      "CommandReceipt",
    ] as const
  ).map((name) => [name, ajv.compile({ ...schema, $ref: `#/$defs/${name}` })]),
);
function safe(value: unknown): void {
  if (typeof value === "number" && !Number.isSafeInteger(value))
    throw new Error("Invalid ticket integer");
  if (typeof value === "string") {
    for (const character of value) {
      const point = character.codePointAt(0)!;
      if (point === 0 || (point >= 0xd800 && point <= 0xdfff))
        throw new Error("Invalid ticket text");
    }
  }
  if (value !== null && typeof value === "object")
    for (const item of Object.values(value)) safe(item);
}
function validate<N extends keyof Contracts>(
  name: N,
  value: unknown,
): Contracts[N] {
  if (!validators.get(name)?.(value))
    throw new Error("Invalid ticket contract");
  safe(value);
  return value as Contracts[N];
}
export function ticketIdentity(value: unknown): value is string {
  return typeof value === "string" && /^[A-Za-z0-9_-]{1,512}$/.test(value);
}
export function ticketPath(id: string): string {
  if (!ticketIdentity(id)) throw new Error("Invalid ticket identity");
  return `/v1/cases/${id}`;
}
export function receiptPath(id: string): string {
  if (!ticketIdentity(id)) throw new Error("Invalid command identity");
  return `/v1/commands/${id}`;
}
export function supportPath(scope: TicketScope, id?: string): string {
  if (
    !opaqueIdentity(scope.tenant) ||
    !opaqueIdentity(scope.project) ||
    (id !== undefined && !ticketIdentity(id))
  )
    throw new Error("Invalid Support scope");
  return (
    `/t/${encodeURIComponent(scope.tenant)}/p/${encodeURIComponent(scope.project)}/support` +
    (id === undefined ? "" : `/cases/${id}`)
  );
}
export function supportSelectionPath(
  path: string,
  session: SessionView,
  project: string,
): string | null {
  const detail = matchPath(
    "/t/:tenantId/p/:projectId/support/cases/:caseId",
    path,
  );
  const root = matchPath("/t/:tenantId/p/:projectId/support", path);
  if (path !== "/support" && !detail && !root) return null;
  if (!session.tenant_id || !project) return "/support";
  const scope = { tenant: session.tenant_id, project };
  if (
    detail &&
    ticketIdentity(detail.params.caseId) &&
    path === supportPath(scope, detail.params.caseId) &&
    session.access_state === "active" &&
    session.project_permissions?.application_project_id === project &&
    session.principal_type === "tenant_user"
  )
    return supportPath(scope, detail.params.caseId);
  return supportPath(scope);
}
export function validateTicketBody(
  value: unknown,
  project: string,
): TicketBody {
  const body = validate("CaseCreate", value);
  if (!opaqueIdentity(project) || body.application_project_id !== project)
    throw new Error("Foreign ticket project");
  return body;
}
export function validateTicketReceipt(
  value: unknown,
  previous?: TicketReceipt,
): TicketReceipt {
  const record = validate("CommandReceipt", value);
  if (
    !ticketIdentity(record.command_id) ||
    !ticketIdentity(record.case_id) ||
    record.run_id !== null
  )
    throw new Error("Not a ticket intake receipt");
  if (
    previous &&
    (record.command_id !== previous.command_id ||
      record.case_id !== previous.case_id ||
      record.generation !== previous.generation ||
      record.sequence !== previous.sequence ||
      record.workflow_binding_id !== previous.workflow_binding_id ||
      record.projection_version < previous.projection_version)
  )
    throw new Error("Uncorrelated ticket receipt");
  return record;
}
export function ticketMessageBody(
  message: string,
  ticket: Pick<Ticket, "generation" | "objective_revision">,
): TicketMessageBody {
  return validate("CaseMessage", {
    message,
    generation: ticket.generation,
    expected_objective_revision: ticket.objective_revision,
  });
}
export function validateTicketMessageReceipt(
  value: unknown,
  target: Pick<Ticket, "case_id" | "generation">,
  previous?: TicketMessageReceipt,
): TicketMessageReceipt {
  const record = validate("CommandReceipt", value);
  if (
    !ticketIdentity(record.command_id) ||
    !ticketIdentity(target.case_id) ||
    record.case_id !== target.case_id ||
    record.generation !== target.generation ||
    record.sequence < 1 ||
    (previous &&
      (record.command_id !== previous.command_id ||
        record.case_id !== previous.case_id ||
        record.generation !== previous.generation ||
        record.sequence !== previous.sequence ||
        record.workflow_binding_id !== previous.workflow_binding_id ||
        record.run_id !== previous.run_id ||
        record.projection_version < previous.projection_version))
  )
    throw new Error("Uncorrelated ticket message receipt");
  // A nullable Run correlation is contract data, never evidence of execution.
  return record as TicketMessageReceipt;
}
export function validateTicketMessageAdmission(
  status: number,
  value: unknown,
  location: string | null,
  origin: string,
  target: Pick<Ticket, "case_id" | "generation">,
): TicketMessageReceipt {
  if (status !== 202)
    throw new Error("Invalid ticket message admission status");
  const record = validateTicketMessageReceipt(value, target);
  const path = receiptPath(record.command_id);
  if (location !== path && location !== origin + path)
    throw new Error("Invalid ticket message receipt Location");
  return record;
}
export function ticketCancellationBody(
  reason: string,
  ticket: Pick<Ticket, "generation" | "objective_revision" | "run_id">,
): TicketCancellationBody {
  if (ticket.generation !== 1 || ticket.run_id !== null)
    throw new Error("Unsupported cancellation target");
  return validate("CaseControl", {
    reason,
    generation: ticket.generation,
    expected_objective_revision: ticket.objective_revision,
  });
}
export function validateTicketCancellation(
  status: number,
  value: unknown,
  location: string | null,
  origin: string,
  target: Pick<Ticket, "case_id" | "generation" | "run_id">,
): TicketCancellationReceipt {
  const result = validate("CancellationReceipt", value);
  const command = validateTicketMessageAdmission(
    status,
    result.command,
    location,
    origin,
    target,
  );
  if (
    target.generation !== 1 ||
    target.run_id !== null ||
    result.cancellation_generation !== 1 ||
    result.cleanup_pending !== true ||
    command.run_id !== null ||
    command.status !== "received" ||
    command.sequence < 2 ||
    command.projection_version !== 0
  )
    throw new Error("Unsupported cancellation receipt");
  return result;
}
export function validateTicketAdmission(
  status: number,
  value: unknown,
  location: string | null,
  origin: string,
): TicketReceipt {
  if (status !== 202) throw new Error("Invalid ticket admission status");
  const record = validateTicketReceipt(value);
  const path = receiptPath(record.command_id);
  // Compare original strings: no URL normalization, foreign origin or suffix.
  if (location !== path && location !== origin + path)
    throw new Error("Invalid ticket receipt Location");
  return record;
}
export function validateTicket(
  value: unknown,
  id: string,
  project: string,
  previous?: Ticket,
): Ticket {
  const record = validate("Case", value);
  if (
    !ticketIdentity(id) ||
    record.case_id !== id ||
    record.application_project_id !== project ||
    (previous &&
      (record.projection_version < previous.projection_version ||
        record.generation < previous.generation))
  )
    throw new Error("Foreign or stale ticket projection");
  return record;
}
