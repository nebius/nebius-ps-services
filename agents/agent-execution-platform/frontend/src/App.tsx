import type { ReactNode } from "react";

export function App({ children }: { children?: ReactNode }) {
  return (
    <main>
      <header>
        <p className="eyebrow">One workspace · AEP + ASA</p>
        <h1>Agent Execution Platform + AI Support Agent</h1>
      </header>
      {children}
    </main>
  );
}
