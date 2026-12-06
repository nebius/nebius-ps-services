import { FederationDisable } from "./FederationDisable";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useOutletContext, useParams } from "react-router";
import type { WorkspaceContext } from "./ProductLanding";
import type {
  FederationConnection,
  FederationContracts,
} from "./lib/federation";
import {
  credentialSubmission,
  credentialOperationPath,
  federationPath,
  federationTestPath,
  isFederationIdentity,
  reconcileGeneration,
  reconcilePath,
  validateFederation,
  validateFederationConnection,
  validateFederationPage,
  validateFederationTestReceipt,
  sensitiveSignInPath,
  sameFederationTestCandidate,
  federationActivationCommand,
  federationActivationResource,
  sameFederationActivationCandidate,
  validateFederationActivationReceipt,
  ordinaryFederationSignInPath,
} from "./lib/federation";
import {
  ContractMismatchError,
  isRetryWindowOpen,
  RequestError,
} from "./lib/session";
import type { RetryWindow } from "./lib/session";

type Page = FederationContracts["FederationConnectionPage"];
type TestIntent = {
  candidate: FederationConnection;
  body: FederationContracts["AccessRevisionCommand"];
  key: string;
  window: RetryWindow | null;
  resolve: () => void;
};
type TestNavigation = {
  candidate: FederationConnection;
  receipt: FederationContracts["FederationTestStart"];
  window: RetryWindow;
};
type ActivationIntent = {
  candidate: FederationConnection;
  body: FederationContracts["FederationActivate"];
  path: string;
  key: string;
  window: RetryWindow | null;
  resolve: () => void;
  handoff: ReturnType<WorkspaceContext["captureFederationHandoff"]>;
  self: boolean;
};

export function FederationSettings() {
  const context = useOutletContext<WorkspaceContext>();
  const { tenantId } = useParams();
  const { session } = context;
  if (!session) return null;
  if (
    session.access_state !== "active" ||
    !tenantId ||
    !isFederationIdentity(tenantId) ||
    tenantId !== session.tenant_id ||
    !session.governance_permissions.includes("tenant.federation.manage")
  )
    return (
      <section className="panel">
        <h2>Identity providers</h2>
        <p>
          Identity provider settings are unavailable for your current access.
        </p>
      </section>
    );
  return (
    <FederationManager
      key={`${session.principal_id}:${tenantId}`}
      {...context}
      tenant={tenantId}
    />
  );
}

