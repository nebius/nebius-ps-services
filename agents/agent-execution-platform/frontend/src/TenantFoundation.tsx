import { useOutletContext, useParams } from "react-router";
import { ExtensionInstallation } from "./ExtensionInstallation";
import { ExtensionUpload } from "./ExtensionUpload";
import type { WorkspaceContext } from "./ProductLanding";
import { extensionScope, type ExtensionTarget } from "./lib/extension-scope";

export function TenantFoundation() {
  const { client, session } = useOutletContext<WorkspaceContext>();
  const { tenantId } = useParams();
  const target: ExtensionTarget | null = tenantId
    ? { kind: "tenant", tenant: tenantId }
    : null;
  if (!session || !target || !extensionScope(session, target, "manage"))
    return (
      <section className="panel">
        <h2>Tenant Foundation</h2>
        <p>These settings are unavailable for your current tenant access.</p>
      </section>
    );
  return (
    <section className="panel" aria-label="Tenant Foundation settings">
      <h2>Tenant Foundation</h2>
      <p>
        Manage instruction-only candidates for this tenant. Content
        qualification does not activate a candidate or grant runtime access to
        any project.
      </p>
      <ExtensionUpload client={client} session={session} target={target} />
      <ExtensionInstallation
        client={client}
        session={session}
        target={target}
      />
    </section>
  );
}
