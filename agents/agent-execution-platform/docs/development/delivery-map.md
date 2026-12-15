# Design and delivery map

This map accounts for the complete documentation tree and preserves the original 190 slice IDs.
It records current ownership and evidence limits; it does not certify complete implementation.
The [machine map](../contracts/delivery-map.json) contains every source binding and relationship.
The [recovered projection](../planning/recovered-program.json) retains original criteria and dependencies.

## Coverage and proof boundaries

- Documents: **676**, with **758,861** frozen structural units.
- Derived documents bound by the enclosing validation result: **3**.
- Original slices: **190**; recovered definitions: **180**; unavailable definitions: **10**.
- Component evidence: **84** native contributions plus **1** separately unallocated delivered commit.
- New full-slice acceptance credit from this map: **0**. Current product acceptance is **not reverified**.
- Open accounting and qualification gaps: **109**; see their owners and actions below.
- Reviewed structural routing: **203** documents / **134,387** units; **11** explicitly unresolved routes.

The inherited 12/190 checkpoint is historical and not freshly reverified. The recovered migration has ten whole-slice records; later SLICE-006/021 context must not be fabricated from task admissions.

A file's structural units inherit its declared document-scope route unless explicit unit routes refine it. This catches missing or changed
blocks, leaves and rows; it does not prove independent semantic ownership or implementation of every clause.
Current catalog identities retain exact source pointers, definition hashes, first implementation packages
and original final-acceptance slice owners. Reviewed overlays are current relations, not recovered history.
Historical material, research, fixtures and component evidence remain distinct from current authority.

## Current obligation catalogs

| Catalog | Items |
| --- | ---: |
| acceptance | 605 |
| checks | 134 |
| definitions | 676 |
| features | 46 |
| fixture_cases | 3780 |
| gates | 42 |
| operations | 427 |
| packages | 8 |
| protocols | 63 |
| readiness | 23 |
| requirements | 46 |

## Phases and exits

Phase 0 is an external infrastructure prerequisite. W-08 retains separate 8A candidate and 8B production exits.
Recorded planning order does not authorize or restart the retired workflow engine.

| Phase | Slices | Recorded predecessor | Exit criteria |
| --- | ---: | --- | ---: |
| Phase-0 | 0 | none | 0 |
| W-01 | 23 | none | 24 |
| W-02 | 16 | W-01 | 17 |
| W-03 | 6 | W-02 | 7 |
| W-04 | 26 | W-03 | 27 |
| W-05 | 9 | W-04 | 10 |
| W-06 | 28 | W-05 | 29 |
| W-07 | 5 | W-06 | 6 |
| Phase-8A | 56 | W-07 | 1 |
| Phase-8B | 21 | Phase-8A | 669 |

## Original slice inventory

Criteria counts refer to retained original definitions. Component links are candidates unless explicitly
documented; neither kind awards whole-slice credit. Missing definitions have no invented check assignment.

| Slice | Phase | Original criteria | Recorded dependencies | Component evidence |
| --- | --- | --- | --- | --- |
| SLICE-001 | W-01 | unavailable | unavailable | unjoined |
| SLICE-002 | W-01 | unavailable | unavailable | unjoined |
| SLICE-003 | W-01 | unavailable | unavailable | unjoined |
| SLICE-004 | W-01 | unavailable | unavailable | unjoined |
| SLICE-005 | W-01 | unavailable | unavailable | unjoined |
| SLICE-006 | W-01 | W-01-C11 | SLICE-005 | unjoined |
| SLICE-007 | W-01 | W-01-C6 | SLICE-006 | N004:slice-007 |
| SLICE-008 | W-01 | W-01-C2 | SLICE-004 | N003:slice-008, N072:agent-catalog-sources, N073:support-instruction-sources, N074:support-role-bindings, N075:support-skill-requirements, N076:support-skill-artifact-references, N077:support-skill-archives, N078:support-skill-content, N079:support-tool-resolution, N080:support-workspace-narrowing, N081:support-tool-artifact-references, N083:support-role-model-references, N084:support-role-model-eligibility |
| SLICE-009 | W-01 | unavailable | unavailable | unjoined |
| SLICE-010 | W-01 | unavailable | unavailable | unjoined |
| SLICE-011 | W-01 | unavailable | unavailable | unjoined |
| SLICE-012 | W-01 | unavailable | unavailable | unjoined |
| SLICE-013 | W-01 | W-01-C13 | SLICE-012 | N005:slice-013 |
| SLICE-014 | W-01 | W-01-C14 | SLICE-013 | N009:slice-014 |
| SLICE-015 | W-01 | W-01-C15 | SLICE-014 | N010:slice-015, N069:extension-installation, N070:extension-qualification, N071:foundation-extensions-ui, N082:tools-view-bundle-membership |
| SLICE-016 | W-01 | W-01-C-GRA | SLICE-015 | unjoined |
| SLICE-017 | W-01 | W-01-C-AEP | SLICE-016 | N008:slice-017 |
| SLICE-018 | W-01 | W-01-C-CW | SLICE-017 | N007:slice-018 |
| SLICE-019 | W-01 | W-01-C-WT | SLICE-018 | N036:slice-019 |
| SLICE-020 | W-01 | unavailable | unavailable | unjoined |
| SLICE-021 | W-01 | W-01-C-SA | SLICE-020 | unjoined |
| SLICE-022 | W-01 | W-01-C141 | SLICE-021 | unjoined |
| SLICE-023 | W-01 | W-01, W-01-CLOSURE | SLICE-022 | unjoined |
| SLICE-024 | W-02 | W-02-C3 | SLICE-023 | N027:slice-024, N044:s024-installation-dispatch-witness-followup, N045:s024-reviewed-installation-originals-followup, N046:s024-installation-target-observation-followup, N047:s024-original-installation-issuer-followup, N048:s024-original-journal-initialization-followup, N049:s024-original-database-initialization-followup, N050:authenticated-migration-payload, N051:authenticated-migration-provenance-alignment, N052:authenticated-fresh-schema, N053:original-installation-observation, N054:original-local-binding-key, N055:original-local-operators, N056:runtime-schema-readback, N057:runtime-database-inputs, N058:runtime-original-owner, N059:original-runtime-authentication, N060:original-runtime-journal-publication, N061:original-runtime-journal-observation, N062:original-migration-journal, N063:original-frozen-prefix, N064:original-mutation-seal, N065:original-sealed-prefix, N066:bounded-denial-reducer, N067:original-observed-denials, N068:denial-reconciliation |
| SLICE-025 | W-02 | W-02-C7 | SLICE-024 | N011:slice-025 |
| SLICE-026 | W-02 | W-02-C9 | SLICE-025 | N028:slice-026 |
| SLICE-027 | W-02 | W-02-C10 | SLICE-026 | N040:slice-027 |
| SLICE-028 | W-02 | W-02-C-AEP | SLICE-027 | unjoined |
| SLICE-029 | W-02 | W-02-C1 | SLICE-028 | N033:slice-029 |
| SLICE-030 | W-02 | W-02-C2 | SLICE-029 | unjoined |
| SLICE-031 | W-02 | W-02-C4 | SLICE-030 | N042:slice-031, unallocated:catalog-gateway-startup |
| SLICE-032 | W-02 | W-02-C5 | SLICE-031 | unjoined |
| SLICE-033 | W-02 | W-02-C6 | SLICE-032 | N012:slice-033 |
| SLICE-034 | W-02 | W-02-C8 | SLICE-033 | unjoined |
| SLICE-035 | W-02 | W-02-C-CW | SLICE-034 | unjoined |
| SLICE-036 | W-02 | W-02-C-WT | SLICE-035 | unjoined |
| SLICE-037 | W-02 | W-02-C11 | SLICE-036 | unjoined |
| SLICE-038 | W-02 | W-02-C-SA | SLICE-037 | unjoined |
| SLICE-039 | W-02 | W-02, W-02-C141 | SLICE-038 | N037:slice-039 |
| SLICE-040 | W-03 | W-03-C1 | SLICE-039 | unjoined |
| SLICE-041 | W-03 | W-03-C2 | SLICE-040 | unjoined |
| SLICE-042 | W-03 | W-03-C3 | SLICE-041 | unjoined |
| SLICE-043 | W-03 | W-03-C-CW | SLICE-042 | unjoined |
| SLICE-044 | W-03 | W-03-C-WT | SLICE-043 | unjoined |
| SLICE-045 | W-03 | W-03, W-03-C-SA | SLICE-044 | unjoined |
| SLICE-046 | W-04 | W-04-C9 | SLICE-045 | unjoined |
| SLICE-047 | W-04 | W-04-C10 | SLICE-046 | unjoined |
| SLICE-048 | W-04 | W-04-C15 | SLICE-047 | unjoined |
| SLICE-049 | W-04 | W-04-C18 | SLICE-048 | N006:slice-049 |
| SLICE-050 | W-04 | W-04-C14 | SLICE-049 | unjoined |
| SLICE-051 | W-04 | W-04-C17 | SLICE-050 | unjoined |
| SLICE-052 | W-04 | W-04-C6 | SLICE-051 | unjoined |
| SLICE-053 | W-04 | W-04-C1 | SLICE-052 | unjoined |
| SLICE-054 | W-04 | W-04-C2 | SLICE-053 | unjoined |
| SLICE-055 | W-04 | W-04-C3 | SLICE-054 | unjoined |
| SLICE-056 | W-04 | W-04-C4 | SLICE-055 | unjoined |
| SLICE-057 | W-04 | W-04-C5 | SLICE-056 | N026:slice-057 |
| SLICE-058 | W-04 | W-04-C7 | SLICE-057 | unjoined |
| SLICE-059 | W-04 | W-04-C8 | SLICE-058 | unjoined |
| SLICE-060 | W-04 | W-04-C11 | SLICE-059 | unjoined |
| SLICE-061 | W-04 | W-04-C12 | SLICE-060 | unjoined |
| SLICE-062 | W-04 | W-04-C13 | SLICE-061 | unjoined |
| SLICE-063 | W-04 | W-04-C16 | SLICE-062 | unjoined |
| SLICE-064 | W-04 | W-04-C-GRA | SLICE-063 | unjoined |
| SLICE-065 | W-04 | W-04-C-AEP | SLICE-064 | unjoined |
| SLICE-066 | W-04 | W-04-C-CW | SLICE-065 | unjoined |
| SLICE-067 | W-04 | W-04-C-WT | SLICE-066 | unjoined |
| SLICE-068 | W-04 | W-04-C19 | SLICE-067 | unjoined |
| SLICE-069 | W-04 | W-04-C-SA | SLICE-068 | unjoined |
| SLICE-070 | W-04 | W-04-C141 | SLICE-069 | unjoined |
| SLICE-071 | W-04 | W-04, W-04-CLOSURE | SLICE-070 | unjoined |
| SLICE-072 | W-05 | W-05-C1 | SLICE-071 | unjoined |
| SLICE-073 | W-05 | W-05-C2 | SLICE-072 | unjoined |
| SLICE-074 | W-05 | W-05-C3 | SLICE-073 | unjoined |
| SLICE-075 | W-05 | W-05-C4 | SLICE-074 | unjoined |
| SLICE-076 | W-05 | W-05-C5 | SLICE-075 | unjoined |
| SLICE-077 | W-05 | W-05-C-CW | SLICE-076 | unjoined |
| SLICE-078 | W-05 | W-05-C-WT | SLICE-077 | unjoined |
| SLICE-079 | W-05 | W-05-C-SA | SLICE-078 | unjoined |
| SLICE-080 | W-05 | W-05, W-05-CLOSURE | SLICE-079 | unjoined |
| SLICE-081 | W-06 | W-06-C1 | SLICE-080 | N031:slice-081 |
| SLICE-082 | W-06 | W-06-C2 | SLICE-081 | unjoined |
| SLICE-083 | W-06 | W-06-C3 | SLICE-082 | unjoined |
| SLICE-084 | W-06 | W-06-C4 | SLICE-083 | unjoined |
| SLICE-085 | W-06 | W-06-C5 | SLICE-084 | unjoined |
| SLICE-086 | W-06 | W-06-C6 | SLICE-085 | N017:slice-086 |
| SLICE-087 | W-06 | W-06-C7 | SLICE-086 | unjoined |
| SLICE-088 | W-06 | W-06-C8 | SLICE-087 | unjoined |
| SLICE-089 | W-06 | W-06-C9 | SLICE-088 | N013:slice-089 |
| SLICE-090 | W-06 | W-06-C10 | SLICE-089 | N034:slice-090 |
| SLICE-091 | W-06 | W-06-C11 | SLICE-090 | N043:slice-091 |
| SLICE-092 | W-06 | W-06-C12 | SLICE-091 | unjoined |
| SLICE-093 | W-06 | W-06-C13 | SLICE-092 | N041:slice-093 |
| SLICE-094 | W-06 | W-06-C15 | SLICE-093 | unjoined |
| SLICE-095 | W-06 | W-06-C16 | SLICE-094 | unjoined |
| SLICE-096 | W-06 | W-06-C17 | SLICE-095 | N029:slice-096 |
| SLICE-097 | W-06 | W-06-C18 | SLICE-096 | unjoined |
| SLICE-098 | W-06 | W-06-C19 | SLICE-097 | unjoined |
| SLICE-099 | W-06 | W-06-C-IAM | SLICE-098 | N016:slice-099 |
| SLICE-100 | W-06 | W-06-C-GRA | SLICE-099 | unjoined |
| SLICE-101 | W-06 | W-06-C-UI | SLICE-100 | N014:slice-101 |
| SLICE-102 | W-06 | W-06-C-AEP | SLICE-101 | N021:slice-102 |
| SLICE-103 | W-06 | W-06-C-CW | SLICE-102 | N030:slice-103 |
| SLICE-104 | W-06 | W-06-C-WT | SLICE-103 | N038:slice-104 |
| SLICE-105 | W-06 | W-06-C20 | SLICE-104 | unjoined |
| SLICE-106 | W-06 | W-06-C-SA | SLICE-105 | unjoined |
| SLICE-107 | W-06 | W-06-C141 | SLICE-106 | N032:slice-107 |
| SLICE-108 | W-06 | W-06, W-06-CLOSURE | SLICE-107 | unjoined |
| SLICE-109 | W-07 | W-07-C1 | SLICE-108 | unjoined |
| SLICE-110 | W-07 | W-07-C2 | SLICE-109 | unjoined |
| SLICE-111 | W-07 | W-07-C-CW | SLICE-110 | unjoined |
| SLICE-112 | W-07 | W-07-C-WT | SLICE-111 | unjoined |
| SLICE-113 | W-07 | W-07, W-07-C-SA | SLICE-112 | unjoined |
| SLICE-114 | Phase-8A | Candidate8A:W-08-C1 | SLICE-113 | unjoined |
| SLICE-115 | Phase-8A | Candidate8A:W-08-C2 | SLICE-114 | unjoined |
| SLICE-116 | Phase-8A | Candidate8A:W-08-C3 | SLICE-115 | unjoined |
| SLICE-117 | Phase-8A | Candidate8A:W-08-C4 | SLICE-116 | unjoined |
| SLICE-118 | Phase-8A | Candidate8A:W-08-C5 | SLICE-117 | unjoined |
| SLICE-119 | Phase-8A | Candidate8A:W-08-C6 | SLICE-118 | unjoined |
| SLICE-120 | Phase-8A | Candidate8A:W-08-C7 | SLICE-119 | unjoined |
| SLICE-121 | Phase-8A | Candidate8A:W-08-C8 | SLICE-120 | unjoined |
| SLICE-122 | Phase-8A | Candidate8A:W-08-C9 | SLICE-121 | unjoined |
| SLICE-123 | Phase-8A | Candidate8A:W-08-C10 | SLICE-122 | unjoined |
| SLICE-124 | Phase-8A | Candidate8A:W-08-C11 | SLICE-123 | unjoined |
| SLICE-125 | Phase-8A | Candidate8A:W-08-C12 | SLICE-124 | unjoined |
| SLICE-126 | Phase-8A | Candidate8A:W-08-C13 | SLICE-125 | unjoined |
| SLICE-127 | Phase-8A | Candidate8A:W-08-C14 | SLICE-126 | unjoined |
| SLICE-128 | Phase-8A | Candidate8A:W-08-C-GRA | SLICE-127 | unjoined |
| SLICE-129 | Phase-8A | Candidate8A:W-08-C-AEP | SLICE-128 | unjoined |
| SLICE-130 | Phase-8A | Candidate8A:W-08-C-CW | SLICE-129 | unjoined |
| SLICE-131 | Phase-8A | Candidate8A:W-08-C-WT | SLICE-130 | unjoined |
| SLICE-132 | Phase-8A | Candidate8A:W-08-C15 | SLICE-131 | unjoined |
| SLICE-133 | Phase-8A | Candidate8A:W-08-C-SA | SLICE-132 | unjoined |
| SLICE-134 | Phase-8A | Candidate8A:W-08-CLOSURE | SLICE-133 | unjoined |
| SLICE-135 | Phase-8A | 283 (machine map) | SLICE-134 | unjoined |
| SLICE-136 | Phase-8A | 151 (machine map) | SLICE-135 | unjoined |
| SLICE-137 | Phase-8A | 45 (machine map) | SLICE-136 | unjoined |
| SLICE-138 | Phase-8A | 100 (machine map) | SLICE-137 | unjoined |
| SLICE-139 | Phase-8A | 456 (machine map) | SLICE-138 | unjoined |
| SLICE-140 | Phase-8A | 158 (machine map) | SLICE-139 | unjoined |
| SLICE-141 | Phase-8A | 118 (machine map) | SLICE-140 | N023:slice-141 |
| SLICE-142 | Phase-8A | 124 (machine map) | SLICE-141 | unjoined |
| SLICE-143 | Phase-8A | 134 (machine map) | SLICE-142 | unjoined |
| SLICE-144 | Phase-8A | 189 (machine map) | SLICE-143 | unjoined |
| SLICE-145 | Phase-8A | 51 (machine map) | SLICE-144 | unjoined |
| SLICE-146 | Phase-8A | 741 (machine map) | SLICE-145 | N015:slice-146 |
| SLICE-147 | Phase-8A | 82 (machine map) | SLICE-146 | N022:slice-147 |
| SLICE-148 | Phase-8A | 121 (machine map) | SLICE-147 | unjoined |
| SLICE-149 | Phase-8A | 130 (machine map) | SLICE-148 | unjoined |
| SLICE-150 | Phase-8A | 52 (machine map) | SLICE-149 | N020:slice-150 |
| SLICE-151 | Phase-8A | 22 (machine map) | SLICE-150 | unjoined |
| SLICE-152 | Phase-8A | 157 (machine map) | SLICE-151 | N018:slice-152 |
| SLICE-153 | Phase-8A | 21 (machine map) | SLICE-152 | unjoined |
| SLICE-154 | Phase-8A | 154 (machine map) | SLICE-153 | unjoined |
| SLICE-155 | Phase-8A | 238 (machine map) | SLICE-154 | N039:slice-155 |
| SLICE-156 | Phase-8A | 1344 (machine map) | SLICE-155 | unjoined |
| SLICE-157 | Phase-8A | 95 (machine map) | SLICE-156 | unjoined |
| SLICE-158 | Phase-8A | 59 (machine map) | SLICE-157 | unjoined |
| SLICE-159 | Phase-8A | 43 (machine map) | SLICE-158 | unjoined |
| SLICE-160 | Phase-8A | 198 (machine map) | SLICE-159 | unjoined |
| SLICE-161 | Phase-8A | 105 (machine map) | SLICE-160 | unjoined |
| SLICE-162 | Phase-8A | 367 (machine map) | SLICE-161 | N019:slice-162 |
| SLICE-163 | Phase-8A | 13 (machine map) | SLICE-162 | unjoined |
| SLICE-164 | Phase-8A | 24 (machine map) | SLICE-163 | unjoined |
| SLICE-165 | Phase-8A | 85 (machine map) | SLICE-164 | N024:slice-165 |
| SLICE-166 | Phase-8A | 20 (machine map) | SLICE-165 | unjoined |
| SLICE-167 | Phase-8A | 163 (machine map) | SLICE-166 | unjoined |
| SLICE-168 | Phase-8A | 55 (machine map) | SLICE-167 | unjoined |
| SLICE-169 | Phase-8A | Milestone-8A | SLICE-168 | unjoined |
| SLICE-170 | Phase-8B | W-08-C1 | SLICE-169 | unjoined |
| SLICE-171 | Phase-8B | W-08-C2 | SLICE-170 | unjoined |
| SLICE-172 | Phase-8B | 649 (machine map) | SLICE-171 | N035:slice-172 |
| SLICE-173 | Phase-8B | W-08-C4 | SLICE-172 | unjoined |
| SLICE-174 | Phase-8B | W-08-C5 | SLICE-173 | unjoined |
| SLICE-175 | Phase-8B | W-08-C6 | SLICE-174 | unjoined |
| SLICE-176 | Phase-8B | W-08-C7 | SLICE-175 | unjoined |
| SLICE-177 | Phase-8B | W-08-C8 | SLICE-176 | unjoined |
| SLICE-178 | Phase-8B | W-08-C9 | SLICE-177 | unjoined |
| SLICE-179 | Phase-8B | W-08-C10 | SLICE-178 | unjoined |
| SLICE-180 | Phase-8B | W-08-C11 | SLICE-179 | unjoined |
| SLICE-181 | Phase-8B | W-08-C12 | SLICE-180 | unjoined |
| SLICE-182 | Phase-8B | W-08-C13 | SLICE-181 | unjoined |
| SLICE-183 | Phase-8B | W-08-C14 | SLICE-182 | unjoined |
| SLICE-184 | Phase-8B | W-08-C-GRA | SLICE-183 | unjoined |
| SLICE-185 | Phase-8B | W-08-C-AEP | SLICE-184 | unjoined |
| SLICE-186 | Phase-8B | W-08-C-CW | SLICE-185 | unjoined |
| SLICE-187 | Phase-8B | W-08-C-WT | SLICE-186 | unjoined |
| SLICE-188 | Phase-8B | W-08-C15 | SLICE-187 | unjoined |
| SLICE-189 | Phase-8B | W-08-C-SA | SLICE-188 | unjoined |
| SLICE-190 | Phase-8B | W-08-CLOSURE | SLICE-189 | unjoined |

