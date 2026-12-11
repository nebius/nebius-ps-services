import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useOutletContext, useParams } from "react-router";
import { GroupMembersView } from "./GroupMembersView";
import { TenantRoleAssignmentsView } from "./TenantRoleAssignmentsView";
import type { TenantRoleReview } from "./TenantRoleAssignmentsView";
import type { WorkspaceContext } from "./ProductLanding";
import type {
  AccessContracts,
  AccessGroup,
  AccessMember,
  MemberCandidate,
  AccessRole,
  AccessAssignment,
} from "./lib/project-access";
import { candidateQuery, validateCandidates } from "./lib/project-access";
import {
  candidatesPath,
  commandPath,
  createGroupCommand,
  renameGroupCommand,
  groupsPath,
  membersPath,
  membershipCommand,
  tenantScope,
  validateGroups,
  validateMembers,
  validateReceipt,
  rolesPath,
  assignmentsPath,
  projectsPath,
  validateRoles,
  validateProjects,
  validateAssignments,
  grantRoleCommand,
  revokeRoleCommand,
} from "./lib/tenant-membership";
import type {
  TenantCommand,
  TenantScope,
  TenantProject,
} from "./lib/tenant-membership";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { RetryWindow } from "./lib/session";

type Pending = {
  command: TenantCommand;
  key: string;
  retryWindow: RetryWindow | null;
  resolve: () => void;
};
// A bounded presentation cache, never evidence of complete discovery or authority.
function remember<T>(
  previous: Map<string, T>,
  items: T[],
  key: (item: T) => string,
) {
  const next = new Map(previous);
  for (const item of items) {
    next.delete(key(item));
    next.set(key(item), item);
  }
  while (next.size > 200) next.delete(next.keys().next().value!);
  return next;
}

export function TenantMembership() {
  const context = useOutletContext<WorkspaceContext>();
  const { tenantId } = useParams();
  const scope = tenantScope(context.session);
  if (!context.session) return null;
  if (!scope || scope.tenant !== tenantId)
    return (
      <section className="panel">
        <h2>Tenant members</h2>
        <p>These settings are unavailable for your current tenant access.</p>
      </section>
    );
  return (
    <MembershipPanel
      key={JSON.stringify([scope, context.session.authorization_revision])}
      {...context}
      scope={scope}
    />
  );
}

