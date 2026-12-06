import { useEffect, useState } from "react";
import type { SessionView } from "./lib/contracts";
import type { createSessionClient } from "./lib/session";
import { validateSpecialistContract } from "./lib/specialist-contracts";
import type { SpecialistContracts } from "./lib/specialist-contracts";
import { AgentDraftCreate } from "./AgentDraftCreate";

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
  useEffect(() => {
    let active = true;
    setPage(null);
    setSelected("");
    setFailed(false);
    const unregister = client.registerTeardown(() => {
      active = false;
      setPage(null);
      setSelected("");
      setFailed(true);
    });
    const project = session.project_permissions?.application_project_id;
    const path = `/v1/tenants/${encodeURIComponent(session.tenant_id ?? "")}/projects/${encodeURIComponent(project ?? "")}/agent-profiles`;
    const query = new URLSearchParams({ limit: "50" });
    if (cursor) query.set("cursor", cursor);
    void client
      .query(["agent-profiles", cursor], `${path}?${query}`)
      .then(({ value }) => {
        const result = validateSpecialistContract("AgentProfilePage", value);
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
  function next(value: string | null) {
    setPage(null);
    setSelected("");
    setCursor(value);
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
        Configuration checks and activation are not yet available.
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
            value={selected}
            onChange={(event) => setSelected(event.target.value)}
          >
            <option value="">Choose a profile</option>
            {page.items.map((item) => (
              <option key={item.profile_id} value={item.profile_id}>
                {item.name}
              </option>
            ))}
            <option value="custom">Custom</option>
          </select>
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
              refreshAccess={refreshAccess}
            />
          )}
          {page.next_cursor && (
            <button type="button" onClick={() => next(page.next_cursor)}>
              Next profiles
            </button>
          )}
          {cursor && (
            <button type="button" onClick={() => next(null)}>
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
