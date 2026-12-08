# BridgeLink ERP — Development Plan (Approved)

**Client:** Apicon  **Source of truth:** [`docs/srs/BuildSmart-ERP-SRS.pdf`](srs/BuildSmart-ERP-SRS.pdf) (product renamed BuildSmart → **BridgeLink** on 2026-12-06) (SRS v1.1, 6 Dec 2026)
**Plan status:** Approved by client on 2026-12-06. Every phase follows this plan + SRS. Changes are recorded in §11 (Change log).

---

## 1. Scope summary (126 features)

| Module | IDs | Count | Phase |
|---|---|---|---|
| Procurement & Stores | PR-01 → PR-21 | 21 | B |
| Vendor Management | VN-01 → VN-06 | 6 | B |
| Projects, Planning & Estimation | PL-01 → PL-12 | 12 | C |
| Work Progress & Contractor | WK-01 → WK-10 | 10 | C |
| Issue / Snag | SN-01 → SN-03 | 3 | C |
| QC & Inspection | QC-01 → QC-04 | 4 | C |
| Sales & Client Billing | SL-01 → SL-07 | 7 | C |
| HRMS, Tenant & Parking | HR-01 → HR-18 | 18 | D |
| Tally Export | TL-01 | 1 | E |
| Mobile App (Android, iOS later) | MB-01 → MB-08 | 8 | B–D |
| Labour Management | LB-01 → LB-07 | 7 | D |
| Asset Management | AS-01 → AS-06 | 6 | D |
| Plant & Machinery | MC-01 → MC-10 | 10 | D |
| In-house Accounting | AC-01 → AC-13 | 13 | E |

Cross-cutting contracts (SRS pp. 3–14): ORG-01..04, QR-01..07, AUTO-01..05, AI-01..06, WF-01..04, DATA-01..07, API-01..04, UI-01..02, RBAC-01..03 + 38 roles, UX-03..05, QA-01..04, E2E-01..08, NFR-01..05.

## 2. Technology stack

| Layer | Choice |
|---|---|
| Backend | Django 5 + Django REST Framework, Python 3.12 (Docker) |
| Database | PostgreSQL 16 (exclusion constraints for overlaps, fixed decimals) |
| Async | Redis + Celery + celery-beat (reports, exports, OCR, escalation, outbox) |
| API contract | drf-spectacular OpenAPI 3; regression-checked in CI |
| Object storage | MinIO locally, S3-compatible in prod; private buckets, signed URLs |
| Web ERP | React 18 + TypeScript + Vite, Ant Design 5 (custom Apicon theme), TanStack Query, React Router, Orval (typed client from OpenAPI), i18next (hi/en), ECharts, Gantt component |
| Android | Kotlin + Jetpack Compose (Material 3), Hilt, Retrofit/OkHttp, Room + SQLCipher, WorkManager, CameraX, ML Kit (QR + on-device OCR), verified App Links. minSdk 26 |
| AI assistant | Provider-neutral gateway in Django (`assistant` app); default Claude; tools call scoped ERP services only |
| Dev/CI | Docker Compose, GitHub Actions, pytest, Vitest, Playwright, JUnit/Compose UI tests |

## 3. Brand theme (from apicon.in + Apicon logo)

| Token | Hex | Usage |
|---|---|---|
| `primary` | `#465AA3` | Buttons, links, active states (apicon.in `--theme-color`) |
| `ink` | `#0E121D` | Headings, sidebar background (apicon.in `--title-color`) |
| `dark` | `#080E1C` | Auth hero panel (apicon.in `--black-color2`) |
| `body` | `#4D5765` | Body text (apicon.in `--body-color`) |
| `accent` | `#FFB539` | Highlights, active-menu marker (apicon.in `--yellow-color`) |
| `success` | `#367A3F` | Approved/Posted (logo green) |
| `danger` | `#DC3545` | Reject, overdue, errors |
| `surface` / `border` | `#F3F4F6` / `#E9EDF5` | Page background, dividers |

Font: **Poppins** (self-hosted via @fontsource). Auth hero image: Apicon's Chikhaldara suspension bridge (from apicon.in). Logo: `docs/apicon-logo.png`.

## 4. Repository layout

```
/ (repo root)
├── backend/            Django project
│   ├── config/         settings, urls, celery
│   ├── core/           org/entity/project/site, envelope base model, numbering, audit, outbox, idempotency
│   ├── iam/            users, roles (38 templates), assignments, delegation, RBAC resolver, field masking
│   ├── workflow/       approval templates, stages, transitions, inbox, SLA/escalation
│   ├── files/          uploads, versions, scoped download, OCR jobs
│   ├── qr/             aliases, routing profiles, scan audit, action map
│   ├── masters/        items, UOM, conversions, warehouses/bins, cost codes
│   ├── reports/        report jobs and exports
│   ├── procurement/ vendors/ inventory/
│   ├── projects/ contracts/ quality/ snags/
│   ├── sales/ hr/ payroll/ property/
│   ├── labour/ assets/ plant/
│   ├── accounting/ tally/
│   └── assistant/
├── web/                React + TS ERP
├── android/            Kotlin/Compose app
├── docs/               this plan, SRS, feature-coverage, ADRs, UAT scripts
└── docker-compose.yml
```

## 5. Core architecture rules (apply to every module)

