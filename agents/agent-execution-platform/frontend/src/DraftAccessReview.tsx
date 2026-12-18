import type { SpecialistContracts } from "./lib/specialist-contracts";
import type { AuthoringOptions } from "./lib/agent-authoring";

type Review = {
  settings: SpecialistContracts["AgentSettings"];
  budget: AuthoringOptions["budget_profiles"][number] | undefined;
  loadingBudget?: boolean;
  revision: number | null;
  changed: boolean;
};

function BudgetComparison({
  settings,
  budget,
}: Pick<Review, "settings" | "budget">) {
  if (!budget || budget.profile_id !== settings.budget_profile_id)
    return <p>No matching budget is available for comparison.</p>;
  const request = settings.safeguards;
  if (request.max_parallel_helpers > request.max_helpers)
    return (
      <p>
        Parallel helpers exceed total helpers. Review the request before
        comparing budgets.
      </p>
    );
  // Compare the five common ceilings in the same units as check_configuration.
  // This uses startup declarations and cannot determine effective limits.
  const limits = [
    ["Model calls", request.max_model_calls, budget.max_model_calls],
    [
      "Cost in USD microunits",
      request.max_cost_microunits,
      budget.max_cost_microunits,
    ],
    [
      "Duration in milliseconds",
      request.max_duration_seconds * 1000,
      budget.max_duration_ms,
    ],
    ["Helpers", request.max_helpers, budget.max_children],
    [
      "Parallel helpers",
      request.max_parallel_helpers,
      budget.max_parallel_children,
    ],
  ] as const;
  const over = limits.filter(([, requested, declared]) => requested > declared);
  if (!over.length)
    return <p>No requested limit exceeds the declared budget.</p>;
  return (
    <>
      <p>
        These requests exceed the declared budget. Saving keeps the values you
        entered.
      </p>
      <ul aria-label="Requests above declared limits">
        {over.map(([label, requested, declared]) => (
          <li key={label}>
            {label} · {requested} requested, {declared} declared
          </li>
        ))}
      </ul>
    </>
  );
}

export function DraftAccessReview({
  settings,
  budget,
  loadingBudget = false,
  revision,
  changed,
}: Review) {
  const request = settings.safeguards;
  const destinations = request.code_destination_ids.length;
  return (
    <section className="draft-access-review" aria-label="Access and readiness">
      <h5>Requested access</h5>
      <dl>
        <dt>Web and files</dt>
        <dd>
          {request.public_web === "governed" ? "Governed web" : "Web off"} ·{" "}
          {request.workspace_files === "read_selected"
            ? "Read selected files"
            : request.workspace_files === "write_selected"
              ? "Edit selected files"
              : "No file access"}
        </dd>
        <dt>Code and destinations</dt>
        <dd>
          {request.code_execution === "isolated"
            ? "Isolated execution"
            : "Code off"}{" "}
          ·{" "}
          {request.code_egress === "none"
            ? "No code network access"
            : destinations +
              " allowlisted destination" +
              (destinations === 1 ? "" : "s")}
        </dd>
        <dt>Private connections</dt>
        <dd>{request.private_connection_ids.length} requested</dd>
        <dt>External changes</dt>
        <dd>
          {request.external_effects === "authorized"
            ? "Perform authorized actions"
            : request.external_effects === "propose"
              ? "Proposals only"
              : "None"}
        </dd>
        <dt>Memory and background work</dt>
        <dd>
          {request.memory === "project_scoped"
            ? "Project memory"
            : "Memory off"}{" "}
          ·{" "}
          {request.background_eligible
            ? "Background eligibility requested"
            : "Background off"}
        </dd>
        <dt>Optional helpers</dt>
        <dd>
          {request.optional_helpers ? (
            <>
              {request.max_helpers} total · {request.max_parallel_helpers} at
              once · Depth {request.max_depth}
            </>
          ) : (
            "Off"
          )}
        </dd>
        <dt>Requested limits</dt>
        <dd>
          {request.max_model_calls} model calls · {request.max_cost_microunits}{" "}
          USD microunits · {request.max_duration_seconds} seconds
        </dd>
      </dl>
      <div aria-live="polite">
        {loadingBudget ? (
          <p>Loading the declared budget…</p>
        ) : (
          <BudgetComparison settings={settings} budget={budget} />
        )}
      </div>
      <h5>Effective access and testing</h5>
      <p>
        Effective access is unconfirmed. Current policy limits, provider and
        data destinations are unavailable. Saving grants no permissions.
      </p>
      <p>
        {revision === null
          ? "New draft is untested."
          : changed
            ? "Unsaved changes are untested."
            : "Test status for revision " + revision + " is unavailable."}{" "}
        A configuration check runs no model or tool.
      </p>
      <p>
        <strong>Test agent</strong> and <strong>Start work</strong> require
        separate decisions. Neither action is available here.
      </p>
    </section>
  );
}
