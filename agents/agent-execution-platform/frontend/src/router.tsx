import { createBrowserRouter } from "react-router";
import { FoundationPage } from "./FoundationPage";
import { ProductLanding } from "./ProductLanding";

export const routes = [
  {
    path: "/",
    element: <FoundationPage />,
    children: [
      { index: true, element: <ProductLanding /> },
      { path: "execution", element: <ProductLanding area="execution" /> },
      { path: "support", element: <ProductLanding area="support" /> },
      {
        path: "t/:tenantId/p/:projectId/execution",
        element: <ProductLanding area="execution" />,
      },
      {
        path: "t/:tenantId/p/:projectId/support",
        element: <ProductLanding area="support" />,
      },
      {
        path: "*",
        element: (
          <section className="panel">
            <h2>Page unavailable</h2>
            <p>Use the navigation to open Agent Execution or AI Support.</p>
          </section>
        ),
      },
    ],
  },
];
export const router = createBrowserRouter(routes);
