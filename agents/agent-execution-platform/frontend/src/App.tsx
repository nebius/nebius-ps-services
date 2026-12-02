import type { ReactNode } from "react";

export function App({ children }: { children?: ReactNode }) {
  return (
    <main>
      <header>
        <p className="eyebrow">Workspace</p>
        <h1>Agent Execution Platform</h1>
      </header>
      {children}
    </main>
  );
}