## Requirement and feature coverage

Every current requirement/feature pair appears below. Document routes and original slice links can be
broad; use the exact catalog pointers and reviewed overlays before allocating an implementation task.
Readiness-domain associations below do not replace each acceptance case's first implementation owner
or establish per-clause completion-check equivalence.

| Requirement / feature | Source documents | Readiness packages | Gates | Check associations |
| --- | ---: | --- | --- | ---: |
| [REQ-001](../requirements.md#req-001-administrator-capabilities-and-connections) / FEAT-001 | 32 | W-01 | Q-ADMIN-CONNECTIONS | 5 |
| [REQ-002](../requirements.md#req-002-agent-execution-and-skills) / FEAT-002 | 43 | W-04 | Q-AGENT-RUNTIME, Q-QUALITY | 8 |
| [REQ-003](../requirements.md#req-003-agent-feature-and-context-engineering-roadmap) / FEAT-003 | 12 | W-04 | Q-AGENT-RUNTIME, Q-CONTEXT | 6 |
| [REQ-004](../requirements.md#req-004-agent-resource-management-and-self-monitoring) / FEAT-004 | 49 | W-04 | Q-RESOURCE-SAFETY | 5 |
| [REQ-005](../requirements.md#req-005-built-in-specialist-agents-and-independent-model-bindings) / FEAT-005 | 106 | W-04 | Q-AGENT-RUNTIME, Q-QUALITY, Q-SPECIALIST-AGENTS | 13 |
| [REQ-006](../requirements.md#req-006-cache-and-redis) / FEAT-006 | 14 | W-07 | Q-CACHE | 1 |
| [REQ-007](../requirements.md#req-007-capability-registration-and-configuration) / FEAT-007 | 37 | W-01 | Q-CAPABILITIES | 5 |
| [REQ-008](../requirements.md#req-008-channels-and-public-api) / FEAT-008 | 33 | W-06 | Q-API | 6 |
| [REQ-009](../requirements.md#req-009-cloud-workspaces-sustained-work-and-automations) / FEAT-009 | 44 | W-06 | Q-WORKFLOW, Q-API, Q-HUMAN-ACCESS, Q-CLOUD-WORKSPACE | 30 |
| [REQ-010](../requirements.md#req-010-distributed-agent-runs) / FEAT-010 | 37 | W-04 | Q-DISTRIBUTED, Q-AEP-PLATFORM | 13 |
| [REQ-011](../requirements.md#req-011-corporate-sso-administrator-guide) / FEAT-011 | 15 | W-01 | Q-HUMAN-ACCESS | 13 |
| [REQ-012](../requirements.md#req-012-git-repositories-builds-and-artifact-publication) / FEAT-012 | 56 | W-06 | Q-GIT-CONNECTIONS, Q-AEP-BUILDS, Q-ARTIFACT-PUBLICATION | 4 |
| [REQ-013](../requirements.md#req-013-hosted-extensions) / FEAT-013 | 30 | W-04 | Q-HOSTED-EXTENSIONS | 5 |
| [REQ-014](../requirements.md#req-014-human-access-and-federation) / FEAT-014 | 62 | W-01 | Q-HUMAN-ACCESS | 13 |
| [REQ-015](../requirements.md#req-015-identity-and-access-management) / FEAT-015 | 64 | W-01 | Q-HUMAN-ACCESS, Q-PROJECT-ISOLATION | 24 |
| [REQ-016](../requirements.md#req-016-information-boundaries-and-handling) / FEAT-016 | 44 | W-01 | Q-RELEASE | 7 |
| [REQ-017](../requirements.md#req-017-whole-system-installation-and-upgrade-contract) / FEAT-017 | 63 | W-01 | Q-RELEASE | 7 |
| [REQ-018](../requirements.md#req-018-integrations-and-credentials) / FEAT-018 | 35 | W-04 | Q-INTEGRATION | 1 |
| [REQ-019](../requirements.md#req-019-knowledge-retrieval-and-memory) / FEAT-019 | 34 | W-03 | Q-KNOWLEDGE, Q-MEMORY | 4 |
| [REQ-020](../requirements.md#req-020-model-provider-administration) / FEAT-020 | 57 | W-01 | Q-ADMIN-CONNECTIONS, Q-AEP-PLATFORM | 10 |
| [REQ-021](../requirements.md#req-021-nebius-workload-identity-and-authorization) / FEAT-021 | 22 | W-01 | Q-WORKLOAD-IDENTITY | 4 |
| [REQ-022](../requirements.md#req-022-nebius-observability-deployment-and-investigation) / FEAT-022 | 19 | W-04 | Q-OBSERVABILITY | 5 |
| [REQ-023](../requirements.md#req-023-observability-runbooks) / FEAT-023 | 18 | W-08 | Q-OBSERVABILITY, Q-RESOURCE-SAFETY | 10 |
| [REQ-024](../requirements.md#req-024-observability) / FEAT-024 | 29 | W-01 | Q-OBSERVABILITY | 5 |
| [REQ-025](../requirements.md#req-025-operations-ha-and-recovery) / FEAT-025 | 38 | W-08 | Q-WORKFLOW, Q-HA, Q-RELEASE | 11 |
| [REQ-026](../requirements.md#req-026-packaging-configuration-and-deployment) / FEAT-026 | 97 | W-01 | Q-RELEASE | 7 |
| [REQ-027](../requirements.md#req-027-integrated-aep-and-asa) / FEAT-027 | 61 | W-04 | Q-AEP-PLATFORM | 5 |
| [REQ-028](../requirements.md#req-028-prompt-prefix-caching-and-model-selection-controls) / FEAT-028 | 21 | W-04 | Q-CONTEXT, Q-PROMPT-CACHE | 7 |
| [REQ-029](../requirements.md#req-029-governed-public-web-research) / FEAT-029 | 22 | W-04 | Q-PUBLIC-WEB, Q-PUBLIC-WEB-RESEARCH | 5 |
| [REQ-030](../requirements.md#req-030-qualification-and-delivery) / FEAT-030 | 79 | W-08 | Q-RELEASE | 7 |
| [REQ-031](../requirements.md#req-031-openai-agents-sdk-integration) / FEAT-031 | 24 | W-04 | Q-AGENT-RUNTIME, Q-CONTEXT | 6 |
| [REQ-032](../requirements.md#req-032-security-and-governance) / FEAT-032 | 42 | W-06 | Q-TASK-ACCESS, Q-PROJECT-ISOLATION | 17 |
| [REQ-033](../requirements.md#req-033-task-permissions-and-sandboxing) / FEAT-033 | 50 | W-06 | Q-TASK-ACCESS | 4 |
| [REQ-034](../requirements.md#req-034-tenants-projects-and-execution-isolation) / FEAT-034 | 47 | W-01 | Q-PROJECT-ISOLATION | 13 |
| [REQ-035](../requirements.md#req-035-troubleshooting-method-routing-and-specialist-roles) / FEAT-035 | 56 | W-04 | Q-QUALITY | 1 |
| [REQ-036](../requirements.md#req-036-web-ui-and-agent-workspace) / FEAT-036 | 59 | W-06 | Q-API, Q-HUMAN-ACCESS, Q-WEB-UI | 20 |
| [REQ-037](../requirements.md#req-037-workflows-and-effects) / FEAT-037 | 43 | W-02 | Q-WORKFLOW, Q-TEMPORAL-AUTH | 6 |
| [REQ-038](../requirements.md#req-038-workspace-tools-agent-assignments-and-execution-environments) / FEAT-038 | 43 | W-06 | Q-AGENT-RUNTIME, Q-CLOUD-WORKSPACE, Q-WORKSPACE-TOOLS | 24 |
| [REQ-039](../requirements.md#req-039-governed-durable-memory) / FEAT-039 | 31 | W-03 | Q-KNOWLEDGE, Q-MEMORY | 4 |
| [REQ-040](../requirements.md#req-040-wider-workspace-and-environment-interfaces) / FEAT-040 | 21 | W-06 | Q-WORKFLOW, Q-API, Q-HUMAN-ACCESS, Q-CLOUD-WORKSPACE | 30 |
| [REQ-041](../requirements.md#req-041-user-automation-and-email-interfaces) / FEAT-041 | 29 | W-06 | Q-WORKFLOW, Q-API, Q-HUMAN-ACCESS, Q-CLOUD-WORKSPACE | 30 |
| [REQ-042](../requirements.md#req-042-restricted-native-build-qualification) / FEAT-042 | 23 | W-06 | Q-GIT-CONNECTIONS, Q-AEP-BUILDS, Q-ARTIFACT-PUBLICATION | 4 |
| [REQ-043](../requirements.md#req-043-conflict-safe-artifact-distribution) / FEAT-043 | 24 | W-06 | Q-GIT-CONNECTIONS, Q-AEP-BUILDS, Q-ARTIFACT-PUBLICATION | 4 |
| [REQ-044](../requirements.md#req-044-provider-observability-activation) / FEAT-044 | 21 | W-04 | Q-OBSERVABILITY | 5 |
| [REQ-045](../requirements.md#req-045-conditional-native-model-and-scorer-adapters) / FEAT-045 | 24 | W-04 | Q-AGENT-RUNTIME, Q-QUALITY, Q-SPECIALIST-AGENTS | 13 |
| [REQ-046](../requirements.md#req-046-hostile-execution-and-storage-containment) / FEAT-046 | 30 | W-06 | Q-TASK-ACCESS | 4 |

## Reviewed current overlays

These additions and refinements retain existing package and acceptance ownership. They do not add slice credit.

| Group | Checks | Added definitions / operations / fixture cases | Meaning |
| --- | --- | --- | --- |
| federation | W-01-C6, W-06-C9 | 1 / 2 / 0 | Exact candidate, test receipt, current authorization and immutable credential-operation recovery. |
| tenant-member-discovery | W-01-C6, W-06-C-IAM | 0 / 1 / 0 | Candidate lookup supports explicit group membership under current tenant authority. |
| installation | W-01-C14, W-01-C2, W-02-C3, W-08-C1 | 4 / 0 / 0 | Current combined chart amendment preserves finite lifecycle, exact source/signature/ownership joins and resource ceilings. |
| authoring-options | W-01-C-WT, W-01-C141, W-06-C-WT | 2 / 1 / 0 | Explicit startup allowlist informs authoring with current scoped authorization. |
| model-drafts-publication | W-01-C2, W-06-C-IAM, W-06-C13 | 4 / 0 / 0 | Operator source pins and protected publication preserve distinct model, credential and configuration authorities. |
| model-credential-recovery | W-06-C-IAM, W-06-C13 | 0 / 4 / 0 | Current original-actor authority and immutable ingress identity guard read/reconcile transitions. |
| model-catalog-observation | W-04-C-AEP, W-06-C-IAM, W-06-C13, W-08-C-AEP | 2 / 2 / 0 | Exact staged credential supports bounded observation and original-key recovery; qualified model activation is a later owner. |
| workspace-readiness | W-01-C-CW, W-02-C141, W-06-C-CW | 5 / 4 / 4 | Exact authorized immutable bytes, explicit review and distinct accepted-head CAS protect workspace/specification admission. |
| asa-aep-admission | W-02-C-AEP, W-02-C1, W-04-C-AEP, W-06-C-AEP, W-08-C-AEP | 2 / 0 / 130 | Ticket persistence/reopening is independent of execution; a separately registered current ASA service admits one authorized investigation through stored command identity. |
| repository-workspaces | W-01-C-GRA, W-01-C1, W-04-C-GRA, W-06-C-GRA, W-06-C15, W-06-C16 | 8 / 1 / 20 | Explicit immutable repository source/target/mode identities bind manifests, checkout attempts, results and independent integration. |
| workload-identity | W-01-C13, W-04-C14, W-06-C12 | 3 / 0 / 6 | Explicit adapter/destination/purpose/schema/consumer joins preserve credential containment and disabled-adapter refusal. |
| never-enrolled-connections | W-01-C13, W-02-C5 | 0 / 0 / 19 | A never-enrolled disconnected record has no invented credential generation, verified identity, grant or adapter binding. |
| extension-evidence | W-01-C15, W-04-C-AEP, W-06-C-AEP, W-06-C17, W-08-C-AEP | 2 / 4 / 0 | Current scoped authorization protects scope revisions and exact retained qualification evidence. |
| tool-setup-recovery | W-02-C141, W-06-C-WT | 0 / 0 / 10 | Principal/project/agent-bound tool setup preserves original replay receipts, current permissions and partial-installation ownership. |
| workspace-binding-intersection | W-01-C-WT, W-04-C141, W-06-C-WT | 0 / 0 / 32 | Each attachment intersects current workspace selection, exact agent revision and principal scope; capability/execution identity joins reject silent unions. |
| active-req011 | W-01-C6, W-06-C9, W-08-C10 | 0 / 0 / 0 | Current canonical requirement and complete federation onboarding guide remain active; their prose obligations were absent from the recovered criterion requirement union. |
| active-req032 | W-01-C10, W-01-C7, W-01-C9, W-04-C10, W-04-C8, W-06-C11, W-06-C7, W-08-C7, W-08-C9 | 0 / 0 / 0 | Cross-cutting security has explicit active canonical scope; coverage under other IDs does not remove its own prose obligations. |
| native-resource-review-declarations | W-01-C-GRA, W-01-C2 | 1 / 0 / 15 | Exact immutable native-profile, repository and artifact destination review declarations share the signed configuration carrier; closed kind-specific schema fixtures test their distinct configuration shapes. |
| private-global-budget-content | W-01-C1 | 1 / 0 / 4 | Required canonical private global ceilings authenticate through the signed deployment configuration, join tenant deployment/window and bind original input and replay identity. |
| resource-v2-policy-and-continuous-coverage |  | 10 / 0 / 22 | Explicit v2 policy, qualified interval and condition coverage, and recovery rules bind these current resource definitions and synthetic fixture cases to the resource-management contract. |
| knowledge-inert-markdown-records | W-03-C1, W-03-C3 | 3 / 0 / 0 | Bounded inert Markdown source, ACL and exact capture-byte records prepare source acquisition and project-local lineage without changing their existing owners. |
| mandatory-duty-policy-and-authored-assignments |  | 8 / 3 / 14 | Packaged reviewer/verifier obligations, authenticated policy GET and policy/assignment POST, immutable authored references and exact permission conjunctions share the current mandatory-duty owner. ContractIdentity requires its policy digest; independent missing, malformed and extra-authority controls retain schema meaning. |
| inert-application-service-database-binding |  | 1 / 0 / 2 | The closed binding joins protected deployment/environment and original application-domain digest, separate Case-preparation/effect-control identities and finite pool capacity. Current shape and source provisioning evidence preserves inert application-only access. |
| knowledge-memory-schema-wheel-dependencies |  | 0 / 0 / 2 | Each fixed Knowledge/Memory schema artifact requires its exact ordinary Python wheel dependency. The two negative contract cases reject missing closure independently of accepted original-custody preparation. |
| agent-invocation-current-custody |  | 7 / 1 / 0 | Explicit current definitions and fixture specifications are associated with their canonical feature owner. These are additions to current source contracts, not reconstructed original criteria or observed runtime outcomes. |
| case-jira-current-records |  | 17 / 0 / 0 | Explicit current definitions and fixture specifications are associated with their canonical feature owner. These are additions to current source contracts, not reconstructed original criteria or observed runtime outcomes. |
| protected-control-current-catalog |  | 0 / 0 / 20 | Explicit current definitions and fixture specifications are associated with their canonical feature owner. These are additions to current source contracts, not reconstructed original criteria or observed runtime outcomes. |
| case-service-current-fixtures |  | 0 / 0 / 5 | Explicit current definitions and fixture specifications are associated with their canonical feature owner. These are additions to current source contracts, not reconstructed original criteria or observed runtime outcomes. |
| registry-v4-source-native-declarations |  | 8 / 0 / 0 | Reviewed current Registry v4 declarations and source correspondence are implemented; this relation records no recovered historical criteria or runtime acceptance. |
| immutable-project-partition-policy |  | 1 / 0 / 0 | Selected strict producer schema for immutable project partitions carried in the existing authenticated tenant policy; structural declaration only. |
| pure-corpus-grant-current-contract |  | 5 / 0 / 120 | Five current closed corpus-grant definitions and synthetic fixtures support the integrated pure kernel. This relation does not reconstruct historical criteria or establish runtime acceptance. |
| corpus-grant-admission-records |  | 5 / 0 / 45 | Five closed Application record types and 45 synthetic examples cover admission, observation, authorization decisions, delivery and paging. |

## Component evidence index

Evidence is tied to the recorded implementation revision. Source, installed-package, local, deployed
and production proof are not interchangeable. The machine map retains remaining obligations and source paths.

| Contribution | Commit | Relationship | Candidate slices | Guide |
| --- | --- | --- | --- | --- |
| N001:w01-repository-contracts | `66794fc417d5` | unresolved | unresolved | unjoined |
| N002:w01-installation-contracts | `c4756aa1dbb5` | unresolved | unresolved | [guide](../development/case-worker-target.md) |
| N003:slice-008 | `f9505a63f2e2` | explicit | SLICE-008 | [guide](../development/installation-preview.md) |
| N004:slice-007 | `1badc96ab101` | semantic_candidate | SLICE-007 | [guide](../development/local-operators.md) |
| N005:slice-013 | `3618fc7c6dec` | semantic_candidate | SLICE-013 | [guide](../development/configuration-publication.md) |
| N006:slice-049 | `6f6f8fd84759` | semantic_candidate | SLICE-049 | [guide](../development/resource-measurements.md) |
| N007:slice-018 | `8cb927e59468` | semantic_candidate | SLICE-018 | [guide](../development/private-workspace-uploads.md) |
| N008:slice-017 | `f4ff2e7eb5f4` | semantic_candidate | SLICE-017 | [guide](../development/model-connection-drafts.md) |
| N009:slice-014 | `030a49dd88c0` | semantic_candidate | SLICE-014 | [guide](../development/resource-measurements.md) |
| N010:slice-015 | `cd08420aa602` | explicit | SLICE-015 | [guide](../development/extension-bundle-candidates.md) |
| N011:slice-025 | `e2b69d24d974` | semantic_candidate | SLICE-025 | [guide](../development/project-lifecycle.md) |
| N012:slice-033 | `3f0685585a71` | semantic_candidate | SLICE-033 | [guide](../development/user-session-revocation.md) |
| N013:slice-089 | `06de85cf79dd` | semantic_candidate | SLICE-089 | [guide](../development/federation-disablement.md) |
| N014:slice-101 | `47602e7d9d41` | semantic_candidate | SLICE-101 | [guide](../development/project-lifecycle.md) |
| N015:slice-146 | `8af57ba17fce` | semantic_candidate | SLICE-146 | [guide](../development/custom-access-roles.md) |
| N016:slice-099 | `4516b3f86d2f` | semantic_candidate | SLICE-099 | [guide](../development/custom-access-roles.md) |
| N017:slice-086 | `1b9323bb4fd2` | semantic_candidate | SLICE-086 | [guide](../development/federation-disablement.md) |
| N018:slice-152 | `1164170a7b74` | semantic_candidate | SLICE-152 | [guide](../development/model-configuration-disablement.md) |
| N019:slice-162 | `27e80bffb5e8` | semantic_candidate | SLICE-162 | [guide](../development/native-profile-disablement.md) |
| N020:slice-150 | `b74b2710624a` | semantic_candidate | SLICE-150 | [guide](../development/connection-reservations-ui.md) |
| N021:slice-102 | `2d251f65efde` | explicit | SLICE-102 | [guide](../development/model-connection-disablement.md) |
| N022:slice-147 | `75efc323c230` | semantic_candidate | SLICE-147 | [guide](../development/project-access-ui.md) |
| N023:slice-141 | `e142a0f5b850` | semantic_candidate | SLICE-141 | [guide](../development/workspace-suspension.md) |
| N024:slice-165 | `7bf3816233f9` | semantic_candidate | SLICE-165 | [guide](../development/case-cancellation.md) |
| N025:fr-composition-qualification | `3db2ac1c2894` | unresolved | unresolved | [guide](../development/case-worker-target.md) |
| N026:slice-057 | `036e28d25cf7` | semantic_candidate | SLICE-057 | [guide](../development/extension-quarantine.md) |
| N027:slice-024 | `f78c58623330` | explicit | SLICE-024 | [guide](../development/case-worker-target.md) |
| N028:slice-026 | `9d4c425f8943` | semantic_candidate | SLICE-026 | [guide](../development/resource-reservations.md) |
| N029:slice-096 | `25150e7ccba8` | semantic_candidate | SLICE-096 | [guide](../development/extension-quarantine.md) |
| N030:slice-103 | `94ba8ea6661b` | semantic_candidate | SLICE-103 | [guide](../development/workspace-suspension.md) |
| N031:slice-081 | `7ef0ebf3fb6a` | semantic_candidate | SLICE-081 | [guide](../development/case-cancellation.md) |
| N032:slice-107 | `95c8d55f7c62` | semantic_candidate | SLICE-107 | [guide](../development/agent-drafts.md) |
| N033:slice-029 | `a744a075ff6b` | semantic_candidate | SLICE-029 | [guide](../development/case-application.md) |
| N034:slice-090 | `eb52dd192c26` | semantic_candidate | SLICE-090 | [guide](../development/browser-session-idle.md) |
| N035:slice-172 | `e4ba177da109` | semantic_candidate | SLICE-172 | [guide](../development/project-access-ui.md) |
| N036:slice-019 | `7ebaf70fd9fb` | explicit | SLICE-019 | [guide](../development/authoring-contracts.md) |
| N037:slice-039 | `06981657b056` | semantic_candidate | SLICE-039 | [guide](../development/agent-tool-setup.md) |
| N038:slice-104 | `c8f6d386bc6a` | semantic_candidate | SLICE-104 | [guide](../development/agent-tool-setup.md) |
| N039:slice-155 | `7f972a2e7796` | semantic_candidate | SLICE-155 | [guide](../development/deployment-coordination.md) |
| N040:slice-027 | `e612cfaa9756` | semantic_candidate | SLICE-027 | [guide](../development/task-graphs.md) |
| N041:slice-093 | `54c0cd5e4b9f` | semantic_candidate | SLICE-093 | [guide](../development/model-catalog-check.md) |
| N042:slice-031 | `0740fc93fdb5` | semantic_candidate | SLICE-031 | [guide](../development/model-catalog-check.md) |
| N043:slice-091 | `6b14e4e75375` | semantic_candidate | SLICE-091 | [guide](../development/project-model-configuration-ui.md) |
| N044:s024-installation-dispatch-witness-followup | `bb22e3123df1` | explicit | SLICE-024 | [guide](../development/installation-intent.md) |
| N045:s024-reviewed-installation-originals-followup | `b1a7408e3c51` | explicit | SLICE-024 | [guide](../development/installation-originals.md) |
| N046:s024-installation-target-observation-followup | `33f6b4d37387` | explicit | SLICE-024 | [guide](../development/installation-intent.md) |
| N047:s024-original-installation-issuer-followup | `a0bf9dcc4812` | explicit | SLICE-024 | [guide](../development/installation-intent.md) |
| N048:s024-original-journal-initialization-followup | `3617b3864992` | explicit | SLICE-024 | [guide](../development/installation-journal-initialization.md) |
| N049:s024-original-database-initialization-followup | `1d633ae5d5ea` | explicit | SLICE-024 | [guide](../development/installation-database-initialization.md) |
| N050:authenticated-migration-payload | `10d675a7adef` | explicit | SLICE-024 | [guide](../development/installation-migration-payload.md) |
| N051:authenticated-migration-provenance-alignment | `620090ca9ded` | explicit | SLICE-024 | unjoined |
| N052:authenticated-fresh-schema | `6b9765905e31` | explicit | SLICE-024 | [guide](../development/installation-database-initialization.md) |
| N053:original-installation-observation | `c496fc914df2` | explicit | SLICE-024 | [guide](../development/installation-database-initialization.md) |
| N054:original-local-binding-key | `a3cc6a92d8e0` | explicit | SLICE-024 | [guide](../development/installation-local-key.md) |
| N055:original-local-operators | `266c4500702c` | explicit | SLICE-024 | [guide](../development/installation-local-key.md) |
| N056:runtime-schema-readback | `c0c3535e97bd` | explicit | SLICE-024 | [guide](../development/installation-local-key.md) |
| N057:runtime-database-inputs | `807810e6bf74` | explicit | SLICE-024 | [guide](../development/installation-database-initialization.md) |
| N058:runtime-original-owner | `04fd8e89651a` | explicit | SLICE-024 | [guide](../development/installation-database-initialization.md) |
| N059:original-runtime-authentication | `38dfd444ab9f` | explicit | SLICE-024 | [guide](../development/installation-local-key.md) |
| N060:original-runtime-journal-publication | `99fadd0a6c04` | explicit | SLICE-024 | [guide](../development/current-status.md) |
| N061:original-runtime-journal-observation | `b7bf75880580` | explicit | SLICE-024 | [guide](../development/current-status.md) |
| N062:original-migration-journal | `4bc8ad704240` | explicit | SLICE-024 | [guide](../development/current-status.md) |
| N063:original-frozen-prefix | `0b53f7d3dce9` | explicit | SLICE-024 | [guide](../development/current-status.md) |
| N064:original-mutation-seal | `8ba86229cf31` | explicit | SLICE-024 | [guide](../development/configuration-provenance.md) |
| N065:original-sealed-prefix | `828a60733985` | explicit | SLICE-024 | [guide](../development/current-status.md) |
| N066:bounded-denial-reducer | `edd50d22af7a` | explicit | SLICE-024 | [guide](../development/current-status.md) |
| N067:original-observed-denials | `e969e2a9705d` | explicit | SLICE-024 | [guide](../development/current-status.md) |
| N068:denial-reconciliation | `2176bd4423cc` | explicit | SLICE-024 | [guide](../development/current-status.md) |
| N069:extension-installation | `af27343f7113` | explicit | SLICE-015 | [guide](../development/current-status.md) |
| N070:extension-qualification | `526518624821` | explicit | SLICE-015 | [guide](../development/current-status.md) |
| N071:foundation-extensions-ui | `3ac9478b25a6` | explicit | SLICE-015 | [guide](../development/current-status.md) |
| N072:agent-catalog-sources | `36a61decfabe` | semantic_candidate | SLICE-008 | [guide](../development/configuration-agent-catalog-sources.md) |
| N073:support-instruction-sources | `67cd093da296` | semantic_candidate | SLICE-008 | [guide](../development/configuration-agent-catalog-sources.md) |
| N074:support-role-bindings | `4c4e8de75478` | semantic_candidate | SLICE-008 | [guide](../development/configuration-support-instruction-sources.md) |
| N075:support-skill-requirements | `3008657607be` | semantic_candidate | SLICE-008 | [guide](../development/configuration-support-role-bindings.md) |
| N076:support-skill-artifact-references | `050db7283d04` | semantic_candidate | SLICE-008 | [guide](../development/configuration-support-skill-artifact-references.md) |
| N077:support-skill-archives | `7351fd02fadc` | semantic_candidate | SLICE-008 | [guide](../development/configuration-support-skill-archives.md) |
| N078:support-skill-content | `d469a1ef9537` | semantic_candidate | SLICE-008 | [guide](../development/configuration-support-skill-archives.md) |
| N079:support-tool-resolution | `8c6dd9bd2704` | semantic_candidate | SLICE-008 | [guide](../development/configuration-support-role-bindings.md) |
| N080:support-workspace-narrowing | `abb47464395b` | semantic_candidate | SLICE-008 | [guide](../development/configuration-support-role-bindings.md) |
| N081:support-tool-artifact-references | `1329ed36ea0e` | semantic_candidate | SLICE-008 | [guide](../development/configuration-support-role-bindings.md) |
| N082:tools-view-bundle-membership | `2ef87569b9c9` | explicit | SLICE-015 | [guide](../development/extension-bundle-candidates.md) |
| N083:support-role-model-references | `66f0da254307` | semantic_candidate | SLICE-008 | [guide](../development/configuration-support-role-bindings.md) |
| N084:support-role-model-eligibility | `24398725385f` | semantic_candidate | SLICE-008 | [guide](../development/configuration-support-role-bindings.md) |
| unallocated:catalog-gateway-startup | `b43fe03d5b54` | semantic_candidate | SLICE-031 | [guide](../development/model-catalog-check.md) |

## Complete document inventory

The machine map binds each file and the complete ordered structural-unit manifest. All paths below are
accounted for, including historical extractions. A review-needed route remains an explicit semantic gap.

| Document | Authority | Semantic routing | Units |
| --- | --- | --- | ---: |
| [README.md](../README.md) | evidence | evidence-only | 4 |
| [contracts/README.md](../contracts/README.md) | evidence | evidence-only | 16 |
| [contracts/acceptance.json](../contracts/acceptance.json) | current | mapped-at-unit-scope | 4237 |
| [contracts/agent-templates.json](../contracts/agent-templates.json) | current | mapped-at-unit-scope | 208 |
| [contracts/behavior/administration-and-connections.md](../contracts/behavior/administration-and-connections.md) | current | mapped-at-document-scope | 75 |
| [contracts/behavior/agent-execution-and-skills.md](../contracts/behavior/agent-execution-and-skills.md) | current | mapped-at-document-scope | 173 |
| [contracts/behavior/agent-feature-roadmap.md](../contracts/behavior/agent-feature-roadmap.md) | current | mapped-at-document-scope | 53 |
| [contracts/behavior/agent-resource-management.md](../contracts/behavior/agent-resource-management.md) | current | mapped-at-document-scope | 456 |
| [contracts/behavior/asa-aep-api-boundary.md](../contracts/behavior/asa-aep-api-boundary.md) | current | mapped-at-document-scope | 245 |
| [contracts/behavior/automation-admission-kernel.md](../contracts/behavior/automation-admission-kernel.md) | current | mapped-at-document-scope | 42 |
| [contracts/behavior/builtin-specialist-agents.md](../contracts/behavior/builtin-specialist-agents.md) | current | mapped-at-document-scope | 82 |
| [contracts/behavior/cache-and-redis.md](../contracts/behavior/cache-and-redis.md) | current | mapped-at-document-scope | 97 |
| [contracts/behavior/capability-registration-and-configuration.md](../contracts/behavior/capability-registration-and-configuration.md) | current | mapped-at-document-scope | 72 |
| [contracts/behavior/channels-and-public-api.md](../contracts/behavior/channels-and-public-api.md) | current | mapped-at-document-scope | 153 |
| [contracts/behavior/cloud-workspaces-and-automation.md](../contracts/behavior/cloud-workspaces-and-automation.md) | current | mapped-at-document-scope | 109 |
| [contracts/behavior/context-working-state-kernel.md](../contracts/behavior/context-working-state-kernel.md) | current | mapped-at-unit-scope | 46 |
| [contracts/behavior/contract-consistency.md](../contracts/behavior/contract-consistency.md) | current | mapped-at-document-scope | 18 |
| [contracts/behavior/distributed-agent-runs.md](../contracts/behavior/distributed-agent-runs.md) | current | mapped-at-document-scope | 33 |
| [contracts/behavior/email-submission-kernels.md](../contracts/behavior/email-submission-kernels.md) | current | mapped-at-unit-scope | 31 |
| [contracts/behavior/federation-onboarding.md](../contracts/behavior/federation-onboarding.md) | current | mapped-at-document-scope | 18 |
| [contracts/behavior/git-repositories-and-artifact-registries.md](../contracts/behavior/git-repositories-and-artifact-registries.md) | current | mapped-at-document-scope | 55 |
| [contracts/behavior/hosted-extensions.md](../contracts/behavior/hosted-extensions.md) | current | mapped-at-document-scope | 38 |
| [contracts/behavior/human-access-and-federation.md](../contracts/behavior/human-access-and-federation.md) | current | mapped-at-document-scope | 103 |
| [contracts/behavior/identity-and-access-management.md](../contracts/behavior/identity-and-access-management.md) | current | mapped-at-document-scope | 66 |
| [contracts/behavior/information-boundaries.md](../contracts/behavior/information-boundaries.md) | current | mapped-at-document-scope | 47 |
| [contracts/behavior/installation-and-upgrades.md](../contracts/behavior/installation-and-upgrades.md) | current | mapped-at-document-scope | 89 |
| [contracts/behavior/integrations-and-credentials.md](../contracts/behavior/integrations-and-credentials.md) | current | mapped-at-document-scope | 115 |
| [contracts/behavior/knowledge-retrieval-and-memory.md](../contracts/behavior/knowledge-retrieval-and-memory.md) | current | mapped-at-document-scope | 244 |
| [contracts/behavior/local-operator-journal.md](../contracts/behavior/local-operator-journal.md) | current | mapped-at-document-scope | 85 |
| [contracts/behavior/memory-admission-kernel.md](../contracts/behavior/memory-admission-kernel.md) | current | mapped-at-unit-scope | 31 |
| [contracts/behavior/model-and-evaluation-profiles.md](../contracts/behavior/model-and-evaluation-profiles.md) | current | mapped-at-document-scope | 22 |
| [contracts/behavior/model-provider-administration.md](../contracts/behavior/model-provider-administration.md) | current | mapped-at-document-scope | 114 |
| [contracts/behavior/nebius-workload-identity.md](../contracts/behavior/nebius-workload-identity.md) | current | mapped-at-document-scope | 45 |
| [contracts/behavior/observability-nebius.md](../contracts/behavior/observability-nebius.md) | current | mapped-at-document-scope | 35 |
| [contracts/behavior/observability-runbooks.md](../contracts/behavior/observability-runbooks.md) | current | mapped-at-document-scope | 47 |
| [contracts/behavior/observability.md](../contracts/behavior/observability.md) | current | mapped-at-document-scope | 74 |
| [contracts/behavior/operations-ha-and-recovery.md](../contracts/behavior/operations-ha-and-recovery.md) | current | mapped-at-document-scope | 139 |
| [contracts/behavior/packaging-configuration-and-deployment.md](../contracts/behavior/packaging-configuration-and-deployment.md) | current | mapped-at-document-scope | 228 |
| [contracts/behavior/platform-and-agents.md](../contracts/behavior/platform-and-agents.md) | current | mapped-at-document-scope | 73 |
| [contracts/behavior/portable-execution-profiles.md](../contracts/behavior/portable-execution-profiles.md) | current | mapped-at-document-scope | 22 |
| [contracts/behavior/product-installation.md](../contracts/behavior/product-installation.md) | current | mapped-at-document-scope | 42 |
| [contracts/behavior/prompt-prefix-caching.md](../contracts/behavior/prompt-prefix-caching.md) | current | mapped-at-document-scope | 44 |
| [contracts/behavior/provider-neutral-platform.md](../contracts/behavior/provider-neutral-platform.md) | current | mapped-at-document-scope | 28 |
| [contracts/behavior/public-web-research.md](../contracts/behavior/public-web-research.md) | current | mapped-at-document-scope | 36 |
| [contracts/behavior/qualification-and-delivery.md](../contracts/behavior/qualification-and-delivery.md) | current | mapped-at-document-scope | 145 |
| [contracts/behavior/repository-workspaces.md](../contracts/behavior/repository-workspaces.md) | current | mapped-at-document-scope | 37 |
| [contracts/behavior/retrieval-planning-kernel.md](../contracts/behavior/retrieval-planning-kernel.md) | current | mapped-at-unit-scope | 32 |
| [contracts/behavior/sdk-runtime-integration.md](../contracts/behavior/sdk-runtime-integration.md) | current | mapped-at-document-scope | 39 |
| [contracts/behavior/security-and-governance.md](../contracts/behavior/security-and-governance.md) | current | mapped-at-document-scope | 68 |
| [contracts/behavior/semantic-admission-kernels.md](../contracts/behavior/semantic-admission-kernels.md) | current | mapped-at-document-scope | 50 |
| [contracts/behavior/smtp-email.md](../contracts/behavior/smtp-email.md) | current | mapped-at-document-scope | 31 |
| [contracts/behavior/task-permissions-and-sandboxing.md](../contracts/behavior/task-permissions-and-sandboxing.md) | current | mapped-at-document-scope | 50 |
| [contracts/behavior/tenancy-and-projects.md](../contracts/behavior/tenancy-and-projects.md) | current | mapped-at-document-scope | 42 |
| [contracts/behavior/troubleshooting-method.md](../contracts/behavior/troubleshooting-method.md) | current | mapped-at-document-scope | 66 |
| [contracts/behavior/web-ui.md](../contracts/behavior/web-ui.md) | current | mapped-at-document-scope | 88 |
| [contracts/behavior/workflows-and-effects.md](../contracts/behavior/workflows-and-effects.md) | current | mapped-at-document-scope | 144 |
| [contracts/behavior/workspace-lifecycle-and-schedules.md](../contracts/behavior/workspace-lifecycle-and-schedules.md) | current | mapped-at-document-scope | 36 |
| [contracts/behavior/workspace-tools-and-sandboxes.md](../contracts/behavior/workspace-tools-and-sandboxes.md) | current | mapped-at-document-scope | 123 |
| [contracts/capabilities.json](../contracts/capabilities.json) | current | mapped-at-unit-scope | 277 |
| [contracts/compatibility.json](../contracts/compatibility.json) | current | mapped-at-unit-scope | 641 |
| [contracts/components.json](../contracts/components.json) | current | mapped-at-unit-scope | 1351 |
| [contracts/context-policy.json](../contracts/context-policy.json) | current | mapped-at-unit-scope | 19 |
| [contracts/data-model.json](../contracts/data-model.json) | current | mapped-at-unit-scope | 663 |
| [contracts/decisions.json](../contracts/decisions.json) | current | mapped-at-unit-scope | 601 |
| [contracts/delivery-map.json](../contracts/delivery-map.json) | derived | derived | snapshot |
| [contracts/deployment.json](../contracts/deployment.json) | current | mapped-at-unit-scope | 792 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/Agent-Execution-Platform-Design-Validation.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/Agent-Execution-Platform-Design-Validation.md) | historical | historical | 464 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/Agent-Execution-Platform-Design.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/Agent-Execution-Platform-Design.md) | historical | historical | 337 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/README.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/README.md) | historical | historical | 28 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/README.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/README.md) | historical | historical | 140 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/acceptance.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/acceptance.json) | historical | historical | 3887 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/agent-templates.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/agent-templates.json) | historical | historical | 208 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/administration-and-connections.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/administration-and-connections.md) | historical | historical | 73 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/agent-execution-and-skills.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/agent-execution-and-skills.md) | historical | historical | 171 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/agent-feature-roadmap.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/agent-feature-roadmap.md) | historical | historical | 53 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/agent-resource-management.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/agent-resource-management.md) | historical | historical | 88 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/builtin-specialist-agents.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/builtin-specialist-agents.md) | historical | historical | 62 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/cache-and-redis.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/cache-and-redis.md) | historical | historical | 97 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/capability-registration-and-configuration.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/capability-registration-and-configuration.md) | historical | historical | 68 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/channels-and-public-api.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/channels-and-public-api.md) | historical | historical | 128 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/cloud-workspaces-and-automation.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/cloud-workspaces-and-automation.md) | historical | historical | 100 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/distributed-agent-runs.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/distributed-agent-runs.md) | historical | historical | 31 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/federation-onboarding.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/federation-onboarding.md) | historical | historical | 18 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/git-repositories-and-artifact-registries.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/git-repositories-and-artifact-registries.md) | historical | historical | 52 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/hosted-extensions.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/hosted-extensions.md) | historical | historical | 37 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/human-access-and-federation.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/human-access-and-federation.md) | historical | historical | 76 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/identity-and-access-management.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/identity-and-access-management.md) | historical | historical | 60 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/information-boundaries.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/information-boundaries.md) | historical | historical | 47 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/installation-and-upgrades.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/installation-and-upgrades.md) | historical | historical | 76 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/integrations-and-credentials.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/integrations-and-credentials.md) | historical | historical | 113 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/knowledge-retrieval-and-memory.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/knowledge-retrieval-and-memory.md) | historical | historical | 179 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/model-provider-administration.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/model-provider-administration.md) | historical | historical | 34 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/nebius-workload-identity.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/nebius-workload-identity.md) | historical | historical | 42 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/observability-nebius.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/observability-nebius.md) | historical | historical | 35 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/observability-runbooks.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/observability-runbooks.md) | historical | historical | 47 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/observability.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/observability.md) | historical | historical | 74 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/operations-ha-and-recovery.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/operations-ha-and-recovery.md) | historical | historical | 138 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/packaging-configuration-and-deployment.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/packaging-configuration-and-deployment.md) | historical | historical | 177 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/platform-and-agents.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/platform-and-agents.md) | historical | historical | 60 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/prompt-prefix-caching.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/prompt-prefix-caching.md) | historical | historical | 43 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/public-web-research.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/public-web-research.md) | historical | historical | 36 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/qualification-and-delivery.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/qualification-and-delivery.md) | historical | historical | 146 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/sdk-runtime-integration.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/sdk-runtime-integration.md) | historical | historical | 37 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/security-and-governance.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/security-and-governance.md) | historical | historical | 66 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/task-permissions-and-sandboxing.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/task-permissions-and-sandboxing.md) | historical | historical | 48 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/tenancy-and-projects.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/tenancy-and-projects.md) | historical | historical | 41 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/troubleshooting-method.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/troubleshooting-method.md) | historical | historical | 66 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/web-ui.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/web-ui.md) | historical | historical | 76 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/workflows-and-effects.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/workflows-and-effects.md) | historical | historical | 110 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/workspace-tools-and-sandboxes.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/behavior/workspace-tools-and-sandboxes.md) | historical | historical | 115 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/capabilities.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/capabilities.json) | historical | historical | 277 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/compatibility.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/compatibility.json) | historical | historical | 559 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/components.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/components.json) | historical | historical | 1301 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/context-policy.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/context-policy.json) | historical | historical | 19 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/data-model.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/data-model.json) | historical | historical | 624 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/decisions.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/decisions.json) | historical | historical | 601 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/deployment.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/deployment.json) | historical | historical | 602 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/design-readiness.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/design-readiness.json) | historical | historical | 598 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/distributed-execution.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/distributed-execution.json) | historical | historical | 36 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/extensions.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/extensions.json) | historical | historical | 57 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/administration.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/administration.json) | historical | historical | 780 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/agent-authoring.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/agent-authoring.json) | historical | historical | 3689 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/capabilities.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/capabilities.json) | historical | historical | 1080 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/context.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/context.json) | historical | historical | 1403 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/deployment.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/deployment.json) | historical | historical | 1150 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/distributed.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/distributed.json) | historical | historical | 1086 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/domain.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/domain.json) | historical | historical | 24402 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/human-access.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/human-access.json) | historical | historical | 2387 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/iam.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/iam.json) | historical | historical | 428 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/implementation.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/implementation.json) | historical | historical | 234 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/information-boundaries.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/information-boundaries.json) | historical | historical | 180 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/memory.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/memory.json) | historical | historical | 1088 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/native-delivery.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/native-delivery.json) | historical | historical | 1584 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/packaging.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/packaging.json) | historical | historical | 7533 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/platform.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/platform.json) | historical | historical | 1782 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/prompt-caching.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/prompt-caching.json) | historical | historical | 829 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/public-web.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/public-web.json) | historical | historical | 787 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/resources.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/resources.json) | historical | historical | 1854 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/runtime.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/runtime.json) | historical | historical | 2423 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/task-permissions.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/task-permissions.json) | historical | historical | 651 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/tenancy.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/tenancy.json) | historical | historical | 1339 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/web-ui.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/web-ui.json) | historical | historical | 360 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/workload-identity.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/fixtures/workload-identity.json) | historical | historical | 145 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/human-access.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/human-access.json) | historical | historical | 2396 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/implementation.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/implementation.json) | historical | historical | 1914 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/information-boundaries.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/information-boundaries.json) | historical | historical | 653 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/interactions.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/interactions.json) | historical | historical | 1299 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/native-integrations.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/native-integrations.json) | historical | historical | 211 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/observability.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/observability.json) | historical | historical | 3050 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/openapi.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/openapi.json) | historical | historical | 22748 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/packaging.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/packaging.json) | historical | historical | 1199 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/protocols.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/protocols.json) | historical | historical | 1375 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/administration-and-connections-evidence.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/administration-and-connections-evidence.md) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/aep-platform-2026-11-07.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/aep-platform-2026-11-07.md) | historical | historical | 5 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/agent-authoring-and-safeguards-2026-11-23.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/agent-authoring-and-safeguards-2026-11-23.md) | historical | historical | 11 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/agent-context-management-2026-10-25.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/agent-context-management-2026-10-25.md) | historical | historical | 17 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/agent-features-sdk-2026-10-28.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/agent-features-sdk-2026-10-28.md) | historical | historical | 31 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/agent-resource-safety-2026-11-06.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/agent-resource-safety-2026-11-06.md) | historical | historical | 39 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/builtin-specialist-agents-2026-11-21.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/builtin-specialist-agents-2026-11-21.md) | historical | historical | 23 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/capability-registration-evidence.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/capability-registration-evidence.md) | historical | historical | 10 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/cloud-workspaces-2026-11-20.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/cloud-workspaces-2026-11-20.md) | historical | historical | 42 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/corporate-sso-2026-11-07.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/corporate-sso-2026-11-07.md) | historical | historical | 9 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/distributed-workers-and-extensions-2026-11-06.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/distributed-workers-and-extensions-2026-11-06.md) | historical | historical | 6 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/final-design-evidence-2026-11-08.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/final-design-evidence-2026-11-08.md) | historical | historical | 23 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/git-and-registry-integrations-2026-11-09.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/git-and-registry-integrations-2026-11-09.md) | historical | historical | 19 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/human-access-evidence.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/human-access-evidence.md) | historical | historical | 13 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/iam-rbac-2026-11-07.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/iam-rbac-2026-11-07.md) | historical | historical | 16 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/implementation-readiness-2026-11-16.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/implementation-readiness-2026-11-16.md) | historical | historical | 18 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/knowledge-memory-evidence.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/knowledge-memory-evidence.md) | historical | historical | 19 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/kubernetes-node-placement-2026-10-26.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/kubernetes-node-placement-2026-10-26.md) | historical | historical | 43 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/nebius-workload-identity-2026-11-01.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/nebius-workload-identity-2026-11-01.md) | historical | historical | 13 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/observability-evidence.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/observability-evidence.md) | historical | historical | 18 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/openai-agents-sdk-2026-10-28.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/openai-agents-sdk-2026-10-28.md) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/owned-agent-runtime-2026-10-27.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/owned-agent-runtime-2026-10-27.md) | historical | historical | 20 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/packaging-evidence.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/packaging-evidence.md) | historical | historical | 13 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/project-isolation-and-federation-2026-10-31.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/project-isolation-and-federation-2026-10-31.md) | historical | historical | 6 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/prompt-caching-2026-11-21.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/prompt-caching-2026-11-21.md) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/provider-authentication-2026-11-05.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/provider-authentication-2026-11-05.md) | historical | historical | 14 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/public-web-evidence.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/public-web-evidence.md) | historical | historical | 10 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/task-permissions-evidence.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/task-permissions-evidence.md) | historical | historical | 10 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/troubleshooting-evidence.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/troubleshooting-evidence.md) | historical | historical | 24 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/web-ui-2026-11-13.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/web-ui-2026-11-13.md) | historical | historical | 30 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/workspace-tools-and-boundaries-2026-11-20.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/research/workspace-tools-and-boundaries-2026-11-20.md) | historical | historical | 50 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/agent-authoring-alignment-2026-11-23.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/agent-authoring-alignment-2026-11-23.md) | historical | historical | 18 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/builtin-specialist-agents-2026-11-21.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/builtin-specialist-agents-2026-11-21.md) | historical | historical | 25 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/cloud-workspaces-design-2026-11-20.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/cloud-workspaces-design-2026-11-20.md) | historical | historical | 28 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/distributed-extension-alignment-2026-11-06.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/distributed-extension-alignment-2026-11-06.md) | historical | historical | 14 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/final-design-review-2026-11-08.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/final-design-review-2026-11-08.md) | historical | historical | 21 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/git-build-publication-alignment-2026-11-09.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/git-build-publication-alignment-2026-11-09.md) | historical | historical | 13 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/implementation-readiness-2026-10-30.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/implementation-readiness-2026-10-30.md) | historical | historical | 26 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/implementation-readiness-2026-11-16.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/implementation-readiness-2026-11-16.md) | historical | historical | 22 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/prompt-caching-2026-11-21.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/prompt-caching-2026-11-21.md) | historical | historical | 16 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/web-ui-alignment-2026-11-13.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/web-ui-alignment-2026-11-13.md) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/whole-design-alignment-2026-11-21.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/whole-design-alignment-2026-11-21.md) | historical | historical | 17 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/whole-package-alignment-2026-11-08.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/whole-package-alignment-2026-11-08.md) | historical | historical | 30 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/workspace-tools-and-boundaries-2026-11-20.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/reviews/workspace-tools-and-boundaries-2026-11-20.md) | historical | historical | 30 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/capabilities.schema.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/capabilities.schema.json) | historical | historical | 206 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/deployment-plan.schema.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/deployment-plan.schema.json) | historical | historical | 210 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/deployment.schema.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/deployment.schema.json) | historical | historical | 114 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/domain.schema.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/domain.schema.json) | historical | historical | 19858 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/information-boundaries.schema.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/information-boundaries.schema.json) | historical | historical | 135 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/observability.schema.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/observability.schema.json) | historical | historical | 408 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/packaging.schema.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/packaging.schema.json) | historical | historical | 209 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/role-catalog.schema.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/schemas/role-catalog.schema.json) | historical | historical | 98 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/source-coverage.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/source-coverage.json) | historical | historical | 4688 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/task-permissions.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/task-permissions.json) | historical | historical | 56 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/tenancy.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/tenancy.json) | historical | historical | 95 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/ui/README.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/contracts/ui/README.md) | historical | historical | 61 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/docs/nebius-capacity-planning.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/docs/nebius-capacity-planning.md) | historical | historical | 22 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/README.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/README.md) | historical | historical | 28 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/catalog.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/catalog.json) | historical | historical | 314 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/evals/baselines/manifest.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/evals/baselines/manifest.json) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/evals/troubleshooting-scenarios.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/evals/troubleshooting-scenarios.json) | historical | historical | 496 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-fix/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-fix/SKILL.md) | historical | historical | 18 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-fix/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-fix/agents/openai.yaml) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-fix/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-fix/evals/evals.json) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-fix/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-fix/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-review/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-review/SKILL.md) | historical | historical | 17 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-review/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-review/agents/openai.yaml) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-review/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-review/evals/evals.json) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-review/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-code-review/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-compute-troubleshooting/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-compute-troubleshooting/SKILL.md) | historical | historical | 21 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-compute-troubleshooting/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-compute-troubleshooting/agents/openai.yaml) | historical | historical | 4 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-compute-troubleshooting/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-compute-troubleshooting/evals/evals.json) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-compute-troubleshooting/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-compute-troubleshooting/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-compute-troubleshooting/references/compute.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-compute-troubleshooting/references/compute.md) | historical | historical | 5 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-context-management/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-context-management/SKILL.md) | historical | historical | 10 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-context-management/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-context-management/agents/openai.yaml) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-diagnosis/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-diagnosis/SKILL.md) | historical | historical | 19 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-diagnosis/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-diagnosis/agents/openai.yaml) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-diagnosis/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-diagnosis/evals/evals.json) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-diagnosis/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-diagnosis/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-diagnosis/references/kubernetes.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-diagnosis/references/kubernetes.md) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-diagnosis/references/workload.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-diagnosis/references/workload.md) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-evidence-query/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-evidence-query/SKILL.md) | historical | historical | 22 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-evidence-query/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-evidence-query/agents/openai.yaml) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-evidence-query/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-evidence-query/evals/evals.json) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-evidence-query/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-evidence-query/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-general-troubleshooting/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-general-troubleshooting/SKILL.md) | historical | historical | 21 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-general-troubleshooting/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-general-troubleshooting/agents/openai.yaml) | historical | historical | 4 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-general-troubleshooting/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-general-troubleshooting/evals/evals.json) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-general-troubleshooting/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-general-troubleshooting/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-general-troubleshooting/references/general.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-general-troubleshooting/references/general.md) | historical | historical | 6 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-gpu-performance-troubleshooting/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-gpu-performance-troubleshooting/SKILL.md) | historical | historical | 23 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-gpu-performance-troubleshooting/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-gpu-performance-troubleshooting/agents/openai.yaml) | historical | historical | 4 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-gpu-performance-troubleshooting/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-gpu-performance-troubleshooting/evals/evals.json) | historical | historical | 21 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-gpu-performance-troubleshooting/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-gpu-performance-troubleshooting/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-gpu-performance-troubleshooting/references/gpu.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-gpu-performance-troubleshooting/references/gpu.md) | historical | historical | 8 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-knowledge-research/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-knowledge-research/SKILL.md) | historical | historical | 19 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-knowledge-research/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-knowledge-research/agents/openai.yaml) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-knowledge-research/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-knowledge-research/evals/evals.json) | historical | historical | 100 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-knowledge-research/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-knowledge-research/evals/trigger-prompts.csv) | historical | historical | 12 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-knowledge-research/references/public-web.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-knowledge-research/references/public-web.md) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-network-troubleshooting/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-network-troubleshooting/SKILL.md) | historical | historical | 22 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-network-troubleshooting/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-network-troubleshooting/agents/openai.yaml) | historical | historical | 4 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-network-troubleshooting/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-network-troubleshooting/evals/evals.json) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-network-troubleshooting/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-network-troubleshooting/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-network-troubleshooting/references/network.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-network-troubleshooting/references/network.md) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-orchestration/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-orchestration/SKILL.md) | historical | historical | 23 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-orchestration/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-orchestration/agents/openai.yaml) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-orchestration/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-orchestration/evals/evals.json) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-orchestration/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-orchestration/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-orchestration/references/delegation.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-orchestration/references/delegation.md) | historical | historical | 12 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-repo-map/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-repo-map/SKILL.md) | historical | historical | 16 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-repo-map/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-repo-map/agents/openai.yaml) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-repo-map/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-repo-map/evals/evals.json) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-repo-map/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-repo-map/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-risk-review/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-risk-review/SKILL.md) | historical | historical | 17 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-risk-review/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-risk-review/agents/openai.yaml) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-risk-review/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-risk-review/evals/evals.json) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-risk-review/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-risk-review/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-storage-troubleshooting/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-storage-troubleshooting/SKILL.md) | historical | historical | 22 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-storage-troubleshooting/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-storage-troubleshooting/agents/openai.yaml) | historical | historical | 4 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-storage-troubleshooting/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-storage-troubleshooting/evals/evals.json) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-storage-troubleshooting/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-storage-troubleshooting/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-storage-troubleshooting/references/storage.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-storage-troubleshooting/references/storage.md) | historical | historical | 6 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-test-strategy/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-test-strategy/SKILL.md) | historical | historical | 16 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-test-strategy/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-test-strategy/agents/openai.yaml) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-test-strategy/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-test-strategy/evals/evals.json) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-test-strategy/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-test-strategy/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-triage/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-triage/SKILL.md) | historical | historical | 22 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-triage/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-triage/agents/openai.yaml) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-triage/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-triage/evals/evals.json) | historical | historical | 29 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-triage/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-triage/evals/trigger-prompts.csv) | historical | historical | 8 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-verification/SKILL.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-verification/SKILL.md) | historical | historical | 20 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-verification/agents/openai.yaml](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-verification/agents/openai.yaml) | historical | historical | 3 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-verification/evals/evals.json](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-verification/evals/evals.json) | historical | historical | 15 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-verification/evals/trigger-prompts.csv](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/skills/support-verification/evals/trigger-prompts.csv) | historical | historical | 7 |
| [contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/validation-report.md](../contracts/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/support-agent-skills/validation-report.md) | historical | historical | 28 |
| [contracts/design-extractions/b6ed575d6bf760ccf2f2a54c5ac0dd2ed4a9aedfe71bf9be65acda13a52c756c/manifest.json](../contracts/design-extractions/b6ed575d6bf760ccf2f2a54c5ac0dd2ed4a9aedfe71bf9be65acda13a52c756c/manifest.json) | historical | historical | 67967 |
| [contracts/design-extractions/b6ed575d6bf760ccf2f2a54c5ac0dd2ed4a9aedfe71bf9be65acda13a52c756c/manifest.v2.json](../contracts/design-extractions/b6ed575d6bf760ccf2f2a54c5ac0dd2ed4a9aedfe71bf9be65acda13a52c756c/manifest.v2.json) | historical | historical | 67981 |
| [contracts/design-extractions/b6ed575d6bf760ccf2f2a54c5ac0dd2ed4a9aedfe71bf9be65acda13a52c756c/manifest.v3.json](../contracts/design-extractions/b6ed575d6bf760ccf2f2a54c5ac0dd2ed4a9aedfe71bf9be65acda13a52c756c/manifest.v3.json) | historical | historical | 67981 |
| [contracts/design-extractions/b6ed575d6bf760ccf2f2a54c5ac0dd2ed4a9aedfe71bf9be65acda13a52c756c/source-items.json](../contracts/design-extractions/b6ed575d6bf760ccf2f2a54c5ac0dd2ed4a9aedfe71bf9be65acda13a52c756c/source-items.json) | historical | historical | 23122 |
| [contracts/design-readiness.json](../contracts/design-readiness.json) | current | mapped-at-unit-scope | 745 |
| [contracts/distributed-execution.json](../contracts/distributed-execution.json) | current | mapped-at-unit-scope | 36 |
| [contracts/extensions.json](../contracts/extensions.json) | current | mapped-at-unit-scope | 76 |
| [contracts/fixtures/administration.json](../contracts/fixtures/administration.json) | evidence | mapped-at-unit-scope | 780 |
| [contracts/fixtures/agent-authoring.json](../contracts/fixtures/agent-authoring.json) | evidence | mapped-at-unit-scope | 4540 |
| [contracts/fixtures/alignment.json](../contracts/fixtures/alignment.json) | evidence | mapped-at-unit-scope | 784 |
| [contracts/fixtures/capabilities.json](../contracts/fixtures/capabilities.json) | evidence | mapped-at-unit-scope | 1081 |
| [contracts/fixtures/context.json](../contracts/fixtures/context.json) | evidence | mapped-at-unit-scope | 1403 |
| [contracts/fixtures/deployment.json](../contracts/fixtures/deployment.json) | evidence | mapped-at-unit-scope | 1480 |
| [contracts/fixtures/design-alignment.json](../contracts/fixtures/design-alignment.json) | evidence | mapped-at-unit-scope | 1793 |
| [contracts/fixtures/design-closure.json](../contracts/fixtures/design-closure.json) | evidence | mapped-at-unit-scope | 2846 |
| [contracts/fixtures/distributed.json](../contracts/fixtures/distributed.json) | evidence | mapped-at-unit-scope | 1387 |
| [contracts/fixtures/domain.json](../contracts/fixtures/domain.json) | evidence | mapped-at-unit-scope | 33201 |
| [contracts/fixtures/human-access.json](../contracts/fixtures/human-access.json) | evidence | mapped-at-unit-scope | 2387 |
| [contracts/fixtures/iam.json](../contracts/fixtures/iam.json) | evidence | mapped-at-unit-scope | 428 |
| [contracts/fixtures/implementation.json](../contracts/fixtures/implementation.json) | evidence | mapped-at-unit-scope | 240 |
| [contracts/fixtures/information-boundaries.json](../contracts/fixtures/information-boundaries.json) | evidence | mapped-at-unit-scope | 180 |
| [contracts/fixtures/memory.json](../contracts/fixtures/memory.json) | evidence | mapped-at-unit-scope | 1088 |
| [contracts/fixtures/native-delivery.json](../contracts/fixtures/native-delivery.json) | evidence | mapped-at-unit-scope | 1821 |
| [contracts/fixtures/packaging.json](../contracts/fixtures/packaging.json) | evidence | mapped-at-unit-scope | 7613 |
| [contracts/fixtures/platform.json](../contracts/fixtures/platform.json) | evidence | mapped-at-unit-scope | 3667 |
| [contracts/fixtures/prompt-caching.json](../contracts/fixtures/prompt-caching.json) | evidence | mapped-at-unit-scope | 829 |
| [contracts/fixtures/public-web.json](../contracts/fixtures/public-web.json) | evidence | mapped-at-unit-scope | 792 |
| [contracts/fixtures/resources.json](../contracts/fixtures/resources.json) | evidence | mapped-at-unit-scope | 7281 |
| [contracts/fixtures/runtime.json](../contracts/fixtures/runtime.json) | evidence | mapped-at-unit-scope | 2423 |
| [contracts/fixtures/task-permissions.json](../contracts/fixtures/task-permissions.json) | evidence | mapped-at-unit-scope | 651 |
| [contracts/fixtures/tenancy.json](../contracts/fixtures/tenancy.json) | evidence | mapped-at-unit-scope | 1351 |
| [contracts/fixtures/web-ui.json](../contracts/fixtures/web-ui.json) | evidence | mapped-at-unit-scope | 366 |
| [contracts/fixtures/workload-identity.json](../contracts/fixtures/workload-identity.json) | evidence | mapped-at-unit-scope | 146 |
| [contracts/fixtures/workspace-specification-readiness.json](../contracts/fixtures/workspace-specification-readiness.json) | evidence | mapped-at-unit-scope | 17 |
| [contracts/human-access.json](../contracts/human-access.json) | current | mapped-at-unit-scope | 2674 |
| [contracts/implementation.json](../contracts/implementation.json) | current | mapped-at-document-scope | 2037 |
| [contracts/information-boundaries.json](../contracts/information-boundaries.json) | current | mapped-at-unit-scope | 653 |
| [contracts/interactions.json](../contracts/interactions.json) | current | mapped-at-unit-scope | 1299 |
| [contracts/mandatory-duty-policy.json](../contracts/mandatory-duty-policy.json) | current | mapped-at-unit-scope | 21 |
| [contracts/native-integrations.json](../contracts/native-integrations.json) | current | mapped-at-unit-scope | 252 |
| [contracts/observability.json](../contracts/observability.json) | current | mapped-at-unit-scope | 3050 |
| [contracts/openapi.json](../contracts/openapi.json) | current | mapped-at-unit-scope | 27369 |
| [contracts/packaging.json](../contracts/packaging.json) | current | mapped-at-unit-scope | 1202 |
| [contracts/protocols.json](../contracts/protocols.json) | current | mapped-at-unit-scope | 1601 |
| [contracts/provider-profiles/nebius-capacity-planning.md](../contracts/provider-profiles/nebius-capacity-planning.md) | mixed | mapped-at-unit-scope | 22 |
| [contracts/research/administration-and-connections-evidence.md](../contracts/research/administration-and-connections-evidence.md) | evidence | evidence-only | 7 |
| [contracts/research/aep-platform-2026-11-07.md](../contracts/research/aep-platform-2026-11-07.md) | evidence | evidence-only | 5 |
| [contracts/research/agent-authoring-and-safeguards-2026-11-23.md](../contracts/research/agent-authoring-and-safeguards-2026-11-23.md) | evidence | evidence-only | 11 |
| [contracts/research/agent-context-management-2026-10-25.md](../contracts/research/agent-context-management-2026-10-25.md) | evidence | evidence-only | 17 |
| [contracts/research/agent-features-sdk-2026-10-28.md](../contracts/research/agent-features-sdk-2026-10-28.md) | evidence | evidence-only | 31 |
| [contracts/research/agent-resource-safety-2026-11-06.md](../contracts/research/agent-resource-safety-2026-11-06.md) | evidence | evidence-only | 39 |
| [contracts/research/builtin-specialist-agents-2026-11-21.md](../contracts/research/builtin-specialist-agents-2026-11-21.md) | evidence | evidence-only | 23 |
| [contracts/research/capability-registration-evidence.md](../contracts/research/capability-registration-evidence.md) | evidence | evidence-only | 10 |
| [contracts/research/cloud-workspaces-2026-11-20.md](../contracts/research/cloud-workspaces-2026-11-20.md) | evidence | evidence-only | 42 |
| [contracts/research/corporate-sso-2026-11-07.md](../contracts/research/corporate-sso-2026-11-07.md) | evidence | evidence-only | 9 |
| [contracts/research/design-closure-2026-11-25.md](../contracts/research/design-closure-2026-11-25.md) | evidence | evidence-only | 9 |
| [contracts/research/distributed-workers-and-extensions-2026-11-06.md](../contracts/research/distributed-workers-and-extensions-2026-11-06.md) | evidence | evidence-only | 6 |
| [contracts/research/final-design-evidence-2026-11-08.md](../contracts/research/final-design-evidence-2026-11-08.md) | evidence | evidence-only | 23 |
| [contracts/research/git-and-registry-integrations-2026-11-09.md](../contracts/research/git-and-registry-integrations-2026-11-09.md) | evidence | evidence-only | 19 |
| [contracts/research/human-access-evidence.md](../contracts/research/human-access-evidence.md) | evidence | evidence-only | 13 |
| [contracts/research/iam-rbac-2026-11-07.md](../contracts/research/iam-rbac-2026-11-07.md) | evidence | evidence-only | 16 |
| [contracts/research/implementation-readiness-2026-11-16.md](../contracts/research/implementation-readiness-2026-11-16.md) | evidence | evidence-only | 18 |
| [contracts/research/knowledge-memory-evidence.md](../contracts/research/knowledge-memory-evidence.md) | evidence | evidence-only | 19 |
| [contracts/research/kubernetes-node-placement-2026-10-26.md](../contracts/research/kubernetes-node-placement-2026-10-26.md) | evidence | evidence-only | 43 |
| [contracts/research/nebius-workload-identity-2026-11-01.md](../contracts/research/nebius-workload-identity-2026-11-01.md) | evidence | evidence-only | 13 |
| [contracts/research/observability-evidence.md](../contracts/research/observability-evidence.md) | evidence | evidence-only | 18 |
| [contracts/research/openai-agents-sdk-2026-10-28.md](../contracts/research/openai-agents-sdk-2026-10-28.md) | evidence | evidence-only | 15 |
| [contracts/research/owned-agent-runtime-2026-10-27.md](../contracts/research/owned-agent-runtime-2026-10-27.md) | evidence | evidence-only | 20 |
| [contracts/research/packaging-evidence.md](../contracts/research/packaging-evidence.md) | evidence | evidence-only | 13 |
| [contracts/research/product-installation-2026-12-05.md](../contracts/research/product-installation-2026-12-05.md) | evidence | evidence-only | 7 |
| [contracts/research/project-isolation-and-federation-2026-10-31.md](../contracts/research/project-isolation-and-federation-2026-10-31.md) | evidence | evidence-only | 6 |
| [contracts/research/prompt-caching-2026-11-21.md](../contracts/research/prompt-caching-2026-11-21.md) | evidence | evidence-only | 15 |
| [contracts/research/provider-authentication-2026-11-05.md](../contracts/research/provider-authentication-2026-11-05.md) | evidence | evidence-only | 14 |
| [contracts/research/public-web-evidence.md](../contracts/research/public-web-evidence.md) | evidence | evidence-only | 10 |
| [contracts/research/repository-workspaces-2026-12-05.md](../contracts/research/repository-workspaces-2026-12-05.md) | evidence | evidence-only | 32 |
| [contracts/research/task-permissions-evidence.md](../contracts/research/task-permissions-evidence.md) | evidence | evidence-only | 10 |
| [contracts/research/troubleshooting-evidence.md](../contracts/research/troubleshooting-evidence.md) | evidence | evidence-only | 24 |
| [contracts/research/web-ui-2026-11-13.md](../contracts/research/web-ui-2026-11-13.md) | evidence | evidence-only | 30 |
| [contracts/research/workspace-tools-and-boundaries-2026-11-20.md](../contracts/research/workspace-tools-and-boundaries-2026-11-20.md) | evidence | evidence-only | 50 |
| [contracts/reviews/agent-authoring-alignment-2026-11-23.md](../contracts/reviews/agent-authoring-alignment-2026-11-23.md) | evidence | evidence-only | 18 |
| [contracts/reviews/builtin-specialist-agents-2026-11-21.md](../contracts/reviews/builtin-specialist-agents-2026-11-21.md) | evidence | evidence-only | 25 |
| [contracts/reviews/cloud-workspaces-design-2026-11-20.md](../contracts/reviews/cloud-workspaces-design-2026-11-20.md) | evidence | evidence-only | 28 |
| [contracts/reviews/distributed-extension-alignment-2026-11-06.md](../contracts/reviews/distributed-extension-alignment-2026-11-06.md) | evidence | evidence-only | 14 |
| [contracts/reviews/final-design-review-2026-11-08.md](../contracts/reviews/final-design-review-2026-11-08.md) | evidence | evidence-only | 21 |
| [contracts/reviews/git-build-publication-alignment-2026-11-09.md](../contracts/reviews/git-build-publication-alignment-2026-11-09.md) | evidence | evidence-only | 13 |
| [contracts/reviews/implementation-readiness-2026-10-30.md](../contracts/reviews/implementation-readiness-2026-10-30.md) | evidence | evidence-only | 26 |
| [contracts/reviews/implementation-readiness-2026-11-16.md](../contracts/reviews/implementation-readiness-2026-11-16.md) | evidence | evidence-only | 22 |
| [contracts/reviews/prompt-caching-2026-11-21.md](../contracts/reviews/prompt-caching-2026-11-21.md) | evidence | evidence-only | 16 |
| [contracts/reviews/web-ui-alignment-2026-11-13.md](../contracts/reviews/web-ui-alignment-2026-11-13.md) | evidence | evidence-only | 15 |
| [contracts/reviews/whole-design-alignment-2026-11-21.md](../contracts/reviews/whole-design-alignment-2026-11-21.md) | evidence | evidence-only | 17 |
| [contracts/reviews/whole-package-alignment-2026-11-08.md](../contracts/reviews/whole-package-alignment-2026-11-08.md) | evidence | evidence-only | 30 |
| [contracts/reviews/workspace-tools-and-boundaries-2026-11-20.md](../contracts/reviews/workspace-tools-and-boundaries-2026-11-20.md) | evidence | evidence-only | 30 |
| [contracts/schemas/capabilities.schema.json](../contracts/schemas/capabilities.schema.json) | current | mapped-at-unit-scope | 206 |
| [contracts/schemas/delivery-map.schema.json](../contracts/schemas/delivery-map.schema.json) | derived | derived | 660 |
| [contracts/schemas/deployment-plan.schema.json](../contracts/schemas/deployment-plan.schema.json) | current | mapped-at-unit-scope | 437 |
| [contracts/schemas/deployment.schema.json](../contracts/schemas/deployment.schema.json) | current | mapped-at-unit-scope | 148 |
| [contracts/schemas/domain.schema.json](../contracts/schemas/domain.schema.json) | current | mapped-at-document-scope | 28648 |
| [contracts/schemas/information-boundaries.schema.json](../contracts/schemas/information-boundaries.schema.json) | current | mapped-at-unit-scope | 135 |
| [contracts/schemas/model-catalog-approvals.schema.json](../contracts/schemas/model-catalog-approvals.schema.json) | current | mapped-at-document-scope | 64 |
| [contracts/schemas/model-credential-approvals.schema.json](../contracts/schemas/model-credential-approvals.schema.json) | current | mapped-at-document-scope | 57 |
| [contracts/schemas/observability.schema.json](../contracts/schemas/observability.schema.json) | current | mapped-at-unit-scope | 411 |
| [contracts/schemas/packaging.schema.json](../contracts/schemas/packaging.schema.json) | current | mapped-at-unit-scope | 213 |
| [contracts/schemas/role-catalog.schema.json](../contracts/schemas/role-catalog.schema.json) | current | mapped-at-unit-scope | 98 |
| [contracts/source-coverage.json](../contracts/source-coverage.json) | historical | historical | 4688 |
| [contracts/support-agent-skills/README.md](../contracts/support-agent-skills/README.md) | current | mapped-at-document-scope | 30 |
| [contracts/support-agent-skills/catalog.json](../contracts/support-agent-skills/catalog.json) | current | mapped-at-document-scope | 321 |
| [contracts/support-agent-skills/evals/baselines/manifest.json](../contracts/support-agent-skills/evals/baselines/manifest.json) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/evals/troubleshooting-scenarios.json](../contracts/support-agent-skills/evals/troubleshooting-scenarios.json) | evidence | mapped-at-unit-scope | 496 |
| [contracts/support-agent-skills/skills/support-code-fix/SKILL.md](../contracts/support-agent-skills/skills/support-code-fix/SKILL.md) | current | mapped-at-document-scope | 18 |
| [contracts/support-agent-skills/skills/support-code-fix/agents/openai.yaml](../contracts/support-agent-skills/skills/support-code-fix/agents/openai.yaml) | evidence | evidence-only | 3 |
| [contracts/support-agent-skills/skills/support-code-fix/evals/evals.json](../contracts/support-agent-skills/skills/support-code-fix/evals/evals.json) | evidence | mapped-at-unit-scope | 15 |
| [contracts/support-agent-skills/skills/support-code-fix/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-code-fix/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/skills/support-code-review/SKILL.md](../contracts/support-agent-skills/skills/support-code-review/SKILL.md) | current | mapped-at-document-scope | 17 |
| [contracts/support-agent-skills/skills/support-code-review/agents/openai.yaml](../contracts/support-agent-skills/skills/support-code-review/agents/openai.yaml) | evidence | evidence-only | 3 |
| [contracts/support-agent-skills/skills/support-code-review/evals/evals.json](../contracts/support-agent-skills/skills/support-code-review/evals/evals.json) | evidence | mapped-at-unit-scope | 15 |
| [contracts/support-agent-skills/skills/support-code-review/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-code-review/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/skills/support-compute-troubleshooting/SKILL.md](../contracts/support-agent-skills/skills/support-compute-troubleshooting/SKILL.md) | current | mapped-at-document-scope | 21 |
| [contracts/support-agent-skills/skills/support-compute-troubleshooting/agents/openai.yaml](../contracts/support-agent-skills/skills/support-compute-troubleshooting/agents/openai.yaml) | evidence | evidence-only | 4 |
| [contracts/support-agent-skills/skills/support-compute-troubleshooting/evals/evals.json](../contracts/support-agent-skills/skills/support-compute-troubleshooting/evals/evals.json) | evidence | mapped-at-unit-scope | 15 |
| [contracts/support-agent-skills/skills/support-compute-troubleshooting/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-compute-troubleshooting/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/skills/support-compute-troubleshooting/references/compute.md](../contracts/support-agent-skills/skills/support-compute-troubleshooting/references/compute.md) | current | mapped-at-document-scope | 5 |
| [contracts/support-agent-skills/skills/support-context-management/SKILL.md](../contracts/support-agent-skills/skills/support-context-management/SKILL.md) | current | mapped-at-document-scope | 10 |
| [contracts/support-agent-skills/skills/support-context-management/agents/openai.yaml](../contracts/support-agent-skills/skills/support-context-management/agents/openai.yaml) | evidence | evidence-only | 3 |
| [contracts/support-agent-skills/skills/support-diagnosis/SKILL.md](../contracts/support-agent-skills/skills/support-diagnosis/SKILL.md) | current | mapped-at-document-scope | 19 |
| [contracts/support-agent-skills/skills/support-diagnosis/agents/openai.yaml](../contracts/support-agent-skills/skills/support-diagnosis/agents/openai.yaml) | evidence | evidence-only | 3 |
| [contracts/support-agent-skills/skills/support-diagnosis/evals/evals.json](../contracts/support-agent-skills/skills/support-diagnosis/evals/evals.json) | evidence | mapped-at-unit-scope | 15 |
| [contracts/support-agent-skills/skills/support-diagnosis/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-diagnosis/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/skills/support-diagnosis/references/kubernetes.md](../contracts/support-agent-skills/skills/support-diagnosis/references/kubernetes.md) | current | mapped-at-document-scope | 3 |
| [contracts/support-agent-skills/skills/support-diagnosis/references/workload.md](../contracts/support-agent-skills/skills/support-diagnosis/references/workload.md) | current | mapped-at-document-scope | 3 |
| [contracts/support-agent-skills/skills/support-evidence-query/SKILL.md](../contracts/support-agent-skills/skills/support-evidence-query/SKILL.md) | current | mapped-at-document-scope | 22 |
| [contracts/support-agent-skills/skills/support-evidence-query/agents/openai.yaml](../contracts/support-agent-skills/skills/support-evidence-query/agents/openai.yaml) | evidence | evidence-only | 3 |
| [contracts/support-agent-skills/skills/support-evidence-query/evals/evals.json](../contracts/support-agent-skills/skills/support-evidence-query/evals/evals.json) | evidence | mapped-at-unit-scope | 15 |
| [contracts/support-agent-skills/skills/support-evidence-query/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-evidence-query/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/skills/support-general-troubleshooting/SKILL.md](../contracts/support-agent-skills/skills/support-general-troubleshooting/SKILL.md) | current | mapped-at-document-scope | 21 |
| [contracts/support-agent-skills/skills/support-general-troubleshooting/agents/openai.yaml](../contracts/support-agent-skills/skills/support-general-troubleshooting/agents/openai.yaml) | evidence | evidence-only | 4 |
| [contracts/support-agent-skills/skills/support-general-troubleshooting/evals/evals.json](../contracts/support-agent-skills/skills/support-general-troubleshooting/evals/evals.json) | evidence | mapped-at-unit-scope | 15 |
| [contracts/support-agent-skills/skills/support-general-troubleshooting/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-general-troubleshooting/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/skills/support-general-troubleshooting/references/general.md](../contracts/support-agent-skills/skills/support-general-troubleshooting/references/general.md) | current | mapped-at-document-scope | 6 |
| [contracts/support-agent-skills/skills/support-gpu-performance-troubleshooting/SKILL.md](../contracts/support-agent-skills/skills/support-gpu-performance-troubleshooting/SKILL.md) | current | mapped-at-document-scope | 23 |
| [contracts/support-agent-skills/skills/support-gpu-performance-troubleshooting/agents/openai.yaml](../contracts/support-agent-skills/skills/support-gpu-performance-troubleshooting/agents/openai.yaml) | evidence | evidence-only | 4 |
| [contracts/support-agent-skills/skills/support-gpu-performance-troubleshooting/evals/evals.json](../contracts/support-agent-skills/skills/support-gpu-performance-troubleshooting/evals/evals.json) | evidence | mapped-at-unit-scope | 21 |
| [contracts/support-agent-skills/skills/support-gpu-performance-troubleshooting/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-gpu-performance-troubleshooting/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/skills/support-gpu-performance-troubleshooting/references/gpu.md](../contracts/support-agent-skills/skills/support-gpu-performance-troubleshooting/references/gpu.md) | current | mapped-at-document-scope | 8 |
| [contracts/support-agent-skills/skills/support-knowledge-research/SKILL.md](../contracts/support-agent-skills/skills/support-knowledge-research/SKILL.md) | current | mapped-at-document-scope | 19 |
| [contracts/support-agent-skills/skills/support-knowledge-research/agents/openai.yaml](../contracts/support-agent-skills/skills/support-knowledge-research/agents/openai.yaml) | evidence | evidence-only | 3 |
| [contracts/support-agent-skills/skills/support-knowledge-research/evals/evals.json](../contracts/support-agent-skills/skills/support-knowledge-research/evals/evals.json) | evidence | mapped-at-unit-scope | 100 |
| [contracts/support-agent-skills/skills/support-knowledge-research/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-knowledge-research/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 12 |
| [contracts/support-agent-skills/skills/support-knowledge-research/references/public-web.md](../contracts/support-agent-skills/skills/support-knowledge-research/references/public-web.md) | current | mapped-at-document-scope | 15 |
| [contracts/support-agent-skills/skills/support-network-troubleshooting/SKILL.md](../contracts/support-agent-skills/skills/support-network-troubleshooting/SKILL.md) | current | mapped-at-document-scope | 22 |
| [contracts/support-agent-skills/skills/support-network-troubleshooting/agents/openai.yaml](../contracts/support-agent-skills/skills/support-network-troubleshooting/agents/openai.yaml) | evidence | evidence-only | 4 |
| [contracts/support-agent-skills/skills/support-network-troubleshooting/evals/evals.json](../contracts/support-agent-skills/skills/support-network-troubleshooting/evals/evals.json) | evidence | mapped-at-unit-scope | 15 |
| [contracts/support-agent-skills/skills/support-network-troubleshooting/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-network-troubleshooting/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/skills/support-network-troubleshooting/references/network.md](../contracts/support-agent-skills/skills/support-network-troubleshooting/references/network.md) | current | mapped-at-document-scope | 7 |
| [contracts/support-agent-skills/skills/support-orchestration/SKILL.md](../contracts/support-agent-skills/skills/support-orchestration/SKILL.md) | current | mapped-at-document-scope | 23 |
| [contracts/support-agent-skills/skills/support-orchestration/agents/openai.yaml](../contracts/support-agent-skills/skills/support-orchestration/agents/openai.yaml) | evidence | evidence-only | 3 |
| [contracts/support-agent-skills/skills/support-orchestration/evals/evals.json](../contracts/support-agent-skills/skills/support-orchestration/evals/evals.json) | evidence | mapped-at-unit-scope | 15 |
| [contracts/support-agent-skills/skills/support-orchestration/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-orchestration/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/skills/support-orchestration/references/delegation.md](../contracts/support-agent-skills/skills/support-orchestration/references/delegation.md) | current | mapped-at-document-scope | 12 |
| [contracts/support-agent-skills/skills/support-repo-map/SKILL.md](../contracts/support-agent-skills/skills/support-repo-map/SKILL.md) | current | mapped-at-document-scope | 16 |
| [contracts/support-agent-skills/skills/support-repo-map/agents/openai.yaml](../contracts/support-agent-skills/skills/support-repo-map/agents/openai.yaml) | evidence | evidence-only | 3 |
| [contracts/support-agent-skills/skills/support-repo-map/evals/evals.json](../contracts/support-agent-skills/skills/support-repo-map/evals/evals.json) | evidence | mapped-at-unit-scope | 15 |
| [contracts/support-agent-skills/skills/support-repo-map/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-repo-map/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/skills/support-risk-review/SKILL.md](../contracts/support-agent-skills/skills/support-risk-review/SKILL.md) | current | mapped-at-document-scope | 17 |
| [contracts/support-agent-skills/skills/support-risk-review/agents/openai.yaml](../contracts/support-agent-skills/skills/support-risk-review/agents/openai.yaml) | evidence | evidence-only | 3 |
| [contracts/support-agent-skills/skills/support-risk-review/evals/evals.json](../contracts/support-agent-skills/skills/support-risk-review/evals/evals.json) | evidence | mapped-at-unit-scope | 15 |
| [contracts/support-agent-skills/skills/support-risk-review/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-risk-review/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/skills/support-storage-troubleshooting/SKILL.md](../contracts/support-agent-skills/skills/support-storage-troubleshooting/SKILL.md) | current | mapped-at-document-scope | 22 |
| [contracts/support-agent-skills/skills/support-storage-troubleshooting/agents/openai.yaml](../contracts/support-agent-skills/skills/support-storage-troubleshooting/agents/openai.yaml) | evidence | evidence-only | 4 |
| [contracts/support-agent-skills/skills/support-storage-troubleshooting/evals/evals.json](../contracts/support-agent-skills/skills/support-storage-troubleshooting/evals/evals.json) | evidence | mapped-at-unit-scope | 15 |
| [contracts/support-agent-skills/skills/support-storage-troubleshooting/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-storage-troubleshooting/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/skills/support-storage-troubleshooting/references/storage.md](../contracts/support-agent-skills/skills/support-storage-troubleshooting/references/storage.md) | current | mapped-at-document-scope | 6 |
| [contracts/support-agent-skills/skills/support-test-strategy/SKILL.md](../contracts/support-agent-skills/skills/support-test-strategy/SKILL.md) | current | mapped-at-document-scope | 16 |
| [contracts/support-agent-skills/skills/support-test-strategy/agents/openai.yaml](../contracts/support-agent-skills/skills/support-test-strategy/agents/openai.yaml) | evidence | evidence-only | 3 |
| [contracts/support-agent-skills/skills/support-test-strategy/evals/evals.json](../contracts/support-agent-skills/skills/support-test-strategy/evals/evals.json) | evidence | mapped-at-unit-scope | 15 |
| [contracts/support-agent-skills/skills/support-test-strategy/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-test-strategy/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/skills/support-triage/SKILL.md](../contracts/support-agent-skills/skills/support-triage/SKILL.md) | current | mapped-at-document-scope | 22 |
| [contracts/support-agent-skills/skills/support-triage/agents/openai.yaml](../contracts/support-agent-skills/skills/support-triage/agents/openai.yaml) | evidence | evidence-only | 3 |
| [contracts/support-agent-skills/skills/support-triage/evals/evals.json](../contracts/support-agent-skills/skills/support-triage/evals/evals.json) | evidence | mapped-at-unit-scope | 29 |
| [contracts/support-agent-skills/skills/support-triage/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-triage/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 8 |
| [contracts/support-agent-skills/skills/support-verification/SKILL.md](../contracts/support-agent-skills/skills/support-verification/SKILL.md) | current | mapped-at-document-scope | 20 |
| [contracts/support-agent-skills/skills/support-verification/agents/openai.yaml](../contracts/support-agent-skills/skills/support-verification/agents/openai.yaml) | evidence | evidence-only | 3 |
| [contracts/support-agent-skills/skills/support-verification/evals/evals.json](../contracts/support-agent-skills/skills/support-verification/evals/evals.json) | evidence | mapped-at-unit-scope | 15 |
| [contracts/support-agent-skills/skills/support-verification/evals/trigger-prompts.csv](../contracts/support-agent-skills/skills/support-verification/evals/trigger-prompts.csv) | evidence | mapped-at-unit-scope | 7 |
| [contracts/support-agent-skills/validation-report.md](../contracts/support-agent-skills/validation-report.md) | historical | historical | 28 |
| [contracts/system-design.md](../contracts/system-design.md) | mixed | mapped-at-unit-scope | 334 |
| [contracts/task-permissions.json](../contracts/task-permissions.json) | current | mapped-at-unit-scope | 56 |
| [contracts/tenancy.json](../contracts/tenancy.json) | current | mapped-at-unit-scope | 98 |
| [contracts/ui/README.md](../contracts/ui/README.md) | historical | historical | 61 |
| [design.md](../design.md) | mixed | mapped-at-document-scope | 4503 |
| [development/admission-predicates.md](../development/admission-predicates.md) | mixed | mapped-at-document-scope | 45 |
| [development/agent-activation-invocations.md](../development/agent-activation-invocations.md) | current | mapped-at-document-scope | 68 |
| [development/agent-authoring-options.md](../development/agent-authoring-options.md) | mixed | mapped-at-unit-scope | 22 |
| [development/agent-configuration.md](../development/agent-configuration.md) | mixed | mapped-at-document-scope | 17 |
| [development/agent-drafts.md](../development/agent-drafts.md) | mixed | mapped-at-document-scope | 61 |
| [development/agent-profile-catalog.md](../development/agent-profile-catalog.md) | mixed | mapped-at-unit-scope | 17 |
| [development/agent-runtime-package.md](../development/agent-runtime-package.md) | mixed | mapped-at-unit-scope | 17 |
| [development/agent-tool-setup.md](../development/agent-tool-setup.md) | mixed | mapped-at-document-scope | 20 |
| [development/agent-validation-ui.md](../development/agent-validation-ui.md) | mixed | mapped-at-unit-scope | 8 |
| [development/api-startup.md](../development/api-startup.md) | current | mapped-at-document-scope | 15 |
| [development/application-service-database-binding.md](../development/application-service-database-binding.md) | current | mapped-at-unit-scope | 15 |
| [development/artifact-destination-drafts.md](../development/artifact-destination-drafts.md) | mixed | mapped-at-unit-scope | 19 |
| [development/artifact-destination-review-correspondence.md](../development/artifact-destination-review-correspondence.md) | current | mapped-at-document-scope | 26 |
| [development/authoring-contracts.md](../development/authoring-contracts.md) | mixed | mapped-at-document-scope | 7 |
| [development/browser-session-idle.md](../development/browser-session-idle.md) | mixed | mapped-at-document-scope | 11 |
| [development/budget-allocation-owner.md](../development/budget-allocation-owner.md) | current | mapped-at-unit-scope | 483 |
| [development/budget-conservation.md](../development/budget-conservation.md) | mixed | mapped-at-unit-scope | 13 |
| [development/case-application.md](../development/case-application.md) | mixed | mapped-at-document-scope | 31 |
| [development/case-audiences.md](../development/case-audiences.md) | mixed | mapped-at-unit-scope | 14 |
| [development/case-cancellation.md](../development/case-cancellation.md) | mixed | mapped-at-unit-scope | 15 |
| [development/case-intake-api.md](../development/case-intake-api.md) | mixed | mapped-at-document-scope | 34 |
| [development/case-intake.md](../development/case-intake.md) | mixed | mapped-at-document-scope | 12 |
| [development/case-jira-records.md](../development/case-jira-records.md) | current | mapped-at-document-scope | 55 |
| [development/case-message-authority.md](../development/case-message-authority.md) | mixed | mapped-at-unit-scope | 7 |
| [development/case-projection-reads.md](../development/case-projection-reads.md) | mixed | mapped-at-document-scope | 16 |
| [development/case-registration-fences.md](../development/case-registration-fences.md) | mixed | mapped-at-document-scope | 8 |
| [development/case-service-contracts.md](../development/case-service-contracts.md) | current | mapped-at-document-scope | 63 |
| [development/case-signal-handoffs.md](../development/case-signal-handoffs.md) | mixed | mapped-at-document-scope | 19 |
| [development/case-start-handoffs.md](../development/case-start-handoffs.md) | mixed | mapped-at-document-scope | 16 |
| [development/case-worker-target.md](../development/case-worker-target.md) | mixed | mapped-at-unit-scope | 21 |
| [development/case-worker-verification.md](../development/case-worker-verification.md) | current | mapped-at-document-scope | 48 |
| [development/cloud-workspaces.md](../development/cloud-workspaces.md) | mixed | mapped-at-document-scope | 45 |
| [development/configuration-agent-catalog-sources.md](../development/configuration-agent-catalog-sources.md) | mixed | mapped-at-unit-scope | 26 |
| [development/configuration-budget-accounting.md](../development/configuration-budget-accounting.md) | mixed | mapped-at-unit-scope | 15 |
| [development/configuration-change-drafts.md](../development/configuration-change-drafts.md) | mixed | mapped-at-unit-scope | 18 |
| [development/configuration-change-reviews.md](../development/configuration-change-reviews.md) | mixed | mapped-at-unit-scope | 13 |
| [development/configuration-database.md](../development/configuration-database.md) | mixed | mapped-at-unit-scope | 12 |
| [development/configuration-evidence-retention.md](../development/configuration-evidence-retention.md) | mixed | mapped-at-unit-scope | 9 |
| [development/configuration-import.md](../development/configuration-import.md) | mixed | mapped-at-unit-scope | 22 |
| [development/configuration-provenance.md](../development/configuration-provenance.md) | mixed | mapped-at-document-scope | 24 |
| [development/configuration-publication.md](../development/configuration-publication.md) | mixed | mapped-at-unit-scope | 27 |
| [development/configuration-references.md](../development/configuration-references.md) | mixed | mapped-at-document-scope | 45 |
| [development/configuration-review-evidence.md](../development/configuration-review-evidence.md) | mixed | mapped-at-unit-scope | 11 |
| [development/configuration-review.md](../development/configuration-review.md) | mixed | mapped-at-unit-scope | 24 |
| [development/configuration-runtime-bindings.md](../development/configuration-runtime-bindings.md) | mixed | mapped-at-unit-scope | 8 |
| [development/configuration-source.md](../development/configuration-source.md) | mixed | mapped-at-document-scope | 13 |
| [development/configuration-support-instruction-sources.md](../development/configuration-support-instruction-sources.md) | mixed | mapped-at-unit-scope | 15 |
| [development/configuration-support-role-bindings.md](../development/configuration-support-role-bindings.md) | mixed | mapped-at-unit-scope | 50 |
| [development/configuration-support-skill-archives.md](../development/configuration-support-skill-archives.md) | mixed | mapped-at-document-scope | 22 |
| [development/configuration-support-skill-artifact-references.md](../development/configuration-support-skill-artifact-references.md) | mixed | mapped-at-document-scope | 18 |
| [development/configuration-support-skill-content.md](../development/configuration-support-skill-content.md) | mixed | mapped-at-unit-scope | 24 |
| [development/configuration-support-skill-requirements.md](../development/configuration-support-skill-requirements.md) | mixed | mapped-at-unit-scope | 17 |
| [development/connection-reservations-ui.md](../development/connection-reservations-ui.md) | mixed | mapped-at-unit-scope | 16 |
| [development/connection-review-correspondence.md](../development/connection-review-correspondence.md) | mixed | mapped-at-unit-scope | 15 |
| [development/controlled-model-qualification.md](../development/controlled-model-qualification.md) | mixed | mapped-at-unit-scope | 7 |
| [development/credential-connections.md](../development/credential-connections.md) | mixed | mapped-at-unit-scope | 16 |
| [development/current-configuration-intent.md](../development/current-configuration-intent.md) | mixed | mapped-at-unit-scope | 14 |
| [development/current-native-review.md](../development/current-native-review.md) | mixed | mapped-at-unit-scope | 16 |
| [development/current-status.md](../development/current-status.md) | mixed | mapped-at-document-scope | 202 |
| [development/custom-access-roles.md](../development/custom-access-roles.md) | mixed | mapped-at-unit-scope | 15 |
| [development/delivery-map.md](../development/delivery-map.md) | derived | derived | snapshot |
| [development/deployment-coordination.md](../development/deployment-coordination.md) | mixed | mapped-at-document-scope | 14 |
| [development/deployment-identity.md](../development/deployment-identity.md) | mixed | mapped-at-document-scope | 19 |
| [development/deployment-ownership.md](../development/deployment-ownership.md) | mixed | mapped-at-unit-scope | 20 |
| [development/deployment-selection.md](../development/deployment-selection.md) | mixed | mapped-at-document-scope | 15 |
| [development/deployment-worker-identity.md](../development/deployment-worker-identity.md) | mixed | mapped-at-unit-scope | 11 |
| [development/domain-budget-reservations.md](../development/domain-budget-reservations.md) | mixed | mapped-at-unit-scope | 41 |
| [development/domain-enrollment.md](../development/domain-enrollment.md) | current | mapped-at-unit-scope | 79 |
| [development/domain-installation-custody.md](../development/domain-installation-custody.md) | current | mapped-at-unit-scope | 17 |
| [development/domain-storage.md](../development/domain-storage.md) | mixed | mapped-at-unit-scope | 20 |
| [development/extension-bundle-candidates.md](../development/extension-bundle-candidates.md) | mixed | mapped-at-unit-scope | 19 |
| [development/extension-installation.md](../development/extension-installation.md) | mixed | mapped-at-unit-scope | 51 |
| [development/extension-package-validation.md](../development/extension-package-validation.md) | mixed | mapped-at-document-scope | 17 |
| [development/extension-quarantine.md](../development/extension-quarantine.md) | mixed | mapped-at-document-scope | 28 |
| [development/federation-activation.md](../development/federation-activation.md) | mixed | mapped-at-unit-scope | 21 |
| [development/federation-disablement.md](../development/federation-disablement.md) | mixed | mapped-at-unit-scope | 12 |
| [development/federation-drafts.md](../development/federation-drafts.md) | mixed | mapped-at-document-scope | 26 |
| [development/federation-testing-ui.md](../development/federation-testing-ui.md) | mixed | mapped-at-unit-scope | 16 |
| [development/federation-testing.md](../development/federation-testing.md) | mixed | mapped-at-unit-scope | 15 |
| [development/foundation-apply.md](../development/foundation-apply.md) | mixed | mapped-at-document-scope | 7 |
| [development/foundation-chart.md](../development/foundation-chart.md) | mixed | mapped-at-unit-scope | 12 |
| [development/foundation.md](../development/foundation.md) | mixed | mapped-at-unit-scope | 34 |
| [development/global-budget-content.md](../development/global-budget-content.md) | mixed | mapped-at-unit-scope | 9 |
| [development/human-identity-leases.md](../development/human-identity-leases.md) | current | mapped-at-document-scope | 184 |
| [development/human-permission-catalog.md](../development/human-permission-catalog.md) | mixed | mapped-at-unit-scope | 13 |
| [development/information-boundary-checker.md](../development/information-boundary-checker.md) | mixed | mapped-at-document-scope | 57 |
| [development/installation-database-initialization.md](../development/installation-database-initialization.md) | mixed | mapped-at-unit-scope | 32 |
| [development/installation-denial-reconciliation.md](../development/installation-denial-reconciliation.md) | mixed | mapped-at-unit-scope | 8 |
| [development/installation-intent.md](../development/installation-intent.md) | mixed | mapped-at-document-scope | 31 |
| [development/installation-issuer.md](../development/installation-issuer.md) | mixed | mapped-at-document-scope | 19 |
| [development/installation-journal-initialization.md](../development/installation-journal-initialization.md) | mixed | mapped-at-unit-scope | 21 |
| [development/installation-journal-prefix.md](../development/installation-journal-prefix.md) | mixed | mapped-at-unit-scope | 14 |
| [development/installation-local-key.md](../development/installation-local-key.md) | mixed | mapped-at-unit-scope | 15 |
| [development/installation-local-operators.md](../development/installation-local-operators.md) | mixed | mapped-at-unit-scope | 23 |
| [development/installation-migration-journal.md](../development/installation-migration-journal.md) | mixed | mapped-at-unit-scope | 18 |
| [development/installation-migration-payload.md](../development/installation-migration-payload.md) | mixed | mapped-at-unit-scope | 25 |
| [development/installation-mutation-seal.md](../development/installation-mutation-seal.md) | mixed | mapped-at-unit-scope | 12 |
| [development/installation-observation.md](../development/installation-observation.md) | mixed | mapped-at-unit-scope | 15 |
| [development/installation-observed-denials.md](../development/installation-observed-denials.md) | mixed | mapped-at-unit-scope | 13 |
| [development/installation-originals.md](../development/installation-originals.md) | mixed | mapped-at-unit-scope | 16 |
| [development/installation-preview.md](../development/installation-preview.md) | mixed | mapped-at-unit-scope | 17 |
| [development/installation-runtime-journal.md](../development/installation-runtime-journal.md) | mixed | mapped-at-unit-scope | 21 |
| [development/installation-schema-initialization.md](../development/installation-schema-initialization.md) | mixed | mapped-at-document-scope | 39 |
| [development/installation-sealed-source.md](../development/installation-sealed-source.md) | mixed | mapped-at-unit-scope | 16 |
| [development/installation-target.md](../development/installation-target.md) | mixed | mapped-at-unit-scope | 15 |
| [development/integration-identities-ui.md](../development/integration-identities-ui.md) | mixed | mapped-at-unit-scope | 11 |
| [development/integration-identities.md](../development/integration-identities.md) | mixed | mapped-at-unit-scope | 9 |
| [development/kubernetes-worker-enrollment.md](../development/kubernetes-worker-enrollment.md) | mixed | mapped-at-unit-scope | 22 |
| [development/local-composition.md](../development/local-composition.md) | mixed | mapped-at-document-scope | 21 |
| [development/local-operator-factors.md](../development/local-operator-factors.md) | mixed | mapped-at-unit-scope | 17 |
| [development/local-operators.md](../development/local-operators.md) | mixed | mapped-at-unit-scope | 55 |
| [development/local-upload-scanner.md](../development/local-upload-scanner.md) | mixed | mapped-at-unit-scope | 24 |
| [development/login-historical-qualification.md](../development/login-historical-qualification.md) | mixed | mapped-at-unit-scope | 10 |
| [development/model-catalog-check.md](../development/model-catalog-check.md) | mixed | mapped-at-document-scope | 34 |
| [development/model-configuration-disablement.md](../development/model-configuration-disablement.md) | mixed | mapped-at-unit-scope | 10 |
| [development/model-connection-disablement.md](../development/model-connection-disablement.md) | mixed | mapped-at-document-scope | 15 |
| [development/model-connection-drafts.md](../development/model-connection-drafts.md) | mixed | mapped-at-document-scope | 24 |
| [development/model-consumer-access.md](../development/model-consumer-access.md) | current | mapped-at-document-scope | 80 |
| [development/model-credential-staging.md](../development/model-credential-staging.md) | mixed | mapped-at-document-scope | 21 |
| [development/model-credential-ui.md](../development/model-credential-ui.md) | mixed | mapped-at-document-scope | 17 |
| [development/model-gateway.md](../development/model-gateway.md) | mixed | mapped-at-document-scope | 90 |
| [development/model-qualification-relay.md](../development/model-qualification-relay.md) | mixed | mapped-at-document-scope | 7 |
| [development/model-qualification.md](../development/model-qualification.md) | mixed | mapped-at-unit-scope | 25 |
| [development/namespace-quotas.md](../development/namespace-quotas.md) | mixed | mapped-at-unit-scope | 11 |
| [development/native-connection-review-correspondence.md](../development/native-connection-review-correspondence.md) | mixed | mapped-at-unit-scope | 20 |
| [development/native-profile-disablement.md](../development/native-profile-disablement.md) | mixed | mapped-at-unit-scope | 10 |
| [development/native-profile-drafts-ui.md](../development/native-profile-drafts-ui.md) | mixed | mapped-at-unit-scope | 11 |
| [development/native-profile-drafts.md](../development/native-profile-drafts.md) | mixed | mapped-at-unit-scope | 23 |
| [development/oidc-login.md](../development/oidc-login.md) | mixed | mapped-at-document-scope | 28 |
| [development/oidc-profile.md](../development/oidc-profile.md) | mixed | mapped-at-document-scope | 29 |
| [development/private-workspace-uploads.md](../development/private-workspace-uploads.md) | mixed | mapped-at-document-scope | 24 |
| [development/project-access-ui.md](../development/project-access-ui.md) | mixed | mapped-at-document-scope | 25 |
| [development/project-access.md](../development/project-access.md) | mixed | mapped-at-document-scope | 34 |
| [development/project-configuration-evidence.md](../development/project-configuration-evidence.md) | mixed | mapped-at-unit-scope | 16 |
| [development/project-lifecycle.md](../development/project-lifecycle.md) | mixed | mapped-at-document-scope | 17 |
| [development/project-model-configuration-ui.md](../development/project-model-configuration-ui.md) | mixed | mapped-at-document-scope | 32 |
| [development/project-model-configurations.md](../development/project-model-configurations.md) | mixed | mapped-at-document-scope | 21 |
| [development/project-model-publication.md](../development/project-model-publication.md) | mixed | mapped-at-unit-scope | 37 |
| [development/prompt-cache-contracts.md](../development/prompt-cache-contracts.md) | mixed | mapped-at-document-scope | 58 |
| [development/prompt-cache-validation.md](../development/prompt-cache-validation.md) | mixed | mapped-at-unit-scope | 14 |
| [development/protected-control-originals.md](../development/protected-control-originals.md) | current | mapped-at-document-scope | 86 |
| [development/public-web-admission.md](../development/public-web-admission.md) | mixed | mapped-at-document-scope | 59 |
| [development/release-archives.md](../development/release-archives.md) | mixed | mapped-at-unit-scope | 18 |
| [development/release-artifact-signatures.md](../development/release-artifact-signatures.md) | current | mapped-at-document-scope | 5 |
| [development/release-artifacts.md](../development/release-artifacts.md) | mixed | mapped-at-document-scope | 12 |
| [development/release-chart-dependencies.md](../development/release-chart-dependencies.md) | current | mapped-at-document-scope | 21 |
| [development/release-compatibility.md](../development/release-compatibility.md) | mixed | mapped-at-unit-scope | 16 |
| [development/release-evidence.md](../development/release-evidence.md) | mixed | mapped-at-unit-scope | 7 |
| [development/release-inventory.md](../development/release-inventory.md) | mixed | mapped-at-document-scope | 7 |
| [development/release-manifest-verification.md](../development/release-manifest-verification.md) | mixed | mapped-at-document-scope | 15 |
| [development/repository-binding-drafts.md](../development/repository-binding-drafts.md) | mixed | mapped-at-unit-scope | 17 |
| [development/repository-review-correspondence.md](../development/repository-review-correspondence.md) | mixed | mapped-at-document-scope | 20 |
| [development/resource-measurements.md](../development/resource-measurements.md) | mixed | mapped-at-unit-scope | 14 |
| [development/resource-reservations.md](../development/resource-reservations.md) | mixed | mapped-at-unit-scope | 19 |
| [development/run-control-records.md](../development/run-control-records.md) | current | mapped-at-document-scope | 57 |
| [development/run-owner-records.md](../development/run-owner-records.md) | current | mapped-at-document-scope | 154 |
| [development/runtime-content-templates.md](../development/runtime-content-templates.md) | mixed | mapped-at-unit-scope | 12 |
| [development/session-revocation.md](../development/session-revocation.md) | mixed | mapped-at-unit-scope | 15 |
| [development/specialist-contracts.md](../development/specialist-contracts.md) | mixed | mapped-at-unit-scope | 18 |
| [development/support-tickets-ui.md](../development/support-tickets-ui.md) | mixed | mapped-at-document-scope | 19 |
| [development/task-graphs.md](../development/task-graphs.md) | mixed | mapped-at-document-scope | 19 |
| [development/task-permissions.md](../development/task-permissions.md) | mixed | mapped-at-document-scope | 45 |
| [development/tenancy-isolation.md](../development/tenancy-isolation.md) | mixed | mapped-at-document-scope | 24 |
| [development/tenant-budget-content.md](../development/tenant-budget-content.md) | mixed | mapped-at-unit-scope | 9 |
| [development/tenant-group-commands.md](../development/tenant-group-commands.md) | mixed | mapped-at-unit-scope | 12 |
| [development/tenant-group-membership.md](../development/tenant-group-membership.md) | mixed | mapped-at-document-scope | 16 |
| [development/tenant-membership-ui.md](../development/tenant-membership-ui.md) | mixed | mapped-at-unit-scope | 25 |
| [development/tenant-role-assignments.md](../development/tenant-role-assignments.md) | mixed | mapped-at-unit-scope | 13 |
| [development/user-session-revocation.md](../development/user-session-revocation.md) | mixed | mapped-at-unit-scope | 11 |
| [development/worker-credential-command.md](../development/worker-credential-command.md) | mixed | mapped-at-unit-scope | 15 |
| [development/worker-purpose-credentials.md](../development/worker-purpose-credentials.md) | current | mapped-at-unit-scope | 17 |
| [development/workspace-custody.md](../development/workspace-custody.md) | mixed | mapped-at-unit-scope | 21 |
| [development/workspace-specification-readiness.md](../development/workspace-specification-readiness.md) | mixed | mapped-at-unit-scope | 15 |
| [development/workspace-specifications-ui.md](../development/workspace-specifications-ui.md) | mixed | mapped-at-document-scope | 12 |
| [development/workspace-specifications.md](../development/workspace-specifications.md) | mixed | mapped-at-document-scope | 12 |
| [development/workspace-suspension.md](../development/workspace-suspension.md) | mixed | mapped-at-unit-scope | 20 |
| [implementation-plan.md](../implementation-plan.md) | current | mapped-at-document-scope | 16 |
| [planning/recovered-program.json](../planning/recovered-program.json) | historical | historical | 122429 |
| [reports/design-closure-2026-11-25/closure.md](../reports/design-closure-2026-11-25/closure.md) | evidence | evidence-only | 24 |
| [reports/design-closure-2026-11-25/coverage.json](../reports/design-closure-2026-11-25/coverage.json) | evidence | evidence-only | 824 |
| [reports/design-closure-2026-11-25/provenance.json](../reports/design-closure-2026-11-25/provenance.json) | derived | derived | snapshot |
| [reports/design-closure-2026-11-25/validation.json](../reports/design-closure-2026-11-25/validation.json) | evidence | evidence-only | 197 |
| [reports/design-closure-2026-11-25/validation.md](../reports/design-closure-2026-11-25/validation.md) | evidence | evidence-only | 14 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/design-review.md](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/design-review.md) | historical | historical | 9 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/domains.json](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/domains.json) | historical | historical | 506 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/gaps.md](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/gaps.md) | historical | historical | 20 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) | historical | historical | 5 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json) | historical | historical | 1188 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md) | historical | historical | 6 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/report.md](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/report.md) | historical | historical | 9 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md) | historical | historical | 8 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/review.json](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/review.json) | historical | historical | 75113 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/roadmap.json](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/roadmap.json) | historical | historical | 8779 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/roadmap.md](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/roadmap.md) | historical | historical | 12 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source-inventory.json](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source-inventory.json) | historical | historical | 853 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv) | historical | historical | 4199 |
| [reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/validation.md](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/validation.md) | historical | historical | 8 |
| [requirements.md](../requirements.md) | current | mapped-at-document-scope | 777 |

