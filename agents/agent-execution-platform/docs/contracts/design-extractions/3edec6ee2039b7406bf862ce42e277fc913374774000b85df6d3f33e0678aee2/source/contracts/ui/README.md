# Agent Execution Platform UI previews

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

## Current agent authoring — edition 1.41

The existing [interactive preview — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) now demonstrates
Purpose → Capabilities → Review, nine catalog profiles plus Custom, Model controls,
Tools & knowledge, Safeguards, saved draft return from project tool setup, and
separate Test/Start actions. Editing uses the same flow. The
[workspace visual study — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) shows the matching layout.
Other administration/workspace views retain their original scope below.

Everything is synthetic and in memory, including draft recovery. The preview
accepts no credentials or real uploads and performs no provider/backend calls.
Production durable drafts, per-component account/target authorizations, background
grants, private source intake and native model behavior require implementation.
The [current alignment record](../reviews/agent-authoring-alignment-2026-11-23.md)
records the local checks and their limits. Historical screenshots and counts below
remain historical; they are not current authoring/runtime evidence.

On 23 November 2026, the current interaction checker passed 267 assertions and
the workspace study passed 50, with zero external requests/page errors. Current
authoring covers 1440, 1024, 390 and 320 px. Purpose, Safeguards, Review and mobile
views were visually inspected. These results qualify only the local artifacts.

## Earlier visual-study scope

Before the edition 1.41 authoring refresh, the [Web UI visual study — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md)
illustrated edition 1.35 layouts and the interaction previews covered narrower
administration paths. The current files retain those historical areas alongside
the authoring refresh described above. Production runtime, private-workspace
persistence and access enforcement remain unimplemented. The
[normative UI topic](../behavior/web-ui.md) owns behavior and stack.

With Playwright and Google Chrome available, run the study's offline checks with
`node contracts/ui/validate-web-workspace.cjs` from the package root. As with the
earlier checker, `NODE_PATH` may locate an existing Playwright installation and
`AEP_SCREENSHOT_DIR` may name an existing screenshot directory. These checks cover
four screen sizes, keyboard/history navigation, stale review controls, print
visibility, relocation and JavaScript-disabled reading. They qualify only the
synthetic artifact, not the application's runtime or accessibility conformance.

