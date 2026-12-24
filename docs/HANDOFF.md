# BridgeLink ERP — handoff (2026-12-09)

For any engineer or coding agent continuing this repo. Read `CLAUDE.md` / `AGENTS.md`, `docs/DEVELOPMENT_PLAN.md`
(§5 architecture rules, §11 change log) and `docs/CHECKLIST.md` first. The SRS PDF (`docs/srs/`, git-ignored and confidential)
is the binding contract; feature IDs such as PR-06 refer to it.

## 1. Where things stand
- **Phase A (foundation)** is done: auth (identifier-first, password / email OTP, 9 h session, 7 days with "keep me
  signed in"), RBAC with scopes, workflow engine, numbering, audit/outbox, masters, settings, QR, files, the "Ask Span"
  assistant, and the dark-sidebar shell with launcher.
- **Phase B (procurement and vendors)** delivered so far, each with tests and browser checks:

  | Feature | What it covers |
  |---|---|
  | VN-01 Vendor Database | Maker/checker approval; PAN↔GSTIN check; bank changes need an independent checker; block / unblock |
  | PR-01 Material Request | Create/approve/attachments plus stock reserve, recipient-confirmed issue and reserved/issued/to-procure balances |
  | PR-02 Indent | Buyer queue; per-request balances; held quantity |
  | PR-03 RFQ + VN-04 Vendor portal | Sealed bids; amendments; offline quotes; late-bid queue; vendor portal |
  | PR-04 Quotation Comparison & Award | Normalised landed cost (currency/FX and unit factor); L1/L2/L3 ranking; split award with reasons; `AWD` approval; unawarded quantity released |
  | PR-05 Purchase Order | Delivery lots; GST/retention/LD/TC/warranty; atomic signatory release and commitment; revisions, dispatch, vendor acknowledgement; close/short-close with commitment reversal; inline printable PO and A4 print/PDF |
  | PR-06 GRN / MIN / DC | Vehicle/DC/date/photos, local reviewed photo OCR proposals, schedule/batch/heat receipts, partial reasons, normalized duplicate/invoice/unexpected/excess flags, independent checker, quarantine + QA tasks, PO received quantity and vendor receipt status |
  | PR-07 Raw Material QC | Frozen spec/certificates/lab samples/heat; exact accepted/rejected/held split; QA-lead approval; held review and residual quarantine tasks |
  | PR-08 Purchase Return | GRN batch reservations shared with issues, purchase approval, printable single-use outward pass, verified gate exit and one separate vendor-credit case with finance maker/checker reconciliation |
  | PR-09 Material Transfers | Origin reservations, checker dispatch release, separate transit, checked actual/partial destination receipts, quarantine QA, joint loss/return investigation, reconciled closure and shipment preview |
  | PR-13 Gate Pass | Authorised transaction sources, independent checker activation, observed identity/window/direction/proof verification, reasoned pre-use amendment/cancel, immutable single-use movement and A4 pass |
  | PR-14 Stock Statement | Saved IST period/as-of balances, exact ledger valuation, separate holds/transit, per-UOM totals, immutable transaction drill-down and matching scoped CSV exports |
  | PR-11 Warehousing | Base-UOM append-only ledger, bins/batches/conditions, checker openings and dated counts, reorder/FIFO/manual rules, live-location closure guards |
  | PR-12 Issue / Return | MR/WBS accepted-stock reservations, named-recipient handover, weighted-average costs, inspected/capped partial returns and original-cost consumption reversals |

- **Status:** 266 full-suite backend checks pass (Sales release, 2026-12-09) (`docker compose exec -T backend pytest -q`), and the web build passes (`cd web && npx tsc --noEmit -p . && npx vite build`).
- **Git:** `main` on https://github.com/anshul1504/apicon-real-infra-erp (public until the project is complete). Never commit `.env`, secrets or `docs/srs/`.

## 2. How to run
- **Backend:** `docker compose up -d`, then:
  - `docker compose exec -T backend python manage.py migrate`
  - `docker compose exec -T backend python manage.py seed_demo` (seed is idempotent; re-run it after changing role grants in `iam/catalogue.py`)
- **Web:** `cd web && npm run dev -- --host` serves on :5173 and proxies `/api` to :8000.
- **Demo credentials:** use the local `DEMO_PASSWORD` environment configuration; never document or commit passwords.
- **Users:**
  - `buyer` (procurement buyer)
  - `proc.approver` (approver / award approver / PO signatory)
  - `vendor.admin`
  - `accounts` (vendor credit-note maker)
  - `finance.checker` (independent credit reconciliation)
  - `eng.sky` (site issue recipient)
  - `gate.sky`, `store.sky`, `checker.sky` (gate / receiving / stock checker)
  - `store.met`, `checker.met` (destination transfer store / checker)
  - `qa.sky`, `qa.lead` (inspector / QA lead)
  - `vendor.ganesh`, `vendor.western` (external vendors)
  - `superadmin` (password from env or printed once)
- **Demo data:**
  - Project SKY
  - RFQ/APC/2026-27/00002, awarded
  - AWD/APC/2026-27/00001: Western 20 MT + Ganesh 10 MT
  - PO/APC/2026-27/00001 to Western: released and acknowledged

## 3. Code map and conventions (follow the existing pattern)
- **Backend app `procurement/`** follows this per-feature pattern:

  | Part | Files |
  |---|---|
  | Models | `models.py` |
  | Service | `indents.py`, `rfqs.py`, `awards.py`, `purchase_orders.py`, `receipts.py`, `challan_ocr.py`, `raw_quality.py`, `stock.py`, `issues.py`, `purchase_returns.py`, `transfers.py`, `gate_passes.py`, `reservation_history.py`, `stock_statements.py` |
  | API | `*_api.py` |
  | Tests | `tests/test_*.py` |

- **Service functions:**
  - Wrap in `@transaction.atomic` and lock with `select_for_update`.
  - Call `check_version(obj, expectedVersion)` before changing a record, and `bump` after.
  - Record every change with `audit(...)`; publish events with `emit(...)` (outbox).
  - Raise `DomainError(code, field_errors)` for rule failures.
- **Approvals:** `workflow.engine.submit/decide/cancel/eligible_task/history`.
  - Templates are seeded in `seed_demo.py` (doc types MR, IND, VND, AWD, PO, GRN, RQC, SADJ, SRET, PRT, PCR, MTR, TRC, TDC, GTP).
  - Deep links come from `engine.RECORD_PATHS`.
- **APIs:**
  - Use `ScopedViewSetMixin` (`scope_filter`, `get_object_or_404`, which returns 404 when out of scope) and `@idempotent` on creates.
  - Output camelCase.
  - Format decimals with `f"{v.normalize():f}"` (never plain `normalize()`).
- **RBAC:** grants live in `iam/catalogue.py` (role → resource → scope + actions); module visibility lives in `iam/modules.py`.
- **Web (React + TS + antd):**
  - Pages go in `web/src/pages/<feature>/` and routes in `App.tsx`.
  - Navigation is in `lib/nav.tsx`; mark `ready: true` once a screen is built.
  - Use `PageHeader`, `DocSteps`, the `.doc-stats` cards and `statusColor`.
  - Put styles in `styles/global.css`, under a per-feature comment block.
  - Use the Poppins font and the brand palette from `CLAUDE.md`.
  - A global `ErrorBoundary` guards every screen.
- **After every feature:**
  - Update `backend/assistant/knowledge.md` (and `assistant/tools.py` if the feature adds data worth querying).
  - Tick it in `docs/CHECKLIST.md` (strike through + ✅, or 🟡 if partial).
  - Add its row to `docs/feature-coverage.md`.
  - Add a row to the `DEVELOPMENT_PLAN.md` §11 change log.
  - Run the tests and the web build, verify in the browser, commit with a clear message and push.

## 4. Known gaps / follow-ups
- **PO budget check:** waits for the PL-07 budget module. The commitment ledger already records what each release reserves.
- **Freight on PO amendments:** recomputed pro-rata from the award; fine for quantity changes.
- **Document UI:** shared professional headers/summary cards and register filters. Opening existing PO/MR/indent/RFQ/vendor details aligns the authorised entity/project in the header; PO defaults to a real print preview with a separate operational detail/history tab.
- **Stock valuation:** moving weighted average per bin/material; receipt/request UOM conversions must be active and fit 3-decimal stock precision. FIFO is default; a versioned bin/material rule can select manual lots.
- **Notifications:** outbox events are emitted (`purchase_order.released` etc.), but email/notification delivery for vendors is not wired yet.
- **Not built:** Android (deferred by the client), PDF challan OCR (supplier invoice PDF OCR exists for PR-10) and full antivirus scanning (PR-15 has a structural active-content scan only). Photo OCR is local Tesseract, added to the backend image; rebuild it for a fresh environment. OCR proposals always require physical verification.

## 5. Next plan (in order)
1. ✅ **PR-10 Material Billing** delivered (`/procurement/billing`): invoice upload + OCR proposal, 3-way match with entity tolerances, holds, duplicate block, TDS/retention, AP clerk → finance approval posting balanced AP events, approved reversals. Tab titles are dynamic system-wide (`lib/title.ts`).
2. ✅ **PR-15 Document Management** delivered (`/procurement/documents`, revisions, approval evidence, structural scan).
3. ✅ **PR-16 Pending Transactions** delivered (`/procurement/pending`, ageing matrix, snapshots). Use `core.services.business_date()` (IST) for any business-day rule — never `timezone.localdate()` (UTC).
4. ✅ **PR-17 Vendor-wise Reporting** delivered (`/procurement/vendor-report`, drill-to-records, currency basis, CSV).
5. ✅ **PR-18 Material-wise Reports** delivered (`/procurement/material-report`, base UOM, GRN conversion snapshots, exceptions).
6. ✅ **PR-19 Material Rate History** delivered (`/procurement/rate-history`, immutable rate ledger).
7. ✅ **PR-20 Material Consumption & Costing** delivered (`/procurement/consumption`, frozen estimate revisions, consumption vs price variance). Demo planner login: `planner.sky`.
8. ✅ **PR-21 Procurement MIS** delivered (`/procurement/mis`, KPIs reconciled to source reports, published snapshots).
9. ✅ **Client free-issue material register** delivered (`/procurement/free-issue`: PM-approved schedules, voucher receipts into QC as client-owned zero-value stock, returns to department, position with unaccounted qty, frozen reconciliation statements with penal recovery). **Procurement & Stores is complete.** Remaining in Vendors: VN-02/03/05/06 + debarment register.
10. **Phase C:** ✅ Govt contract foundation and Projects & Planning delivered. ✅ Work & Contractors WK-01–10 and Vendor VN-01–06 plus debarment delivered and role/browser checked. ✅ QC & Snags and ✅ Sales & Client Billing (SL-01–07) delivered — Phase C web/backend complete.
11. **Next:** Phase D (HR, Labour, Assets, Plant & Machinery), then E–F per the plan; Android remains deferred.

## 6. Receipt / stock invariants and local verification
- MIN is the internal gate-arrival number; vendor DC is a separate reference, not an invoice. Photo evidence freezes when counted. PO schedules cannot be amended after any gate arrival; use a new PO for changed delivery schedules.
- Duplicate vendor/DC within an entity is normalized and refused before posting. Other flagged receipts need maker explanation and checker note. Tolerance defaults to 0%, configurable by the procurement approver.
- GRN posts quarantine only; QA accepted quantity is the only issuable quantity. A frozen spec accompanies each task; steel/cement require certificate evidence and lab references. Held review does not release stock by itself.
- All movement services lock locations/lots, then documents; receipt services also lock the PO first. Reservations are separate, posted stock/consumption events are append-only (PostgreSQL triggers). Count snapshots reject intervening movement/reservations.
- Issue quantities are base UOM; MR reserved/issued balances stay in request UOM. Named recipient independently confirms issue. Return approval reverses original issue cost and net consumption; quarantine returns create QA tasks.
- `docker compose exec -T backend pytest -q`: **205 passing** (2026-12-09). `npx tsc --noEmit -p .` + `npx vite build`: pass. Migration/system checks: clean.
- Role browser flows: gate → store → checker; inspector → QA lead; stock opening → checker → recipient issue → inspected partial return; vendor GRN status. UI audited at 360/768/1440px using `web/scripts/check-document-workspaces.py` (Python Playwright + local seeded stack). Screenshots are local under `/tmp/bridgelink-ui`; no private data or credentials are committed.
- Print check: one-page signed demo PO and three-page 46-line PO, signatory retained. Browser headers/footers enabled: no browser URL/date/title/page-count margin text. Inline preview uses the same `PoDocument` as the A4 print route.


## 7. PR-08 supplier-return handoff
- Routes: `/procurement/returns` (supplier returns / passes / credit queues), `/new`, `/:id[/edit]`, `/passes/:id`, `/credits/:id`; proof/credit correspondence uses private attachment subroutes. `/print/return-pass/:id` is the A4 outward pass.
- `PurchaseReturn` / lines reserve accepted or rejected posted-GRN lots at draft creation. Reservations share availability with PR-12 issues; rejected return holds also block count adjustments. Cancel/reject releases the hold. Opening/quarantine/held stock cannot be supplier-returned directly.
- `PRT` template: procurement approver, threshold + SoD. After approval store creates a return-specific pass with vehicle/driver/docket/window; unused passes can cancel/reissue. Guard uploads proof and verifies the actual vehicle/driver/outward direction. Under location/lot/return/pass locks, one outbound stock event per line, pass consumption and one `PurchaseReturnCredit` case commit atomically. Replays/parallel writers cannot duplicate them.
- `PCR` template: accounts maker records credit note; finance checker reconciles independently. Normalized duplicate vendor notes are blocked; differences require maker reason + checker note. Rejected notes can be corrected with a reason in the same case, preserving audit/approval history. This operational reconciliation does not post AP/statutory journals (PR-10/Phase E remains pending).
- Expected credit retains original PO material/tax/freight proportions and posted receipt UOM conversion. Supplier return does not silently reduce historical PO received quantity/reopen a PO or commitment. Generic PR-13 gate-pass flows remain pending.
- `web/scripts/check-purchase-return.py` drives all five roles on local seeded demo stock (it deliberately creates a synthetic 0.25-unit return/exit/credit), captures 18 responsive views at 360/768/1440px and a one-page pass PDF under `/tmp/bridgelink-pr08`. Backend acceptance suite is `test_purchase_returns.py` (10 tests), including true parallel reservations/dispatch, expiry/identity/proof, stock-versus-credit separation, SoD/ceilings, duplicate notes, cursor scope, correction history and frozen receipt-UOM basis.

## 8. PR-09 transfer implementation
- `procurement/transfers.py` coordinates source reservations, separate append-only `TransferTransitEvent`, actual `TransferReceipt` and two-party `TransferDiscrepancy`. All writers lock both warehouses/bins in stable order, then source lots and shipment. Destination receipt drafts/investigations also reserve transit; counted drafts are never on-hand. Both endpoint locations stay open until reconciliation, even when dispatch empties the origin.
- Shared scope contracts live in `iam/scope_contracts.py`: transfer/read is origin OR destination; dispatch/close uses origin; receive uses destination; receipt writes use destination; discrepancy workflow stages use their respective party. `Authz.can` and `scope_q` share these anchors. Do not replace these with broad project access in viewsets, attachments or assistant tools.
- Routes `/procurement/transfers`, `/new`, `/:id[/edit]`, `/receipts/:id/*`, `/discrepancies/:id/*`; print `/print/transfer/:id`. APIs `material-transfers`, `transfer-receipts`, `transfer-discrepancies`. Lists retain signed keyset cursors after RBAC. Endpoint query context matches either party without granting additional authority.
- Seed templates `MTR` origin checker, `TRC` destination checker, `TDC` origin then destination checker, all through the workflow engine. `store.met` and `checker.met` supplement the existing SKY counterparts. No passwords are documented or committed.
- Internal stock transfers remain within one legal entity. Cross-entity sales/tax/accounting is outside this internal movement. Proof is mandatory before dispatch/receiving/investigation submission; notes are mandatory for partial counts, joint investigation approvals and loss closure. Generic gate-pass movement is PR-13.
- Destination `StockLot.parent_lot` preserves the root GRN, frozen supplier-credit UOM basis, batch/heat and specifications. Supplier return and QA metadata use root provenance; source GRN links stay permission-checked.

## 9. Dashboard and module layout
- The client explicitly retained the original `Launcher.tsx` module tile-grid UI. Keep its layout; badges reflect delivered `nav.tsx` screens, including transfers. The New request shortcut now checks real context-specific maker permission instead of general procurement module membership.
- Dashboard uses `/workspace/overview` via `lib/workspace.ts`: full database register/status counts, contextual quick actions, recent permitted documents, posted per-UOM condition balances and approval workload. Shared PageHeader/RegisterOverview/status tags/brand styles preserve document UI consistency.
- API summary scope uses the same `Authz` anchors, including both transfer parties; destination visibility never grants source inventory. `my_approvals` includes `projectIds` so both-party workflow tasks appear under the appropriate selected project.
- Browser audit `web/scripts/check-workspace.py` checks original launcher and dashboard for six roles, 36 responsive views plus module search/navigation. It writes screenshots only under `/tmp/bridgelink-workspace`.

- Exit verification: 112 backend tests pass; TypeScript/Vite production build passes; Django system/migration checks clean. Transfer journey: four scoped origin/destination store/checker identities, 15 responsive views and one-page A4 shipment. Workspace journey: six roles, 36 responsive views, original module layout and compact dashboard spacing. Next feature: PR-13 Gate Pass, then PR-14 Stock Statement.

## 10. PR-13 gate-pass implementation
- `MaterialGatePass` + immutable `GateMovementEvent`; `gate_passes.py` registry validates only existing authorised sources and endpoint scope, snapshots materials/amount, and issues GTP workflow authority. `gate_pass_api.py` exposes keyset queues, source choices, amendment/transitions and idempotent guard verification. Gate movements lock the originating transaction/locations before the pass, matching existing stock writers.
- Active pass amendments preserve an audit snapshot and go back to draft; the same source/location remains fixed. Source version changes require amendment/resubmission. Maker and pass approver cannot perform physical guard verification. Observed direction/vehicle/driver/ID, proof and validity must match. Unique authority/event keys plus immutable DB trigger prevent another effect from a used pass or newly issued duplicate authority.
- Source adapters: released PO → inward MIN/photo handoff for PR-06; approved MTR → origin stock-to-transit dispatch; dispatched MTR → destination physical gate entry, with actual receipt/QA separate; active PR-08 return-specific authority → existing one-exit/one-credit dispatch. Asset sources are registered when the asset register exists; never authorise free-text unapproved stock movements.
- Source/destination gate roles: existing `gate.sky` plus `gate.met`; templates include GTP. UI `/procurement/gate-pass[/new,/:id/edit]` with private attachment subroutes and A4 `/print/gate-pass/:id`. It reuses shared summary/header/stepper/table/print components and updates original module availability.
- Shared system spacing now lives in the final screen-only block in `global.css`. Avoid adding extra section margins inside vertical Space layouts; use the shared compact header/card/table/form spacing. Print styles are isolated from these density rules.
- Client's repeated spacing correction is implemented in shared RegisterOverview/RegisterToolbar and the final screen-only density block: compact numeric KPI layout (wide currency variant), no duplicate category/helper lines, uniform section gaps, compact table/forms and hidden unnecessary single-page pagination while preserving explicit size controls. Read-only audits cover 59 document views, 36 launcher/dashboard views and 36 settings/profile/forms/gate views.

- PR-13 exit verified: 120 backend tests pass, TypeScript/Vite build and system/migration checks pass. Six-role gate journey and 36 responsive gate views pass; shared spacing audits cover another 131 views. PO and gate pass each print on one A4 page with browser margin artifacts suppressed. Next: PR-14 Stock Statement, then PR-10 billing.

## 11. PR-14 stock statement implementation
- `stock_statements.py` generates a saved project stock statement under repeatable-read isolation, outside the idempotency wrapper's transaction. Snapshot balances and copied stock/reservation/transit event membership are immutable, fingerprinted and cursor-paginated; later stock posting cannot change its drill-down/export. Date cutoffs use Asia/Kolkata and today stops at generation time.
- `stock_statement_api.py` serves generation, saved list/detail, frozen rows/movements and matching balance/movement CSVs. Every saved multi-site report re-authorises its frozen row scopes before read/export/replay; source links are independently permission-checked. Filters include warehouse, material, lot, exact batch/heat, condition and zero balances. The old `/procurement/stock` URL redirects to `/procurement/stock-statement`.
- Signed `StockReservationEvent` deltas are captured by the existing atomic `receipts.changed` path for issue/return/transfer reservation owners. Migration 0016 baselines existing current holds and seals `ReservationHistoryEpoch`; older historical hold/availability values are unknown, not zero. Test seeding recreates the marker only after an empty test database flush.
- Exact quantity/value equations are retained in CSVs; quantities aggregate by UOM. Zero-quantity posted valuation residuals remain visible, since hiding them would drop ledger value. Transit rows carry no on-hand receipt/closing value; outgoing and incoming transit values stay separate.
- UI uses the existing compact headers/summary cards and responsive tables. Detail drills to frozen opening/period stock, hold/release and transit events. Store checker/auditor/management may generate read snapshots without obtaining inventory maker/posting authority. Dashboard and Ask Span include permitted saved statements and the generation shortcut.
- `web/scripts/check-stock-statements.py` generates reports only (no inventory mutation), verifies six roles, 36 responsive list/detail views, source drill-down and 12 CSV exports with exact opening + inward − outward = closing checks. Artifacts stay under `/tmp/bridgelink-pr14`.

- PR-14 exit verified: 128 backend tests pass; TypeScript/Vite production build, Django system check and migration drift check pass. Six role journeys, 36 responsive views and 12 balance/movement CSV exports reconcile exactly. Local backend/worker images were rebuilt from existing requirements after Docker restart; frontend/API are running. Next: PR-10 PO–accepted-GRN–invoice matching and approval.


## 12. Government tender and client agreement foundation (2026-12-08)
- `projects/models.py`: `Tender` (`TND`) and one `ClientAgreement` (`LOA`) per won tender, migration `projects/0003`. `projects/tenders.py` uses project → entity → tender → agreement locks where competing references are written, so normalized entity-wide references cannot race across projects. Creation remains project-scoped; closed projects cannot start tenders.
- `projects/tender_api.py`: `/tenders` and `/client-agreements`, scoped keyset queues, idempotent creates, versions and workflow transitions. Cached create responses re-check current visibility before returning. Maker roles: PMO_PLANNER / CONTRACTS_MAKER; checker: PROJECT_MANAGER with configured ceiling and SoD; entity oversight: management/auditor/finance. `TND` and `LOA` templates are seeded.
- Tender: NIT/client authority/work/location/publication/deadline (IST), INR estimated/bid values and completion duration → evidenced PM bid authority → actual portal acknowledgement/time → dated client won/lost finding with proof. Terms freeze after bid authority. Only pre-bid cancellation is allowed, with reason.
- Agreement: signed LOA/agreement numbers and dates, contract INR value, commencement/original completion and IE/AE contact → independent PM approval with signed evidence. Value differences need maker explanation plus checker note. Approved terms freeze. No stock/commitment/AP entries are fabricated, and project activation remains PL-01. EMD/BG, BOQ, advances, EOT and formal contract amendments remain separate increments.
- Bid/result proof is retained on the tender by exact file revision/checksum with an audit event. Withdrawal is blocked; future revisions preserve the retained original. It is separate from the immutable set of evidence captured when bid authority was approved. Submission locks evidence while approval evidence is captured.
- UI `/projects/tenders[/new,/:id/edit,/:id/attachments/*,/:id/agreement/new]`, `/projects/agreements[/:id/edit,/:id/attachments/*]` reuses compact PageHeader / summary cards / DocSteps / private documents, with dynamic record titles. Read-only records render no empty action strip. Dashboard/inbox and `search_client_contracts` use the same scope resolver. Existing module tile layout is retained.
- Acceptance: `projects/tests/test_tenders.py` (5 cases, including duplicate/invalid/out-of-scope/stale/idempotent writes, SoD/ceilings, proof/approval locks and frozen agreement). `web/scripts/check-tenders.py` runs planner→PM, bid/result and signed-contract approval, then four roles at 360/768/1440px (48 views); local artifacts only in `/tmp/bridgelink-tenders`. Exit verified: 163 backend tests pass; 8 final tender/document tests pass; TypeScript/Vite build and Django system/migration checks pass. Four roles / 48 responsive views and the planner→PM journey pass with no page/server errors. Next: EMD, performance BG and security-deposit expiry tracking.
- A pre-existing free-issue test used a fixed 7 Dec statement cutoff while creating stock on the current day. Its dates now derive from IST `business_date()`; production historical cutoff logic was correct and remains unchanged.


## 13. EMD / performance BG / security deposit register (2026-12-08)
- Models `ContractSecurity` (SEC), `SecurityAction` (SECCH), immutable `SecurityEvent` and `SecurityAlert`, migrations `projects/0004`–`0005`; services `projects/securities.py`, APIs `projects/security_api.py`. Root lock order: project → entity → tender → instrument → request. Normalized bank/reference is entity-unique; action references are instrument-unique, with one live request enforced under locks and a partial unique constraint.
- EMD links a tender; performance BG/deposit requires its approved client agreement. Beneficiary comes from the tender. Face amount, issuer/remitting bank, actual issue date, original-document custodian, validity/claim/return dates are documented; BG validity and explicit claim deadline are mandatory, cash deposits may instead use their contractual return date. Original instrument terms freeze at finance confirmation. Draft/cancelled/rejected proposals have zero confirmed exposure.
- Renewal / partial release / invocation are separate evidenced finance approvals. Renewal cannot reduce cover or change the face amount. Confirmed amounts cannot overrun remaining exposure; pending requests change no exposure. Each effect posts one append-only event with before/after terms; replacement face amounts are separate instruments, never silent changes. No cash/GL postings are claimed.
- AP/AR maker (entity), planner and contracts maker (project) draft; finance independently confirms through SEC / SECCH; PM (project), auditor and management (entity) read. `contracts.sky` is seeded for the contracts-maker role. AP gains supporting tender/agreement view, without bid/contract approval authority.
- Hourly `projects.tasks.security_expiry_alerts` is registered in Celery beat. Validity, claim and return deadlines have idempotent 90/60/30/7-day/today buckets; overdue repeats once per IST day. Immutable alerts retain exposure at generation; current applicability follows renewal/closure. Register risk is live even before the job runs. Outbox alert events are emitted; external email is still outside the implemented delivery path.
- UI `/projects/securities[/new,/:id/edit,/:id/change/new,/:id/attachments/*]`, `/projects/securities/actions/:id[/edit,/attachments/*]`; API `/contract-securities` (+sources, alerts, changes, transitions), `/security-actions`. Compact shared components / dynamic titles / private evidence are retained. `search_contract_securities`, dashboard and inbox use current scopes.
- Exit: 169 backend tests pass; final 8 security/workspace tests pass after draft-exposure / claim-date / demo-role refinements. TypeScript/Vite and Django checks pass. Browser `web/scripts/check-securities.py`: initial finance confirmation → ₹25k partial release from ₹100k → date renewal with ₹75k remaining, original terms retained; 7 roles / 84 responsive views, no page/server errors. Artifacts stay under `/tmp/bridgelink-securities`. Worker and frontend/backend are running.
- The user explicitly requested continuous development until Projects & Planning reaches 100%. The active goal includes the government foundation, PL-01…12 and bridge registers; do not stop after an individual increment. ✅ BOQ/SOR and PL-02 reusable work catalogue delivered (`/projects/works`, `/projects/rate-schedules`, `/projects/boq`; `projects/tests/test_work_and_boq.py`, 8 tests). ✅ PL-01 Project Master delivered (`/projects/master`; `projects/tests/test_project_master.py`, 5 tests): setup-gated activation, open-item closure, closed-project pre-save freeze with approved PCW correction windows (org admin), team / sites / stores / calendar versions. Live DB was migrated (0009) and only the new project_master / project_correction grants and the PCW template were synced — seed_demo was not re-run. ✅ PL-08 WBS delivered (`/projects/wbs`; `projects/tests/test_wbs.py`; migration 0010 applied live, wbs_change grants + WBSC template synced). ✅ PL-09/10/11 scheduling + Gantt and PL-06 DPR delivered (`test_schedule.py`, `test_dpr.py`; migration 0011 applied live; schedule / dpr grants and SCH / DPR templates synced; a demo SKY baseline SCH/APC/2026-27/00001 and calendar v1 were created through the UI journey). ✅ PL-05 drawings, PL-03/04 estimates + rate master and PL-07 budget & forecast delivered (`test_drawings.py`, `test_estimates.py`, `test_budgets.py`; migrations 0012–0014 applied live; drawing / estimate / resource_rate / budget grants and DRG / EST / BUD templates synced with scratchpad sync.py). ✅ PL-12 MIS, govt contract administration (`/projects/contract-admin`) and all bridge registers delivered (`test_mis.py`, `test_contract_admin.py`, `test_bridge.py`; migrations 0015–0016 applied live; grants / templates CTR, EOT, ADV, PVC, BBS synced). Projects & Planning module complete. Next: Work & Contractors (WK-01 →) govt items (advance, escalation, EOT/LD, IE/AE log) and bridge registers.


## Work & Contractors continuation (2026-12-09)
- WK-01 implemented in `contracts/models.py`, `common.py`, `work_orders.py`, `wo_api.py`; migration 0001 introduces contracts schema scaffolding, 0002 retains signed-release file snapshots. Subsequent models are not delivered features by themselves.
- API `/work-orders` and `/wo-variations`; UI `/contracts/work-orders`, variations and `/print/work-order/:id`. Maker is `contracts.sky`; PM technical review → finance approval; maker uploads signed copy and records acceptance for release. Scope-value commitments appear in PL-07 controls; GST/TDS rates are explicit contract inputs (zero defaults), no assumed statutory percentages.
- Work scope uses published WBS. Demo WBS was published through the existing planner endpoint for the synthetic browser journey. Contracts references now prevent free structural WBS edits. No full seed was rerun: only new work-order grants and WO/WOV templates were synced locally, preserving credentials and project states.
- Work order PDFs reuse PO document classes and print margin suppression, including logo/legal party details, words/totals, commercial terms, milestones, variations and signature blocks. Register and per-order scope CSV are scoped and export-grant checked. Shared fluid width + mobile stepper fixes resolve the client's screenshot gap/overflow.
- `web/scripts/check-work-orders.py` drives maker → PM → finance → signed release; 7 roles at 360/768/1440 (42 views), scoped document upload subroute, one-page + long-scope A4 verification. Artifacts only under `/tmp/bridgelink-wk01`.
- WK-02 / WK-03 are now exposed and verified as described below. The subsequent WK-04–10 feature exit checks below supersede this checkpoint.

- WK-01 exit: full backend suite **205 passing**, TypeScript/Vite passing; Django system/migration checks clean. Browser **42 views** pass, one-page signed WO and **3-page / 46-line** scope PDF keep signatures and suppress browser margin text.


## WK-02 / WK-03 execution handoff (2026-12-09)
- Services `contracts/labour.py`, `measurements.py`; typed/scoped/idempotent APIs `execution_api.py`; UI `Execution.tsx` / `Attendance.tsx`. Worker attendance is an immutable source row with a workflow adapter (CATT), numbered/versioned and anchored to its worker's entity/project; deployment and MB use normal envelopes (DLR / MB).
- Seed roles: `labour.sky` (LABOUR_SUPERVISOR), `measurement.sky` (MEASUREMENT_CHECKER). Local review identities were created without changing any existing passwords. To enable newly built screens on an existing database, run `python manage.py sync_contracts_access` (new command); it changes only feature grants and missing templates, preserving configured routes and accounts. The client-reported Labour Not found was resolved and verified as Super Admin.
- Roster vs manual aggregate is exclusive per trade/contractor/date/shift. Differences between claimed and approved counts require an exception; roster counts/hours reconcile exactly. PM approval freezes source IDs and deployment rows; submitted deployments lock their attendance source. DPR prefill exposes matching approved snapshots separately, without overwriting site resource entries.
- MB arithmetic is explicit (no evaluated expressions): count / length / area / volume / justified direct quantity. Released WO and dated line revision are checked at capture and approval; checker sign-off rechecks cumulative scope under parent locks. Verified records are immutable; signed quantity corrections are separate original-rate adjustments. Active bill allocation uniqueness already exists at DB level; contractor-bill API is now delivered under WK-06 below.
- Print/preview uses one PO-styled document for each record, with legal parties, source WO, source quantities/hours, certification basis, reviewer and retained approval history. Scoped CSV is available at register and record level. Export sits in the search/refresh toolbar. A shared readiness catalogue drives sidebar, launcher and command search: **3 Live screens**, remaining WK screens planned. Original module tile layout retained.
- Verification: 209 full-suite tests pass, with final focused execution/WO checks after the last changes; TypeScript/Vite and system/migration checks clean. `web/scripts/check-contract-execution.py`: 7 roles / 84 responsive views and branded DLR/MB PDFs. Additional browser checks cover export alignment (9 views), shared width/preview (12 views), and sidebar/launcher's matching Live count. Artifacts stay in /tmp; no tokens/credentials are committed.
- Historical checkpoint at 892b71f: WK-01–03 delivered. This checkpoint is superseded by the Vendor / Work & Contractors feature exit checks below.

- Current integration work: contractor bill import aliases resolve duplicate BillForm/BillDetail declarations; Vendor governance/history/analysis and contracts report routes now mounted. Vendor Analysis received compact filters/KPI/coverage/search styling and passed 3 responsive browser checks. Vendor/Reports acceptance and module completion are still being verified; do not claim whole modules complete from mounted routes alone.

- Settings UI now uses scoped `.settings-workspace` with operational-style compact card/header/form spacing, shared register toolbar and mobile directory wrapping. Business/permission rules unchanged; production web build checked.

- Live-status audit: six primary Vendor workspaces and ten Work & Contractors workspaces now have passing feature checks. Nested templates, policies, revocations and attendance stay inside their parent workspaces. Whole-module release awaits full regression; primary-screen counts are not feature percentages.

- Client navigation rule: keep one sidebar destination per primary workspace. Scoring templates, qualification policies and revocations remain accessible via their parent Vendor page actions; attendance remains inside Daily Labour Reports. Removed redundant nested sidebar entries; routes and permissions are retained. Module Live counts now count primary workspaces only.

## Vendor final verification (2026-12-09)
- VN-02/03/05/06 + government debarment implemented in `vendors/governance.py`, `governance_api.py`, `intelligence.py`, `eligibility.py`, `integration.py`; vendor migration0002 applied live. Existing procurement0023 dynamic `__latest__` dependencies were pinned to their original pre-existing leaves to prevent new vendor migrations retroactively changing the applied graph; no data was faked/unapplied.
- Shared vendor integrations: explicit router/grants/file-owner registry/workflow links/templates; `sync_vendor_access` preserves accounts/configured routes. Hourly certificate alert job registered. Central eligibility is consumed by Vendor.award_eligible and new WO/PO create/release helpers. QA roles, PM and contracts maker now receive module navigation matching their actual vendor read/assessment grants (fixed QA lead being blocked by shell despite eligible approval).
- Eight vendor acceptance tests pass; final focused document/vendor run: 10 pass. Browser `check-vendor-governance.py`: 168 views, certificate renewal, QA template/assessment, debarment→revocation, three branded PDFs, no page/server failures. Additional History/Analysis checks: 12 role-scoped CSV exports reconcile with filtered rows, other-project denial and both PDFs suppress browser URLs. Full regression completed with 238 passing tests; 13 final focused export/privacy/eligibility checks also pass.

## Work & Contractors feature exit checks (2026-12-09)
- WK-04: `certificates.py` / `certificate_api.py`, checklist + WSW waiver model, source-staleness/sign-off guards; 3 acceptance tests, 63 responsive views and branded signed WCC PDF verified.
- WK-05: `document_api.py` and document services; parent-WO locks, staged publication/revision, exact historical file checksums, external own-party resolver in `iam/contract_parties.py` shared by Authz and file downloads. Two focused acceptance cases pass; 36 role views, publication/revision/CSV checked. Old sign-off evidence cannot be removed. Only primary workspaces remain in sidebar; nested actions stay in pages.
- WK-06: `billing.py` / `bill_api.py`, 8 passing acceptance cases incl ThreadPool same-MB allocation, financial masking, balanced AP, original recovery-limited credit adjustments and independent capped settlements. Browser: 42 views, one-page signed bill PDF, no page/server errors. Fixed missing supporting WO/MB read for AP maker, aliased contractor/procurement BillForm names in App, and gave MB selector an explicit accessible label.
- WK-07–10: `reports.py` / `report_api.py`, six acceptance cases passed in integration run; source-scoped financial accrual basis, versioned assumptions/CTC inputs and immutable snapshots. Browser: 48 views, four report PDFs and frozen snapshot PDF, expected-date revision leaves actual cash unchanged. Finance scope unified with bill masking; PM/planner operational MIS stays available without monetary authority.
- Contract migrations0006 adds billing/settlement fields and report versions; 0007 immutable AP/WO/cash/report/input/line-revision triggers; 0008 blocks updates/deletes of posted bill allocations. All three migrations applied live. Seed + narrow sync templates/grants updated; no full seed run on live, existing credentials retained.
- All feature badges/docs are now synced to verified feature checks. Complete-module release gate passed: 238 full-suite tests plus 13 final focused export/privacy/award tests; TypeScript/Vite and system/migration checks clean. Vendor and Work & Contractors module tiles are Live, matching the verified primary sidebar workspaces.

- Final integration review: Vendor History/Analysis now use dedicated branded `/print/vendor-report/:mode` documents (no filter controls in PDFs), with matching scoped CSV/browser checks in `web/scripts/check-vendor-reports.py`. Procurement award submit/approve retains `VENDOR_NOT_ELIGIBLE` while reporting exact qualification/debarment reasons; final focused tests cover this hold and contract-document CSV privacy. Contracts0007 explicitly depends on procurement0009 so a fresh database creates the immutable-event function before the contract triggers.

## Current module release
Vendor VN-01–06 plus debarment and Work & Contractors WK-01–10 are complete for the approved web/backend scope. Module tiles and sidebar now agree on Live status; nested actions are not duplicated. Validation: 238 full-suite + 13 focused passing tests; 357 role/responsive views across the new Vendor/WK journeys, 12 additional scoped vendor exports and formal PDFs; global settings/filter/browser checks and URL-free A4 PDFs. Backend, Vite and the refreshed expiry-alert worker remain running. Next plan scope is activity QC / snags and client billing; later HR, accounting/Tally and deferred Android are not part of these two completed modules.

## QC & Snags active development (2026-12-09)
- Client next-module priority: complete QC-01–04, SN-01–03 and bridge QA registers as one verified web/backend module. Three owners work in separate Django apps (`quality`, `snags`, `bridge_quality`) and matching quality pages; root owns shared integration, migration sequencing, completion/evidence gates and final release.
- Initial schemas/migrations0001 for all three apps created and applied locally. Module tile says In progress; no new QC/Snag feature marked Live yet. Completion checks will cover WCC sign-off, WO/project closure and activity/structural completion. Earlier completed Vendor/Contracts scope remains Live.

## QC & Snags release (2026-12-09)
- Complete and Live: QC-01–04 (`quality` app), SN-01–03 (`snags` app), ⭐ bridge QA (`bridge_quality` app) with shared completion gates in `core/quality_gates.py` (WCC sign-off, activity finish, WO / project closure) and header alerts `/me/quality-alerts`. Migrations 0001 for all three apps applied live; `sync_quality_access` syncs grants/templates without touching accounts.
- Sidebar: 10 Live workspaces (checklists, escalations, version reports, test plans, pour cards, cube tests, pile tests, bearing & joint, NCR, issues & snags). Launcher tile shows "10 live · Live".
- Snag people pickers now label options `name · role` (`snags/services.py::pick`); `web/scripts/check-quality-snags.py` updated for icon-prefixed button names and preselected multi-select options.
- Global filter system appended at the end of `styles/global.css`: consistent min widths for Space-wrapped selects, one label style, 32 px date inputs, 2-column mobile grid, horizontally scrolling status segments. Sweep: 150 routes / 47 filter screens, desktop + 390 px, zero overflow / uneven-height findings.
- Verification: 51 focused QC/snag/bridge/gate/contracts tests; browser journeys inspections 84 views, snags 54 views, bridge QA 120 views (formal PDFs, no page/server errors); role sweep 132 views across 6 roles. Browser scripts create DEMO-prefixed records on the local DB.
- Next: Sales & Client Billing (SL-01 → SL-07).

## Sales & Client Billing release (2026-12-09)
- Complete and Live: SL-01–07 in the `sales` app (`models.py`, `services.py`, `api.py`, `integration.py`), pages in `web/src/pages/sales/Sales.tsx`. Flow: approved agreement + BOQ → sales order (PM approval) → joint measurement JMR (measurement checker / PM verify) → RA bill + frozen abstract (PM approval) → dispatch packet / acknowledgement / client return → client certificate (finance checker) → receipt (AP/AR maker → finance checker posts, reconcile, reverse) → MIS.
- Existing DBs: run `python manage.py sync_sales_access` (grants + missing approval routes SO, JMR, RAB, CCB, CRC, CRV); accounts, passwords and transactions untouched. Do not re-run `seed_demo` on the live DB.
- Module navigation (`iam/modules.py`) must list every role that holds a sales grant — enforced by `test_every_role_with_a_sales_grant_can_open_the_sales_module`. Receipt form reads `/client-receipts/agreements` (receipt grant), not measurement choices.
- Shared print: `web/src/components/PrintDoc.tsx` (letterhead, meta, parties, tables, totals + amount in words, terms, signatures, status watermark). Sales prints: `/print/sales-order|measurement|client-certificate|money-receipt/:id`, plus `/print/ra-bill/:id`. Sales detail APIs return `company`.
- Global flash messages: `web/src/lib/flash.tsx` wraps `App.useApp().message` into branded top-right cards (3 s auto-hide, max 4); styles at the end of `styles/global.css`.
- Verification: 9 sales tests; `web/scripts/check-sales.py` full journey across 7 roles, 182 views at 360 / 1440 px with zero overflow, 5 PDFs text-checked. Creates DEMO-prefixed records on the local DB.

## Formal PDFs for earlier modules (2026-12-09)
- `web/src/pages/print/ModulePrints.tsx` reuses each record's detail API: `/print/material-request|indent|rfq|comparative|grn|issue-slip|supplier-bill|dpr|bbs|eot|price-variation/:id` (comparative uses the RFQ id). Header buttons via `PrintButton` from `components/PrintDoc.tsx`; approval signatures come from `/…/history` where the detail API has no trail.
- `PrintDoc` fetches the company block from `GET /letterhead` (entity → project → current context) when the API has no `company`; `landscape` prop switches @page; footer with page x of y is a print margin box.
- Verified: all 11 rendered to A4 PDF (7 with live records, DPR/BBS/EOT/PVC with fixtures — no live records yet), buttons present and no overflow at 360 / 1440 px; `core/tests/test_letterhead.py`.

## Labour Management LB-01–07 (2026-12-09)
- Backend app `backend/labour/` (models, services, api, integration, tests); routes `labour-trades|workers|rates|attendance|wages|payments|count`. Approval templates LTR / LBW / LRT / LAT / LWR / LPB; install on existing DBs with `python manage.py sync_labour_access` (already run on the dev DB — do not re-seed).
- Web `web/src/pages/labour/Labour.tsx`; nav `/labour/*` Live; PDFs `/print/wage-register|muster-roll|wage-payment|labour-card/:id`.
- Key rules: identity = last-4 + salted hash (dedupe), induction before activation, inactive workers blocked (PM / HR reactivate), rate precedence 6→1 with same-precedence overlap rejection and immutable approved versions, overlapping confirmed shifts rejected, QR scans upsert one line, unrated / unpayable wage lines blocked and left unconsumed, contractor-paid runs are memo only, failed payments stay due with numbered attempts.
- Verified: `labour/tests/test_labour.py` (10 tests) and `web/scripts/check-labour.py` (live UI journey, 4 PDFs, no overflow at 360 / 1440). Demo users `payroll`, `rate.checker`, `hr.admin` were added on the dev DB without a password (token login in scripts); set passwords from Settings → Users if needed.
## Asset Management AS-01–06 (2026-12-10)
- Backend app `backend/assets/` (models, services, api, integration, tests); routes `assets|asset-issues|asset-disposals|asset-depreciation|asset-maintenance`. Approval templates AST (finance) / AIS (PM) / ADS (finance) / ADR (finance) / AMJ (maintenance checker); install on existing DBs with `python manage.py sync_asset_access` (already run on the dev DB — do not re-seed).
- Web `web/src/pages/assets/Assets.tsx`; nav `/assets/*` Live; PDFs `/print/asset-card|asset-issue|asset-disposal|asset-depreciation|asset-job/:id`.
- Key rules: availability is always derived (status → open custody → blocking maintenance); one open custody per asset (DB partial unique + asset row lock); idempotent return; disposal blocked while in custody or before posted depreciation, one per asset, book value frozen; depreciation unique per asset + period-end (posted), reversal only of the latest posting.
- Verified: `assets/tests/test_assets.py` (6 tests) and `web/scripts/check-assets.py` (live UI journey, 5 PDFs, no overflow at 360 / 1440). Demo users `asset.sky`, `maint.checker` were added on the dev DB without a password; partial demo assets tagged `DEMO-TS-*` exist from script runs.
- Added after AS-01..06: register CSV import (`/assets/import`, `assets/import` with `dryRun`, all-or-nothing), bulk actions (`assets/bulk`), QR label sheet (`/print/asset-labels?ids=`), physical verification (`asset-verifications`, AVF → finance checker, migration `0002`, applied on dev DB with `sync_asset_access`). Tests: 8 in `assets/tests/test_assets.py`; live journey extended in `web/scripts/check-assets.py`. Leftover demo data `DEMO-MIG-*` and AVF docs from script runs.

## Plant & Machinery MC-01–10 (2026-12-10)
- Backend app `backend/plant/` (models, services, api, integration, tests); routes `machines|machine-specs|machine-bookings|machine-meter-resets|machine-logs|machine-downtime|machine-fuel|machine-repairs|machine-services|machine-work-orders`. Templates MCH / MBK / MRJ / MWO (PM), MSP / MMR / MDT / MSV (maintenance checker), MLG (site engineer), MFI (store checker). Install on existing DBs with `python manage.py sync_plant_access` (already run on the dev DB — do not re-seed). Migration `plant 0001` applied on dev DB.
- Web `web/src/pages/plant/Plant.tsx`; nav `/plant/*` Live; PDFs `/print/machine-card|machine-logbook|machine-fuel|machine-repair|machine-service|machine-wo/:id`. Plant work-order components are imported in `App.tsx` with a `Machine` prefix (contracts already has `WorkOrders`).
- Key rules: availability derived (`services.refresh`); booking confirm / dispatch under a machine row lock (overlap, operator, breakdown, repair, certificates, hire window); one open downtime per machine and one active spec per machine (DB partial unique); meter continuity with reviewed reset; fuel issue and repair parts debit stock once (`fuel:<id>`, `repair:<job>:<part>`); work-order close one cost event (`mwo:<id>:cost`, unique).
- Verified: `plant/tests/test_plant.py` (9 tests) and `web/scripts/check-plant.py` (live UI journey across MC-01..10, 5–6 PDFs, no overflow at 360 / 1440; fuel posting is skipped live when SKY has no accepted diesel lot). Demo users `plant.sky`, `operator.sky` added on dev DB without a password; demo machines `DM????-EX` exist from script runs.

## HR — People batch HR-01 / 02 / 04 / 14 (2026-12-10)
- Backend app `backend/hr/` (models, access, services, api, integration, tasks, tests); routes `employees|employee-changes|employee-exits|employee-documents|employee-transfers|vacancies|candidates`. Templates EMP / ECH / EDC / VAC / OFR (HR admin), SEP (manager → HR `approve_hr`), TRF (releasing `approve` → receiving `receive` → HR `approve_hr`). Install on existing DBs: `python manage.py migrate hr` + `python manage.py sync_hr_access` (no re-seed). Transfer destination anchor in `iam/scope_contracts.py`; HR attachments checked via `hr.access.can` in `files/api.owner`.
- Self scope: `RoleGrant.scope='self'` for EMPLOYEE_SELF, resolved in `hr/access.py` (`visible_q`, `can`, `sections`). Employee payload sections: roster · personal (`view_personal` / self) · pay (`view_pay` / self). Aadhaar never stored in full.
- Dated effects: `services.apply_due()` (celery `hr-dated-changes`, hourly, and on HR list / detail reads). Exits close RoleAssignments at the last working day at approval time; transfers re-date assignments at approval time.
- Web `web/src/pages/hr/Hr.tsx`; nav HR People leaves Live; `MyProfile` / `Transfers*` imported in `App.tsx` with `Hr` / `Employee` prefixes (name clashes).
- Verified: `hr/tests/test_hr.py` (7 tests) and `web/scripts/check-hr.py` (live UI journey). Next HR batches: time (HR-10/11/13), payroll (HR-05/08/12), claims & benefits (HR-03/06/07/09), MIS / dashboard / tenant / parking (HR-15–18).

## HR — Time batch HR-10 / 11 / 13 (2026-12-11)
- Models `backend/hr/time_models.py` (imported at the end of `hr/models.py`): Shift, EmployeeShift, Holiday, TimePolicy (per entity), AttendanceDay (one per employee-day, project / site attribution), Punch (one open per employee), Regularization (ARG), AttendancePeriod (ATP), LeaveType, LeaveLedger (append-only, `period_key` idempotent credits), LeaveRequest (LVR), OvertimeClaim (OTC). Services `hr/time_services.py`, API `hr/time_api.py`; migration `hr/0002_time`.
- Routes `attendance` (`me`, `punch`, `team`, `mark`, `register`, `export`, detail), `attendance-regularizations`, `attendance-periods` (`refresh`, `lines-export`), `leave-requests` (`preview`, `choices`, `withdraw` transition), `leave-balances` (`adjust`), `overtime-claims` (`eligible`), `hr-time-setup` (`shift`, `assign-shift`, `holiday`, `holiday-delete`, `policy`, `leave-type`).
- Templates ARG (supervisor), ATP (HR / payroll checker), LVR (manager → HR `approve_hr` with `min_amount` 0.1 — `flow(amount=shortfall)`), OTC (supervisor → HR `approve_hr`). `TEMPLATES` tuples may carry a 4th element = stage `min_amount`. Install: `migrate hr` + `sync_hr_access` (also adds the QR action `hr_punch` → `/hr/attendance/punch?qr={qr}`; `QrLanding` substitutes `{qr}`; `qr/api.py` now lists self-scope actions).
- Defaults are created lazily per company (`ensure_defaults`): GEN 09–18 + NIGHT 21–06 shifts (Sunday off), policy, CL / SL / EL / CO / ML / PTL / LOP / PER, national holidays this + next year. Housekeeping `apply_time_due()` (celery `hr-attendance-exceptions`, hourly): stale open punches → missing out-punch; comp-off FIFO lapse.
- Locking: any AttendancePeriod `in_review` / `approved` covering a date refuses punches, marks, regularisations, leave (submit / approve / withdraw), OT and holiday edits (PERIOD_LOCKED). Approval guard `manager_guard` (no self-approval; HO requests → reporting manager or HR).
- Web `web/src/pages/hr/Time.tsx` (shared helpers exported from `Hr.tsx`); CSS `.punch-panel`, `.att-cal*` in `global.css`. Geolocation needs HTTPS — on plain http (LAN dev) the location is "denied" and recorded as an exception under the default flag policy.
- Verified: `hr/tests/test_time.py` (5 tests) and `web/scripts/check-time.py` (live UI journey; it cancels its freeze draft so the demo month stays open). Payroll followed in batch 3 (below).

## HR — Payroll batch HR-05 / 08 / 12 (2026-12-11)
- Models `backend/hr/payroll_models.py` (imported at the end of `hr/models.py`): PayrollConfig (PSC, statutory rules, effective month), EmployeeLoan (LON) + LoanEvent (append-only ledger; outstanding = sum) + LoanRevision (LRV), PayrollRun (PRN) + PayrollLine (frozen `rates`, components as JSON, project split) + PayrollAdjustment, PayrollInputUse (unique `OTC:<claim>` / `LOAN:<loan>:<YYYY-MM>` keys lock inputs to one run), PayrollPosting (balanced, unique `source_key`). Services `hr/payroll_services.py`, API `hr/payroll_api.py`; migration `hr/0003_payroll`.
- Routes `payroll-configs`, `employee-loans` (`disburse` transition with the UTR as note), `loan-revisions`, `payroll-runs` (`refresh`, `hold`, `adjust`, `adjust-remove`, `lines/<id>`, `register-export`, `ecr`, `esi-export`, `bank-export`; transitions `post` / `publish` / `reverse` beyond the workflow ones), `payslips` (published lines; employee sees own). Templates PSC (payroll checker), LON (HR → finance), LRV (payroll / finance checker), PRN (payroll checker). `FINANCE_CHECKER` now sees the HR module. Install: `migrate hr` + `sync_hr_access`.
- Posting source keys: `payroll-run:<id>:accrual` / `:reversal`, `loan:<id>:disbursed`, `loan-revision:<id>:settled`. Accounts are operational names (SALARY_AND_WAGES, EMPLOYER_PF_CONTRIBUTION, NET_SALARY_PAYABLE, PF_PAYABLE, ESI_PAYABLE, PROFESSION_TAX_PAYABLE, TDS_PAYABLE_SALARY, EMPLOYEE_LOANS_ADVANCES, BANK_PAYMENT_CLEARING …) for the Phase E GL mapping.
- Web `web/src/pages/hr/Payroll.tsx` (runs, run detail with slip drawer / adjustments / journal / rules used, payslips + `/print/payslip/:id`, loans + revisions, PF & statutory rules).
- Verified: `hr/tests/test_payroll.py` (3 tests) and `web/scripts/check-payroll.py` (live UI journey on a month 6 months back — it freezes that month, signs off rules if none, gives emp.sky a DEMO bank account if blank, and posts / publishes a DEMO run; it creates the `payroll.checker` demo login if missing). Note: pytest uses `--reuse-db`; after changing a migration run once with `--create-db`.

## HR — Benefits & property batches HR-03 / 06 / 07 / 09 / 15 / 16 / 17 / 18 (2026-12-11) — HR module complete
- Models `hr/benefits_models.py` (ExpenseCategory, ExpenseClaim CLM + lines, PaidExpense unique fingerprint, InsurancePolicy INS + enrolments + claim refs, ReviewCycle EVC + Evaluation) and `hr/property_models.py` (TenantCase TNC, RehabUnit, TenantAllotment ALT with `one_active_final_allotment_per_unit` / `_per_case` constraints, ParkingBay, ParkingAllocation PRK). Services `hr/benefits_services.py`, `hr/property_services.py`; API `hr/benefits_api.py`, `hr/property_api.py`, `hr/insights.py` (MIS + dashboard). Migrations `hr/0004_benefits`, `hr/0005_property`. Install: `migrate hr` + `sync_hr_access`.
- Payroll link: approved payroll-channel claims enter `calc_line` as a reimbursement (input key `CLM:<id>`), settled on `post_run`, unsettled on `reverse_run`.
- Templates CLM (manager → finance checker `approve_finance`), INS / EVC / PRK (HR admin), TNC (PM), ALT (PM, then ORG_ADMIN `approve_override` only for overrides). Celery: `flag_expired_insurance`, `expire_parking_allocations` every 6 h. Assistant tools `search_hr_benefits`, `search_hr_property`.
- Web `web/src/pages/hr/Benefits.tsx`, `Property.tsx`, `Insights.tsx`; all HR nav items ready.
- Verified: `hr/tests/test_benefits.py` (4) + `hr/tests/test_property.py` (3), full backend suite green, `npm run build`, and `web/scripts/check-hr-benefits.py` (opens every new HR page per role without JS errors / 5xx and runs a DEMO claim submit → manager approve; creates the `benefits`, `redev.sky`, `parking` demo logins if missing). Python Playwright now lives in a venv (Homebrew Python 3.15 has none): `python3 -m venv <dir> && <dir>/bin/pip install playwright && <dir>/bin/playwright install chromium`.

## Accounts — Books batch AC-01 / 02 / 08 / 13 (2026-12-11)
- New app `backend/accounting` (models AccountGroup, GlAccount GLA, FiscalPeriod, PostingPolicy PPM, Voucher JV + VoucherLine, SourceEvent; services `accounting/services.py`; API `accounting/api.py`; workflow templates / grants in `accounting/integration.py`). Migration `accounting/0001_initial`. Install on an existing DB: `migrate accounting` + `python manage.py sync_accounting_access` (do not re-run `seed_demo` on live).
- Ledger sync: Celery beat `accounting-ledger-sync` every 900 s (`accounting.tasks.sync_ledger`); also "Sync now" on `/accounts/postings` and after a policy is signed. Collectors read procurement / contractor AP events, sales receivable events and HR payroll postings; each source key posts once (DB unique).
- Setup per entity: `/accounts/books` → Install standard chart (finance checker) → review / approve draft posting policy at `/accounts/policy` (finance checker, not the drafter).
- Web `web/src/pages/accounts/Books.tsx`; nav accounts leaves books / coa / ledgers / policy / journals / postings / trial-balance / periods are ready, the rest stay roadmap. Assistant tool `search_accounts`.
- Verified: `accounting/tests/test_ledger.py` (4), full backend suite, `npm run build`, `web/scripts/check-accounts.py` (installs books if missing, signs the policy with a second finance user, syncs, posts + reverses DEMO JVs, checks TB balanced and opens every accounts page per role without JS errors / 5xx; creates the `accountant` demo login if missing).

## Accounts — Payments, statements, tax, forecasting & Tally (AC-03..07 / 09..12, ⭐ TDS, ⭐ project P&L, TL-01) (2026-12-11) — Accounts module complete
- Same `accounting` app. Payments: `accounting/payments.py` (vendor payment VPY), `accounting/bankreco.py` (statement import, matching, BRS), API `accounting/payment_api.py`. Reports: `accounting/statements.py` (P&L, project P&L, balance sheet, cash flow, expenses, signed statements FST), `accounting/tax.py` + `tax_papers.py` (GST / TDS working, TXW), `accounting/forecast.py` (FCS), `accounting/tally.py` + `xlsx.py` (TLX), models in `accounting/report_models.py`, API `accounting/reports_api.py`. Migrations `0002_payments_bank`, `0003_reports_tally` (applied on dev DB; then `python manage.py sync_accounting_access`).
- Routes: `customer-payments`, `vendor-payments`, `bank-reco`, `bank-reconciliations`, `reports/{pnl,balance-sheet,cash-flow,project-pnl,expenses}`, `financial-statements`, `tax-working`, `cash-forecasts` (not `/forecasts` — project budgets own it), `tally-exports`.
- Web: `web/src/pages/accounts/Payments.tsx`, `web/src/pages/accounts/Reports.tsx`; every Accounts nav leaf is now ready (`/accounts/forecast` redirects to `/accounts/forecasts`). Assistant `search_accounts` covers all kinds.
- Verified: `accounting/tests/test_payments.py` (3) + `accounting/tests/test_reports.py` (4), full backend suite, `npm run build`, `web/scripts/check-accounts-reports.py` (prepares a DEMO P&L snapshot, DEMO forecast and a Tally batch, opens every payments / statements / tax / forecast / Tally page per role: 0 JS errors, 0 5xx). Playwright needs a venv (Homebrew Python has none).
- Dev-data notes: DEMO forecast `FCS/APC/2026-27/00001` and a draft P&L statement exist; Tally batch `TLX/APC/2026-27/00001` (empty Nov period) was cancelled. Tally ledger mappings are not yet filled on the dev DB — use "Suggest for blanks" on `/accounts/tally/mappings` before the first real batch.

## Cross-module audit (2026-12-11)
- New ledger collectors in `accounting/services.py` (`_collect_stores`, `_collect_assets`, `_collect_labour`) + default keys in `DEFAULT_RULES`; `with_default_rules` used by `posting-policies/revise`. Budget actuals `projects/budgets.py::_actuals` (material + sub-contract + labour + equipment), WO commitments. `contracts/billing.py::_qc_hold` (QC_BILLING_HOLD) and settlement check subtracts Accounts vendor-payment reservations.
- Dev DB: 27 new module postings (assets 22, labour 3, stores 2) sit in `/accounts/postings` as UNMAPPED_KEY until finance revises the posting policy (open signed policy → Revise → submit → second finance user signs). This needs a human sign-off; it was deliberately not automated.
- Tests: `accounting/tests/test_module_links.py` (2).

## Module overview pages (2026-12-11)
- `web/src/pages/ModuleHome.tsx` renders every module root from `navFor` / `moduleOfPath` (no per-module code). Routes wired in `web/src/App.tsx` before the `*` catch-all; `/accounts` home moved to `/accounts/books`.
- Launcher tile → overview when the module has children; sidebar flyout header is a button to the overview.
- Styles: `.module-home`, `.module-tiles`, `.module-tile` in `web/src/styles/global.css`.
- Check: `pwvenv/bin/python web/scripts/check-modules.py` (mgmt + accountant, skips modules the role is not granted).

## ⭐ IT Helpdesk IT-01..06 (2026-12-11)
- App `backend/helpdesk/` (models, services, api, middleware, integration, tasks); routes `/it-tickets`, `/access-requests`, `/system-health`.
- Install on an existing DB: `migrate helpdesk` + `sync_helpdesk_access` (role IT_SUPPORT, grants, ACR route). Dev DB done. Demo users `it.support`, `it.lead` exist only on a fresh seed — on the live dev DB assign IT_SUPPORT in Settings.
- `HealthMiddleware` sits after `TraceIdMiddleware`; slow threshold `HEALTH_SLOW_MS` (default 2000). Beat task `helpdesk-sla-sweep` every 5 min — restart worker/beat after deploy.
- Backup job must call `python manage.py record_backup --status ok|failed [--size N --location … --restore-tested]`.
- Web: `web/src/pages/helpdesk/Helpdesk.tsx`, header `components/ReportIssue.tsx` (bug icon; last failed request kept in sessionStorage `bs.lastError`). Check: `web/scripts/check-helpdesk.py` (withdraws its own ticket).
- UI clean-up same day: no SRS / phase / LIVE / roadmap labels on launcher, module pages, sidebar flyout; flyout stays inside the viewport (`shiftY`); active module auto-scrolls into view.

## Ask Span tool contracts AI-03 / AI-05 / AI-06 (2026-12-11)
- `backend/assistant/contracts.py`: list_contexts, search_records, get_record, get_kpi, find_sop, prepare_draft, create_review_link (schemas in `tools.CONTRACT_TOOLS`, prepended to `TOOLS`). Add a record type by adding a row to `RECORDS` (model label + allowlisted fields) — never add sensitive fields.
- `tools.call()` is the only entry point from the gateway: allowlist + `ToolCall` log (masked args). Models `AssistantDraft`, `ToolCall` (migration assistant 0001).
- Review link → `MrForm` reads `?draft=&t=`, prefills, posts `/assistant/drafts/{id}/used` after save.
- Tests: `backend/assistant/tests/test_contracts.py`.
- Dev DB: 2026-12-11 demo IT users `it.support` / `it.lead` (IT_SUPPORT, APC) created like the seed. Posting-policy Revise → Sign still needs two finance users in the UI (automation blocked by policy).

## Phase F quality batch (2026-12-11)
- E2E journeys: `backend/core/tests/test_e2e_01..06_*.py` (reuse module test helpers; each signs the posting policy via `accounting.tests.test_payments.ready`).
- CLRA: `labour/services.py` `_clra_check` (submit + confirm), `CLRA_THRESHOLD = 20`; register `GET /labour-count/contractors-register?project=`; licence = vendor document type `labour_license`.
- Parking tenant party: `ParkingAllocation.tenant_case` (hr 0006); REDEVELOPMENT_OFFICER has parking draft rights (`sync_hr_access` run on dev).
- Backup: `BACKUP_PASSPHRASE=… scripts/backup.sh` nightly; `scripts/restore-drill.sh` monthly; both record on System health. Keep the passphrase in the secret manager.
- Security: `config/settings.py` non-debug block; renamed colliding `schema` attributes (`iam/settings_api.py` → `form_schema`, `projects/rate_schedule_api.py` → `input_schema`).
- Production server: `gunicorn config.wsgi:application -w <2×CPU+1> --threads 4` (added to requirements); never `runserver` — it times out at ~100 simultaneous requests.
- Checks: `web/scripts/check-responsive.py`, `web/scripts/check-assistant-draft.py`, `scripts/perf-check.py` (NFR-01; run against production-like workers for acceptance).

## Data-entry reduction AUTO-01..05 (2026-12-11)
- App `backend/autofill` (models: FieldProvenance, RecentSelection, FormTemplate, ImportJob/ImportRow, DocumentExtraction, FormSession; migration 0001 applied on dev; `sync_autofill_access` run).
- Routes: `/field-provenance`, `/recent-selections`, `/form-templates` (+ `/{id}/use`), `/import-jobs` (+ `/{id}/commit`, `/template?kind=`), `/document-extractions` (+ `/{id}/review`), `/voice-drafts`, `/form-metrics` (+ `/summary`).
- Web: `web/src/lib/autofill.ts` (useProvenance, useFormMetrics, useRecent), `components/Autofill.tsx` (SourceTag, TemplateMenu, VoiceCapture, MissingAsk, ImportButton), `components/DocumentCapture.tsx` (OCR review drawer from RecordAttachments), page `/settings/data-entry`.
- DPR prefill now returns `previous` (latest earlier DPR of the site) for "Copy previous DPR".
- Dockerfile adds `tesseract-ocr-hin` (OCR runs `eng+hin` when present; installed in the running container too).
- New dependency `openpyxl==3.1.*` for .xlsx import (pip-installed in the running container; rebuild image picks it up).
- Check: `web/scripts/check-autofill.py`; tests `backend/autofill/tests/test_autofill.py` (9).

## Reports module, PDFs and UI consistency pass (2026-12-11)
- `core/audit_api.py`: `AuditViewSet` (`/audit-events`, facets, CSV export; `audit_trail` grant, entity scope + null-entity events), `ExportLogViewSet` (`/export-log`, `printed`), and `ExportAuditMiddleware` (logs API file downloads as `data.export`). Web `main.tsx` posts `beforeprint` to `/export-log/printed`. Grants sync: `manage.py sync_reports_access`.
- Web `pages/reports/Reports.tsx`: `/reports/center`, `/reports/exports`, `/reports/audit`.
- New A4 prints: `pages/print/AccountsPrints.tsx` (`/print/journal/:id`, `/print/payment-voucher/:id`, `/print/brs/:id`) and `pages/print/HrLetters.tsx` (`/print/offer-letter/:id`, `/print/relieving-letter/:id`). They reuse the detail APIs, so field access (offer CTC) is unchanged.
- CSS: grid tracks use `minmax(min(Npx,100%),1fr)` so they never overflow a 360–390 px phone. Use the same pattern for new grids.
- Tests: `core/tests/test_reports_audit.py` (3).
- `lib/api.ts errorText`: a bare 404 "Not found" (record outside role/project scope) or generic 403 now reads as a plain "not in your role / project access" message on every page that shows `errorText`.
- Crawl (superadmin + eng.sky, 191 routes, desktop + 390 px): no overflow, no "Coming soon", no page errors. Remaining eng.sky 403/404 are role-scope denials by design.

## Role dashboards (2026-12-11)
- API `core/dashboard_api.py` → `GET /dashboard/role?entity&project&site`:
  - `FOCUS` (role → lead modules), `SECTIONS` (one builder per module plus `me`), and the chart helpers `by_field` / `monthly` / `daily`.
  - A section is shown only for modules in `for_roles` with a view grant on that register.
  - Errors in one section are logged and skipped, so the rest of the dashboard still loads.
- Web: `pages/Dashboard.tsx` and `components/Charts.tsx` (`ColumnChart`, `TrendChart`, `DonutChart`, `BarList`, `ChartSpec`). CSS is under `.dash-*` / `.chart-*`.
- To add a widget, append to the module builder and use links that exist in `App.tsx`. Status colours come from `STATUS` in Charts.tsx.
- Tests: `core/tests/test_role_dashboard.py` (3).

## Notifications, email reminders, search, inbox and header polish (2026-12-11)
- `backend/notify/`:
  - `models.py`: `Notification` is unique per (user, source_key) and keeps read, emailed and resolved state. `Preference` holds the email flags, reminder hours, digest time and days, and quiet hours.
  - `services.py`: `sync`, `deliver`, `digest`, `sweep`, and the `mailable` guard (reserved / demo domains get no mail).
  - `api.py`.
  - Celery beat entry `notify-sweep` runs every 300 s. **The worker must be restarted** to load it.
- `core/api/quality_alerts.alerts_for(user)` is now reusable (used by the sweep).
- `core/search_api.py` → `GET /search?q=&entity=`. The `MODELS` map is resource → model; add a register there to make it searchable.
- `core/api/views.my_approval_history` → `/me/approvals/history?kind=submitted|decided`. It re-checks view access per record.
- Web:
  - `components/NotificationCenter.tsx`;
  - `pages/notify/Notifications.tsx` (list + settings rows);
  - `components/CommandPalette.tsx` (record search + recent);
  - `pages/Inbox.tsx`;
  - `components/ReportIssue.tsx` (urgency cards, paste screenshot);
  - `components/Assistant.tsx` (starter cards by module, wide mode, copy, follow-ups; opens on the `bs:assistant-open` event);
  - the Help menu in `Shell.tsx`;
  - Report Center masonry.
- `lib/api.ts` no longer stores 400 / 401 / 404 / 409 / 422 as the "last error" offered to IT.
- Tests: `notify/tests/test_notify.py` (8).
- Ask Span guided flow: `FLOW` in `components/Assistant.tsx`. Menu nodes hold options (`next` / `go` / `ask` / `event`, filtered by `mod`). "Find a record" switches the input to `/search`.
- Pagination audit (2026-12-11): `core/api/paging.window()` provides `?cursor=<offset>&limit=` with `nextCursor` and `total`.
  - Applied to the DPR register, customer payments and contract worker attendance. All three were silently capped at 200 or 500 rows. Customer-payment CSV and summary totals were computed on the capped rows; they are now computed on the full queryset.
  - Web: `lib/paged.tsx` (`usePagedList`, `LoadMore`).
  - Monthly registers (statements, tax papers, Tally batches, forecasts) keep 200–300 caps, which equals decades of data.
  - Other registers already use DRF cursor pagination with Next page.
  - Test: `core/tests/test_paging.py`.
- Dashboard: the module tab strip is replaced by a *My focus / All modules* toggle plus a *Jump to module* select (no horizontal scrollbar).
- Emails: `notify/templates/notify/email.html` uses the same branded design as the sign-in OTP mail (inline CID logo, accent bar, category-coloured rows, Overdue badge, stat tiles on the daily summary, CTA, settings footer). Wall-clock rules (digest time, quiet hours, due times, dashboard 'today') use IST through `ist()`; server TIME_ZONE stays UTC.

## Android app UI + MB-02 (2026-12-11)
- Update: Ask Span chat (`Span.kt`: markdown replies, record links → native tabs or web, guided menu, starters, retry, typing indicator); premium pass in `Ui.kt`/`Screens.kt` (floating nav with centre Scan QR, Span floating button, hero card, skeletons, redesigned Profile). `readTimeout` raised to 75 s for AI answers.
- `android/app/src/main/java/com/apicon/bridgelink/`:
  - `Ui.kt`: theme, `CurvedHeader`, `SectionCard`, `KpiTile`, `Pill` and Canvas charts. `ChartSpec` renders the same `/dashboard/role` contract as the web.
  - `Screens.kt`: Auth, AppShell (bottom nav and QR FAB), Home, Approvals and `DecisionSheet`, Search, Alerts, Profile, QR actions.
  - `BridgeViewModel.kt`: tabs, parallel dashboard load, `decide`, notifications, search, prefs.
  - `ErpApi.kt`: any HTTP verb, Idempotency-Key, 409 conflict, single-flight token refresh.
- Backend: `/me/approvals` items carry `decideApi`, built from `core.api.views.DECIDE_API` (80 registers) and verified by test. Registers that need extra decision inputs are left out, so the app opens the ERP for them.
- Build: `JAVA_HOME=/opt/homebrew/opt/openjdk@17/... ./gradlew --offline assembleDebug`. Install on AVD `Medium_Phone_API_37.0`. The emulator reaches the dev server at `10.0.2.2:8000` / `:5173`.
- Tests: `testDebugUnitTest`, `connectedDebugAndroidTest` (ShellTest, VaultTest).


## Vendor quote links (2026-12-11)
- `procurement/quote_links.py` (sign / resolve / send), `procurement/tasks.py` (`procurement.send_quote_links`), public views `public_quote` / `public_quote_decline` in `rfq_api.py`, web `pages/quote/VendorQuote.tsx` at `/quote/:token`.
- Migration `procurement.0027_rfq_quote_links` (applied to dev DB). The Celery worker must be restarted once so it registers the new task (until then, sending falls back only if the broker is down).
- Vendor emails come from Vendor → contacts. `notify.services.send_branded` is the shared branded mail helper.

## Android in-app ERP viewer (2026-12-11)
- `ErpWeb.kt` (`ErpWebScreen`), `BridgeViewModel.openInApp(path)`; `MainActivity.openWeb` now routes there. File chooser via `FilePick` + `GetMultipleContents`.

## Android native modules (2026-12-11)
- Backend `core/mobile_api.py` (+ `approval_item` helper in `core/api/views.py`); Android `Modules.kt`; nav: Home · Modules · Scan QR · Approvals · Alerts (Profile from Home header). Web `Shell.tsx` renders content-only when the user-agent contains `BridgeLinkApp/`.

## AWS go-live kit (2026-12-21)
- `deploy/aws/README.md` is the runbook (resources, server prep, first deploy, updates, Android release, ops, go-live gate). `deploy/aws/docker-compose.prod.yml` + `deploy.sh` (build → `check --deploy` → migrate → collectstatic → up → health). `web/Dockerfile` + `web/Caddyfile` (HTTPS, SPA fallback, `/api` `/admin` `/q` → backend, `/static` from shared volume). Backend image runs gunicorn as non-root; `.dockerignore` keeps `.env` out of images.
- Settings: `S3_ENABLED=1` uses the IAM role (no keys), `DB_SSLMODE`, `CSRF_TRUSTED_ORIGINS`, `STATIC_ROOT`, spectacular check warnings silenced. `GET /api/v1/health` (db + redis).
- Live DB: `python manage.py bootstrap_live --admin-email … --entity-code … --entity-name …` (password from `BOOTSTRAP_ADMIN_PASSWORD` or prompt). `seed_demo` now calls the shared `foundation(org)`. Never run `seed_demo` live.

## Mobile app admin control (2026-12-21)
- `core/app_config.py` (model `core.MobileAppConfig`, migration core 0007): `GET /mobile/config` (anonymous part = update/maintenance/support/features), `GET/PUT /settings/mobile-app` (admin). `gate()` is called from `iam/authentication.py` (every JWT request) and `iam/auth_api._tokens` (sign-in) only when `X-Client: android`. Hidden modules filtered in `core/mobile_api._scoped`. Cached 60 s per org, cleared on save.
- Web `pages/settings/MobileAppControl.tsx` at `/settings/mobile-app` (Settings → Organisation → Mobile App). Android: `ErpApi` sends `X-App-Version` (= versionCode — bump it on every release), VM `cfg`/`gate`/`feature()`, `GateScreen`, `AppNotices`, server quick actions (`quickIcon`), config reload on resume.

## Work Tasks (2026-12-17)
- Backend app `worktasks` (models, services with level rule, api), `notify` category `task` + reminders hook in `notify.services.sync`, module `tasks` for every internal user (`iam/modules.py`). Web `pages/tasks/Tasks.tsx` at `/tasks` (+ nav/launcher). Android `Tasks.kt`.
- 2026-12-22 upgrade: migration `worktasks.0002_checklist_todo` (models `WorkTaskItem` checklist, `TodoItem` personal to-do; dev DB migrated). API: `POST /work-tasks/{id}/items`, `PATCH|DELETE /work-tasks/{id}/items/{itemId}`, `checklist` on create, list `status=today|overdue|board`, counts `today` + `closedWeek`, rows carry `checklist {done,total}`; `GET|POST /todos`, `PATCH|DELETE /todos/{id}`, `POST /todos/clear-done`, `POST /todos/{id}/assign`. Web: tabs My To-Do / My tasks / Assigned by me / Everyone (`?view=`), stat cards, grouped list (Overdue/Today/Tomorrow/This week/Later), Board view (`?layout=board`), 4-step progress + checklist in the drawer; `pages/tasks/Todo.tsx`. Tests: `worktasks/tests/test_worktasks.py` (6). Android does not show checklist/to-do yet.

## Website careers link (2026-12-21)
- `hr/careers_api.py`, migration `hr.0007_website_careers` (vacancy `on_website`, `website_text`; candidate `applied_for`, `website_ref`). Dev DB migrated.
- Go-live: set `CAREERS_API_KEY` (long random) in `deploy/aws/.env.production` and the same value as `BRIDGELINK_KEY` on the website, with `BRIDGELINK_URL=https://<erp domain>`. `CAREERS_ENTITY_CODE` picks the company for applications without a vacancy.
- Live check: `web/scripts/check-careers.py <output folder>` (ERP and website running locally).
- The website header has a Login button that opens the ERP `/login` (website env `BRIDGELINK_LOGIN_URL`).
- Tests run 2026-12-21: `hr/tests/test_careers.py` and `hr/tests/test_hr.py`, 11 passing. The full suite was stopped part way (slow password hashing): the first 135 tests passed, the rest were not run.

## Web Search (2026-12-22)
- `backend/core/websearch.py` → `GET /api/v1/web-search` (throttle `websearch` 30/min, cache 10 min). Setting `SEARXNG_URL` (empty = off, 503 SEARCH_OFF). Engine config `deploy/searxng/settings.yml` (Bing, Brave, DuckDuckGo; news: Bing/Brave; images: Bing/Brave). Dev compose service `searxng` (host port 8089 for debugging only); prod compose service `searxng` with `SEARXNG_SECRET`, no port published.
- Web `pages/search/WebSearch.tsx` at `/search`, nav item "Web Search" (module `search`), ⌘K row "Search the web for …".
- Tests: `core/tests/test_websearch.py` (4 passing). Browser check: desktop + mobile screenshots, no JS errors.
- Google-style redesign (same day): `GET /web-search/suggest` (SearXNG autocompleter = Google suggestions, throttle `websuggest` 240/min, cached 1 h, empty list on any failure), Videos tab, `total`, infobox `facts`, Wikipedia summary moved from answers to the panel; engines now Google (usually refused) + Brave, DuckDuckGo, Yahoo, Bing, Wikipedia/Wikidata (need `general.contact_url`), YouTube, currency. Throttle `websearch` 60/min (All tab fetches images + videos rows too). Favicons load from icons.duckduckgo.com in the browser. 7 tests passing.
- Team Chat page now fits the screen (no page scroll; footer hidden on `/chat`, CSS `.app-main:has(.ch)`).

## Calendar + Jitsi meetings (2026-12-22)
- Backend app `meetings`: `Event` (organiser, start/end, all-day, repeat none/daily/weekdays/weekly/monthly + until + `skip_dates`, reminder minutes, online + random `room`, optional project, colour, cancelled, version) and `Attendee` (response pending/yes/maybe/no). Repeats are expanded on read in India time (`services.occurrences`). Rules in `meetings/services.py`, endpoints in `meetings/api.py` docstring. Notify category `meeting` (notify 0004; bell only, no email). Celery beat `meeting-reminders` every 60 s (`meetings.tasks.meeting_reminders`; one reminder per occurrence per person). Module `calendar` for every internal user.
- Jitsi: `JITSI_URL` (default https://meet.jit.si); room `BridgeLink-<20 hex>`; the link is only shown to the organiser and invitees and opens in a new tab (meet.jit.si limits embedded iframes, so no embed). A self-hosted Jitsi can replace it by changing `JITSI_URL`.
- Web `pages/calendar/Calendar.tsx` at `/calendar` (Day/Week/Month/List, editor with busy warning, event view with Join / RSVP / .ics / cancel this day or all, Meet now). Work tasks (assignee, active) and dated to-dos are overlaid (Tasks tick box).
- Tests: `meetings/tests/test_meetings.py` (5 passing). Browser check: create with invitee + Jitsi link, week / month / list, invitee answers Yes on a phone-size screen; no JS errors. Dev DB has one demo meeting "Pier P3 pour review" (pm.sky → eng.sky) made through the UI.

## Mail (2026-12-22)
- Backend app `mail`: `MailAccount` (password Fernet-encrypted, key `MAIL_SECRET_KEY` or derived from `SECRET_KEY`; changing the key means people re-enter passwords), `SentLog` (no message text). `mail/services.py` does IMAP/SMTP (imaplib/smtplib, TLS on 993/465 or STARTTLS on 143/587, other ports refused), refuses servers that resolve to private addresses (SSRF), cleans HTML with `nh3` and blocks remote pictures until asked. Endpoints in `mail/api.py` docstring. Throttle `mailsend` 30/hour. Module `mail` for every internal user. New deps: `cryptography`, `nh3`.
- Web `pages/mail/Mail.tsx` at `/mail` (three panes; mail shown in a sandboxed iframe with its own CSP; compose window), sidebar badge via `useChatBadge(..., "/mail/unread", 120000)`.
- `MAIL_ALLOW_PRIVATE_HOSTS=1` only for local test servers (allows any host/port, plain IMAP/SMTP) — never on live. Go-live: set `MAIL_SECRET_KEY` (long random) in `deploy/aws/.env.production`.
- Tests: `mail/tests/test_mail.py` (6 passing, fake IMAP/SMTP). Browser check against a throwaway local GreenMail container (connect, read, show pictures, download, reply, send with attachment, archive, Sent, mobile): no JS errors. Test mailbox removed afterwards.

## Team Chat (2026-12-22)
- Backend app `chat` (models Conversation / Member / Message / Reaction, Postgres sequence `chat_change_seq` created in `chat.0001`), `chat/services.py` (rules), `chat/api.py` (endpoints listed in its docstring). `notify` category `chat` (migration notify 0003). Module `chat` for every internal user (`iam/modules.py`). Files stored under `chat/` in default storage (S3 in production).
- Web `pages/chat/Chat.tsx` at `/chat`; sidebar badge via `lib/chat.ts` (`/chat/unread` every 30 s); the Ask Span floating button is hidden on `/chat`.
- Voice messages: `Message.kind="voice"` + `duration` (chat 0002). Browser MediaRecorder (WebM/Opus; MP4 on Safari) → multipart `voice=1&duration=`; server checks the audio signature (WebM/Ogg/MP4), 1–300 s, 10 MB. Player in `VoiceNote` (Chat.tsx) loads the file only on first ▶.
- Tests: `chat/tests/test_chat.py` (6 passing). Browser check with two users (message, reply, photo, blue ticks, group, mention, mobile): no JS errors.


## Hiring flow — resume match to joining (2026-12-22)
- Backend: `hr/resume_match.py` (pypdf text + score), `hr/hiring.py` (auto-screen, rounds → meetings Event/Jitsi, letters, signed candidate link `bridgelink.candidate-portal` with per-candidate nonce rotated per letter, 7-day offer lapse, BGV), `hr/hiring_api.py` (public `/public/join/...`, `letter-templates`), models `LetterTemplate`, `BgvItem` (`hr/hiring_models.py`), migration hr 0008. Beat `hr-offer-lapse` hourly. Default templates are created on first use per org.
- New dependency `pypdf` (requirements.txt) — rebuild backend/worker images on deploy.
- Web: `pages/hr/Hiring.tsx` (MatchCard, RoundsPanel, LettersPanel, BgvPanel, ScreeningCard, LetterTemplates), `pages/careers/CandidatePortal.tsx` at `/join/:token`.
- Mails go to candidates only for mailable addresses (example.com / .demo never mailed); if not mailed, HR gets the link to share. Dev backend points at the real SMTP — use example.com addresses in checks.
- Tests: `hr/tests/test_hiring.py` (5). Browser check: auto shortlist 98% / auto reject 10%, plan + schedule 3 rounds (one video), results, offer sent, candidate accepted on a 390 px phone, joining letter, 7 documents uploaded, verified, cleared → confirmed; no JS errors.

## Android — Workspace tiles (2026-12-22)
- `Screens.kt` `WorkspaceCard` (Chat, Mail, Calendar, To-Do `/tasks?view=todo`, Web Search) opens routes in the in-app viewer; `BridgeViewModel.badges` from `chat/unread` + `mail/unread` on dashboard load.
- `ErpWeb.kt`: `onPermissionRequest` grants only RESOURCE_AUDIO_CAPTURE for our origin after the RECORD_AUDIO runtime prompt (`MicPermission`, MainActivity); `DownloadBridge` JS interface + shim turns `<a download href="blob:">` into a file in Downloads (MediaStore, API 29+; app files dir below).
- Microphone in a WebView needs a secure page: works on https (release) and on `127.0.0.1` with `adb reverse`; not on `http://10.0.2.2`.
- Build: JDK 17 (`/opt/homebrew/opt/openjdk@17`), `ANDROID_HOME=~/Library/Android/sdk`; `./gradlew assembleDebug testDebugUnitTest` passes. Not yet checked on a device (the running emulator was stuck on a system update screen).

## Live: bridgelink.apicon.in (2026-12-22)
- Runs on the apicon.in EC2 (ap-south-1, t3.small) beside the website: `~/bridgelink` with `deploy/aws/docker-compose.prod.yml` + `docker-compose.shared.yml` (db, redis, searxng, backend, worker, beat, web). Secrets only in `~/bridgelink/deploy/aws/.env.production` (mode 600, generated on the server).
- The website's Caddy (`Apicon Website/deploy/Caddyfile`) holds 80/443 and forwards `bridgelink.apicon.in` to the `bridgelink-web` container on the `apicon-website_default` network.
- **Client data loaded (2026-12-22)** from the client's HR / Policy / Recruitment files with a one-off ORM import (script and data kept outside the repo; live DB backed up first): 4 legal entities (APC Pvt Ltd, ARI proprietorship / Aquatic Pumps Industries, KCP, INF — matching the payroll companies), 125 employees (84 active, 41 separated, codes 10001…), 180 verified employee documents, 4 HR insurance policies with 141 enrolments, 27 vehicles/plant with RC + policy PDFs, 752 company documents (Office files converted to PDF), holidays 2023–26, 32 closed candidates. Open with HR: 47 joining dates were taken from the first payroll month (notes say "confirm"); exit dates of separated staff are blank.
- CI backend tests run as 4 matrix shards (`CI_SHARD=i/4`, see `backend/conftest.py`) × 4 xdist workers, each worker on its own Redis db.
- Deploy is gated by the fast `smoke` job (check, migration check, auth, access audit, role sync, mail routing; ~5–7 min), not the full suite. The 4 shards still run on every push: a red shard after a deploy means fix forward at once.
- Go-live data: Settings (or HR) → Go-live data import. Download the workbook, departments fill their sheet, upload once → Check → Import. Code: `backend/autofill/onboarding.py`; test `autofill/tests/test_onboarding.py`.
- **CI/CD** `.github/workflows/ci-cd.yml`: web build + backend checks/tests in the production image on every push/PR; on `main` it pushes images to ECR (`bridgelink-backend`, `bridgelink-web`, last 5 kept) and runs `deploy/aws/deploy-shared.sh <registry> <sha>` on the server through SSM (pull → check --deploy → migrate → collectstatic → up → health). Repo variables `AWS_DEPLOY_ROLE`, `DEPLOY_INSTANCE_ID`; IAM role `bridgelink-github-deploy` trusts only `repo:anshul1504/apicon-real-infra-erp:environment:production`.
- Backup: cron 03:30 IST `deploy/aws/backup-shared.sh` → `~/bridgelink-backups` (14 days) and S3 `bridgelink/`.
- Live DB was set up with `bootstrap_live` (no demo data). Super admin: info@apicon.in, password set by the owner through Forgot password. After releases that add roles/templates, re-run `bootstrap_live` with the same arguments.
- Manual roll-out if CI is down: build amd64 images, push to ECR with a tag, then on the server `deploy/aws/deploy-shared.sh <registry> <tag>`.
- DNS `bridgelink` A record → 13.234.15.170 added in the cPanel zone on 2026-12-22. The website is linked: `BRIDGELINK_URL`, `BRIDGELINK_KEY` (= ERP `CAREERS_API_KEY`) and `BRIDGELINK_LOGIN_URL` are set in the website's server env, so vacancies come from HR and applications go to HR > Recruitment.