## Explicit supersessions

- **combined-product-chart**: The explicit product-installation contract supersedes the selected separate first-party chart family. Preserve D-86 as historical context; do not execute both designs.
  Original: `D-86`. Current: `docs/contracts/behavior/product-installation.md`.
- **ticket-reopen-fixture**: The old fixture is removed and the current ticket-only reopen case is an explicit unverified candidate, not proven equivalence.
  Original: `docs/contracts/fixtures/domain.json#/reopen_semantic_fixtures/cases:exhausted-aggregate`. Current: `docs/contracts/fixtures/domain.json#/reopen_semantic_fixtures/cases:exhausted-aggregate-ticket-reopen`.

## Open gaps and next actions

- **historical-definitions** — Original definitions for SLICE-001–005, 009–012 and 020 are unavailable; ten completion records remain.
  Owner: delivery planning. Action: Preserve the records and known IDs; recover authentic definitions if additional evidence appears. Do not pair the ten unmatched checks by ordinal.
  Blocked claim: Byte-exact original 190-slice program and original criterion/dependency ownership for these ten slices.
- **semantic-clause-review** — All 174 targeted documents now have complete reviewed structural-unit routing; 11 routes retain a precise unresolved source/ownership interpretation. Other current documents retain their reviewed document or exact catalog scope.
  Owner: design and implementation reviewers. Action: Resolve the individually identified source conflicts and ownership ambiguities before relying on those specific statements. Preserve current versus historical evidence and do not infer runtime completion.
  Blocked claim: Every source statement has a resolved current interpretation, or routing proves implementation/acceptance.
