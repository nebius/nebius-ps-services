import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "./App";

describe("App", () => {
  it("renders the project heading", () => {
    render(<App />);

    expect(
      screen.getByRole("heading", {
        name: "Agent Execution Platform + AI Support Agent",
      }),
    ).toBeInTheDocument();
  });
});
