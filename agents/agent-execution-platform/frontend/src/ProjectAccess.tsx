import { GroupMembersView } from "./GroupMembersView";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useOutletContext, useParams } from "react-router";
import type { WorkspaceContext } from "./ProductLanding";
import {
  accessPath,
  accessScope,
  addMemberCommand,
  candidateQuery,
  candidatesPath,
  commandPath,
  grantCommand,
  groupCommand,
  itemIdentity,
  membersPath,
  removeMemberCommand,
  revokeCommand,
  validateAccessPage,
  validateAccessResult,
  validateCandidates,
  validateMembersPage,
} from "./lib/project-access";
import type {
  AccessAssignment,
  AccessCommand,
  AccessContracts,
  AccessGroup,
  AccessItem,
  AccessMember,
  AccessRole,
  AccessScope,
  Catalog,
  MemberCandidate,
} from "./lib/project-access";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { RetryWindow } from "./lib/session";

type Page = { items: AccessItem[]; next_cursor: string | null };
type Pages = Record<Catalog, Page | null>;
type Pending = {
  command: AccessCommand;
  key: string;
  retryWindow: RetryWindow | null;
  resolve: () => void;
};
const catalogs: Catalog[] = ["groups", "roles", "role-assignments"];
const emptyPages = (): Pages => ({
  groups: null,
  roles: null,
  "role-assignments": null,
});
const catalogLabel = {
  groups: "groups",
  roles: "roles",
  "role-assignments": "assignments",
};
// Each catalog remains forward-pageable; this is a name cache, not a reachability limit.
const NAME_CACHE_LIMIT = 200;

function RoleIdentity({ role }: { role: AccessRole }) {
  return (
    <>
      <p>Role type: {role.kind === "builtin" ? "Built-in" : "Tenant custom"}</p>
      <p>Role identifier: {role.role_id}</p>
      <p>Role scope: Project</p>
      <p>Displayed role revision: {role.revision}</p>
    </>
  );
}

export function ProjectAccess() {
  const context = useOutletContext<WorkspaceContext>();
  const { tenantId, projectId } = useParams();
  const scope = accessScope(context.session, context.selected);
  if (!context.session) return null;
  if (!scope || tenantId !== scope.tenant || projectId !== scope.project)
    return (
      <section className="panel">
        <h2>Groups and roles</h2>
        <p>
          These settings are unavailable for your current project access. Select
          an authorized project above.
        </p>
      </section>
    );
  return (
    <AccessPanel
      key={JSON.stringify([
        scope,
        context.session.authorization_revision,
        context.session.project_permissions?.authorization_revision,
      ])}
      {...context}
      scope={scope}
    />
  );
}