- **runtime-requalification** — Existing catalog qualification statuses and component trial boundaries remain unchanged.
  Owner: each package qualification owner. Action: Freeze exact source, installed package, target, selected profile, workflow and independent oracle; rerun applicable current acceptance and phase exits.
  Blocked claim: Current full-slice, full-phase, installed, deployed or production acceptance.
- **historical-twelve** — The inherited checkpoint says 12/190; the retained migration contains ten whole-slice records and two additional task admissions, not twelve whole-slice records.
  Owner: delivery evidence reconciliation. Action: Retain 12/190 as unverified historical context; join complete acceptance receipts for SLICE-006 and SLICE-021 before confirming it.
  Blocked claim: Freshly verified 12/190 full-slice completion.
- **component-criterion-joins** — Some native contribution numbers are only semantic candidates; broad Phase-8 groups and three cross-cutting contributions lack exact original criterion joins.
  Owner: delivery planning and component owners. Action: Review component source and scoped evidence against each proposed original criterion; leave many-criterion umbrella slices partial until all obligations pass.
  Blocked claim: One component contribution equals one original slice, or all original criteria are delivered.
- **unallocated-delivered-commit** — Commit b43fe03d5b5415e6ce24171bb04ed14160cfc9c0 is delivered but absent from the 84 native allocation records.
  Owner: delivery evidence reconciliation. Action: Keep it as a separately indexed delivered commit unless an authentic allocation record is found.
  Blocked claim: An invented 85th native contribution or full-slice acceptance record.
