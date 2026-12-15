import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { SessionView } from "./lib/contracts";
import type { createSessionClient } from "./lib/session";
import { validateSpecialistContract } from "./lib/specialist-contracts";
import type { SpecialistContracts } from "./lib/specialist-contracts";
import { AgentDraftCreate } from "./AgentDraftCreate";
import { validateStartingProfile } from "./lib/agent-authoring";

type Change = { selected: string } | { cursor: string | null };

export function ProfileCatalog({
  client,
  session,
  refreshAccess,
}: {
  client: ReturnType<typeof createSessionClient>;
  session: SessionView;
  refreshAccess: () => Promise<void>;
}) {
  const [page, setPage] = useState<
    SpecialistContracts["AgentProfilePage"] | null
  >(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [selected, setSelected] = useState("");
  const [failed, setFailed] = useState(false);
  const [edited, setEdited] = useState(false);
  const [change, setChange] = useState<Change | null>(null);
  const picker = useRef<HTMLSelectElement>(null);
  const focusOnPage = useRef(false);
  const keep = useRef<HTMLButtonElement>(null);
  const uncertain = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("agent"),
  );
  const pending = edited && uncertain;
  useEffect(() => {
    if (change) keep.current?.focus();
  }, [change]);
  useEffect(() => {
    if (!page || !focusOnPage.current) return;
    focusOnPage.current = false;
    if (document.activeElement === document.body) picker.current?.focus();
  }, [page]);
  useEffect(() => {
    let active = true;
    setPage(null);
    setSelected("");
    setFailed(false);
    setEdited(false);
    setChange(null);
    const unregister = client.registerTeardown(() => {
      active = false;
      focusOnPage.current = false;
      setPage(null);
      setSelected("");
      setFailed(true);
      setEdited(false);
      setChange(null);
    });
    const project = session.project_permissions?.application_project_id;
    const path = `/v1/tenants/${encodeURIComponent(session.tenant_id ?? "")}/projects/${encodeURIComponent(project ?? "")}/agent-profiles`;
    const query = new URLSearchParams({ limit: "50" });
    if (cursor) query.set("cursor", cursor);
    void client
      .query(["agent-profiles", cursor], `${path}?${query}`)
      .then(({ value, status }) => {
        if (status !== 200) throw new Error("Unexpected catalog status");
        const result = validateSpecialistContract("AgentProfilePage", value);
        result.items.forEach(validateStartingProfile);
        if (
          new Set(result.items.map((item) => item.profile_id)).size !==
            result.items.length ||
          (result.next_cursor !== null &&
            (result.items.length === 0 || result.next_cursor === cursor))
        )
          throw new Error("Invalid catalog page");
        if (active) setPage(result);
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    return () => {
      active = false;
      unregister();
    };
  }, [client, session, cursor]);
  const profile = page?.items.find((item) => item.profile_id === selected);
  function apply(next: Change) {
    if (pending) return;
    setEdited(false);
    setChange(null);
    if ("selected" in next) {
      setSelected(next.selected);
      picker.current?.focus();
    } else {
      focusOnPage.current = true;
      setPage(null);
      setSelected("");
      setCursor(next.cursor);
    }
  }
  function requestChange(next: Change) {
    if (pending) return;
    if (edited) setChange(next);
    else apply(next);
  }
  return (
    <section className="profile-catalog" aria-label="Agent profile catalog">
      <h3>Choose a starting profile</h3>
      <p>
        {session.project_permissions?.permissions.includes(
          "project.agents.manage",
        )
          ? "Preview a starting profile or save an incomplete draft."
          : "Preview only. Saving requires agent management access."}{" "}
        Selecting a profile starts no work and grants no tools or model access.
        Check configuration separately on a saved draft. Activation is
        unavailable.
      </p>
      {failed ? (
        <>
          <p role="alert">
            Profiles are unavailable. Refresh your current access to try again.
          </p>
          <button
            type="button"
            onClick={() => {
              setCursor(null);
              void refreshAccess();
            }}
          >
            Refresh current access
          </button>
        </>
      ) : page ? (
        <>
          <label htmlFor="agent-profile">Agent profile</label>
          <select
            id="agent-profile"
            ref={picker}
            disabled={pending}
            value={selected}
            onChange={(event) =>
              requestChange({ selected: event.target.value })
            }
          >
            <option value="">Choose a profile</option>
            {page.items.map((item) => (
              <option key={item.profile_id} value={item.profile_id}>
                {item.name}
              </option>
            ))}
            <option value="custom">Custom</option>
          </select>
          {change && !pending && (
            <section aria-label="Unsaved draft edits">
              <p>
                Changing the starting profile or page will discard your unsaved
                edits.
              </p>
              <button
                type="button"
                ref={keep}
                onClick={() => {
                  setChange(null);
                  picker.current?.focus();
                }}
              >
                Keep editing
              </button>
              <button type="button" onClick={() => apply(change)}>
                Discard edits and continue
              </button>
            </section>
          )}
          {page.items.length === 0 && <p>No release profiles are available.</p>}
          {profile && (
            <article className="profile-preview" aria-label="Selected profile">
              <h4>{profile.name}</h4>
              <p>{profile.purpose}</p>
              <p>
                Revision {profile.revision} · {profile.category}
              </p>
              <p className="availability">Not evaluated</p>
              <details>
                <summary>Starting instructions</summary>
                <p className="profile-instructions">{profile.instructions}</p>
              </details>
              <h4>Example tasks</h4>
              <ul>
                {profile.examples.map((example) => (
                  <li key={example}>{example}</li>
                ))}
              </ul>
              <h4>Requested capabilities</h4>
              {profile.requested_capabilities.length ? (
                <ul>
                  {profile.requested_capabilities.map((capability) => (
                    <li key={capability}>{capability}</li>
                  ))}
                </ul>
              ) : (
                <p>No optional tools requested.</p>
              )}
              <h4>Model requirements</h4>
              <ul>
                {profile.model_requirements.map((requirement) => (
                  <li key={requirement}>{requirement}</li>
                ))}
              </ul>
            </article>
          )}
          {selected === "custom" && (
            <p>
              Start with a blank General agent. Instructions, optional tools and
              model choices must be supplied explicitly.
            </p>
          )}
          {(profile || selected === "custom") && (
            <AgentDraftCreate
              client={client}
              session={session}
              profile={profile ?? null}
              onEdited={(value) => {
                setEdited(value);
                setChange(null);
              }}
              refreshAccess={refreshAccess}
            />
          )}
          {page.next_cursor && (
            <button
              type="button"
              disabled={pending}
              onClick={() => requestChange({ cursor: page.next_cursor })}
            >
              Next profiles
            </button>
          )}
          {cursor && (
            <button
              type="button"
              disabled={pending}
              onClick={() => requestChange({ cursor: null })}
            >
              First profiles
            </button>
          )}
        </>
      ) : (
        <p role="status">Loading profiles…</p>
      )}
    </section>
  );
}
