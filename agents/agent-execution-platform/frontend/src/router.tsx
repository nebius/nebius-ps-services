import { createBrowserRouter } from "react-router";
import { FederationSettings } from "./FederationSettings";
import { FoundationPage } from "./FoundationPage";
import { ProductLanding } from "./ProductLanding";
import { AgentDraftPage, AgentToolSetupPage } from "./AgentToolSetupPage";
import { ProjectAccess } from "./ProjectAccess";
import { ProjectLifecycle } from "./ProjectLifecycle";
import { SupportTickets } from "./SupportTickets";
import { TenantMembership } from "./TenantMembership";
import { TenantRoles } from "./TenantRoles";
import { TenantFoundation } from "./TenantFoundation";

export const routes = [
  {
    path: "/",
    element: <FoundationPage />,
    children: [
      { path: "t/:tenantId/settings/members", element: <TenantMembership /> },
      { path: "t/:tenantId/settings/roles", element: <TenantRoles /> },
      {
        path: "t/:tenantId/settings/foundation",
        element: <TenantFoundation />,
      },
      {
        path: "t/:tenantId/p/:projectId/settings/access",
        element: <ProjectAccess />,
      },
      {
        path: "t/:tenantId/p/:projectId/settings/lifecycle",
        element: <ProjectLifecycle />,
      },
      {
        path: "t/:tenantId/settings/identity-providers",
        element: <FederationSettings />,
      },
      { index: true, element: <ProductLanding /> },
      { path: "execution", element: <ProductLanding area="execution" /> },
      { path: "support", element: <SupportTickets /> },
      {
        path: "t/:tenantId/p/:projectId/execution",
        element: <ProductLanding area="execution" />,
      },
      {
        path: "t/:tenantId/p/:projectId/execution/agents/:agentId",
        element: <AgentDraftPage />,
      },
      {
        path: "t/:tenantId/p/:projectId/execution/agents/:agentId/tool-setup",
        element: <AgentToolSetupPage />,
      },
      {
        path: "t/:tenantId/p/:projectId/support",
        element: <SupportTickets />,
      },
      {
        path: "t/:tenantId/p/:projectId/support/cases/:caseId",
        element: <SupportTickets />,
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