function FederationManager({
  client,
  session,
  tenant,
  refreshAccess,
  refreshTenantAccess,
  captureFederationHandoff,
}: WorkspaceContext & { tenant: string }) {
  const [page, setPage] = useState<Page | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [record, setRecord] = useState<FederationConnection | null>(null);
  const [displayName, setDisplayName] = useState("");
  const [clientId, setClientId] = useState("");
  const [expires, setExpires] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [recoveryReady, setRecoveryReady] = useState(false);
  const [testIntent, setTestIntent] = useState<TestIntent | null>(null);
  const [activationIntent, setActivationIntent] =
    useState<ActivationIntent | null>(null);
  const [testNavigation, setTestNavigation] = useState<TestNavigation | null>(
    null,
  );
  const [, changed] = useState(0);
  const secret = useRef<HTMLInputElement>(null);
  const version = useRef(0);
  const working = useRef(false);
  const retryEpoch = useRef(0);
  const accessHandoff = useRef<{
    handoff: ActivationIntent["handoff"];
    outcome: "confirmed" | "unconfirmed" | "not-sent";
  } | null>(null);
  const visited = useRef(new Set<string>());
  const revisions = useRef(new Map<string, number>());
  const base = federationPath(tenant);
  const upload = record
    ? client.federationUpload(record.identity_provider_id)
    : null;
  const testUnknown = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("federation-test"),
  );
  const writeUnknown = useSyncExternalStore(client.subscribeCreates, () =>
    client.hasUnconfirmedCreate("federation-write"),
  );
  const reauthentication = session ? sensitiveSignInPath(session) : null;
  useEffect(() => {
    if (writeUnknown) setTestNavigation(null);
  }, [writeUnknown]);
  function canStartTest() {
    return (
      !busy &&
      !unavailable &&
      !testUnknown &&
      !client.hasUnconfirmedCreate("federation-write") &&
      !upload &&
      !!record &&
      record.provider_kind === "oidc" &&
      record.entra_directory_id === null &&
      !!record.client_id &&
      record.state !== "retired" &&
      record.state !== "disabled" &&
      record.credential.status === "staged" &&
      !!record.credential.expires_at &&
      Date.parse(record.credential.expires_at) > Date.now()
    );
  }

  function clearEditor() {
    if (secret.current) secret.current.value = "";
    setRecord(null);
    setDisplayName("");
    setClientId("");
    setExpires("");
    setRecoveryReady(false);
    setTestIntent(null);
    setActivationIntent(null);
    setTestNavigation(null);
    ++retryEpoch.current;
  }
  function install(value: FederationConnection) {
    if (secret.current) secret.current.value = "";
    revisions.current.set(value.identity_provider_id, value.revision);
    setRecord(value);
    setDisplayName(value.display_name);
    setClientId(value.client_id ?? "");
    setExpires("");
    setTestNavigation(null);
  }
  async function currentDetail(provider: string, minimumRevision: number) {
    const response = await client.query(
      ["federation-detail", provider],
      federationPath(tenant, provider),
    );
    const value = validateFederationConnection(
      response.value,
      tenant,
      provider,
    );
    if (value.revision < minimumRevision)
      throw new Error("Stale provider detail");
    return { value, actions: response.actions };
  }
  function failure(error: unknown, fallback: string) {
    setMessage(
      error instanceof ContractMismatchError
        ? "The service changed. Refresh current access before continuing."
        : fallback,
    );
  }
  // A detail hint discovers an operation; absence never clears local uncertainty.
  function discover(provider: string, location: string | null) {
    const generation = reconcileGeneration(location, tenant, provider);
    if (generation === null) return;
    const marker =
      client.federationUpload(provider) ??
      client.beginFederationUpload(provider, null);
    // A generic hint may belong to another administrator. It cannot identify
    // an upload whose response was lost; that requires the original key lookup.
    if (marker.operationKey === null)
      client.recordFederationGeneration(provider, marker.operation, generation);
  }

  useEffect(() => {
    const admitted = ++version.current;
    working.current = false;
    setBusy(false);
    setUnavailable(false);
    setPage(null);
    setCursor(null);
    setMessage("");
    visited.current.clear();
    revisions.current.clear();
    clearEditor();
    const unsubscribe = client.subscribeFederationUploads(() =>
      changed((value) => value + 1),
    );
    const unregister = client.registerTeardown((reason) => {
      const pending = accessHandoff.current;
      accessHandoff.current = null;
      // This precedes query cancellation, which can conceal RequestError.status.
      // Consume the reference first because the parent clears access as well.
      if ((reason === 401 || reason === 403) && pending)
        pending.handoff(pending.outcome, true);
      version.current += 1;
      working.current = false;
      setUnavailable(true);
      setBusy(false);
      setPage(null);
      setCursor(null);
      clearEditor();
      setMessage("Current access changed. Refresh access to continue.");
    });
    const invalidateTestNavigation = () => {
      ++retryEpoch.current;
      setTestIntent((value) => (value ? { ...value, window: null } : null));
      setActivationIntent((value) =>
        value ? { ...value, window: null } : null,
      );
      setTestNavigation(null);
    };
    document.addEventListener("visibilitychange", invalidateTestNavigation);
    window.addEventListener("pagehide", invalidateTestNavigation);
    window.addEventListener("pageshow", invalidateTestNavigation);
    void client
      .query(["federation-page", null], `${base}?limit=50`)
      .then(({ value }) => {
        const next = validateFederationPage(value, tenant);
        if (next.next_cursor && !next.items.length)
          throw new Error("Invalid page");
        if (admitted === version.current) setPage(next);
      })
      .catch((error) => {
        if (admitted === version.current)
          failure(
            error,
            "Identity providers are unavailable. Refresh current access to try again.",
          );
      });
    return () => {
      accessHandoff.current = null;
      version.current += 1;
      if (secret.current) secret.current.value = "";
      unregister();
      unsubscribe();
      ++retryEpoch.current;
      document.removeEventListener(
        "visibilitychange",
        invalidateTestNavigation,
      );
      window.removeEventListener("pagehide", invalidateTestNavigation);
      window.removeEventListener("pageshow", invalidateTestNavigation);
    };
  }, [base, client, session, tenant]);

  useEffect(() => {
    if (!testNavigation) return;
    let timer: ReturnType<typeof setTimeout>;
    function expire() {
      if (!testNavigation || !isRetryWindowOpen(testNavigation.window)) {
        setTestNavigation(null);
        return;
      }
      timer = setTimeout(
        expire,
        Math.min(
          2147483647,
          Math.max(
            1,
            Date.parse(testNavigation.receipt.expires_at) - Date.now(),
          ),
        ),
      );
    }
    expire();
    return () => clearTimeout(timer);
  }, [testNavigation]);

  async function loadPage(after: string | null) {
    if (working.current || unavailable) return;
    const admitted = ++version.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    clearEditor();
    setPage(null);
    try {
      const query = new URLSearchParams({ limit: "50" });
      if (after) query.set("cursor", after);
      const { value } = await client.query(
        ["federation-page", after],
        `${base}?${query}`,
      );
      const next = validateFederationPage(value, tenant);
      if (
        next.next_cursor &&
        (!next.items.length ||
          next.next_cursor === after ||
          visited.current.has(next.next_cursor))
      )
        throw new Error("Invalid page continuation");
      if (admitted !== version.current) return;
      if (after === null) visited.current.clear();
      else visited.current.add(after);
      setPage(next);
      setCursor(after);
    } catch (error) {
      if (admitted === version.current)
        failure(error, "The provider list could not be refreshed.");
    } finally {
      if (admitted === version.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  async function open(provider: string) {
    if (working.current || unavailable) return;
    const admitted = ++version.current;
    const knownRevision = Math.max(
      record?.identity_provider_id === provider ? record.revision : 0,
      page?.items.find((item) => item.identity_provider_id === provider)
        ?.revision ?? 0,
      revisions.current.get(provider) ?? 0,
    );
    working.current = true;
    setBusy(true);
    setMessage("");
    // Refresh also discards any unsubmitted password and unsaved form values.
    clearEditor();
    try {
      const { value: next, actions } = await currentDetail(
        provider,
        knownRevision,
      );
      if (admitted !== version.current) return;
      discover(provider, actions.location);
      if (next.credential.status === "uncertain") {
        const marker =
          client.federationUpload(provider) ??
          client.beginFederationUpload(provider, null);
        if (marker.operationKey === null)
          client.recordFederationGeneration(
            provider,
            marker.operation,
            next.credential.credential_generation,
          );
      }
      install(next);
      setRecoveryReady(true);
    } catch (error) {
      if (admitted === version.current)
        failure(
          error,
          "The provider could not be refreshed. Refresh the list to try again.",
        );
    } finally {
      if (admitted === version.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  async function save() {
    if (
      !record ||
      working.current ||
      unavailable ||
      upload ||
      testIntent ||
      client.hasUnconfirmedCreate("federation-write") ||
      record.state === "retired"
    )
      return;
    const admitted = version.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    if (secret.current) secret.current.value = "";
    try {
      const command = validateFederation("FederationDraftCommand", {
        display_name: displayName.trim(),
        client_id: record.first_activated_at
          ? record.client_id
          : clientId.trim() || null,
        provider_profile_id: record.provider_profile_id,
        expected_revision: record.revision,
      });
      const { value } = await client.mutate(
        `${federationPath(tenant, record.identity_provider_id)}/draft`,
        command,
        crypto.randomUUID(),
      );
      const next = validateFederationConnection(
        value,
        tenant,
        record.identity_provider_id,
      );
      if (
        next.revision <= record.revision ||
        next.provider_profile_id !== record.provider_profile_id ||
        next.issuer !== record.issuer ||
        next.provider_kind !== record.provider_kind ||
        next.entra_directory_id !== record.entra_directory_id ||
        (record.first_activated_at !== null &&
          (next.client_id !== record.client_id ||
            next.first_activated_at !== record.first_activated_at))
      )
        throw new Error("Unexpected provider revision");
      if (admitted !== version.current) return;
      install(next);
      setMessage(
        "Draft saved. These changes do not change active sign-in settings.",
      );
    } catch (error) {
      if (admitted === version.current) {
        clearEditor();
        failure(
          error,
          "The save could not be confirmed. Open the provider again to review its current settings.",
        );
      }
    } finally {
      if (admitted === version.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  async function submitCredential() {
    // The password lives only in the uncontrolled input and this single request.
    // Clear the DOM before validation/dispatch, never put it in React/cache state.
    let entered = secret.current?.value ?? "";
    if (secret.current) secret.current.value = "";
    if (
      !record ||
      working.current ||
      unavailable ||
      upload ||
      testIntent ||
      client.hasUnconfirmedCreate("federation-write") ||
      record.provider_kind !== "oidc" ||
      !record.client_id
    )
      return;
    let body;
    try {
      body = credentialSubmission(record.revision, entered, expires);
    } catch {
      setMessage(
        "Enter a client secret of at most 4096 bytes and a future expiry date and time.",
      );
      return;
    } finally {
      entered = "";
    }
    const provider = record.identity_provider_id;
    setTestNavigation(null);
    const key = crypto.randomUUID();
    const marker = client.beginFederationUpload(provider, key);
    const admitted = version.current;
    working.current = true;
    setBusy(true);
    setExpires("");
    setRecoveryReady(false);
    setMessage("");
    try {
      const { value } = await client.mutate(
        `${federationPath(tenant, provider)}/credentials`,
        body,
        key,
      );
      const metadata = validateFederation(
        "FederationCredentialMetadata",
        value,
      );
      if (
        metadata.method !== "client_secret" ||
        metadata.credential_generation <= 0 ||
        metadata.expires_at_source !== "administrator"
      )
        throw new Error("Unexpected credential response");
      client.recordFederationGeneration(
        provider,
        marker.operation,
        metadata.credential_generation,
      );
      if (metadata.status === "staged")
        client.resolveFederationUpload(provider, marker.operation);
      if (admitted !== version.current) return;
      setRecord({ ...record, credential: metadata });
      setMessage(
        metadata.status === "staged"
          ? "Client secret saved. It is not active for sign-in."
          : "The submission is not confirmed. Refresh the provider, then check the submission status.",
      );
    } catch (error) {
      if (error instanceof RequestError) {
        const generation = reconcileGeneration(
          error.actions.location,
          tenant,
          provider,
        );
        if (
          error.status === 409 &&
          generation !== null &&
          client.federationUpload(provider)?.operation === marker.operation
        ) {
          // This completed preflight rejected our upload without consuming it.
          // The advertised operation may belong to another administrator.
          client.resolveFederationUpload(provider, marker.operation);
          const outstanding = client.beginFederationUpload(provider, null);
          client.recordFederationGeneration(
            provider,
            outstanding.operation,
            generation,
          );
        }
      }
      if (admitted === version.current)
        failure(
          error,
          "The submission could not be confirmed. The secret has been cleared. Refresh the provider, then check the submission status before submitting another secret.",
        );
    } finally {
      // No retry record or request payload is retained after this one attempt.
      body = undefined;
      if (admitted === version.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  async function findSubmission() {
    if (!record || !upload?.operationKey || working.current || unavailable)
      return;
    const admitted = version.current;
    const provider = record.identity_provider_id;
    working.current = true;
    setBusy(true);
    setRecoveryReady(false);
    setMessage("");
    try {
      // Each explicit lookup uses a distinct cache identity and no-store transport.
      // The original safe key identifies the upload; no credential body is sent.
      const result = await client.query(
        [
          "federation-operation",
          provider,
          upload.operationKey,
          crypto.randomUUID(),
        ],
        credentialOperationPath(tenant, provider, upload.operationKey),
      );
      if (admitted !== version.current) return;
      const metadata = validateFederation(
        "FederationCredentialMetadata",
        result.value,
      );
      const generation = reconcileGeneration(
        result.actions.location,
        tenant,
        provider,
      );
      if (generation === null || generation !== metadata.credential_generation)
        throw new Error("Uncorrelated credential operation");
      client.recordFederationGeneration(provider, upload.operation, generation);
      const latest = await currentDetail(provider, record.revision);
      if (admitted !== version.current) return;
      if (metadata.status === "staged" || metadata.status === "absent")
        client.resolveFederationUpload(provider, upload.operation);
      install(latest.value);
      discover(provider, latest.actions.location);
      setRecoveryReady(true);
      setMessage(
        metadata.status === "staged"
          ? "Your client secret submission was saved. Current provider settings are shown below."
          : metadata.status === "absent"
            ? "Your submission did not save a usable credential. Current provider settings are shown below."
            : "Your submission was found but is still unconfirmed. Check its status to continue.",
      );
    } catch (error) {
      if (admitted === version.current)
        failure(
          error,
          "The original submission could not be confirmed. Keep checking its status before submitting another secret.",
        );
    } finally {
      if (admitted === version.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  async function reconcile() {
    if (
      client.hasUnconfirmedCreate("federation-write") ||
      !record ||
      !upload?.generation ||
      !recoveryReady ||
      working.current ||
      unavailable
    )
      return;
    const admitted = version.current;
    const provider = record.identity_provider_id;
    const generation = upload.generation;
    working.current = true;
    setBusy(true);
    setMessage("");
    try {
      const command = validateFederation("AccessRevisionCommand", {
        expected_revision: record.revision,
      });
      const { value } = await client.mutate(
        reconcilePath(tenant, provider, generation),
        command,
        crypto.randomUUID(),
      );
      const metadata = validateFederation(
        "FederationCredentialMetadata",
        value,
      );
      if (metadata.credential_generation !== generation)
        throw new Error("Foreign credential generation");
      if (admitted !== version.current) return;
      // The operation may belong to an older draft. Read the current candidate
      // separately rather than projecting old generation metadata onto it.
      const latest = await currentDetail(provider, record.revision);
      if (admitted !== version.current) return;
      // Only this generation's authoritative terminal reconciliation resolves the
      // marker. A GET showing absent/staged cannot settle a lost upload response.
      if (metadata.status === "staged" || metadata.status === "absent")
        client.resolveFederationUpload(provider, upload.operation);
      install(latest.value);
      discover(provider, latest.actions.location);
      setRecoveryReady(true);
      setMessage(
        metadata.status === "staged"
          ? "Client secret saved. It is not active for sign-in."
          : metadata.status === "absent"
            ? "The submission did not save a usable credential. You may submit a new secret."
            : "The submission is still unconfirmed. Check its status again later.",
      );
    } catch (error) {
      if (admitted === version.current) {
        setRecoveryReady(false);
        failure(
          error,
          "The submission is still unconfirmed. Refresh the provider before checking its status again.",
        );
      }
    } finally {
      if (admitted === version.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  async function sendTest(intent: TestIntent, retry: boolean) {
    if (
      client.hasUnconfirmedCreate("federation-write") ||
      working.current ||
      unavailable ||
      (retry && !isRetryWindowOpen(intent.window))
    )
      return;
    const admitted = version.current,
      retryVersion = retryEpoch.current;
    const started = {
      monotonicStart: performance.now(),
      wallStart: Date.now(),
    };
    working.current = true;
    setBusy(true);
    setTestIntent(intent);
    setTestNavigation(null);
    setMessage("");
    if (secret.current) secret.current.value = "";
    let window = intent.window;
    try {
      const response = await client.mutate(
        federationTestPath(tenant, intent.candidate.identity_provider_id),
        intent.body,
        intent.key,
      );
      window =
        retryVersion === retryEpoch.current ? response.retryWindow : null;
      const receipt = validateFederationTestReceipt(
        response.value,
        response.status,
        response.actions.location,
        intent.candidate,
      );
      if (admitted !== version.current) return;
      // Even an expired historical receipt acknowledges this command. It never
      // establishes current eligibility or renews the server's test cookie.
      intent.resolve();
      setTestIntent(null);
      setMessage(
        "Sign-in test request confirmed. No sign-in settings were activated.",
      );
      try {
        const latest = await currentDetail(
          intent.candidate.identity_provider_id,
          intent.candidate.revision,
        );
        if (admitted !== version.current) return;
        install(latest.value);
        if (!sameFederationTestCandidate(intent.candidate, latest.value)) {
          setMessage(
            "The saved candidate changed. Review it before starting another sign-in test.",
          );
          return;
        }
        if (Date.parse(receipt.expires_at) <= Date.now()) {
          setMessage(
            "The confirmed test link has expired. Start a new test explicitly when ready.",
          );
          return;
        }
        const navigationWindow = {
          ...started,
          duration: Date.parse(receipt.expires_at) - started.wallStart,
        };
        if (
          retryVersion === retryEpoch.current &&
          isRetryWindowOpen(navigationWindow)
        )
          setTestNavigation({
            candidate: latest.value,
            receipt,
            window: navigationWindow,
          });
      } catch {
        if (admitted === version.current) {
          clearEditor();
          setMessage(
            "Test request confirmed. Current provider settings could not be checked; open the provider again before starting another test.",
          );
        }
      }
    } catch (error) {
      if (admitted !== version.current) return;
      if (error instanceof RequestError) {
        if (error.status !== null && error.status >= 400 && error.status < 500)
          window = null;
        else if (error.retryWindow !== null) window = error.retryWindow;
      }
      if (retryVersion !== retryEpoch.current) window = null;
      setTestIntent({ ...intent, window });
      failure(
        error,
        "The test request could not be confirmed. Other sign-in tests are paused; refreshing or a denied request does not confirm its outcome.",
      );
    } finally {
      if (admitted === version.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  function startTest() {
    if (!record || working.current) return;
    if (!canStartTest()) {
      setMessage(
        "Refresh the provider and check its saved client secret before starting a test.",
      );
      return;
    }
    const intent: TestIntent = {
      candidate: structuredClone(record),
      body: validateFederation("AccessRevisionCommand", {
        expected_revision: record.revision,
      }),
      key: crypto.randomUUID(),
      window: null,
      resolve: client.beginCreate("federation-test"),
    };
    void sendTest(intent, false);
  }

  function canActivate() {
    if (
      !record ||
      !session ||
      record.provider_kind !== "oidc" ||
      record.entra_directory_id !== null ||
      !record.client_id ||
      !ordinaryFederationSignInPath(
        session,
        tenant,
        record.identity_provider_id,
      ) ||
      busy ||
      unavailable ||
      client.hasUnconfirmedCreate("federation-write") ||
      testUnknown ||
      testIntent ||
      upload
    )
      return false;
    try {
      federationActivationCommand(record);
      return true;
    } catch {
      return false;
    }
  }

  async function sendActivation(intent: ActivationIntent, retry: boolean) {
    if (
      working.current ||
      unavailable ||
      (retry && !isRetryWindowOpen(intent.window))
    )
      return;
    const admitted = version.current,
      retryVersion = retryEpoch.current;
    working.current = true;
    setBusy(true);
    setActivationIntent(intent);
    setTestNavigation(null);
    setMessage("");
    const handoff = {
      handoff: intent.handoff,
      outcome: "unconfirmed" as "confirmed" | "unconfirmed" | "not-sent",
    };
    accessHandoff.current = handoff;
    if (secret.current) secret.current.value = "";
    let window = intent.window;
    try {
      const response = await client.mutate(
        intent.path,
        intent.body,
        intent.key,
      );
      window = intent.window ?? response.retryWindow;
      validateFederationActivationReceipt(
        response.value,
        response.status,
        response.actions.location,
        intent.candidate,
      );
      if (admitted !== version.current) return;
      intent.resolve();
      handoff.outcome = "confirmed";
      setActivationIntent(null);
      setMessage("Activation confirmed. Checking current provider settings…");
      if (intent.self) {
        intent.handoff("confirmed", false);
        return;
      }
      try {
        const latest = await currentDetail(
          intent.candidate.identity_provider_id,
          intent.candidate.revision,
        );
        if (admitted !== version.current) return;
        install(latest.value);
        setMessage(
          "Activation confirmed. Current provider settings are shown separately below.",
        );
      } catch {
        // Auth loss is handled by the teardown before query cancellation.
        if (admitted !== version.current) return;
        clearEditor();
        setMessage(
          "Activation confirmed. Current provider settings could not be checked; open the provider again before another change.",
        );
      }
    } catch (error) {
      if (admitted !== version.current) return;
      if (error instanceof RequestError) {
        if (error.status !== null && error.status >= 400 && error.status < 500)
          window = null;
        else window = intent.window ?? error.retryWindow;
      }
      if (retryVersion !== retryEpoch.current) window = null;
      setActivationIntent({ ...intent, window });
      failure(
        error,
        "Activation could not be confirmed. New federation writes are paused; provider reads, denial and expiry do not settle this request.",
      );
    } finally {
      if (accessHandoff.current === handoff) accessHandoff.current = null;
      if (admitted === version.current) {
        working.current = false;
        setBusy(false);
      }
    }
  }

  async function activate() {
    if (!record || working.current || !canActivate()) return;
    const candidate = structuredClone(record);
    const body = federationActivationCommand(candidate);
    const handoff = captureFederationHandoff(
      tenant,
      candidate.identity_provider_id,
    );
    const pending = { handoff, outcome: "not-sent" as const };
    accessHandoff.current = pending;
    const admitted = version.current;
    working.current = true;
    setBusy(true);
    setMessage("");
    if (secret.current) secret.current.value = "";
    let intent: ActivationIntent | null = null;
    try {
      const latest = await currentDetail(
        candidate.identity_provider_id,
        candidate.revision,
      );
      if (admitted !== version.current) return;
      if (!sameFederationActivationCandidate(candidate, latest.value)) {
        install(latest.value);
        setMessage(
          "Saved settings changed. Review the current candidate before explicitly activating it.",
        );
        return;
      }
      intent = {
        candidate,
        body,
        path:
          federationActivationResource(tenant, candidate.identity_provider_id) +
          "/activate",
        key: crypto.randomUUID(),
        window: null,
        resolve: client.beginCreate("federation-write"),
        handoff,
        self: session?.identity_provider_id === candidate.identity_provider_id,
      };
    } catch (error) {
      if (admitted === version.current)
        failure(
          error,
          "Current saved settings could not be checked. No activation was sent.",
        );
    } finally {
      if (accessHandoff.current === pending) accessHandoff.current = null;
      if (admitted === version.current) {
        working.current = false;
        setBusy(false);
      }
    }
    if (intent && admitted === version.current)
      await sendActivation(intent, false);
  }

  return (
    <section
      className="panel federation-settings"
      aria-label="Identity provider settings"
    >
      <p className="eyebrow">Settings</p>
      <h2>Identity providers</h2>
      <p>
        Review existing providers and revise saved drafts. Saving a draft or
        client secret does not activate sign-in.
      </p>
      {message && <p role="status">{message}</p>}
      {writeUnknown && (
        <div className="receipt" role="status">
          <p>
            An earlier federation change needs confirmation. New federation
            writes in this tenant are paused.
          </p>
          {activationIntent ? (
            <>
              <button
                type="button"
                disabled={
                  busy ||
                  unavailable ||
                  !isRetryWindowOpen(activationIntent.window)
                }
                onClick={() => void sendActivation(activationIntent, true)}
              >
                Retry original activation request
              </button>
              <p>
                Only the original request can be retried within its original
                server-provided window. Leaving or refreshing this page discards
                that retry information.
              </p>
            </>
          ) : (
            <p>
              Only an available original request can be retried. Provider reads
              cannot confirm an earlier command's outcome.
            </p>
          )}
        </div>
      )}
      {testUnknown && (
        <div className="receipt" role="status">
          <p>
            A sign-in test request needs confirmation. New tests in this tenant
            are paused.
          </p>
          {testIntent ? (
            <>
              <button
                type="button"
                disabled={
                  busy ||
                  unavailable ||
                  writeUnknown ||
                  !isRetryWindowOpen(testIntent.window)
                }
                onClick={() => void sendTest(testIntent, true)}
              >
                Retry original test request
              </button>
              <p>
                The original request can be retried only within its
                server-provided window. Leaving or refreshing this page discards
                that retry information.
              </p>
            </>
          ) : (
            <p>
              The original request is no longer available on this page; provider
              reads cannot confirm it.
            </p>
          )}
        </div>
      )}
      <button
        type="button"
        disabled={busy}
        onClick={() => void refreshAccess()}
      >
        Refresh current access
      </button>
      {!unavailable && (
        <>
          <button
            type="button"
            disabled={busy}
            onClick={() => void loadPage(null)}
          >
            Refresh provider list
          </button>
          {page && (
            <>
              {!page.items.length && (
                <p>No identity providers are available.</p>
              )}
              <ul className="draft-list">
                {page.items.map((item) => (
                  <li key={item.identity_provider_id}>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void open(item.identity_provider_id)}
                    >
                      {item.display_name}
                    </button>
                    <span> {item.state}</span>
                  </li>
                ))}
              </ul>
              {cursor && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void loadPage(null)}
                >
                  First page
                </button>
              )}
              {page.next_cursor && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void loadPage(page.next_cursor)}
                >
                  Next providers
                </button>
              )}
            </>
          )}
          {record && (
            <article aria-label="Selected identity provider">
              <h3>{record.display_name}</h3>
              <dl>
                <dt>Issuer</dt>
                <dd>{record.issuer}</dd>
                <dt>Sign-in callback</dt>
                <dd>{record.redirect_uri}</dd>
                <dt>Status</dt>
                <dd>{record.state}</dd>
                <dt>Credential status</dt>
                <dd>{record.credential.status}</dd>
                <dt>Credential expiry</dt>
                <dd>
                  {record.credential.expires_at ?? "Not available"}
                  {record.credential.expires_at_source === "administrator" &&
                    " (administrator supplied)"}
                </dd>
              </dl>
              <FederationDisable
                key={JSON.stringify([
                  record.identity_provider_id,
                  record.revision,
                ])}
                candidate={record}
                session={session!}
                client={client}
                blocked={
                  busy ||
                  unavailable ||
                  testUnknown ||
                  testIntent !== null ||
                  upload !== null
                }
                refreshTenantAccess={refreshTenantAccess}
              />
              <section aria-label="Activate saved sign-in settings">
                <h4>Activate saved sign-in settings</h4>
                <p>
                  Saved candidate revision: {record.revision}. Active revision:{" "}
                  {record.active_revision ?? "None"}. Credential generation:{" "}
                  {record.credential.credential_generation}.
                </p>
                <p>
                  Saved client ID: {record.client_id ?? "Not set"}. Saved name:{" "}
                  {record.display_name}. Unsaved form changes are not activated.
                </p>
                <p>
                  Activation ends every session using this provider
                  {session?.identity_provider_id === record.identity_provider_id
                    ? ", including your current session"
                    : ""}
                  . You may need to sign in again.
                </p>
                <button
                  type="button"
                  disabled={!canActivate()}
                  onClick={() => void activate()}
                >
                  Activate tested settings
                </button>
              </section>
              <section aria-label="Sign-in test">
                <h4>Test saved sign-in settings</h4>
                <p>
                  {record.state === "tested" && record.test_receipt_id !== null
                    ? "Current candidate has a passing test"
                    : "No current passing test"}
                </p>
                <p>
                  Verify your current sign-in before starting a test. This uses
                  your current provider and returns to the home page.
                </p>
                {reauthentication && !busy && (
                  <a href={reauthentication}>Verify current sign-in</a>
                )}
                <button
                  type="button"
                  disabled={!canStartTest()}
                  onClick={startTest}
                >
                  Start sign-in test
                </button>
                <p>
                  A saved client ID and an unexpired client secret are needed.
                  Testing does not activate sign-in.
                </p>
                {testNavigation && !writeUnknown && (
                  <a
                    href={testNavigation.receipt.redirect_url}
                    referrerPolicy="no-referrer"
                    onClick={(event) => {
                      if (
                        busy ||
                        unavailable ||
                        client.hasUnconfirmedCreate("federation-write") ||
                        !isRetryWindowOpen(testNavigation.window) ||
                        !sameFederationTestCandidate(
                          testNavigation.candidate,
                          record,
                        )
                      ) {
                        event.preventDefault();
                        setTestNavigation(null);
                      }
                    }}
                  >
                    Continue sign-in test
                  </a>
                )}
              </section>
              <button
                type="button"
                disabled={busy}
                onClick={() => void open(record.identity_provider_id)}
              >
                Refresh provider
              </button>
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  void save();
                }}
              >
                <fieldset
                  disabled={
                    busy ||
                    !!upload ||
                    !!testIntent ||
                    writeUnknown ||
                    record.state === "retired"
                  }
                >
                  <legend>Draft settings</legend>
                  <label htmlFor="federation-name">Display name</label>
                  <input
                    id="federation-name"
                    value={displayName}
                    maxLength={512}
                    required
                    onChange={(event) => setDisplayName(event.target.value)}
                  />
                  <label htmlFor="federation-client">Client ID</label>
                  <input
                    id="federation-client"
                    value={clientId}
                    maxLength={512}
                    readOnly={record.first_activated_at !== null}
                    onChange={(event) => setClientId(event.target.value)}
                  />
                  {record.first_activated_at !== null && (
                    <p>The client ID is fixed after the first activation.</p>
                  )}
                  <button type="submit" disabled={!displayName.trim()}>
                    Save draft
                  </button>
                </fieldset>
              </form>
              {upload && (
                <div className="receipt" role="status">
                  <p>
                    A credential submission needs confirmation. Refresh the
                    provider to find its status. A missing credential does not
                    confirm that the submission failed.
                  </p>
                  {upload.operationKey !== null && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void findSubmission()}
                    >
                      Find submission
                    </button>
                  )}
                  {upload.generation !== null && (
                    <button
                      type="button"
                      disabled={busy || writeUnknown || !recoveryReady}
                      onClick={() => void reconcile()}
                    >
                      Check submission status
                    </button>
                  )}
                </div>
              )}
              {record.provider_kind === "oidc" && record.state !== "retired" ? (
                <form
                  onSubmit={(event) => {
                    event.preventDefault();
                    void submitCredential();
                  }}
                  autoComplete="off"
                >
                  <fieldset
                    disabled={
                      busy ||
                      writeUnknown ||
                      !!upload ||
                      !!testIntent ||
                      !record.client_id
                    }
                  >
                    <legend>Client secret</legend>
                    {!record.client_id && (
                      <p>Save a client ID before adding a client secret.</p>
                    )}
                    <label htmlFor="federation-secret">Client secret</label>
                    <input
                      id="federation-secret"
                      name="client-secret"
                      ref={secret}
                      type="password"
                      autoComplete="new-password"
                      required
                    />
                    <label htmlFor="federation-expiry">
                      Expiry date and time (your local time)
                    </label>
                    <input
                      id="federation-expiry"
                      type="datetime-local"
                      value={expires}
                      required
                      onChange={(event) => setExpires(event.target.value)}
                    />
                    <p>
                      Use the expiry supplied by your identity provider. This
                      date is recorded as administrator supplied.
                    </p>
                    <button type="submit">Submit client secret</button>
                  </fieldset>
                </form>
              ) : (
                <p>
                  Credential setup for this provider is not available here yet.
                </p>
              )}
            </article>
          )}
        </>
      )}
    </section>
  );
}