On 2026-11-13 the Web UI study passed 49 assertions on Chrome 157.0.8103.51 with
zero attempted external requests and zero page errors. Desktop/mobile screenshots
and four-page A4 print layouts were inspected. The existing previews also passed
198 assertions after catalog alignment. See the [edition 1.35 validation](../../Agent-Execution-Platform-Design-Validation.md#web-ui-alignment--edition-135)
for scope and remaining qualification.

## Historical interaction previews — through edition 1.34

Open [AEP preview — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md). Keep its adjacent
[platform script — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) and [SSO script — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) in
the same folder. The nine project areas
are Overview, Agents, Runs, Models, Tools, Knowledge, **support agent**, Activity
and Settings. Tenant and project selectors remain visible. The separate Preview
role control demonstrates explicit duties; it is fixture setup, not product IAM.

Settings also links to [Git repositories, builds and publication — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md),
the edition 1.34 synthetic journey for native connections, isolated builds,
publication authority and uncertain-outcome reconciliation.

Settings → Identity and projects → Single Sign-On demonstrates company-neutral
callback reservation, incomplete drafts, client configuration, synthetic credential
enrollment, recent administrator authentication, candidate test and explicit
activation. Profile edits, credential rotation and administrator reauthentication
invalidate test evidence; disabled connections retain their client-identity lock.
Provider-denied and missing-freshness examples preserve the prior active head.
No form accepts credentials or certificate/key files; no provider is contacted.
The separate Administration scope selector is synthetic fixture setup, not an
authorization mechanism. See the [administrator guide](../behavior/federation-onboarding.md).

The primary journey creates a model connection, records a synthetic credential
receipt under a separate role, activates the connection, sets a project default,
creates an agent and admits a Run with a visible effective selection. Tenant
connections need explicit project grants. Unavailable GLM-5 serverless appears
blocked; the available TF/OpenAI rows are synthetic qualification fixtures.
General Runs need no case. Support investigations link Cases to the same Runs.

Tools retains its five-step installation preview and mandatory inheritance.
Agent definitions attach installed tools. Revocation blocks further dispatch;
checkpoint/wait/resume demonstrates new execution epochs. No code or provider
work runs. Inputs and events remain in memory; reload resets everything. Neither
preview accepts credentials, sends external requests or stores browser data.
Settings provides the existing identity, federation, project, foundation and
integration journeys with their separate permission modes.

[Task permission review — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) remains a separate scoped-action
preview. The [executive presentation — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md)
is self-contained, offline and printable, with 12 integrated slides.

The presentation summarizes edition 1.41, including private workspaces, optional
specialists, independent model bindings, caching and the complete Phase 0,
W-01–W-07 and W-08 8A/8B sequence. See the [whole-design alignment evidence](../../Agent-Execution-Platform-Design-Validation.md#whole-design-alignment--21-november-2026)
for current checks. The interaction previews and dated screenshots retain their
original scope and edition labels.

## Reproduce local browser checks

With Playwright and Google Chrome already available to Node:

```sh
node contracts/ui/validate-preview.cjs
```

Run from the package root. If Playwright is installed outside that root, supply
its module directory through `NODE_PATH`. Optional `AEP_SCREENSHOT_DIR` names an
existing output directory for synthetic screenshots. The script uses a disposable
browser context, blocks external HTTP(S), and closes its browser on completion.
It does not install dependencies, access accounts or run application services.

On 2026-11-07, the then-current preview passed 167 Playwright assertions with zero
external requests and zero page errors. Screenshots were visually inspected.
The checks cover desktop/390 px mobile navigation, model/credential
duties, agent creation, explicit selection, pinned defaults, revoked grants,
support linkage, extension attachment/revocation, project/tenant separation,
keyboard dialogs, layout bounds, landmarks, offline presentation and storage.
The 38 SSO checks additionally cover callback reservation, exact candidate test,
reauthentication, profile/credential invalidation, identity locks and isolation.
They establish local synthetic UI behavior, not API authorization, actual upload
scanning, provider compatibility or Kubernetes isolation. Accessibility checks
are focused; no comprehensive accessibility certification is claimed.

- [SSO desktop — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md)
- [SSO mobile — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md)
- [Platform desktop — edition 1.30 — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md)
- [Platform mobile — edition 1.30 — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md)
- [Executive architecture — edition 1.30 — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md)
- [Whole-package validation evidence](../../Agent-Execution-Platform-Design-Validation.md#company-neutral-sso--edition-131)

Earlier dated evidence below describes its original preview edition and does not
supersede the current navigation or qualify new flows.

## Historical preview evidence

Edition 1.24 extends the administrator preview with application-project selection, separate governance/content grants, explicit role assignments, provisioning states and independently tested OIDC connections. Historical assertion counts below do not qualify the current preview. This is synthetic UI state without a backend, provider exchange or actual authorization enforcement.

Open [administrator-tools.html — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) in a browser. This portable local design artifact has no backend, network access, credential input or persistent storage. Reload resets its synthetic state. It does not implement or qualify the application.

Project Tools opens first. Identity and Access provides Users, Groups, Roles, Single Sign-On and Audit views for two synthetic organizations. Try a pending user's Chat & tasks view, assign a separate User role through a project-owned group, then suspend that user. Create a group or custom role, switch organizations, and inspect the separate audit histories. The federation controls demonstrate draft editing, simulated test sign-in, activation of the exact tested revision and consumption of the test receipt. These controls never contact Entra or accept credentials. The preview conservatively protects its administrator; platform bootstrap, MFA/recovery, real login, task execution, channel pairing and concurrent persistence require the actual product.

The capability areas demonstrate Skills, MCP servers/tools, Connections and Activity/reviews, bound to the selected organization and application project. This navigation switches illustrative journeys; it is not an authorization mechanism. Production navigation and every API operation must follow the current session's permissions. Operational views require the corresponding explicit category-specific project grant; tenant governance alone cannot expose project inventory, probes or credentials. All source-catalogued Skills and server families remain present, with eleven illustrative tool rows; project views do not expose private quarantined submissions. Production discovery must enumerate the complete reviewed tool inventory.

The [IAM contract](../behavior/identity-and-access-management.md) owns role enforcement; the [human access contract](../behavior/human-access-and-federation.md) owns identity and federation. The [administration contract](../behavior/administration-and-connections.md) owns capability review, connection enrollment, credential custody and reversible toggles.

On 26 October 2026, Playwright passed 25 identity/user preview assertions covering pending access, group grants, sample task admission, suspension, custom-role ceilings, group editing, two-tenant isolation, audit separation, test invalidation/activation/replay, no test-created user, administrator protection and keyboard dismissal. Additional checks passed inherited server disable, refused child enable, restored availability, candidate refusal and the simulated connection verification gate. Identity, federation and dialog layouts fit 390 px without horizontal overflow. Desktop/mobile screenshots were refreshed and visually inspected; mobile user rows were adjusted to keep names and buttons readable. No external requests, page errors or persistent browser storage were observed. Embedded human/capability catalogs match their canonical sources. These are local preview observations only; ADM-23 and IAM-18 remain not-run against the actual application.

- [Desktop preview — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md)
- [Mobile preview — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md)

## Task permission review — edition 1.14

Open [task-permissions.html — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) for the separate task review
preview. It illustrates production configuration reads, a one-use VM start,
separate task/cloud-grant authority, approval reuse, additional-target review,
denial, expiry and independently recorded cleanup. The examples contain no
backend, credentials, external requests or persistent browser storage.

Playwright passed 22 interaction and containment assertions on October 26, 2026.
The read flow reused matching approval; the write flow blocked a task-only
approver until a separately authorized grant decision, prevented replay and
required approval for the displayed new target. Expiry blocked dispatch without
claiming remote work or grants had been removed. Desktop and 390 px mobile
layouts had no horizontal overflow; screenshots were visually inspected.
These observations qualify only this local preview, not runtime TP acceptance.

- [Task review desktop — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md)
- [Task review mobile — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md)

## Inventory alignment — 29 October 2026

The preview now includes the already selected VictoriaMetrics MCP family from the
canonical capability catalog. It remains disabled and requires qualification;
source inventory is not an enabled connection. A focused Playwright check confirmed
the row, disabled state, desktop/mobile overflow bounds, empty browser storage and
absence of console errors or external requests. This did not rerun the historical
identity/permission journeys or refresh their screenshots.

## Edition 1.24 preview verification

On 2026-10-31, Playwright passed 25 synthetic interaction assertions across tenant/project selection, separate content grants, pending users, provisioning/readiness/suspension, independent OIDC connection activation, role/group dialogs and existing administration tabs. Desktop and mobile layouts were visually inspected; the 390 px mobile page had no horizontal overflow and the browser reported no errors or warnings. These are local preview checks, not live SSO, authorization, Kubernetes or database evidence.

Alignment adds isolated project availability/activity state, project operational authorization, bounded member discovery without tenant-role disclosure, and an explicit pending Slack-message project choice. Synthetic selection replay returns the same receipt; case creation follows durable intake.

The follow-up alignment passed 27 synthetic interaction assertions and three 390 px layout assertions for project operational grants, tenant/project denial, independent availability/activity, bounded member lookup, explicit Slack choice/replay, connection verification and separate content grants. Desktop and mobile were visually inspected; the browser reported no warnings/errors or external requests. Earlier screenshots and counts remain historical evidence.

## Provider connection wording — edition 1.26

The Tavily examples now show account/team API-key ownership and verification,
with no separate service account or OAuth-consent prerequisite. The preview
continues to accept no secrets and makes no provider calls. Its existing MCP
connection dialog does not implement the separate [model administration design](../behavior/model-provider-administration.md).
Earlier screenshots and interaction results are historical.

The edition 1.26 update passed JavaScript syntax and focused label checks. Browser
validation was not rerun because the available Playwright tool failed to load;
no live portal or provider behavior is claimed.

## Distributed Runs and hosted tools — edition 1.28

[Administration preview — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) now starts at Project Tools. Tenant
Foundation, Project Tools (Effective, Project-installed, Inherited, Activity) and Project
Runs share tenant/project selection. The five-step installer shows supported sources,
component inspection, access, synthetic isolated tests and a scoped activation receipt.
Inherited entries are locked. Preview permission modes demonstrate project installation,
view-only access and tenant governance without project-content access. Run examples show
bounded groups, bottlenecks, budgets, repository partial results, steering and cancellation.

State remains in memory and resets on reload. The preview does not read uploaded file
contents, make network requests, execute extensions or persist production receipts.
Browser-close durability is a backend contract and remains unqualified. Historical desktop
and mobile images accompany the preview; earlier dated screenshots/results above are
historical, not claims about the current interface.

## Edition 1.29 IAM alignment

The embedded human catalog matches the sixteen-role scoped IAM contract. This
preview remains illustrative, not authorization evidence. The new project model
settings and separate credential workflow are specified in the [IAM contract](../behavior/identity-and-access-management.md#project-model-administration); this preview does not implement those forms or their backend.

On 2026-11-07, local Playwright checks passed 29 assertions for pending access,
explicit project grants, independent integration/credential/audit duties,
Run create/steer/cancel controls, suspension, revocable credential roles and
metadata-only tool views.
Desktop and 390 px mobile layouts were inspected; mobile had no horizontal
overflow and no page errors were observed. Separate native-viewport captures
confirmed the mobile layout after a full-page capture repeated tiles. These
synthetic observations do not qualify a real browser session or backend; the
application browser, OIDC, persistence and concurrency acceptance remain not-run.

## Git, build and publication preview — edition 1.34

Open [native delivery preview — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) from Settings or directly.
It demonstrates project-scoped connection registration, separate credential proof,
activation, skill/build steps, private/public publication and unknown-outcome
reconciliation. Fixture controls explicitly simulate qualification, disclosure and
provider conflict behavior. There are no secret fields, network requests, persistent
storage or real builds. Existing publish-* scripts are not executed. The dedicated
Playwright checks run through validate-preview.cjs alongside the existing previews.

On 2026-11-09, the complete Playwright suite passed 198 assertions, including 31
native delivery assertions, with zero external requests and zero page errors.
Desktop and 390 px mobile layouts were visually inspected. These results establish
synthetic preview behavior only; no backend, provider, skill or builder is qualified.

## Edition 1.37 scope notice

These HTML previews are earlier synthetic studies of the Run-centered experience.
They do not implement the [new persistent workspace and automation journeys](../behavior/cloud-workspaces-and-automation.md)
or its Agent Execution / AI Support Agent switcher. The earlier edition labels
are intentional. New frontend/API/permission contracts and browser qualification
belong to W-01–W-06 and Q-CLOUD-WORKSPACE; screenshot or preview checks cannot
qualify that increment.

## Edition 1.38 design scope

[Agent creation and workspace tools](../behavior/workspace-tools-and-sandboxes.md)
adds agent-first setup, supported reasoning settings, contextual tool assignment
and automatic workspace/execution-environment behavior. Existing HTML previews
are earlier synthetic studies; they do not implement or validate this new journey.
Deliver it against matched real API/permission contracts with WT-15–WT-18 and
existing Playwright/accessibility gates before claiming UI readiness.

## Edition 1.39 caching controls

[Prompt caching](../behavior/prompt-prefix-caching.md#model-selection-experience)
defines the provider/model-dependent user controls and review states. The earlier
HTML studies do not implement these controls. PC-04 requires the real typed API
projection, inheritance/reset behavior, persisted Run pins and keyboard/mobile
checks before UI delivery; historical preview results are not caching evidence.
