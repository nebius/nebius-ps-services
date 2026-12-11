import { useEffect, useRef } from "react";

// Only an explicit, successful page request may move focus. Shared loading,
// failed reads and scope changes must not turn later updates into navigation.
export function usePageFocus(
  page: object | null,
  busy: boolean,
  scope: string,
) {
  const heading = useRef<HTMLHeadingElement>(null);
  const pending = useRef<{
    page: object | null;
    scope: string;
    trigger: HTMLButtonElement;
  } | null>(null);
  useEffect(() => {
    const request = pending.current;
    if (!request) return;
    if (request.scope !== scope) {
      pending.current = null;
      return;
    }
    if (busy) return;
    pending.current = null;
    if (
      page !== null &&
      page !== request.page &&
      (document.activeElement === request.trigger ||
        document.activeElement === document.body)
    )
      heading.current?.focus();
  }, [page, busy, scope]);
  return {
    heading,
    requestFocus(trigger: HTMLButtonElement) {
      pending.current = { page, scope, trigger };
    },
  };
}