1. **Envelope (DATA-01):** UUID id, org, entity, optional project/site, `document_no`, `status`, integer `version`, created/updated at/by, `effective_date`, `supersedes_id`. Money/qty = `Decimal` with UOM/currency.
2. **RBAC (RBAC-02):** entity match → record/party/assignment visibility → role action grant → workflow stage/named reviewer → threshold & separation of duties → field masking. One resolver for API, reports, exports, attachments. Never trust client-supplied role/scope/amount.
3. **Workflow (WF-01/02):** Draft → Submitted → In Review → Approved → Executed/Posted → Closed; Returned / Rejected / Delegated. Versioned templates, route materialised at submit, self-approval blocked where configured, note required on return/reject/override/reversal.
4. **Safe writes (WF-03):** `expectedVersion` on every mutation (409 `STALE_VERSION`); `Idempotency-Key` on creates (same key + same payload → same record; changed payload → 409). Domain change + audit + outbox in one transaction.
5. **Stock:** on-hand derived only from posted stock events; reservations and in-transit separate.
6. **Accounting:** unique `source_event_id` → one balanced journal. Corrections by reversal only.
7. **Numbering (AUTO-04):** server-side after validation, per entity/doc type/FY; voided numbers never reused.
8. **API (API-01):** `/api/v1`, cursor lists `{items, nextCursor}`, errors `{code, message, fieldErrors, traceId, retryable}`, responses include `permissions` and `permittedTransitions`. 401/403/404/409/422/429 per SRS.
9. **Timestamps:** stored UTC, displayed Asia/Kolkata (WF-04).
10. **No duplicate copies:** Android and web use the same API and records (QA-04).

## 6. Phases and exit criteria

**Current delivery priority (client update, 6 Dec 2026): finish web Phase A first, especially Settings, Organisation, Users and Roles; web ERP before Android.** Android work is deferred until the ERP workflows are complete; the existing Android shell is preserved as a prototype and its UI will be redesigned before further mobile delivery. Web phases may proceed after their web/backend foundation gates pass; deferred Android gates remain open and do not block ERP development. This changes delivery order, not SRS scope.


### Phase A — Foundation
Org/entity/project/site; users, 38 role templates, dated assignments, delegation, MFA hook; workflow engine; audit/outbox/idempotency/numbering; file service; QR `/q/{code}` + resume + site picker + role shortcuts; masters (item, UOM, warehouse/bin, WBS skeleton, CoA skeleton); web shell (login, context switcher, dashboard, inbox, generic list/detail/history, theme); Android shell (login, QR scan, action picker, encrypted offline queue, sync screen).
**Exit:** cross-project access tests, resumable QR actions, attachment upload, duplicate-safe writes, seeded field roles.

### Phase B — Procurement, Vendor, Stores
PR-01..21, VN-01..06, GRN OCR, QC quarantine, 3-way match, AP source events; Android MB-01, MB-03.
**Exit:** all PR/VN acceptance cases; E2E-01 through verified invoice settlement.

### Phase C — Projects, Contracts, QC/Snag, Sales
PL-01..12 (incl. Gantt), WK-01..10, SN-01..03, QC-01..04, SL-01..07; Android MB-02, MB-04, MB-05, MB-07, MB-08.
**Exit:** E2E-02/03, baseline versioning, dual-billing protection, mobile pre/post-sales.

### Phase D — HR, Labour, Tenant/Parking, Asset, Plant
HR-01..18, LB-01..07, AS-01..06, MC-01..10; Android MB-06 + operator flows.
**Exit:** E2E-04/05/06, all mobile source flows, sensitive-field access tests.

### Phase E — Accounting & Tally
AC-01..13, TL-01, statutory working schedules (config-driven, nothing hardcoded).
**Exit:** E2E-07/08, verified parallel financial run.

### Phase F — Assistant & hardening
Embedded assistant (web + Android) with tools from AI-03, Hindi/Hinglish, AI-06 UAT prompts, NFR-01 perf, backup/restore drill. iOS and ChatGPT plugin only after client confirmation.

## 7. Definition of Done (per feature)
Each feature ID is Done only when `docs/feature-coverage.md` lists: UI route(s), API, role grant, state change, side effect, failure codes, **passing test name**. Tests cover the acceptance clause plus zero/invalid input, out-of-scope principal, stale version, duplicate operation, self-approval and over-threshold (QA-01).

## 8. Testing & CI
pytest (domain + API), Vitest + Playwright (web journeys at 360/768/1440 px), JUnit + Compose UI (offline, retry, app-kill). CI: migrations, seed, OpenAPI diff, smoke tests.

## 9. Working defaults for client decisions (SRS p. 52)

| ID | Default used until client says otherwise |
|---|---|
| D-01 | One company-wide QR; user picks authorised site; location denial → supervisor exception |
| D-02 | Weighted-average valuation; GRN accrual OFF (AP on invoice); tolerances configurable (default 0%) |
| D-03 | Demo seed: 1 org, 2 legal entities, 3 projects; Indian FY numbering `PREFIX/ENT/FY/#####` |
| D-04 | GST/PF as working schedules; rates & Tally template via config |
| D-05 | Tenant/parking rules per SRS minimum; contractor wage responsibility configurable |
| D-06 | Android minSdk 26; email/mobile + password login (OTP/SSO later); AI provider = Claude via gateway |
| D-07 | Synthetic seed data until client provides masters |

## 10. Environment prerequisites
- Docker (present) — runs Postgres, Redis, MinIO, backend (Python 3.12).
- Node.js 20+ for web (`brew install node`).
- Android Studio (JDK 17 + SDK) for the app.