function MembershipPanel({
  client,
  session,
  refreshTenantAccess,
  scope,
}: WorkspaceContext & { scope: TenantScope }) {
  const [groups, setGroups] = useState<
    AccessContracts["AccessGroupPage"] | null
  >(null);
  const [group, setGroup] = useState<AccessGroup | null>(null);
  const [page, setPage] = useState<
    AccessContracts["AccessMembershipPage"] | null
  >(null);
  const [candidates, setCandidates] = useState<MemberCandidate[] | null>(null);
  const [person, setPerson] = useState<MemberCandidate | null>(null);
  const [removal, setRemoval] = useState<AccessMember | null>(null);
  const [search, setSearch] = useState("");
  const [name, setName] = useState("");
  const [renamed, setRenamed] = useState("");
  const [roles, setRoles] = useState<AccessContracts["AccessRolePage"] | null>(
    null,
  );
  const [assignments, setAssignments] = useState<
    AccessContracts["AccessRoleAssignmentPage"] | null
  >(null);
  const [projects, setProjects] = useState<ReturnType<
    typeof validateProjects
  > | null>(null);
  const [roleNames, setRoleNames] = useState(new Map<string, AccessRole>());
  const [projectNames, setProjectNames] = useState(
    new Map<string, TenantProject>(),
  );
  const [roleId, setRoleId] = useState("");
  const [projectId, setProjectId] = useState("");
  const [roleReview, setRoleReview] = useState<TenantRoleReview | null>(null);
  const [roleMessage, setRoleMessage] = useState("");
  const [groupReview, setGroupReview] = useState<Extract<
    TenantCommand,
    { kind: "create" | "rename" }
  > | null>(null);
  const [message, setMessage] = useState("");
  const [memberMessage, setMemberMessage] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(true);
  const [unavailable, setUnavailable] = useState(false);
  const version = useRef(0),
    retryEpoch = useRef(0),
    working = useRef(false),
    mounted = useRef(false);
  const readController = useRef<AbortController | null>(null);
  const uncertain = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("tenant-access"),
  );
  const blocked = busy || unavailable || uncertain || pending !== null;
  const base = groupsPath(scope);

  function cancelRead() {
    readController.current?.abort();
    readController.current = null;
    if (working.current) {
      working.current = false;
      setBusy(false);
    }
  }
  function clearMembers() {
    setPage(null);
    setCandidates(null);
    setPerson(null);
    setRemoval(null);
    setSearch("");
    setMemberMessage("");
  }
  function clearGroupDrafts() {
    setName("");
    setRenamed("");
    setGroupReview(null);
  }
  function clearRoles() {
    setRoles(null);
    setAssignments(null);
    setProjects(null);
    setRoleNames(new Map());
    setProjectNames(new Map());
    setRoleId("");
    setProjectId("");
    setRoleReview(null);
    setRoleMessage("");
  }
  function clearViews() {
    clearGroupDrafts();
    clearRoles();
    cancelRead();
    clearMembers();
    setGroups(null);
    setGroup(null);
    setPending(null);
  }
  // Only reads use this controller. A changed group/search cancels its old read;
  // a dispatched command keeps its exact intent until confirmation or teardown.
  async function read(
    path: string,
    key: (string | null)[],
    install: (value: unknown) => void,
    failure: string,
    reportFailure: (message: string) => void = setMemberMessage,
  ) {
    const controller = new AbortController(),
      admitted = version.current;
    readController.current = controller;
    working.current = true;
    setBusy(true);
    try {
      const response = await client.query(
        ["tenant-access", ...key],
        path,
        controller.signal,
      );
      if (
        version.current === admitted &&
        readController.current === controller &&
        !controller.signal.aborted
      )
        install(response.value);
    } catch {
      if (
        version.current === admitted &&
        readController.current === controller &&
        !controller.signal.aborted
      )
        reportFailure(failure);
    } finally {
      if (readController.current === controller) {
        readController.current = null;
        working.current = false;
        setBusy(false);
      }
    }
  }
  function readGroups(after: string | null) {
    if (working.current || unavailable) return;
    clearMembers();
    clearGroupDrafts();
    clearRoles();
    setGroup(null);
    setGroups(null);
    const query = new URLSearchParams({ limit: "50" });
    if (after !== null) query.set("cursor", after);
    void read(
      base + "?" + query,
      ["groups", after],
      (value) => setGroups(validateGroups(value, scope, after)),
      "Tenant groups are unavailable. Refresh tenant access to try again.",
    );
  }
  function readMembers(selected: AccessGroup, after: string | null) {
    if (working.current || unavailable) return;
    setPage(null);
    setPerson(null);
    setRemoval(null);
    setMemberMessage("");
    const query = new URLSearchParams({ limit: "50" });
    if (after !== null) query.set("cursor", after);
    void read(
      membersPath(scope, selected.group_id) + "?" + query,
      ["members", selected.group_id, after],
      (value) =>
        setPage(validateMembers(value, scope, selected.group_id, after)),
      "Members are unavailable. Refresh the member page to try again.",
    );
  }
  function selectGroup(selected: AccessGroup) {
    if (unavailable || (working.current && !readController.current)) return;
    cancelRead();
    clearMembers();
    clearGroupDrafts();
    clearRoles();
    setGroup(selected);
    setRenamed(selected.name);
    readMembers(selected, null);
  }
  function readRoleCatalog(
    kind: "roles" | "assignments" | "projects",
    after: string | null,
  ) {
    if (!group || working.current || unavailable) return;
    setRoleReview(null);
    setRoleMessage("");
    const query = new URLSearchParams({ limit: "50" });
    if (after !== null) query.set("cursor", after);
    if (kind === "roles") {
      setRoles(null);
      setRoleId("");
      setProjectId("");
      if (after === null) setRoleNames(new Map());
    } else if (kind === "projects") {
      setProjects(null);
      setProjectId("");
      if (after === null) setProjectNames(new Map());
    } else setAssignments(null);
    const path =
      kind === "roles"
        ? rolesPath(scope)
        : kind === "projects"
          ? projectsPath(scope)
          : assignmentsPath(scope);
    void read(
      path + "?" + query,
      [kind, group.group_id, after],
      (value) => {
        if (kind === "roles") {
          const page = validateRoles(value, scope, after);
          setRoles(page);
          setRoleNames((previous) =>
            remember(previous, page.items, (item) => item.role_id),
          );
        } else if (kind === "projects") {
          const page = validateProjects(value, scope, after);
          setProjects(page);
          setProjectNames((previous) =>
            remember(
              previous,
              page.items,
              (item) => item.application_project_id,
            ),
          );
        } else setAssignments(validateAssignments(value, scope, after));
      },
      kind === "projects"
        ? "Project choices are unavailable. Project actions need a named target returned by your current project access. Tenant roles remain available."
        : "Role details are unavailable. Reload the relevant page before reviewing a change.",
      (failure) => {
        // A failed continuation can mean its authority-bound cursor expired.
        // Earlier names from that catalog cannot authorize a fresh review.
        if (kind === "roles") {
          setRoleNames(new Map());
          setRoleId("");
        } else if (kind === "projects") {
          setProjectNames(new Map());
        }
        if (kind !== "assignments") setProjectId("");
        setRoleReview(null);
        setRoleMessage(failure);
      },
    );
  }
  function reviewRole(assignment?: AccessAssignment) {
    if (!group || blocked || working.current) return;
    setRoleReview(null);
    try {
      const role = roleNames.get(assignment?.role_id ?? roleId);
      if (!role) throw new Error("Unresolved role");
      const targetId = assignment
        ? assignment.scope.application_project_id
        : projectId;
      const project =
        role.scope === "project"
          ? (projectNames.get(targetId ?? "") ?? null)
          : null;
      const command = assignment
        ? revokeRoleCommand(scope, group, role, project, assignment)
        : grantRoleCommand(scope, group, role, project);
      setGroupReview(null);
      setPerson(null);
      setRemoval(null);
      setRoleReview({ command, role, project });
      setRoleMessage("");
    } catch {
      setRoleMessage(
        "Select a current named role and, for project roles, a visible named project before reviewing this change.",
      );
    }
  }
  function changeSearch(value: string) {
    if (unavailable || (working.current && !readController.current)) return;
    cancelRead();
    setSearch(value);
    setCandidates(null);
    setPerson(null);
    setRemoval(null);
    setMemberMessage("");
  }
  function searchPeople() {
    if (!group || working.current || unavailable) return;
    let query: string;
    try {
      query = candidateQuery(search);
    } catch {
      setMemberMessage(
        "Enter a literal name search of 3 through 120 Unicode characters.",
      );
      return;
    }
    setCandidates(null);
    setPerson(null);
    setRemoval(null);
    setMemberMessage("");
    void read(
      candidatesPath(scope, query),
      ["candidates", group.group_id, query],
      (value) => setCandidates(validateCandidates(value).items),
      "Eligible search results are unavailable. Submit the search again to retry this read.",
    );
  }
  useEffect(() => {
    mounted.current = true;
    version.current += 1;
    clearViews();
    setUnavailable(false);
    const unregister = client.registerTeardown(() => {
      version.current += 1;
      retryEpoch.current += 1;
      clearViews();
      setUnavailable(true);
    });
    const invalidate = () => {
      retryEpoch.current += 1;
      setPending((value) => (value ? { ...value, retryWindow: null } : null));
    };
    document.addEventListener("visibilitychange", invalidate);
    window.addEventListener("pagehide", invalidate);
    window.addEventListener("pageshow", invalidate);
    const query = new URLSearchParams({ limit: "50" });
    void read(
      base + "?" + query,
      ["groups", null],
      (value) => setGroups(validateGroups(value, scope, null)),
      "Tenant groups are unavailable. Refresh tenant access to try again.",
    );
    return () => {
      mounted.current = false;
      version.current += 1;
      cancelRead();
      unregister();
      document.removeEventListener("visibilitychange", invalidate);
      window.removeEventListener("pagehide", invalidate);
      window.removeEventListener("pageshow", invalidate);
    };
  }, [client, session, base]);

  async function refresh() {
    if (working.current) return;
    clearViews();
    working.current = true;
    setBusy(true);
    setUnavailable(true);
    try {
      await refreshTenantAccess();
    } catch {
      if (mounted.current)
        setMessage(
          "Current tenant access is unavailable. Refresh before continuing.",
        );
    } finally {
      if (mounted.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  async function send(request: Pending, retry: boolean) {
    if (
      working.current ||
      unavailable ||
      (retry && !isRetryWindowOpen(request.retryWindow))
    )
      return;
    const admitted = version.current,
      retryGeneration = retryEpoch.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setMessage("");
    let retryWindow = request.retryWindow,
      confirmed = false;
    try {
      const response = await client.mutate(
        commandPath(scope, request.command),
        request.command.body,
        request.key,
      );
      if (version.current !== admitted) return;
      retryWindow =
        retryGeneration === retryEpoch.current ? response.retryWindow : null;
      validateReceipt(
        response.value,
        response.actions.location,
        scope,
        request.command,
      );
      request.resolve();
      confirmed = true;
      clearViews();
      working.current = true;
      setBusy(true);
      setUnavailable(true);
      setMessage(
        "Command confirmed. Refreshing current tenant access. Select a group to view current members.",
      );
      await refreshTenantAccess();
    } catch (error) {
      if (confirmed) {
        if (mounted.current)
          setMessage(
            "Command confirmed, but current tenant access could not be refreshed. Refresh before continuing.",
          );
        return;
      }
      const noEffect =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [400, 401, 403, 404, 413, 422].includes(error.status ?? 0));
      // A first explicit rejection cannot have changed membership. Session
      // teardown may already have run for 401/403; the original marker token
      // still fences this resolution. A denied retry never resolves it.
      if (!retry && noEffect) request.resolve();
      if (version.current !== admitted) return;
      if (!retry && noEffect) {
        setPending(null);
        setMessage(
          "The command was rejected. Refresh tenant access before trying again.",
        );
        setUnavailable(true);
        return;
      }
      if (error instanceof RequestError) {
        if (error.status !== null && error.status >= 400 && error.status < 500)
          retryWindow = null;
        else if (
          error.retryWindow !== null &&
          retryGeneration === retryEpoch.current
        )
          retryWindow = error.retryWindow;
      }
      if (retryGeneration !== retryEpoch.current) retryWindow = null;
      setPending({ ...request, retryWindow });
      setMessage(
        error instanceof RequestError && error.status === 409
          ? "The command conflicted with current state or policy. Its outcome is unconfirmed. Refreshing lists does not identify the cause or confirm the command."
          : "The command outcome is unconfirmed. New changes are paused. Refreshing lists does not confirm this command.",
      );
    } finally {
      if (
        version.current === admitted ||
        (confirmed && mounted.current && !readController.current)
      ) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  function reviewGroup(kind: "create" | "rename") {
    if (blocked || working.current) return;
    setGroupReview(null);
    try {
      if (kind === "rename" && !group) return;
      const command =
        kind === "create"
          ? createGroupCommand(scope, name)
          : renameGroupCommand(scope, group!, renamed);
      setPerson(null);
      setRemoval(null);
      setRoleReview(null);
      setGroupReview(command);
      setMessage("");
    } catch {
      setMessage(
        "Enter a literal name of 1 through 512 Unicode characters without a null character.",
      );
    }
  }
  function start(makeCommand: () => TenantCommand) {
    if (
      blocked ||
      working.current ||
      client.hasUnconfirmedCreate("tenant-access")
    )
      return;
    try {
      const command = makeCommand();
      void send(
        {
          command,
          key: crypto.randomUUID(),
          retryWindow: null,
          resolve: client.beginCreate("tenant-access"),
        },
        false,
      );
    } catch {
      setMessage(
        "Review a valid group name or select a current named group and person before changing it.",
      );
    }
  }
  return (
    <section className="panel" aria-label="Tenant membership">
      <h2>Tenant members</h2>
      <p>
        Create and rename tenant groups, and manage their members and roles.
        These lists do not show effective rights.
      </p>
      <button type="button" disabled={busy} onClick={() => void refresh()}>
        Refresh tenant access
      </button>
      {message && <p role="status">{message}</p>}
      {!group && memberMessage && <p role="status">{memberMessage}</p>}
      {uncertain && (
        <p role="status">
          An earlier tenant command is unconfirmed. New changes remain paused,
          including after leaving this page.
        </p>
      )}
      {pending && (
        <button
          type="button"
          disabled={
            busy || unavailable || !isRetryWindowOpen(pending.retryWindow)
          }
          onClick={() => void send(pending, true)}
        >
          Retry exact tenant command
        </button>
      )}
      {pending && (
        <p>
          A retry uses the original command only while its server-provided retry
          window is open. Leaving or refreshing this page discards that retry
          intent.
        </p>
      )}
      {!unavailable && (
        <>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              reviewGroup("create");
            }}
          >
            <label htmlFor="tenant-group-name">New tenant group name</label>
            <input
              id="tenant-group-name"
              value={name}
              maxLength={1024}
              disabled={blocked}
              onChange={(event) => {
                setName(event.target.value);
                setGroupReview(null);
              }}
            />
            <button type="submit" disabled={blocked}>
              Review new group
            </button>
          </form>
          <p>Names contain 1–512 Unicode characters. Spaces are preserved.</p>
          {groupReview?.kind === "create" && (
            <section aria-label="Create group review">
              <h3>Create tenant group</h3>
              <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
                {groupReview.body.name}
              </p>
              <button
                type="button"
                disabled={blocked}
                onClick={() => start(() => groupReview)}
              >
                Create group
              </button>
            </section>
          )}
          <h3>Tenant groups</h3>
          <p>
            {groups
              ? `Showing ${groups.items.length} groups on this page. ${groups.next_cursor ? "More groups are available." : "End of this group page sequence."}`
              : "Group page not loaded."}
          </p>
          <ul aria-label="Tenant groups">
            {groups?.items.map((item) => (
              <li key={item.group_id}>
                <button
                  type="button"
                  disabled={busy && !readController.current}
                  onClick={() => selectGroup(item)}
                >
                  {item.name}
                </button>
                <details>
                  <summary>Group details for {item.name}</summary>
                  <p>Group identifier: {item.group_id}</p>
                </details>
              </li>
            ))}
          </ul>
          <button
            type="button"
            disabled={busy || !groups?.next_cursor}
            onClick={() => {
              if (groups?.next_cursor) readGroups(groups.next_cursor);
            }}
          >
            Next groups
          </button>
          {group && (
            <>
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  reviewGroup("rename");
                }}
              >
                <label htmlFor="tenant-group-rename">
                  New name for selected group
                </label>
                <input
                  id="tenant-group-rename"
                  value={renamed}
                  maxLength={1024}
                  disabled={blocked}
                  onChange={(event) => {
                    setRenamed(event.target.value);
                    setGroupReview(null);
                  }}
                />
                <button type="submit" disabled={blocked}>
                  Review rename
                </button>
              </form>
              {groupReview?.kind === "rename" && (
                <section aria-label="Rename group review">
                  <h3>Rename {group.name}</h3>
                  <p
                    style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}
                  >
                    New name: {groupReview.body.name}
                  </p>
                  <button
                    type="button"
                    disabled={blocked}
                    onClick={() => start(() => groupReview)}
                  >
                    Rename group
                  </button>
                </section>
              )}
            </>
          )}
          {group && (
            <GroupMembersView
              group={group}
              page={page}
              candidates={candidates}
              person={person}
              removal={removal}
              search={search}
              message={memberMessage}
              busy={busy}
              unavailable={unavailable}
              blocked={blocked}
              readInFlight={readController.current !== null}
              onRefresh={() => readMembers(group, null)}
              onNext={() => {
                if (page?.next_cursor) readMembers(group, page.next_cursor);
              }}
              onSearch={searchPeople}
              onSearchChange={changeSearch}
              onReviewAdd={(item) => {
                setGroupReview(null);
                setRoleReview(null);
                setPerson(item);
                setRemoval(null);
              }}
              onReviewRemove={(item) => {
                setGroupReview(null);
                setRoleReview(null);
                setRemoval(item);
                setPerson(null);
              }}
              onAdd={() => {
                if (person)
                  start(() => membershipCommand(scope, group, person, true));
              }}
              onRemove={() => {
                if (removal)
                  start(() => membershipCommand(scope, group, removal, false));
              }}
            />
          )}
          {group && (
            <TenantRoleAssignmentsView
              group={group}
              roles={roles}
              assignments={assignments}
              projects={projects}
              roleNames={roleNames}
              projectNames={projectNames}
              selectedRole={roleNames.get(roleId) ?? null}
              selectedProject={projectNames.get(projectId) ?? null}
              review={roleReview}
              message={roleMessage}
              busy={busy}
              blocked={blocked}
              onLoad={readRoleCatalog}
              onRole={(id) => {
                setRoleId(id);
                setProjectId("");
                setRoleReview(null);
              }}
              onProject={(id) => {
                setProjectId(id);
                setRoleReview(null);
              }}
              onReviewGrant={() => reviewRole()}
              onReviewRevoke={reviewRole}
              onSubmit={() => {
                if (roleReview) start(() => roleReview.command);
              }}
            />
          )}
        </>
      )}
    </section>
  );
}
