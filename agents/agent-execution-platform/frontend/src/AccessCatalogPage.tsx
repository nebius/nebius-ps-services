import { useId } from "react";
import type { ReactNode } from "react";
import { usePageFocus } from "./usePageFocus";

export function AccessCatalogPage({
  label,
  nextLabel,
  page,
  busy,
  unavailable,
  onNext,
  children,
}: {
  label: string;
  nextLabel: string;
  page: { items: readonly unknown[]; next_cursor: string | null } | null;
  busy: boolean;
  unavailable: boolean;
  onNext: () => void;
  children: ReactNode;
}) {
  const summary = useId();
  const { heading, requestFocus } = usePageFocus(page, busy, label);
  return (
    <section aria-label={label}>
      <h3 ref={heading} tabIndex={-1} aria-describedby={summary}>
        {label}
      </h3>
      {children}
      <p id={summary}>
        {page
          ? `Showing ${page.items.length} items on this page. ${page.next_cursor ? "More items are available." : "End of this catalog page sequence."}`
          : "Catalog not loaded."}{" "}
        These lists describe project-owned access only.
      </p>
      <button
        type="button"
        disabled={busy || unavailable || !page?.next_cursor}
        onClick={(event) => {
          requestFocus(event.currentTarget);
          onNext();
        }}
      >
        Next {nextLabel}
      </button>
    </section>
  );
}
