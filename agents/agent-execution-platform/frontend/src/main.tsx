import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router/dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { router } from "./router";
import "./styles.css";

const rootElement = document.getElementById("root");
if (rootElement === null) throw new Error("Root element was not found.");
const queries = new QueryClient({
  defaultOptions: { queries: { retry: false } },
});
createRoot(rootElement).render(
  <StrictMode>
    <QueryClientProvider client={queries}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
