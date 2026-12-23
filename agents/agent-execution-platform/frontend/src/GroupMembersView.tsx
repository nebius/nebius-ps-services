import { useId } from "react";
import { usePageFocus } from "./usePageFocus";
import type {
  AccessContracts,
  AccessGroup,
  AccessMember,
  MemberCandidate,
} from "./lib/project-access";

type Props = {
  group: AccessGroup;
  page: AccessContracts["AccessMembershipPage"] | null;
  candidates: MemberCandidate[] | null;
  person: MemberCandidate | null;
  removal: AccessMember | null;
  search: string;
  message: string;
  busy: boolean;
  unavailable: boolean;
  blocked: boolean;
  readInFlight: boolean;
  onRefresh: () => void;
  onNext: () => void;
  onSearch: () => void;
  onSearchChange: (value: string) => void;
  onReviewAdd: (person: MemberCandidate) => void;
  onReviewRemove: (person: AccessMember) => void;
  onAdd: () => void;
  onRemove: () => void;
};

// Presentation only: each scope owns reads, authority, commands and uncertainty.
export function GroupMembersView({
  group,
  page,
  candidates,
  person,
  removal,
  search,
  message,
  busy,
  unavailable,
  blocked,
  readInFlight,
  onRefresh,
  onNext,
  onSearch,
  onSearchChange,
  onReviewAdd,
  onReviewRemove,
  onAdd,
  onRemove,
}: Props) {
  const summary = useId();
  const { heading, requestFocus } = usePageFocus(page, busy, group.group_id);
  return (
    <section className="access-members" aria-label="Group members">
      <h3 ref={heading} tabIndex={-1} aria-describedby={summary}>
        Members of {group.name}
      </h3>
      <p>
        Names may repeat; use the read-only person details to distinguish them.
        Existing members remain listed regardless of candidate eligibility.
      </p>
      <p>
        A displayed page or eligible search result does not prove that a person
        is absent from this group. Adding an existing member can conflict.
      </p>
      {message && <p role="status">{message}</p>}
      <button type="button" disabled={busy || unavailable} onClick={onRefresh}>
        Refresh members
      </button>
      <p id={summary}>
        {page
          ? `Showing ${page.items.length} members on this page. ${page.next_cursor ? "More members are available." : "End of this member page sequence."}`
          : "Member page not loaded."}
      </p>
      <ul aria-label="Existing members">
        {page?.items.map((item) => (
          <li key={item.user_id}>
            <p>{item.display_name}</p>
            <details>
              <summary>Person details for {item.display_name}</summary>
              <p>Person identifier: {item.user_id}</p>
              <p>Membership revision: {item.revision}</p>
            </details>
            <button
              type="button"
              disabled={blocked}
              onClick={() => {
                onReviewRemove(item);
              }}
            >
              Review removal of {item.display_name}
            </button>
          </li>
        ))}
      </ul>
      <button
        type="button"
        disabled={busy || unavailable || !page?.next_cursor}
        onClick={(event) => {
          requestFocus(event.currentTarget);
          onNext();
        }}
      >
        Next members
      </button>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          onSearch();
        }}
      >
        <label htmlFor="access-member-search">Member name search</label>
        <input
          id="access-member-search"
          value={search}
          disabled={unavailable || (busy && !readInFlight)}
          onChange={(event) => onSearchChange(event.target.value)}
        />
        <button type="submit" disabled={busy || unavailable}>
          Search eligible people
        </button>
      </form>
      <p>
        Search is literal, from 3 through 120 Unicode characters, with at most
        20 results. It is not a complete directory.
      </p>
      {candidates && (
        <ul aria-label="Eligible search results">
          {candidates.map((item) => (
            <li key={item.user_id}>
              <button
                type="button"
                disabled={blocked}
                onClick={() => {
                  onReviewAdd(item);
                }}
              >
                {item.display_name}
              </button>
              <details>
                <summary>Candidate details for {item.display_name}</summary>
                <p>Person identifier: {item.user_id}</p>
              </details>
            </li>
          ))}
        </ul>
      )}
      {candidates?.length === 0 && (
        <p>No eligible people returned for this search.</p>
      )}
      {person && (
        <section aria-label="Add member review">
          <h4>
            Add {person.display_name} to {group.name}
          </h4>
          <p>Person identifier: {person.user_id}</p>
          <button type="button" disabled={blocked} onClick={() => onAdd()}>
            Add member
          </button>
        </section>
      )}
      {removal && (
        <section aria-label="Remove member review">
          <h4>
            Remove {removal.display_name} from {group.name}
          </h4>
          <p>Person identifier: {removal.user_id}</p>
          <button type="button" disabled={blocked} onClick={() => onRemove()}>
            Remove member
          </button>
        </section>
      )}
    </section>
  );
}
