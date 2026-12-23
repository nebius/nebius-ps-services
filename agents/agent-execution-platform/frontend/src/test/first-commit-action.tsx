import { useLayoutEffect, type ReactNode } from "react";
import { screen } from "@testing-library/react";
import { expect } from "vitest";

/** Exercise the first committed controls before React flushes passive effects. */
export function FirstCommitAction({
  button,
  children,
}: {
  button: string;
  children: ReactNode;
}) {
  useLayoutEffect(() => {
    const action = screen.getByRole<HTMLButtonElement>("button", {
      name: button,
    });
    expect(action).toBeEnabled();
    action.click();
  }, [button]);
  return children;
}