- **fixture-reopen-supersession** — The old exhausted-aggregate fixture is absent; exhausted-aggregate-ticket-reopen is a current candidate relation.
  Owner: ASA ticket and AEP admission reviewers. Action: Compare the complete old and current workflow/oracle semantics before accepting equivalence. Preserve the removal and current candidate identity.
  Blocked claim: A name resemblance proves a semantics-preserving replacement or transferred historical acceptance.
- **p31-check-membership** — P-31 has W-01 first ownership and Q-RELEASE coverage but is absent from current completion_checks acceptance_ids.
  Owner: installation contract owner. Action: Review the proposed W-01-C2 relation as current design ownership and amend the canonical contract through its owner if needed.
  Blocked claim: P-31 already has a direct recorded package-check membership.
- **changed-source-applicability** — Current definitions and 23 retained source-only document bindings have changed since original planning.
  Owner: affected design and qualification owners. Action: Use current source bytes, the ten changed acceptance definitions and four changed checks; assess invalidated component evidence before reusing it.
  Blocked claim: Historical source hashes or successful old trials automatically qualify the current contract.
- **unit-7e4cb44f7ea9f048** — docs/contracts/decisions.json: D-86 still labels six separate chart families selected, while current product-installation.md:6-10 and D-54 select their combined-chart successor. Preserve historical identity and route explicit supersession; do not activate both meanings.
  Owner: design and qualification owners for W-01-C-AEP, W-01-C15, W-02-C-AEP, W-02-C1, W-04-C-AEP, W-06-C-AEP, W-06-C-IAM, W-06-C13, W-06-C17, W-08-C-AEP. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-8e3b7bee62247e8e** — docs/contracts/system-design.md: Undifferentiated application/delivery not-started wording must be reconciled with current implemented component evidence and still-incomplete full packages; no automatic delivered or runtime-qualified status follows.
  Owner: design and qualification owners for W-01-C-AEP, W-01-C-CW, W-01-C-GRA, W-01-C-SA, W-01-C-WT, W-01-C1, W-01-C10, W-01-C11, W-01-C12, W-01-C13, W-01-C14, W-01-C141, W-01-C15, W-01-C16, W-01-C2, W-01-C3, W-01-C4, W-01-C5, W-01-C6, W-01-C7, W-01-C8, W-01-C9, W-01-CLOSURE, W-02-C-AEP, W-02-C-CW, W-02-C-SA, W-02-C-WT, W-02-C1, W-02-C10, W-02-C11, W-02-C141, W-02-C2, W-02-C3, W-02-C4, W-02-C5, W-02-C6, W-02-C7, W-02-C8, W-02-C9, W-03-C-CW, W-03-C-SA, W-03-C-WT, W-03-C1, W-03-C2, W-03-C3, W-04-C-AEP, W-04-C-CW, W-04-C-GRA, W-04-C-SA, W-04-C-WT, W-04-C1, W-04-C10, W-04-C11, W-04-C12, W-04-C13, W-04-C14, W-04-C141, W-04-C15, W-04-C16, W-04-C17, W-04-C18, W-04-C19, W-04-C2, W-04-C3, W-04-C4, W-04-C5, W-04-C6, W-04-C7, W-04-C8, W-04-C9, W-04-CLOSURE, W-05-C-CW, W-05-C-SA, W-05-C-WT, W-05-C1, W-05-C2, W-05-C3, W-05-C4, W-05-C5, W-05-CLOSURE, W-06-C-AEP, W-06-C-CW, W-06-C-GRA, W-06-C-IAM, W-06-C-SA, W-06-C-UI, W-06-C-WT, W-06-C1, W-06-C10, W-06-C11, W-06-C12, W-06-C13, W-06-C141, W-06-C15, W-06-C16, W-06-C17, W-06-C18, W-06-C19, W-06-C2, W-06-C20, W-06-C3, W-06-C4, W-06-C5, W-06-C6, W-06-C7, W-06-C8, W-06-C9, W-06-CLOSURE, W-07-C-CW, W-07-C-SA, W-07-C-WT, W-07-C1, W-07-C2, W-08-C-AEP, W-08-C-CW, W-08-C-GRA, W-08-C-SA, W-08-C-WT, W-08-C1, W-08-C10, W-08-C11, W-08-C12, W-08-C13, W-08-C14, W-08-C15, W-08-C2, W-08-C3, W-08-C4, W-08-C5, W-08-C6, W-08-C7, W-08-C8, W-08-C9, W-08-CLOSURE. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-94e44a45df8628cd** — docs/contracts/system-design.md: The application-root-empty statement is stale relative to current implemented sources and development evidence; owner must separate historical status from current product scope.
  Owner: design and qualification owners for W-01-C-AEP, W-01-C10, W-01-C14, W-01-C15, W-01-C2, W-01-C3, W-01-C7, W-01-C8, W-01-C9, W-01-CLOSURE, W-02-C-AEP, W-02-C1, W-02-C3, W-02-C7, W-02-C8, W-03-C3, W-04-C-AEP, W-04-C10, W-04-C11, W-04-C12, W-04-C13, W-04-C8, W-05-C5, W-06-C-AEP, W-06-C-IAM, W-06-C11, W-06-C13, W-06-C17, W-06-C7, W-07-C1, W-07-C2, W-08-C-AEP, W-08-C1, W-08-C3, W-08-C7, W-08-C8, W-08-C9. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-afd1513e76c3c3aa** — docs/contracts/system-design.md: The predecessor chart IDs awaiting materialization statement no longer matches current packaging.json chart:aep closure; owner must reconcile status wording while retaining the selected combined-chart contract.
  Owner: design and qualification owners for W-01-C14, W-01-C2, W-01-C3, W-01-C8, W-01-CLOSURE, W-02-C1, W-02-C2, W-02-C3, W-03-C2, W-04-C2, W-06-C-IAM, W-06-C13, W-07-C1, W-08-C1, W-08-C3, W-08-C8. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-085fbf136558fef0** — docs/contracts/fixtures/domain.json: The retained SourceItem:ec3297cd2a564437fb596ef8 names exhausted-aggregate; no exact semantic equivalence evidence joins that removed case to this current exhausted-aggregate-ticket-reopen case. Current overlay scope is retained, but the old identity and acceptance are not reassigned.
  Owner: design and qualification owners for W-01-C-AEP, W-02-C-AEP, W-02-C1, W-04-C-AEP, W-06-C-AEP, W-08-C-AEP. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-8fb6b1d00bad813b** — docs/contracts/schemas/deployment-plan.schema.json: P-31 retains an explicit installation lifecycle obligation but has no direct completion-check acceptance membership in current implementation.json; check membership is not inferred.
  Owner: design and qualification owners for W-01-C2, W-08-C1. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-e5450a080d131136** — docs/contracts/schemas/deployment-plan.schema.json: DeploymentPlanSchemaDefinition:Instance and DeploymentPlanSchemaProperty:instances have no literal current schema object. Exact semantic replacement/equivalence to ProductRelease/releases is not established by the retained catalog; current release-plan ownership is mapped independently.
  Owner: design and qualification owners for W-01-C2, W-08-C1. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-f81db28b796623e9** — docs/contracts/provider-profiles/nebius-capacity-planning.md: No measured profile or executed100/1000/10000-agent envelope is supplied by this document.
  Owner: design and qualification owners for W-08-C-AEP, W-08-C12, W-08-C13. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-39f0cdfdf04729e3** — docs/contracts/provider-profiles/nebius-capacity-planning.md: Exact measured target/profile trials and numeric resource/capacity evidence remain unavailable in this source.
  Owner: design and qualification owners for W-08-C-AEP, W-08-C12. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-d63bfb32b6d88bbc** — docs/contracts/support-agent-skills/evals/baselines/manifest.json: The referenced shared-diagnosis-0.1.0.zip is absent; its declared SHA256 and 54-file inventory cannot be independently checked from this document set.
  Owner: design and qualification owners for W-06-C3, W-08-C-SA. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-4cc83a77384a46d0** — docs/contracts/support-agent-skills/evals/troubleshooting-scenarios.json: The named baselines/shared-diagnosis-0.1.0.zip is absent from the current document tree; recover and verify its declared hash before comparator execution. No baseline result is present.
  Owner: design and qualification owners for W-06-C3, W-08-C-SA, W-08-C14. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-9bab4157151caf0c** — docs/contracts/support-agent-skills/evals/troubleshooting-scenarios.json: Numeric per-domain quality thresholds and trial counts are not frozen here; establish them before release trials.
  Owner: design and qualification owners for W-06-C3, W-08-C-SA. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-eb3c319ccee8cbd3** — docs/development/agent-authoring-options.md: Startup projection and authenticated candidate checks do not establish current active configuration, grants, availability, reservation or runtime activation.
  Owner: design and qualification owners for W-01-C-AEP, W-01-C14. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-3b30c551c6a3af35** — docs/development/agent-profile-catalog.md: Browsing and local selection do not save/validate/activate agents or close the complete authoring, specialist, accessibility or production journeys.
  Owner: design and qualification owners for W-01-C141. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-3915371cce1a6392** — docs/development/agent-runtime-package.md: Local macOS package/import/lock proof does not establish Linux image equivalence, provider execution, runtime authority or complete configuration closure.
  Owner: design and qualification owners for REQ-026, REQ-031. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-d71b4a4902692601** — docs/development/agent-validation-ui.md: The browser trial lacks a protected candidate; configured success, current provider authority and activation remain unproven.
  Owner: design and qualification owners for W-06-C-AEP. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-b9274c66d4aeb34b** — docs/development/case-audiences.md: The private publisher does not establish protected production invocation, C-10 qualification or live recovery synchronization.
  Owner: design and qualification owners for REQ-008, REQ-015, REQ-027, REQ-037. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-4c18ab58fc05e734** — docs/development/case-cancellation.md: Received cancellation fences do not establish workflow drain, terminal cancellation, investigation cleanup, admitted effects stopping or complete slice acceptance.
  Owner: design and qualification owners for W-06-C1. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-4eae2f545ccb7524** — docs/development/case-message-authority.md: The unmounted reader does not authenticate a worker, settle commands or implement later authenticated message application.
  Owner: design and qualification owners for REQ-008, REQ-014, REQ-015, REQ-027, REQ-037. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-33c904beb73196cb** — docs/development/case-worker-target.md: Pending-process component proof, including declared staging-assisted native Kubernetes execution, does not prove product registry delivery, combined-chart installation, issuer enrollment, Temporal admission or Case application.
  Owner: design and qualification owners for REQ-017, REQ-026, REQ-027, REQ-037. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-4b20331bb9e8b616** — docs/development/configuration-agent-catalog-sources.md: Catalog-source identity does not establish compiled role catalogs, grants, full dependency closure, import/activation or hosted execution.
  Owner: design and qualification owners for REQ-007, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-88fe33ae69ca3d3d** — docs/development/configuration-evidence-retention.md: Historical immutable retention does not publish desired/current state, prove current provider state at commit or qualify import/runtime admission. Project-scoped historical retention in docs/development/project-configuration-evidence.md preserves the same current-authority and provider-qualification limitation.
  Owner: design and qualification owners for REQ-012, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-75d166379a2fbde2** — docs/development/configuration-publication.md: Original installation provenance/current policy producers and genuine executing-gateway publication verification remain unavailable; no positive whole publication or provider inference proof.
  Owner: design and qualification owners for REQ-020, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-53455f06484db322** — docs/development/configuration-review-evidence.md: Sampled GitHub observation does not establish atomic provider state, GitLab approval provenance, deployed provider permissions or current import authority.
  Owner: design and qualification owners for REQ-012, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-1685844891cbd4dc** — docs/development/configuration-review-evidence.md: This block says protected retention implementation remains pending, while configuration-evidence-retention.md describes the implemented M31 retention owner. Preserve this unresolved current-versus-predecessor wording; do not erase either evidence boundary.
  Owner: design and qualification owners for REQ-012, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-86d0d7d24c9e15d4** — docs/development/configuration-review.md: Local loopback/provider-policy observation does not prove deployed Git provider version/permissions, authenticated approval content or later import authority.
  Owner: design and qualification owners for REQ-012, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-65a81ae9e5b60187** — docs/development/configuration-runtime-bindings.md: Authenticated declarations and installed raw-lock identity do not establish OCI payload equivalence, optional dependency closure, Linux execution or runtime grants.
  Owner: design and qualification owners for REQ-026, REQ-031. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-f1d22aa46cc7b159** — docs/development/configuration-support-instruction-sources.md: This owner authenticates selected sources; core policy-to-file mapping, composed catalog admission and mandatory runtime loading/grants remain outside its proof.
  Owner: design and qualification owners for REQ-002, REQ-007, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-d79697bb8827a4b4** — docs/development/configuration-support-role-bindings.md: Local declaration/reference/eligibility proof does not establish core ceilings, composed role_catalog_digest, policy-to-file mapping, current grants or runtime activation.
  Owner: design and qualification owners for REQ-002, REQ-007, REQ-020, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-05642367b1451435** — docs/development/configuration-support-skill-content.md: Curated selected mandatory bytes and exact signed version labels do not qualify runtime loading, grants, activation or behavioral effectiveness.
  Owner: design and qualification owners for REQ-002, REQ-007, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-cdf02b885b96dee3** — docs/development/configuration-support-skill-requirements.md: This owner's dependency/tool declaration joins do not by themselves verify complete archives or runtime admission; later artifact/archive owners remain distinct.
  Owner: design and qualification owners for REQ-002, REQ-007, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-e0f74c39fbc42f18** — docs/development/connection-reservations-ui.md: Local reservation/disconnect UI proof covers inert metadata, not provider ownership, credential enrollment, SMTP delivery, activation or C10.
  Owner: design and qualification owners for REQ-001, REQ-018, REQ-036. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-7e045c5e73c19061** — docs/development/controlled-model-qualification.md: The fixed synthetic target cannot establish real inference, external billing, genuine C10 grants/settlement or qualification publication.
  Owner: design and qualification owners for REQ-020, REQ-026, REQ-031. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-b19ef1e4b3b25135** — docs/development/credential-connections.md: Reserved/disconnected metadata does not qualify provider reachability, credential custody/enrollment or deployed activation.
  Owner: design and qualification owners for REQ-001, REQ-018. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-436c9f8daa84d83a** — docs/development/custom-access-roles.md: Local role/assignment behavior does not establish distributed authorization propagation, production deployment or complete IAM acceptance.
  Owner: design and qualification owners for REQ-015, REQ-036. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-7a3e75d59ed79e8a** — docs/development/deployment-ownership.md: Unmounted bounded Kubernetes observations grant no registration, release authority, current SQL/recovery fence or positive old-writer quiescence.
  Owner: design and qualification owners for REQ-017, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-42d9c8c74d61b59c** — docs/development/deployment-worker-identity.md: Immutable Kubernetes observations and local controlled HTTPS/component evidence do not establish enrollment, current C10 authority, Pod-local key delivery, Temporal or successful Case application.
  Owner: design and qualification owners for REQ-017, REQ-027, REQ-037. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-ac74533dbe7f939c** — docs/development/domain-storage.md: Local PostgreSQL/PgBouncer/S3 fixture conformance does not qualify production transport/HA/restore/CNPG/Kubernetes or independent physical recovery.
  Owner: design and qualification owners for W-01-C5. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-1a87ae20650bd332** — docs/development/extension-bundle-candidates.md: Structural candidate/view membership does not authenticate bundle_digest, selected inventory ownership, current permissions, mandatory active inheritance or dispatch.
  Owner: design and qualification owners for W-01-C15. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-853d7ffe3f011166** — docs/development/extension-installation.md: Instruction-only local qualification/ready_to_activate is not activation, effective-bundle inheritance, trusted runtime consumption or Nebius/storage-TLS qualification.
  Owner: design and qualification owners for W-01-C15. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-ffadca5172fcbfb3** — docs/development/federation-activation.md: Controlled issuer/custody/API/browser evidence does not establish external providers, deployment, certificate trust, upstream rotation, newer source or complete OIDC qualification.
  Owner: design and qualification owners for REQ-014, REQ-015. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-e4be0e642028f78a** — docs/development/federation-disablement.md: Alternate-session local disablement does not prove future provider availability, protected denial replication, production recovery or full OIDC-03.
  Owner: design and qualification owners for REQ-014, REQ-015, REQ-036. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-65850d7c965a56ed** — docs/development/federation-testing-ui.md: Synthetic UI transport checks do not establish actual issuer/browser/deployment qualification; producer/native evidence remains separate.
  Owner: design and qualification owners for REQ-014, REQ-036. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-b459027510cf6625** — docs/development/federation-testing.md: Local controlled TLS/SQL testing does not establish production DNS/provider/profile/RBAC/recovery installation or activation.
  Owner: design and qualification owners for REQ-014, REQ-015. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-90590c69d2e3de6b** — docs/development/foundation-chart.md: Combined-chart values/rendering remain unqualified for image execution, Kubernetes custody, installation, CNI enforcement, recovery and full W01-C2.
  Owner: design and qualification owners for REQ-017, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-38eba1f0166f89b2** — docs/development/foundation.md: Frozen local API/package trials and predecessor chart results do not qualify current combined-source deployment, providers, Kubernetes/HA or full W01-C2.
  Owner: design and qualification owners for REQ-008, REQ-014, REQ-015, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-ce26c66d920c5451** — docs/development/foundation.md: This fourteen-object split-foundation description is predecessor behavior: foundation-chart.md explicitly retires the standalone foundation/worker charts in favor of the combined chart. Do not route it as current combined-chart implementation.
  Owner: design and qualification owners for REQ-017, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-86e92031a01078d8** — docs/development/foundation.md: The 149-case/fourteen-object evidence belongs to the retired predecessor chart, not the current combined product chart.
  Owner: design and qualification owners for REQ-017, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-2b4193050c36bcd9** — docs/development/human-permission-catalog.md: Raw packaged vocabulary identity and original signatures do not prove current database grants, loaded runtime state, configuration admission or activation.
  Owner: design and qualification owners for REQ-015, REQ-026. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-e275cd9fb75d9149** — docs/development/installation-database-initialization.md: Local signed originals/TLS SQL/witness composition does not qualify operational custodian retention, current provider semantics, recovery or complete installation.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-81d6fc67f8319f2b** — docs/development/installation-database-initialization.md: The guide says all 53 application migrations, while extension-installation.md documents forward migrations 54/55 and fresh-schema postconditions 5. Establish the intended predecessor/current source applicability before treating this numeric schema statement as current.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-aba26320dc2503d4** — docs/development/installation-denial-reconciliation.md: Pure supplied-history planning neither authenticates input provenance nor writes restrictions; a quarantined destination owner, atomic application, complete tail, old-writer exclusion and successor handoff remain required.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-f0978707e5e6ad65** — docs/development/installation-journal-prefix.md: A frozen published prefix is not complete source history or an atomic remote-writer fence; recovery requires source cut, denial-tail completeness, exclusion/replay/successor and provider retention qualification.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-6438b0ed441e743b** — docs/development/installation-local-key.md: Original key custody is not enrollment/public login, atomic remote revocation fencing, memory zeroization or cross-cluster recovery authority.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-12cb2adf1fb0c1e8** — docs/development/installation-local-key.md: The current-tense integration paragraph cites fresh-schema postconditions 3, while extension-installation.md describes postconditions 5. Preserve its implemented custody boundary, but resolve the numeric predecessor/current applicability before assigning current full-schema evidence.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-eb05c16b98b9aa99** — docs/development/installation-local-operators.md: Original-bound local operator composition and frozen source/wheel partitions do not qualify public login, runtime authentication, cloud provisioning, independent recovery or complete installation.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-c446fbcd3e2e4ae1** — docs/development/installation-migration-journal.md: Exact original-bound attachment/freeze does not establish complete history, remote writer exclusion, provider conditional-write/IAM qualification or recovery admission.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-daf4dfc12180d3ce** — docs/development/installation-migration-payload.md: Authenticated ordinary-wheel migration description grants no SQL authority; actual schema execution, provider installation and FEAT-017/S024 acceptance remain separate.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-7c862970ca2ecdc8** — docs/development/installation-migration-payload.md: The guide declares application versions 1–53 in current tense; extension-installation.md describes subsequent migrations 54/55. Determine predecessor applicability versus a stale inventory statement without changing historical proof.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-0a0e751ac3f91be6** — docs/development/installation-journal-initialization.md: Local producer/consumer trials do not qualify live Kubernetes, custodian authority, independent retention, abrupt-crash recovery or complete installation.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-761beea18ecab952** — docs/development/installation-mutation-seal.md: A seal fences future local persisted writes only; source uniqueness, remote writers, complete drain/replay, successor handoff and recovery opening require separate proof.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-6aea1695a8f21276** — docs/development/installation-observation.md: The observer takes locks and creates local verification work; it is not non-intervening during contention and grants no enrollment, recovery or live-cluster qualification.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-45bdd8cf4da8c0c4** — docs/development/installation-observed-denials.md: The report is not a transferable replay credential; source uniqueness/tail completeness, old-writer exclusion, persistent application, destination admission and successor opening remain required.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-df76de72ec583555** — docs/development/installation-originals.md: Synthetic signed originals and local TLS repository trials do not qualify a hosted repository, current trust-policy approval, release execution or whole installation.
  Owner: design and qualification owners for W-01-C2, W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-22648fdfdf56f6c0** — docs/development/installation-preview.md: Local Helm rendering is not server-side validation, reuse/ownership proof, phase-handler execution, apply or complete SLICE-008 acceptance.
  Owner: design and qualification owners for W-01-C2. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-50cc3d37bcfc48db** — docs/development/installation-runtime-journal.md: An externally verified pending write stays pending; complete source lineage, deny-only replay, successor recovery and provider durability remain independently unqualified.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-7ce92bf5734a1b96** — docs/development/installation-sealed-source.md: Matching the sealed database and journal does not prove physical-source uniqueness across restore/cloning, complete original lineage or recovery authority.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-0a031b0597c6f5b6** — docs/development/installation-target.md: UID matches are neither physical-cluster uniqueness nor an atomic cross-object snapshot; bootstrap, original witnesses and complete installation remain separate.
  Owner: design and qualification owners for W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-9aabd6e387832259** — docs/development/integration-identities-ui.md: The recorded local browser trial uses controlled issuer/static assets and broad prerequisites; provider identity, enrollment, activation and complete IAM/UI acceptance remain open.
  Owner: design and qualification owners for W-06-C-IAM, W-06-C-UI. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-d01e8b6fd6b7a234** — docs/development/integration-identities.md: Declaration persistence does not verify external ownership, provider permissions or credentials and grants no connection, enrollment or activation authority.
  Owner: design and qualification owners for W-06-C-IAM. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-966b419692807d76** — docs/development/kubernetes-worker-enrollment.md: Controlled TLS/WSS proof does not qualify actual Pod-only key custody, external issuer, registrar composition, queue admission or positive Case SQL authority.
  Owner: design and qualification owners for W-02-C-AEP. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-127d9a0a9a50e431** — docs/development/local-operator-factors.md: Primitive crypto tests do not establish authenticator interoperability, atomic consumption, trusted ingress, local login, current authority or independent recovery.
  Owner: design and qualification owners for W-01-C6. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-e64a330a0d048bc6** — docs/development/local-operators.md: Private sessions are not public administrators; public login, complete independent denial tail, original-source uniqueness and recovery reopening remain closed.
  Owner: design and qualification owners for W-01-C6, W-02-C3. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-07a9e165bf603e47** — docs/development/local-upload-scanner.md: UTF-8 admission is not malware classification; local container proof does not qualify complete HTTP/DB/object-store upload, deployed isolation or general containment.
  Owner: design and qualification owners for W-01-C-CW, W-04-C18. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-96916ad7bd7f2831** — docs/development/login-historical-qualification.md: This binds one historical producer to specified dependency/interpreter inputs; it neither amends old results nor proves a fresh full login/deployment acceptance run.
  Owner: design and qualification owners for W-01-C11. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-508dd84e05cf81de** — docs/development/model-configuration-disablement.md: Only inert candidates are supported; actual dispatch-time active-model fencing, provider behavior, recovery and deployment remain open.
  Owner: design and qualification owners for W-06-C-AEP, W-06-C-IAM. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-78200abd6829267f** — docs/development/model-qualification.md: The guide explicitly says candidate native tests have not run; actual C10/TLS execution, duplicate handoff, cancellation and complete publication require separate trials.
  Owner: design and qualification owners for W-06-C-IAM. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-06b731ccc2eba400** — docs/development/namespace-quotas.md: Rendered quota objects and synthetic allocations do not prove node capacity, admission enforcement, dynamic project quotas or measured headroom.
  Owner: design and qualification owners for W-01-C14. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-0108ad8f5f6e0653** — docs/development/native-profile-disablement.md: Local SQL/API/browser results do not prove active dispatch cancellation, provider credentials, activation, deployment or complete native-service acceptance.
  Owner: design and qualification owners for W-01-C-GRA, W-06-C-IAM. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-4118348bd3580e07** — docs/development/native-profile-drafts-ui.md: The ordinary browser trial proves only its declared inert create/revise/connection flow; negative provider, credential, activation and deployment qualification remain separate.
  Owner: design and qualification owners for W-01-C-GRA, W-06-C-UI. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-22c211ff3a5024b5** — docs/development/native-profile-drafts.md: Draft declaration checks are only part of GRA-01/SLICE-016; allowlists, current resource authority, adapter ceilings and provider activation remain unqualified. Project-scoped historical retention in docs/development/project-configuration-evidence.md preserves the same current-authority and provider-qualification limitation.
  Owner: design and qualification owners for W-01-C-GRA. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-30a1136d2d0ea3ea** — docs/development/project-model-publication.md: Supplied qualification bytes or hashes grant no authority; real immutable readers, current final-commit checks, whole-publication verification and gateway activation remain required.
  Owner: design and qualification owners for W-01-C2, W-06-C-IAM. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-51006f5f56f2451f** — docs/development/prompt-cache-validation.md: Driver regression seams are not real signature or complete conformance proof; changed source/dependency pins require reviewed current trials without rewriting historical inventories.
  Owner: design and qualification owners for W-01-C16, W-01-C2. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-3a2c5400e9d73264** — docs/development/release-archives.md: File presence and signed local bytes do not verify nested chart dependencies, rendering, image layers, evidence issuers, installation or runtime readiness.
  Owner: design and qualification owners for W-01-C2. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-c1452d5109d16db6** — docs/development/release-compatibility.md: Declared gate outcomes and opaque evidence are not actual qualification, issuer authenticity, current policy, upgrade eligibility or rollback safety.
  Owner: design and qualification owners for W-01-C2, W-02-C3, W-08-C1. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-1666aef2b38b394a** — docs/development/release-evidence.md: Evidence remains opaque: issuer authenticity, report conclusions, vulnerability/license policy and runtime qualification are not established by byte closure.
  Owner: design and qualification owners for W-01-C2. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-d447ec359ebff1d9** — docs/development/resource-measurements.md: Temporary files and local child faults do not prove real cgroup provenance, complete ancestor limits, Linux enforcement, workload containment or reservation release.
  Owner: design and qualification owners for W-01-C14, W-04-C18. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-aabc5de78768f8a2** — docs/development/resource-reservations.md: Synthetic allocations and quiescence facts do not prove protected production issuance, Run admission, actual resource cleanup or measured 100 MiB response reserve.
  Owner: design and qualification owners for W-02-C9. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-d9a2b16c12fe2ad5** — docs/development/runtime-content-templates.md: No admitted Pod or shipped coordinator entrypoint is established; C-20 execution binding/service account, actual image/runtime controls and measured capacity remain required.
  Owner: design and qualification owners for W-01-C14. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-19ccacc7a43b8802** — docs/development/session-revocation.md: Local HTTPS/PostgreSQL order and expiry tests do not complete upstream disable propagation, provider-outage behavior, identity-provider or deployment qualification.
  Owner: design and qualification owners for W-02-C6, W-06-C10. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-8ead3dd1f6f218e5** — docs/development/specialist-contracts.md: Retained contract/artifact results predate later sources; no provider execution, authenticated model grant, delegation, full activation or production qualification follows.
  Owner: design and qualification owners for W-01-C-SA. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-d1e0f4cdb10089ce** — docs/development/tenant-budget-content.md: Content conservation is not current tenant/window authority, global pool continuity, deployed accounting, import, activation or Run admission.
  Owner: design and qualification owners for W-01-C1. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-bf87581fe8d0c516** — docs/development/tenant-group-commands.md: Scoped API/SQL proof does not establish browser, bootstrap, distributed denial delivery, role lifecycle, deletion or whole-IAM qualification.
  Owner: design and qualification owners for W-01-C6, W-06-C-IAM. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-b1eb54e2c4043273** — docs/development/tenant-membership-ui.md: The combined browser proof is local single-project with a broad administrator; minimum roles, second-project isolation, last-admin protection, SSO and deployment remain open.
  Owner: design and qualification owners for W-06-C-IAM, W-06-C-UI. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-7160b6a843646af8** — docs/development/tenant-role-assignments.md: These local backend checks do not prove browser journeys, restore replay, distributed delivery, deployment or complete IAM; custom-role/deletion owners are separate.
  Owner: design and qualification owners for W-01-C6, W-06-C-IAM. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-b1dc73414a6fa9ed** — docs/development/user-session-revocation.md: Upstream IdP logout, user-directory UI, Slack consistency, distributed interruption and restore enforcement remain open; no full S033/IAM-11/IAM-19 credit.
  Owner: design and qualification owners for W-02-C6, W-06-C-IAM. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-700c0a4f07aa3804** — docs/development/worker-credential-command.md: Host-path/UID substitution in subprocess controls proves a local component only, not actual Pod custody, external issuer, WSS delivery, registry or Case authority.
  Owner: design and qualification owners for W-02-C-AEP. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-d8d611e4ef1ef11a** — docs/development/workspace-custody.md: Controlled wire/MinIO proof and fixture admin credentials do not qualify deployment IAM/provider durability, scanner isolation or complete authenticated workspace publication.
  Owner: design and qualification owners for W-01-C-CW, W-04-C18. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-3e893a0610995c18** — docs/development/workspace-specification-readiness.md: Semantic review records are not independent test or execution authority; native component workflows do not establish browser, deployment, Run steering or implementation delivery.
  Owner: design and qualification owners for W-01-C-CW. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.
- **unit-c027a5020fa550bf** — docs/development/workspace-suspension.md: General Run/lease quiescence, shared workspaces, restore/archive/deletion and deployment remain open; eligibility-clock fixtures do not prove elapsed retention.
  Owner: design and qualification owners for W-01-C-CW, W-06-C-CW. Action: Resolve this specific source/evidence limitation at the declared owner; retain original revisions and failed trials, then rerun affected checks before claiming acceptance.
  Blocked claim: The unresolved relation or evidence described above is current, equivalent or independently qualified.

## Maintaining the map

Review changed source intent and clause ownership before refreshing bindings. Preserve historical identities
and evidence revisions; record refinements as current overlays or explicit supersessions. Recompute current
catalogs, document/unit bindings and this human view with the functions in `delivery_coverage.py`.
Publish canonical requirement/design changes through their existing owner, then refresh provenance and run
`make check-design`. Validation rejects omitted files/identities, changed definitions and overstated summary
claims. Passing the accounting check with open gaps is not a claim of semantic or product completion.
