import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { AccessCatalogPage } from "./AccessCatalogPage";

afterEach(cleanup);

const first = { items: ["first"], next_cursor: "next" };
const last = { items: ["last"], next_cursor: null };

function view(
  page: { items: string[]; next_cursor: string | null } = first,
  busy = false,
  label = "Project-owned groups",
) {
  return (
    <>
      <input aria-label="Unrelated control" />
      <AccessCatalogPage
        label={label}
        nextLabel="groups"
        page={page}
        busy={busy}
        unavailable={false}
        onNext={vi.fn()}
      >
        <ul>
          {page.items.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </AccessCatalogPage>
    </>
  );
}

function next() {
  const button = screen.getByRole("button", { name: "Next groups" });
  button.focus();
  fireEvent.click(button);
}

it("moves keyboard focus before new results and describes the completed page", () => {
  const { rerender } = render(view());
  expect(screen.getByRole("heading")).not.toHaveFocus();
  next();
  rerender(view(first, true));
  expect(screen.getByRole("heading")).not.toHaveFocus();
  rerender(view(last));
  expect(screen.getByRole("heading")).toHaveFocus();
  expect(screen.getByRole("heading")).toHaveAccessibleDescription(
    "Showing 1 items on this page. End of this catalog page sequence. These lists describe project-owned access only.",
  );
  expect(screen.getByRole("button", { name: "Next groups" })).toBeDisabled();
});

it("preserves focus when the reader moves elsewhere during the request", () => {
  const { rerender } = render(view());
  next();
  rerender(view(first, true));
  const other = screen.getByRole("textbox");
  other.focus();
  rerender(view(last));
  expect(other).toHaveFocus();
});

it("does not focus after failure or a later unsolicited page update", () => {
  const { rerender } = render(view());
  next();
  rerender(view(first, true));
  rerender(view(first));
  expect(screen.getByRole("heading")).not.toHaveFocus();
  rerender(view(last));
  expect(screen.getByRole("heading")).not.toHaveFocus();
});

it("drops navigation intent when the catalog scope changes", () => {
  const { rerender } = render(view());
  next();
  rerender(view(first, true));
  rerender(view(last, false, "Other catalog"));
  expect(screen.getByRole("heading")).not.toHaveFocus();
});

it("does not turn ordinary page refreshes into focus changes", () => {
  const { rerender } = render(view());
  const other = screen.getByRole("textbox");
  other.focus();
  rerender(view(last));
  expect(other).toHaveFocus();
});