## 11. Change log
| Date | Change |
|---|---|
| 2026-12-06 | Plan approved; Phase A started. |
| 2026-12-06 | PR-01 Material Request built in Phase A as the reference slice (SRS QA-02 sample flow); stock reservation/issue completes in Phase B. |
| 2026-12-06 | MinIO image unavailable from registry; dev uses local disk storage (`S3_ENDPOINT` empty). S3/MinIO config retained for prod. |
| 2026-12-06 | Node 26 used (Node 20 disabled in Homebrew). |
| 2026-12-06 | Product renamed BuildSmart → **BridgeLink** (client request). Internal DB/user names left as `buildsmart` to keep local data. |
| 2026-12-06 | Auth: email + password → 6-digit email OTP (2-step), forgot/reset via OTP, logout with token blacklist. SMTP via Apicon mail server (credentials in gitignored backend/.env). |
| 2026-12-06 | UI theme switched to apicon.in palette and Poppins font. |
| 2026-12-06 | Login offers Password or Email-OTP. Password sign-in asks for OTP only on risk: unknown/expired device (30-day trust after OTP), ≥3 failed attempts in 15 min, or missing device id. |
| 2026-12-06 | Added `SUPER_ADMIN` role (client request, beyond SRS's 38): union of all grants, rebuilt by `seed_demo`; SoD/self-approval rules still apply. User `superadmin` (email noreply@apicon.in). |
| 2026-12-06 | Login is identifier-first: email → password (default) with “Sign in with email code” as the alternative; Password/OTP toggle removed. |
| 2026-12-06 | Sign-in session = one 9-hour shift (hard end; refresh cannot extend it). "Keep me signed in" = 7 days. Configurable via `SESSION_HOURS` / `REMEMBER_DAYS`. |
| 2026-12-06 | Admin shell redesigned: dark sidebar with bottom profile menu (roles, session end, sign out); header holds sidebar collapse, company → project → site switcher, ⌘K search, Create, approvals bell. New dashboard (hero, KPIs, recent/approvals, module roadmap). |
| 2026-12-06 | Post-login home = module launcher. Modules shown per role (`iam/modules.py`, returned in `/me.modules`; SUPER_ADMIN sees all); other module URLs show “no access” (API stays RBAC-checked). Dashboard moved to `/dashboard`. Sidebar module screens open in a flyout beside the sidebar; sidebar keeps its scroll position. Header has profile menu. Footer: “Design & Developed by The Webfix” → thewebfix.in (app + auth pages). |
| 2026-12-06 | Client-requested web assistant delivered early as a read-only preview during Phase A. Scoped request/approval/project tools and offline guide fallback; full AI-01..06 and Android remain Phase F. Compact idle card (344px wide), bounded conversation, Poppins; browser history isolated per user. |
| 2026-12-06 | Client named the assistant Ask Span; refined compact welcome with readable 14px message/input text, 13px suggestion chips and 16px header. |
| 2026-12-06 | Ask Span launcher and panel avoid the visible footer. Shared authentication layout includes local sign-in/OTP/reset help only; no ERP tools, provider calls or saved auth transcript. |
| 2026-12-06 | Ask Span position refined at client discretion: aligned bottom-right anchor, 24px desktop/16px mobile edge spacing, 12px panel-to-launcher gap, footer clearance and device safe-area support. |
| 2026-12-06 | Client requested removal of yellow from Ask Span; launcher uses brand blue with white icon and header avatar uses a soft blue accent. |
| 2026-12-06 | Rechecked Downloads SRS against repository copy: identical SHA-1 `b719257997dd5e76bfe91c5059ee56d4bcfdbeb4`. Continued Phase A with Android Kotlin/Compose shell; installed JDK 17 alongside Android Studio JBR 25 to build with pinned AGP 8.7.3 / Gradle 8.10.2. |
| 2026-12-06 | Android first increment uses OkHttp and Android Keystore AES-GCM for session credentials; Hilt, Retrofit, Room/SQLCipher and WorkManager remain pending. QR capture currently uses Google Code Scanner with manual-code fallback; CameraX/OCR follows later. Current QR sign-in handoff is memory-only, ten minutes; server opaque resume token/process-death handling remain open. Production host and signed App Links association are not configured. |
| 2026-12-06 | Android debug APK built and installed on API 37 emulator. Three unit and three device tests passed; lint reports zero errors (six version/target warnings). Phase A remains open; next dependency is encrypted account-scoped offline drafts/sync, followed by durable QR resume and full exit-suite verification. |
| 2026-12-06 | Client explicitly prioritised completing web ERP before further Android work. Android UI, offline queue and remaining mobile gates deferred; preserve prototype. Continue web/backend foundation, then ERP phases B–E; mobile scope remains pending for a later delivery. |
| 2026-12-06 | Web Phase A administration implemented: organisation contact/tax/regional profile, legal entities, projects/sites, user directory, immutable role catalogue, permission matrix, dated scoped assignments and bounded delegation/revocation. Corporate SUPER_ADMIN administers organisation-wide settings; entity admins remain bounded and cannot grant administrator roles. |
| 2026-12-06 | Client-approved authentication override: correct email/password now signs in directly for every role, without risk/MFA OTP challenge. Email-code login stays an explicit alternative; recovery remains OTP-based. This supersedes earlier risk-OTP decisions and defers the SRS ORG-03 privileged MFA requirement. Account identity changes still invalidate old access/refresh sessions using a security version. |
| 2026-12-06 | Organisation setup includes the client-provided public company profile PDF, preserved from https://apicon.in/media/company_profiles/apicon-final.pdf and available through a same-origin download. Organisation fiscal-year preference now drives new number sequences; issued numbers remain unchanged. |
| 2026-12-06 | UI updated per client review: role cards, compact matrix with optional all-actions view, user and assignment summary/filter/detail views, dedicated create/read/edit/delete routes, centered table pagination. Delete deactivates/closes/revokes audited records instead of removing history. Top submenu was removed on request; sticky clickable breadcrumbs and sidebar remain. Auth blank grid row fixed by removing the floating assistant wrapper from grid layout. |
| 2026-12-06 | Audited delivered forms: full-width admin create/edit/read layouts; server-provided field requirements and bounds via scoped `/settings/{kind}/schema`; visible required markers, conditional project/date/coordinate checks, inline server errors and precise decimal inputs. Added existing site latitude/longitude/geofence model fields to ERP/API. Preserve unsaved input and its original version on background refetch. Fixed MR edit context, missing-version handling, cross-project site/foreign-item validation and global UOM conversion lookup; material lines now adapt to panel width. |
| 2026-12-06 | User profile redesigned with account/status hero, contact/activity cards, unique active-role summary and entity-specific assignment cards. Profile actions link to dedicated user create/edit/delete and assignment create/read/edit/revoke pages; assignment creation can prefill the selected user. Duplicate role names removed from user API output; self-deletion and scoped permissions retained. Admin profile-menu link now opens the profile. |
| 2026-12-06 | Client-requested organisation workspace adds setup checklist, company details, legal entities, project/site board, access links, preferences, documents and history. Documents have private administrator downloads, dedicated upload/read/edit/replace/remove pages, 50 MB PDF/image limit, revision retention, optimistic versions and operation UUID replay protection. Self-service profile adds personal details and private image upload/change/remove. Table borders/fixed-column shadows removed, narrow-screen actions grouped, footer flush and trackpad overscroll constrained. Android remains deferred; remaining Phase A gates remain pending. |
| 2026-12-06 | Client authorised completing organisation, identity/access, remaining Settings and a final web audit before Procurement. Added scoped versioned masters CRUD for items/categories/UOM/conversions, warehouses/bins, WBS and account skeleton; configurable per-entity numbering preserves issued sequences. Approval edits publish immutable template revisions and retain submitted routes; configured stage SLAs carry forward, with duplicate-safe overdue reminder events and no automatic decisions. QR administration supports creation, site binding, image download and irreversible alias revocation; short-lived hashed server resume pointers preserve web login handoff and site-specific shortcuts use live authorisation. Legal entity profile expanded with legal structure, registration and address/contact fields. |
| 2026-12-06 | Foundation evidence service hardened: explicit owning-record registry, entity/project scope, signature-checked PDF/images, private download, replay-safe upload, versioned checksum completion and audited removal. Material Request exposes dedicated attachment upload/removal routes. Initial evidence UI accepts PDF/images; spreadsheet ingestion and malware scanning remain separate hardening work. Browser flow fixes include safe internal login redirects, corrupt/stale context fallback, nested Settings navigation, functional page-size selection and read-error retry. Added local/CI migration, backend-test and production-build checks; remote CI execution is not claimed. |
| 2026-12-06 | Phase B started with VN-01 Vendor Database (vendor master precedes RFQ/PO). Govt-bridge additions beyond SRS: vendor types incl. equipment/crane hire, PAN↔GSTIN consistency, MSME/Udyam, IFSC/account validation, identity locked after approval, bank change held for an independent checker, blocked vendors keep history readable. Client direction: build every module “complete advanced” for a large govt bridge contractor (tender/LOA, EMD/BG, BOQ/MB/RA bills, escalation, retention, TDS). New demo users `vendor.admin`, `proc.approver`, `accounts`. Inbox/assistant links now come from `engine.record_link`. |
| 2026-12-06 | PR-02 Indent delivered: buyer queue of approved MR lines with open balance, item-wise consolidation with per-request allocations, held quantity prevents double indenting, release on cancel/reject, lock on approve, `IND` approval template (procurement approver). Seed adds approved SKY demand (skipped in tests via `--no-demo-transactions`). Added `docs/CHECKLIST.md` for client progress tracking and a shared document stepper on detail pages. |
| 2026-12-06 | PR-03 RFQ + VN-04 vendor portal delivered: RFQs hold indent balance; sealed bids (no rates leave the server before authorised opening after the deadline); amendments only extend the deadline and bump revision; buyer can record offline quotes; late bids go to an approver exception queue; opened view ranks landed cost (rate×qty + GST + freight). External vendor users bind to one vendor via `party_type/party_id` and see only the `portal` module. Public repo hygiene: seed passwords from env, SRS PDF not committed. Decimal output no longer uses scientific notation. |
| 2026-12-06 | PR-04 Quotation Comparison & Award delivered: quotes carry currency/FX and per-line quoted-unit factor; ranking uses normalised ₹ landed cost per RFQ unit (rate + GST + pro-rata freight) with GST and freight shown separately; expired or no-longer-eligible offers cannot be awarded. `Award` (AWD) holds per-vendor lines tied to the exact quotation revision; non-L1 or substitute rows need a reason, split awards need a justification, a line cannot exceed its RFQ/indent balance (checked under RFQ lock), one live award per RFQ. Approval via `AWD` template (procurement approver, SoD). On approval the RFQ becomes awarded and unawarded quantity returns to the indent. `AwardLine.ordered_qty` prepared for PR-05 draw-down. |
| 2026-12-06 | PR-05 Purchase Order delivered: vendor PO from an approved award with lot-wise delivery schedule, GST split by place of supply (CGST+SGST vs IGST), retention, LD, inspection, test-certificate and warranty terms. Signatory release (`PO` template) atomically draws award quantity under row locks (concurrent releases refused with OVERCOMMIT), appends to a new `Commitment` ledger and stores an immutable revision snapshot. Amendments are versioned, cannot exceed the award, keep the released revision in force until signed and restore it on rejection/discard; cancel reverses quantity and commitment. Dispatch record, A4 print/PDF view, vendor-portal PO with acknowledgement (vendors see only signed revisions). Budget validation deferred to the Phase C budget module. Web: global error boundary so a crashing screen never leaves a blank page. |

| 2026-12-06 | Client print-preview fix: limit responsive PO stacking to screen media; retain A4 header/address/totals columns, repeat table headings and preserve long-order pagination. Explicit empty page margin boxes remove browser-added date/title/URL/page-number headers and footers. Verified one-page signed demo PO and three-page 46-line PO in Chromium with browser headers enabled. |

| 2026-12-06 | PR-06 delivered: internal MIN gate registration / vendor DC/photos against released PO; schedule/batch/heat GRNs, reviewed local photo OCR (Tesseract added to backend image), default-zero configurable tolerance, normalized duplicate/invoice/unexpected/excess flags, independent GRN checker, quarantine + QA tasks + PO received balances atomically. Duplicate DC blocks posting; other exceptions need maker explanation and checker note. PO close/short-close reverses undelivered pro-rata tax/freight/material commitment. Receipt evidence/schedules freeze after arrival; changed schedules then require a new PO. MIN/DC naming follows the handoff while retaining separate internal and vendor references. |
| 2026-12-06 | PR-07 delivered: frozen receipt specs, certificate/sample evidence, steel heat/cement certificate/lab references, exact accepted/rejected/held split, QA-lead approval, held-stock review and residual quarantine tasks. PR-11 delivered: base-UOM posted ledger, warehouse/bin balances, checker openings, dated-count stale protection, reorder/FIFO/manual rules, live-location closure/archive guards and PostgreSQL append-only event triggers. |
| 2026-12-06 | PR-12 delivered: accepted-stock reservations against approved MR/WBS, independent named-recipient confirmation, per-bin/material moving weighted-average valuation, active UOM conversion, condition-inspected returns capped to net issue, original-cost WBS reversals and quarantine-return QA. This completes PR-01 stock fulfilment. Real concurrent reservations are tested. Idempotency cache now serialises through DRF so datetime-bearing approval history replays safely. Ask Span adds scoped store-record lookup. |
| 2026-12-06 | Client requested professional, consistent document workspaces across delivered pages: common headers, summary cards, register search/status/counts, detail sections, responsive table/tag wrapping and project-header alignment on record open. PO detail defaults to the actual printable document, with Order details & history as a separate tab; A4 output remains independent and suppresses browser margin headers/footers. 92 backend tests, TypeScript/Vite build, role-based browser journeys and responsive UI audit verified locally. |

| 2026-12-06 | PR-08 Purchase Return implemented: posted-GRN accepted/rejected batches, shared issue/return reservations, independent `PRT` purchase approval, return-specific single-use outward pass and gate identity/validity/proof checks. Gate exit atomically posts per-line stock events and one `PCR` credit case; dispatch retries and parallel writers cannot duplicate effects. Signed keyset lists, private evidence, scoped RBAC, versions, audit/outbox and server numbering retained. General PR-13 gate passes remain pending. |
| 2026-12-06 | Supplier credit is reconciled separately by AP/AR maker and finance checker, with normalized note deduplication, reasoned variances and audited correction of rejected notes in the same case. No AP/statutory journal is claimed before PR-10/Phase E. Expected claim uses original PO material/tax/freight proportions and the receipt's posted UOM conversion; outbound accepted stock uses existing moving weighted average. PO received quantity stays historical; returns do not silently reopen orders or commitments. Procurement reviewers receive read access to supporting GRN/QC/lot records. |

| 2026-12-06 | PR-08 exit verified: 102 backend tests pass, TypeScript/Vite production build pass, migration/system checks clean, five-role browser flow and 18 responsive views pass, outward pass prints on one A4 page without browser margin artifacts. Next increment is PR-09 site transfers; generic PR-13 and stock statement PR-14 follow the handoff order. |
| 2026-12-06 | PR-09 implementation: origin accepted-stock holds shared with issues/supplier returns; source checker release; evidence-backed dispatch into a separate PostgreSQL append-only transit ledger; independently checked actual destination receipts, partial transit and quarantine QA tasks. Receipt/discrepancy drafts hold transit; count corrections, normalized receipt deduplication, versions and idempotency preserve safe retries. |
| 2026-12-06 | PR-09 discrepancy extension: signed loss or physically returned-to-origin findings require origin then destination checker approval, independent decisions and notes. Only resolved movements close; losses require reasoned closure. Internal transfers stay within one legal entity; cross-entity sales/tax/accounting and generic PR-13 gate passes remain outside this increment. Dispatch/receipt quantities use base UOM, dispatch moving-average costs are frozen for incoming lots and verified return reversals. |
| 2026-12-06 | PR-09 scope/provenance: shared origin/destination read anchors now feed both Authz object decisions and queryset filters, including workflow, evidence and Ask Span. Actions stay endpoint-specific; site-restricted all-project grants remain site-restricted in query filters. Destination lots retain parent/root GRN provenance for QC and supplier credit, while source GRN links remain permission-checked. Professional transfer/receipt/investigation workspaces include summary cards and the actual A4 shipment preview. |
| 2026-12-06 | Client requested continuing dashboard/module updates alongside development. Dashboard now uses live scoped database totals across delivered registers, contextual creation authority, recent documents, project approval workload and per-UOM posted stock, with loading/error/retry and minute refresh. The original module tile-grid layout is retained per explicit client correction; badges reflect delivered features and the New request shortcut requires real maker authority. Shared PageHeader, summary cards, brand typography/colours, status tags and responsive tables preserve UI consistency. |
| 2026-12-06 | Client dashboard density correction: removed the single-home-icon breadcrumb band, eliminated doubled header/summary bottom margins, reduced dashboard-specific header/KPI/card/table padding, stopped equal-height panel stretching and capped the recent-document snapshot at six rows. Shared document styles remain intact; operational cards prioritise registers with live review/activity over empty registers. Original module layout remains unchanged. |
| 2026-12-06 | PR-09 + workspace exit: 112 backend tests pass, TypeScript/Vite production build passes, system/migration checks clean. Four-role transfer flow, 15 responsive transfer views and one-page A4 shipment pass; six-role original launcher/dashboard audit passes 36 views including desktop density assertions. Frontend verified at the existing LAN :5173 URL. Next increment: PR-13 Gate Pass, followed by PR-14 Stock Statement. |
| 2026-12-06 | PR-13 gate authority: authorised transaction registry (released PO inward, approved transfer outward, dispatched transfer destination entry, active supplier-return outward), source snapshots/version checks, driver-ID reference, validity and GTP checker activation. Reasoned unused amendments revert to draft for fresh approval; cancellation is pre-consumption only. Guard is separate from maker/approver and verifies observed vehicle/identity/direction/window/proof. Immutable unique gate movement keys prevent duplicate use. |
| 2026-12-06 | PR-13 adapters preserve stock boundaries: PO entry creates MIN with copied image proof; transfer exit invokes existing origin-to-transit dispatch; destination entry does not fabricate actual receipts; supplier return consumes existing outward authority with one stock exit and one credit case. Asset sources await Phase D asset register rather than allowing unapproved free-text movements. Private evidence, scoped queues, printable A4 preview, assistant lookup and live dashboard/module availability added. |
| 2026-12-06 | Client requested removing unnecessary spacing across the system. Shared screen-only density uses 8/12/16/24 spacing, removes doubled header/register margins, reduces card/header/table/form/description padding and excess navigation chrome. Existing module tile-grid layout, typography, control usability, responsive tables and print dimensions are retained. |
| 2026-12-06 | Follow-up client spacing screenshot resolved across shared components: numeric summary cards now place values beside labels (75px row on the gate register), headings are 87px with 16px section gaps, repeated category/helper lines are removed, filters receive an 8px gap, and one-page pagination without a size selector is hidden. Many-page pagination and explicit page-size controls remain functional. Monetary values have a wider wrapping variant; original launcher layout is unchanged. |
| 2026-12-06 | PR-13 + shared-spacing exit verified: 120 backend tests pass; TypeScript/Vite build and migration/system checks clean. Six-role physical gate exit/entry flow, 36 responsive gate views, 59 document views, 36 launcher/dashboard views and 36 settings/profile/forms views pass. PO and gate passes retain one-page A4 with browser URL/date/footer suppression. Next: PR-14 Stock Statement, then PR-10 billing. |
| 2026-12-06 | PR-14 implementation: immutable project stock statement snapshots with IST period/as-of, warehouse/material/lot/batch/heat/condition filters; opening/inward/outward/closing quantity and exact posted cost, separate reservation/availability and incoming/outgoing transit. Per-UOM totals, source transaction drill-down and matching formula-safe CSV exports retain the saved fingerprint and movement membership. Repeatable-read generation includes idempotency/numbering/audit/outbox; sealed report and child rows have DB immutability guards. |
| 2026-12-06 | PR-14 history extension: signed hold/release events now follow existing issue, supplier-return and transfer commands, including quantity changes. Existing holds are baselined at migration; pre-tracking historical reservations are explicitly unavailable because earlier mutable quantities cannot be recovered truthfully. Stock/transit as-of history still uses existing immutable posted ledgers. Zero-quantity posted valuation residuals stay in the statement for exact ledger reconciliation. |
| 2026-12-06 | Saved statements re-authorise every frozen site scope before read/export, including idempotency replay, assistant lookup and dashboard counts. Source links retain independent current permissions. Report generation is granted to store checker/auditor/management without giving inventory maker or posting authority. Original module layout and compact shared document styles are retained. |
| 2026-12-06 | Local Docker restart exposed an old backend image missing Pillow; rebuilt backend/worker from the existing declared requirements and verified frontend LAN/API availability. Test bootstrap now treats an explicitly empty optional demo-password environment value the same as unset, without changing runtime seed protections or adding credentials. PR-14 browser flow verified six roles, 36 responsive views, source drill-down and 12 exact-reconciling CSV exports; original stock navigation redirects to the delivered statement route. |
| 2026-12-06 | PR-14 exit verified: 128 backend tests pass, TypeScript/Vite build passes, Django system/migration checks clean. Six scoped role journeys, 36 responsive views and 12 CSV exports pass exact quantity/value reconciliation; historical boundary, immutable snapshot/replay/export, genuine concurrent writer, per-site revocation and signed reservation history cases are covered. Server is running at the existing LAN URL. Next: PR-10 Material Billing. |
| 2026-12-06 | PR-10 Material Billing delivered: invoice OCR is proposal-only (pdftotext/tesseract in the backend image, poppler-utils added), finance checker approves and configures entity match tolerances, AP posting is an operational balanced AP event pending Phase E accounting integration. Browser tab titles now follow every page (module/page name on lists, document number on details). 132 backend tests pass. |
| 2026-12-06 | PR-15 delivered. Upload "scan" is a structural content scan (file signature/decoder validation plus rejection of PDF JavaScript/launch/embedded-file/rich-media and the EICAR marker) — not a signature antivirus; ClamAV-class scanning is deferred to Phase F hardening. Auditor/management viewer gain entity read on PO, MIN, GRN, QC and MR so retained evidence is auditable. Approval evidence is frozen at submission and cannot be withdrawn. |
| 2026-12-07 | PR-16 delivered. "Cutoff" is the ageing reference date applied to the live open set; historical open state is preserved by immutable dated snapshots rather than reconstructed retroactively. A separate approval stage is not used: in-review documents stay in their pipeline stage with the approver role as current owner and SLA due as ageing basis. Fixed a pre-existing timezone defect: storage TZ is UTC, so `timezone.localdate()` lagged IST from 00:00–05:30 (rejected same-day challan/invoice/credit dates, wrong FY on 1 April, PR-14 tests failing after midnight); procurement now uses `core.services.business_date()` (IST). |
| 2026-12-07 | PR-17 delivered. POs carry no own currency field: PO/award values are INR (base) and the "PO currency" shown is the vendor quotation currency with the FX rate stored at bid (rate basis). Invoice balance is shown before payments (posted net payable − reconciled credit) until Phase E AP payments exist. To serve the SRS actors (buyer / finance), buyers gain read-only view of supplier invoices and finance/management/auditor gain read-only view of supplier returns and credit cases. | Plan §11 / SRS PR-17 |
| 2026-12-07 | PR-18 delivered. GRN lines now store the base-UOM conversion snapshot (`base_factor`, `base_qty`) at posting; existing posted lines were backfilled from their GRN stock event. Reserved / available quantities are live values, so they are shown only when the period ends today. PMO planner, buyer, management and auditor gain read-only stock-lot view to serve the SRS actors (store / project controls). | Plan §11 / SRS PR-18 |
| 2026-12-07 | PR-19 delivered. Rate history is a separate append-only ledger written at bid opening, every PO release revision and AP posting, so new rates can never change historical PO revisions. "Estimate revisions" are protected the same way once PL-03 estimates exist (Phase C); until then only PO/quote/invoice history applies. Records created before the ledger were backfilled with today's UOM masters. PMO planner gains read-only RFQ/PO view for its projects (estimator actor). | Plan §11 / SRS PR-19 |
| 2026-12-07 | PR-20 delivered ahead of Phase C PL-03: a procurement-side material estimate (WBS × material × base-UOM qty × rate, planner drafts, PM approves through workflow `MEST`, frozen, superseded by later revisions) is the baseline for consumption variance. When PL-03 project estimates/BOQ arrive they will feed this baseline instead of manual lines. Lines with no posting are shown as not started (no variance) rather than as savings. New demo user `planner.sky` (PMO planner, SKY). | Plan §11 / SRS PR-20 |
| 2026-12-07 | PR-21 delivered as a project dashboard whose KPIs are computed by the PR-16/17/20 reports themselves (no separate KPI store), so values always reconcile with the drilled report. "KPI definition" is fixed per KPI in code (label, formula, basis) rather than user-configurable; configurable KPIs move to Phase F analytics. Snapshots store the publisher's scoped values and are readable by anyone with MIS view on that project. Management, auditor, approver and finance gain read access to pending transactions for the MIS. | Plan §11 / SRS PR-21 |
| 2026-12-07 | Client free-issue material register (⭐ govt-contract addition, not an SRS PR) delivered as client-owned stock on the existing ledger: a `StockLot.ownership` flag keeps govt-supplied material at zero book value, separately averaged / FIFO'd, project-bound and outside supplier returns / AP, while issues, site returns and QC reuse PR-07/PR-12 unchanged. Theoretical requirement is entered per statement (measurement book / RA bill integration arrives with Phase C), recovery uses the agreement's penal rate on excess over theoretical × (1 + wastage %) plus unaccounted quantity. | Plan §11 / CHECKLIST ⭐ |
| 2026-12-08 | Phase C govt-contract foundation: tender bid authority (`TND`, planner/contracts maker → independent PM), actual evidenced bid submission/result, and signed client agreement (`LOA`, independent PM). Entity-normalized reference deduplication is serialized across projects; versions/idempotency/audit/outbox, private retained evidence, compact responsive pages, dynamic titles and scoped assistant/dashboard/inbox integration follow existing patterns. This is the checklist's govt-contract addition, not completion of PL-01 or statutory/financial posting. Original agreed terms freeze after approval; EMD/BG, BOQ, contract variations/EOT remain subsequent increments. |
| 2026-12-08 | Tender/LOA exit: 163 backend tests pass, plus 8 final tender/document tests covering retained post-authority proof without rewriting approval evidence and cached-response scope revocation. TypeScript/Vite and system/migration checks pass; planner→PM journey plus four roles / 48 responsive views pass. Fixed a pre-existing free-issue test's hard-coded 7 Dec statement date to derive from IST business date; production historical-cutoff behavior stays unchanged. Next: EMD / performance BG / security-deposit expiry tracking. |
| 2026-12-08 | Govt security instruments implemented: tender-linked EMD and approved-agreement performance BG / deposits; finance-checked SEC activation plus SECCH renewal/partial release/invocation; append-only confirmed exposure and alert history, idempotent hourly deadline buckets and daily overdue reminders. This custody register records evidenced confirmations rather than inventing bank cash/GL postings; BG renewal changes dates only, face-value replacements are separate instruments. Draft proposals have zero confirmed exposure. API/UI/roles and the scoped assistant/dashboard are integrated. Exit verified: 169 backend tests, 8 final security/workspace tests, TypeScript/Vite and migration checks pass; 7 roles / 84 responsive browser views pass. Next: BOQ/SOR and the reusable work catalogue. |
| 2026-12-09 | PL-02 work / subwork library and govt SOR / client BOQ delivered as entity-level masters (work categories, work items, SOR editions) with PM review workflows WORK / SOR and project-level client BOQs (workflow BOQ) tied to the approved signed agreement. Project WBS receives immutable work snapshots (copy needs the project's WBS maker grant). SOR is a reference rate only and never overrides the agreed BOQ rate; approved SOR / BOQ revisions are frozen and later revisions never re-rate them. Measurement / RA billing against BOQ arrives with WK-03 and Sales. |
| 2026-12-09 | PL-01 Project Master delivered: govt contract particulars (client authority, structure type, contract mode/value, chainage, IE/AE) in a project profile; draft → active needs the mandatory setup checks (client, dates, site, store, project-scoped PM, calendar); active → closed needs an open-item review with zero blocking items (unfinished documents, PR-16 procurement pipeline, stock on hand) and acknowledged warnings (live securities). After closure a pre-save guard freezes every project-bound envelope and WBS save unless an approved PCW correction window (PM request → org admin, max 30 days) is open. Settings › Projects can no longer set status (deviation from the earlier free status field). Project team assignment from PL-01 is limited to non-privileged, non-external roles scoped to the one project; seed_demo no longer resets project status on re-run. |
| 2026-12-09 | PL-08 WBS delivered with an explicit draft → published structure model: publishing freezes an append-only structure version; published or referenced nodes lock their structural fields (parent, code, quantity/UOM, active) behind a PM-approved WBSC revision re-validated on approval (stale revisions fail). Node ids are stable and node events keep before/after paths for historical reports. A pre-save guard also blocks structural edits of locked nodes from Settings › WBS. |
| 2026-12-09 | PL-09/10/11 delivered as one schedule engine: revisions (SCH, PM approval) with calendar-version-frozen working-day CPM; first approval = permanent original baseline, later approvals = current plan (previous superseded); actual dates only from append-only ProgressEvents (manual PM/planner entry or approved DPR) so revisions can never alter actuals. Activity IDs are stable keys across revisions. PL-06 DPR feeds progress on PM approval with per-line idempotent source keys; offline replay by client operation id; cumulative quantity capped at the activity planned quantity; delays are recorded only (EOT/LD will consume them). |
| 2026-12-09 | PL-05 drawings: the SRS "document controller" is mapped to PMO_PLANNER (no separate role in the 39-role catalogue) with a new `issue` action; PM performs technical review (DRG). PL-03/04: dated append-only ResourceRate master per entity (planner / buyer) and EST revisions approved by PM; PL-07: budgets approved by FINANCE_CHECKER (BUD); "committed" uses the existing PO commitment ledger mapped by indent budget code to WBS code / cost code (unmatched shown as Unallocated) and actuals use posted material consumption only until WK / labour / plant cost sources exist. |
| 2026-12-09 | PL-12 portfolio scope = Project Master view grant (role assignment); closed projects listed only on request and never totalled. Govt contract administration: contract terms (CTR, PM), EOT (EOT, PM → client decision), advances (ADV, finance checker), price variation (PVC, PM) with organisation-wide append-only PriceIndex values; IE/AE observations closed by QA lead / PM with the IE reference (no self-closure). Bridge registers use one StructureElement + ordered append-only StageRecord model with stage-specific engineering checks (IE approval refs for deviations) and BBS (BBS, PM) — RA billing / measurement integration arrives with WK-03 and Sales. |

| 2026-12-09 | WK-01 delivered: contracts maker → PM technical review → finance approval (WO/WOV); signed-copy + acceptance-reference release records before-tax work commitments. Published WBS scope and optional approved client BOQ, milestones and configurable commercial terms; dated line revisions preserve original scope/rates. Verified measurement periods cannot be re-rated retroactively; scope gate rejects excess pending approved variation. Closure depends on WK-04 final certification. The new contracts app includes schema scaffolding for subsequent WK features; those remain pending until their own services/UI/tests pass. |
| 2026-12-09 | Client requested PDF/print and exports wherever appropriate throughout the ERP, with formal documents matching Purchase Order quality. WK-01 uses the existing PO brand/typography/print rules for inline preview and A4 PDF; includes signatures, tax/party details, Indian amount words and variation authority. CSV matches register filters, scope and export grants. Fixed shared `.full-width` vertical workspaces shrinking to intrinsic width and mobile lifecycle-row overflow; restored live WO permissions/templates without resetting users, project status or existing transactions. |

| 2026-12-09 | WK-01 exit: 205 backend tests pass; TypeScript/Vite and Django system/migration checks pass. Seven scoped roles / 42 responsive browser views pass; signed one-page and 46-line / three-page A4 documents retain signature blocks without browser URL/date/title margin text. Work & Contractors remains in progress (WK-02–10 pending); no module-wide completion claim. |