function AccessPanel({
  client,
  session,
  scope,
  refreshAccess,
}: WorkspaceContext & { scope: AccessScope }) {
  const [pages, setPages] = useState<Pages>(emptyPages);
  const [groups, setGroups] = useState(new Map<string, AccessGroup>());
  const [roles, setRoles] = useState(new Map<string, AccessRole>());
  const [group, setGroup] = useState<AccessGroup | null>(null);
  const [role, setRole] = useState<AccessRole | null>(null);
  const [revocation, setRevocation] = useState<{
    assignment: AccessAssignment;
    group: AccessGroup;
    role: AccessRole;
  } | null>(null);
  const [name, setName] = useState("");
  const [renamed, setRenamed] = useState("");
  const [memberPage, setMemberPage] = useState<
    AccessContracts["AccessMembershipPage"] | null
  >(null);
  const [candidates, setCandidates] = useState<MemberCandidate[] | null>(null);
  const [search, setSearch] = useState("");
  const [person, setPerson] = useState<MemberCandidate | null>(null);
  const [removal, setRemoval] = useState<AccessMember | null>(null);
  const [memberMessage, setMemberMessage] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(true);
  const [unavailable, setUnavailable] = useState(false);
  const version = useRef(0),
    retryGeneration = useRef(0),
    working = useRef(false);
  const memberRead = useRef<AbortController | null>(null),
    memberGeneration = useRef(0);
  const uncertain = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("project-access"),
  );
  const blocked = busy || unavailable || uncertain || pending !== null;
  const base = accessPath(scope, "groups");

  function cancelMemberRead() {
    memberGeneration.current += 1;
    if (memberRead.current) {
      memberRead.current.abort();
      memberRead.current = null;
      working.current = false;
      setBusy(false);
    }
  }
  function clearMembers() {
    cancelMemberRead();
    setMemberPage(null);
    setCandidates(null);
    setSearch("");
    setPerson(null);
    setRemoval(null);
    setMemberMessage("");
  }
  function clearViews() {
    clearMembers();
    setPages(emptyPages());
    setGroups(new Map());
    setRoles(new Map());
    setGroup(null);
    setRole(null);
    setRevocation(null);
    setName("");
    setRenamed("");
    setPending(null);
  }
  function cache<T extends AccessGroup | AccessRole>(
    prior: Map<string, T>,
    items: T[],
  ): Map<string, T> {
    const next = new Map(prior);
    for (const item of items) {
      const id = itemIdentity(item),
        previous = next.get(id);
      if (previous && item.revision < previous.revision)
        throw new Error("Older catalog revision");
      next.delete(id);
      next.set(id, item);
    }
    while (next.size > NAME_CACHE_LIMIT) next.delete(next.keys().next().value!);
    return next;
  }
  async function read(catalog: Catalog, after: string | null): Promise<Page> {
    const query = new URLSearchParams({ limit: "50" });
    if (after !== null) query.set("cursor", after);
    const value = await client.query(
      ["project-access", catalog, after],
      accessPath(scope, catalog) + "?" + query,
    );
    return validateAccessPage(value.value, scope, catalog, after);
  }
  function install(catalog: Catalog, page: Page) {
    clearMembers();
    setGroup(null);
    if (catalog === "groups") {
      setGroups(cache(groups, page.items as AccessGroup[]));
      setGroup(null);
      setRenamed("");
      setRole(null);
    } else if (catalog === "roles") {
      setRoles(cache(roles, page.items as AccessRole[]));
      setRole(null);
    }
    setRevocation(null);
    setPages((current) => ({ ...current, [catalog]: page }));
  }
  useEffect(() => {
    const admitted = ++version.current;
    clearViews();
    setUnavailable(false);
    setBusy(true);
    working.current = true;
    const unregister = client.registerTeardown(() => {
      version.current += 1;
      working.current = false;
      clearViews();
      setBusy(false);
      setUnavailable(true);
    });
    const invalidate = () => {
      retryGeneration.current += 1;
      setPending((value) => (value ? { ...value, retryWindow: null } : null));
    };
    document.addEventListener("visibilitychange", invalidate);
    window.addEventListener("pagehide", invalidate);
    window.addEventListener("pageshow", invalidate);
    void Promise.all(catalogs.map((catalog) => read(catalog, null)))
      .then(([groupPage, rolePage, assignmentPage]) => {
        if (version.current !== admitted) return;
        setGroups(cache(new Map(), groupPage.items as AccessGroup[]));
        setRoles(cache(new Map(), rolePage.items as AccessRole[]));
        setPages({
          groups: groupPage,
          roles: rolePage,
          "role-assignments": assignmentPage,
        });
      })
      .catch(() => {
        if (version.current === admitted)
          setMessage(
            "Project access lists are unavailable. Refresh current access to try again.",
          );
      })
      .finally(() => {
        if (version.current === admitted) {
          working.current = false;
          setBusy(false);
        }
      });
    return () => {
      version.current += 1;
      cancelMemberRead();
      unregister();
      document.removeEventListener("visibilitychange", invalidate);
      window.removeEventListener("pagehide", invalidate);
      window.removeEventListener("pageshow", invalidate);
    };
  }, [client, session, base]);

  async function readMembers(selected: AccessGroup, after: string | null) {
    if (working.current || unavailable) return;
    const controller = new AbortController(),
      generation = ++memberGeneration.current,
      admitted = version.current;
    memberRead.current = controller;
    working.current = true;
    setBusy(true);
    setMemberPage(null);
    setRemoval(null);
    setPerson(null);
    setMemberMessage("");
    try {
      const query = new URLSearchParams({ limit: "50" });
      if (after !== null) query.set("cursor", after);
      const response = await client.query(
        ["project-access", "members", selected.group_id, after],
        membersPath(scope, selected.group_id) + "?" + query,
        controller.signal,
      );
      const page = validateMembersPage(
        response.value,
        scope,
        selected.group_id,
        after,
      );
      if (
        version.current === admitted &&
        memberGeneration.current === generation &&
        !controller.signal.aborted
      )
        setMemberPage(page);
    } catch {
      if (
        version.current === admitted &&
        memberGeneration.current === generation
      )
        setMemberMessage(
          "Members are unavailable. Refresh the member page to try again.",
        );
    } finally {
      if (memberRead.current === controller) {
        memberRead.current = null;
        working.current = false;
        setBusy(false);
      }
    }
  }
  function selectGroup(selected: AccessGroup) {
    if (unavailable || (working.current && !memberRead.current)) return;
    clearMembers();
    setGroup(selected);
    setRenamed(selected.name);
    setRole(null);
    setRevocation(null);
    void readMembers(selected, null);
  }
  function changeSearch(value: string) {
    if (unavailable || (working.current && !memberRead.current)) return;
    cancelMemberRead();
    setSearch(value);
    setCandidates(null);
    setPerson(null);
    setRemoval(null);
    setMemberMessage("");
  }
  async function searchPeople() {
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
    const selected = group,
      controller = new AbortController(),
      generation = ++memberGeneration.current,
      admitted = version.current;
    memberRead.current = controller;
    working.current = true;
    setBusy(true);
    setCandidates(null);
    setPerson(null);
    setRemoval(null);
    setMemberMessage("");
    try {
      const response = await client.query(
        ["project-access", "candidates", selected.group_id, query],
        candidatesPath(scope, query),
        controller.signal,
      );
      const page = validateCandidates(response.value);
      if (
        version.current === admitted &&
        memberGeneration.current === generation &&
        !controller.signal.aborted
      )
        setCandidates(page.items);
    } catch {
      if (
        version.current === admitted &&
        memberGeneration.current === generation
      )
        setMemberMessage(
          "Eligible search results are unavailable. Submit the search again to retry this read.",
        );
    } finally {
      if (memberRead.current === controller) {
        memberRead.current = null;
        working.current = false;
        setBusy(false);
      }
    }
  }
  async function next(catalog: Catalog) {
    const after = pages[catalog]?.next_cursor;
    if (!after || working.current || unavailable) return;
    const admitted = version.current;
    working.current = true;
    setBusy(true);
    try {
      const page = await read(catalog, after);
      if (version.current === admitted) install(catalog, page);
    } catch {
      if (version.current === admitted)
        setMessage(
          "This catalog page is unavailable. Refresh current access to restart its cursors.",
        );
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  async function refresh() {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    clearViews();
    try {
      await refreshAccess();
    } catch {
      setMessage("Current access is unavailable. Refresh to try again.");
    } finally {
      working.current = false;
      setBusy(false);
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
      retryEpoch = retryGeneration.current;
    working.current = true;
    setBusy(true);
    setPending(request);
    setMessage("");
    let retryWindow = request.retryWindow;
    let confirmed = false;
    try {
      const response = await client.mutate(
        commandPath(scope, request.command),
        request.command.body,
        request.key,
      );
      retryWindow =
        retryEpoch === retryGeneration.current ? response.retryWindow : null;
      validateAccessResult(
        response.value,
        response.actions.location,
        scope,
        request.command,
      );
      request.resolve();
      confirmed = true;
      if (version.current !== admitted) return;
      clearViews();
      setMessage(
        "Command confirmed. Refreshing current access and catalogs. Select a group to view its current members.",
      );
      // A receipt confirms this command; it is not a current authorization projection.
      await refreshAccess();
    } catch (error) {
      if (confirmed) {
        if (version.current === admitted) {
          setUnavailable(true);
          setMessage(
            "Command confirmed, but current access could not be refreshed. Refresh before continuing.",
          );
        }
        return;
      }
      const noEffect =
        error instanceof ContractMismatchError ||
        (error instanceof RequestError &&
          [400, 401, 403, 404, 413, 422].includes(error.status ?? 0));
      if (!retry && noEffect) request.resolve();
      if (version.current !== admitted) return;
      if (!retry && noEffect) {
        setPending(null);
        setMessage(
          "The command was rejected. Refresh current access and check the input before trying again.",
        );
        return;
      }
      if (error instanceof RequestError) {
        if (error.status !== null && error.status >= 400 && error.status < 500)
          retryWindow = null;
        else if (
          error.retryWindow !== null &&
          retryEpoch === retryGeneration.current
        )
          retryWindow = error.retryWindow;
      }
      if (retryEpoch !== retryGeneration.current) retryWindow = null;
      setPending({ ...request, retryWindow });
      setMessage(
        error instanceof RequestError && error.status === 409
          ? "The command conflicted with current state or policy. Its outcome is unconfirmed; refresh the read-only lists. The response does not identify a specific cause."
          : "The command outcome is unconfirmed. New changes are paused. Refreshing lists does not confirm this command.",
      );
    } finally {
      if (version.current === admitted) {
        working.current = false;
        setBusy(false);
      }
    }
  }
  function start(makeCommand: () => AccessCommand) {
    if (
      working.current ||
      unavailable ||
      pending ||
      client.hasUnconfirmedCreate("project-access")
    )
      return;
    try {
      const command = makeCommand();
      const request: Pending = {
        command,
        key: crypto.randomUUID(),
        retryWindow: null,
        resolve: client.beginCreate("project-access"),
      };
      void send(request, false);
    } catch {
      setMessage(
        "Check the input or select a current named group, role or person.",
      );
    }
  }
  function paging(catalog: Catalog) {
    const page = pages[catalog];
    return (
      <div>
        <p>
          {page
            ? "Showing " +
              page.items.length +
              " items on this page. " +
              (page.next_cursor
                ? "More items are available."
                : "End of this catalog page sequence.")
            : "Catalog not loaded."}{" "}
          These lists describe project-owned access only.
        </p>
        <button
          type="button"
          disabled={busy || unavailable || !page?.next_cursor}
          onClick={() => void next(catalog)}
        >
          Next {catalogLabel[catalog]}
        </button>
      </div>
    );
  }
  return (
    <section className="panel" aria-label="Groups and roles">
      <h2>Groups and roles</h2>
      <p>
        Project-owned groups. This view does not describe inherited or effective
        access.
      </p>
      <p>
        The server protects the final usable project administrator. A conflict
        can also mean stale state or another policy restriction.
      </p>
      <p>
        Names may repeat. Open details beside a discovered name to distinguish
        groups and roles. Only recent discovered names are retained; load the
        relevant catalog page if an assignment name is unavailable.
      </p>
      <p>
        Select a discovered group to view its members. After a change, select a
        group again to see current members.
      </p>
      <button type="button" disabled={busy} onClick={() => void refresh()}>
        Refresh current access and lists
      </button>
      {message && <p role="status">{message}</p>}
      {unavailable ? (
        <p>Current project access is unavailable.</p>
      ) : (
        <>
          {uncertain && (
            <p role="status">
              A project-access command is unconfirmed. New changes are paused.
              Navigation and access refresh retain this barrier. A full reload
              does not establish the earlier outcome.
            </p>
          )}
          {pending && (
            <button
              type="button"
              disabled={busy || !isRetryWindowOpen(pending.retryWindow)}
              onClick={() => void send(pending, true)}
            >
              Retry exact command
            </button>
          )}
          <form
            onSubmit={(event) => {
              event.preventDefault();
              start(() => groupCommand(name));
            }}
          >
            <label htmlFor="access-new-group">New group name</label>
            <input
              id="access-new-group"
              required
              value={name}
              disabled={blocked}
              onChange={(event) => setName(event.target.value)}
            />
            <button type="submit" disabled={blocked || !name}>
              Create group
            </button>
          </form>
          <section aria-label="Project-owned groups">
            <h3>Project-owned groups</h3>
            <ul>
              {(pages.groups?.items as AccessGroup[] | undefined)?.map(
                (item) => (
                  <li key={item.group_id}>
                    <button
                      type="button"
                      disabled={unavailable || (busy && !memberRead.current)}
                      onClick={() => selectGroup(item)}
                    >
                      {item.name}
                    </button>
                    <details>
                      <summary>Group details for {item.name}</summary>
                      <p>Group identifier: {item.group_id}</p>
                      <p>Revision: {item.revision}</p>
                    </details>
                  </li>
                ),
              )}
            </ul>
            {paging("groups")}
          </section>
          {group && (
            <section aria-label="Selected group">
              <h3>Selected group: {group.name}</h3>
              <details>
                <summary>Selected group details</summary>
                <p>Group identifier: {group.group_id}</p>
              </details>
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  start(() => groupCommand(renamed, group));
                }}
              >
                <label htmlFor="access-rename">Group name</label>
                <input
                  id="access-rename"
                  required
                  disabled={blocked}
                  value={renamed}
                  onChange={(event) => setRenamed(event.target.value)}
                />
                <button type="submit" disabled={blocked || !renamed}>
                  Rename group
                </button>
              </form>
            </section>
          )}
          {group && (
            <GroupMembersView
              group={group}
              page={memberPage}
              candidates={candidates}
              person={person}
              removal={removal}
              search={search}
              message={memberMessage}
              busy={busy}
              unavailable={unavailable}
              blocked={blocked}
              readInFlight={memberRead.current !== null}
              onRefresh={() => void readMembers(group, null)}
              onNext={() => {
                if (memberPage?.next_cursor)
                  void readMembers(group, memberPage.next_cursor);
              }}
              onSearch={() => void searchPeople()}
              onSearchChange={changeSearch}
              onReviewAdd={(item) => {
                setPerson(item);
                setRemoval(null);
              }}
              onReviewRemove={(item) => {
                setRemoval(item);
                setPerson(null);
              }}
              onAdd={() => {
                if (person) start(() => addMemberCommand(scope, group, person));
              }}
              onRemove={() => {
                if (removal)
                  start(() => removeMemberCommand(scope, group, removal));
              }}
            />
          )}
          <section aria-label="Project roles">
            <h3>Project roles</h3>
            <p>
              Tenant custom role definitions are managed in tenant Settings.
            </p>
            <ul>
              {(pages.roles?.items as AccessRole[] | undefined)?.map((item) => (
                <li key={item.role_id}>
                  <button
                    type="button"
                    disabled={blocked || !group}
                    onClick={() => {
                      setRole(item);
                      setRevocation(null);
                    }}
                  >
                    {item.name}
                  </button>
                  <details>
                    <summary>
                      {item.kind === "builtin" ? "Built-in" : "Tenant custom"}{" "}
                      role details for {item.name}
                    </summary>
                    <RoleIdentity role={item} />
                  </details>
                  <p>Permissions: {item.permissions.join(", ") || "None"}</p>
                </li>
              ))}
            </ul>
            {paging("roles")}
          </section>
          {group && role && (
            <section aria-label="Grant review">
              <h3>
                Grant {role.name} to {group.name}
              </h3>
              <RoleIdentity role={role} />
              <p>
                Assignments follow the current role definition; the displayed
                revision is not pinned.
              </p>
              <p>Permissions: {role.permissions.join(", ") || "None"}</p>
              <button
                type="button"
                disabled={blocked}
                onClick={() => start(() => grantCommand(scope, group, role))}
              >
                Grant role
              </button>
            </section>
          )}
          <section aria-label="Project role assignments">
            <h3>Project role assignments</h3>
            <ul>
              {(
                pages["role-assignments"]?.items as
                  AccessAssignment[] | undefined
              )?.map((item) => {
                const namedGroup = groups.get(item.group_id),
                  namedRole = roles.get(item.role_id);
                return (
                  <li key={item.assignment_id}>
                    <p>
                      {namedGroup?.name ?? "Group name not loaded"} —{" "}
                      {namedRole?.name ?? "Role name not loaded"}
                    </p>
                    {namedGroup && namedRole && (
                      <>
                        <details>
                          <summary>
                            Assignment details for {namedGroup.name} and{" "}
                            {namedRole.name}
                          </summary>
                          <p>Group identifier: {namedGroup.group_id}</p>
                          <p>Assignment identifier: {item.assignment_id}</p>
                          <p>Assignment revision: {item.revision}</p>
                          <RoleIdentity role={namedRole} />
                        </details>
                        <button
                          type="button"
                          disabled={blocked}
                          onClick={() => {
                            setRevocation({
                              assignment: item,
                              group: namedGroup,
                              role: namedRole,
                            });
                            setRole(null);
                          }}
                        >
                          Review revocation
                        </button>
                      </>
                    )}
                  </li>
                );
              })}
            </ul>
            {paging("role-assignments")}
          </section>
          {revocation && (
            <section aria-label="Revocation review">
              <h3>
                Revoke {revocation.role.name} from {revocation.group.name}
              </h3>
              <RoleIdentity role={revocation.role} />
              <p>
                Assignment identifier: {revocation.assignment.assignment_id}
              </p>
              <p>Assignment revision: {revocation.assignment.revision}</p>
              <p>
                Permissions: {revocation.role.permissions.join(", ") || "None"}
              </p>
              <button
                type="button"
                disabled={blocked}
                onClick={() =>
                  start(() => revokeCommand(scope, revocation.assignment))
                }
              >
                Revoke role
              </button>
            </section>
          )}
        </>
      )}
    </section>
  );
}
