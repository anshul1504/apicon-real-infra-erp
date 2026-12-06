# BridgeLink ERP — handoff (2026-12-06)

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
  | PR-11 Warehousing | Base-UOM append-only ledger, bins/batches/conditions, checker openings and dated counts, reorder/FIFO/manual rules, live-location closure guards |
  | PR-12 Issue / Return | MR/WBS accepted-stock reservations, named-recipient handover, weighted-average costs, inspected/capped partial returns and original-cost consumption reversals |

- **Status:** 102 backend tests pass (`docker compose exec -T backend pytest -q`), and the web build passes (`cd web && npx tsc --noEmit -p . && npx vite build`).
- **Git:** `main` on https://github.com/anshul1504/apicon-real-infra-erp (public until the project is complete). Never commit `.env`, secrets or `docs/srs/`.

## 2. How to run
- **Backend:** `docker compose up -d`, then:
  - `docker compose exec -T backend python manage.py migrate`
  - `docker compose exec -T backend python manage.py seed_demo` (seed is idempotent; re-run it after changing role grants in `iam/catalogue.py`)
- **Web:** `cd web && npm run dev -- --host` serves on :5173 and proxies `/api` to :8000.
- **Demo password:** `DEMO_PASSWORD` env or `Demo@123` in DEBUG.
- **Users:**
  - `buyer` (procurement buyer)
  - `proc.approver` (approver / award approver / PO signatory)
  - `vendor.admin`
  - `accounts` (vendor credit-note maker)
  - `finance.checker` (independent credit reconciliation)
  - `eng.sky` (site issue recipient)
  - `gate.sky`, `store.sky`, `checker.sky` (gate / receiving / stock checker)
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
  | Service | `indents.py`, `rfqs.py`, `awards.py`, `purchase_orders.py`, `receipts.py`, `challan_ocr.py`, `raw_quality.py`, `stock.py`, `issues.py`, `purchase_returns.py` |
  | API | `*_api.py` |
  | Tests | `tests/test_*.py` |

- **Service functions:**
  - Wrap in `@transaction.atomic` and lock with `select_for_update`.
  - Call `check_version(obj, expectedVersion)` before changing a record, and `bump` after.
  - Record every change with `audit(...)`; publish events with `emit(...)` (outbox).
  - Raise `DomainError(code, field_errors)` for rule failures.
- **Approvals:** `workflow.engine.submit/decide/cancel/eligible_task/history`.
  - Templates are seeded in `seed_demo.py` (doc types MR, IND, VND, AWD, PO, GRN, RQC, SADJ, SRET, PRT, PCR).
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
- **Not built:** Android (deferred by the client), PDF challan OCR and malware scanning. Photo OCR is local Tesseract, added to the backend image; rebuild it for a fresh environment. OCR proposals always require physical verification.

## 5. Next plan (in order)
1. **PR-09 Transfers**, then **PR-13 Gate Pass** and **PR-14 Stock Statement**. Keep in-transit separate from on-hand and reservations.
2. **PR-10 Material Billing:** PO–accepted-GRN–invoice matching, duplicate vendor invoices, TDS/retention.
3. Remaining vendor VN-02/03/05/06 + debarment register; reports PR-15…21.
4. **Phase C:** govt tender/LOA/EMD/BG, BOQ/SOR, escalation/EOT/LD, project budgets (unlock PO budget validation), bridge registers, WO/MB/RA bills and activity QC.
5. Phases D–F per the plan; Android remains deferred.

## 6. Receipt / stock invariants and local verification
- MIN is the internal gate-arrival number; vendor DC is a separate reference, not an invoice. Photo evidence freezes when counted. PO schedules cannot be amended after any gate arrival; use a new PO for changed delivery schedules.
- Duplicate vendor/DC within an entity is normalized and refused before posting. Other flagged receipts need maker explanation and checker note. Tolerance defaults to 0%, configurable by the procurement approver.
- GRN posts quarantine only; QA accepted quantity is the only issuable quantity. A frozen spec accompanies each task; steel/cement require certificate evidence and lab references. Held review does not release stock by itself.
- All movement services lock locations/lots, then documents; receipt services also lock the PO first. Reservations are separate, posted stock/consumption events are append-only (PostgreSQL triggers). Count snapshots reject intervening movement/reservations.
- Issue quantities are base UOM; MR reserved/issued balances stay in request UOM. Named recipient independently confirms issue. Return approval reverses original issue cost and net consumption; quarantine returns create QA tasks.
- `docker compose exec -T backend pytest -q`: **102 passing**. `npx tsc --noEmit -p .` + `npx vite build`: pass. Migration/system checks: clean.
- Role browser flows: gate → store → checker; inspector → QA lead; stock opening → checker → recipient issue → inspected partial return; vendor GRN status. UI audited at 360/768/1440px using `web/scripts/check-document-workspaces.py` (Python Playwright + local seeded stack). Screenshots are local under `/tmp/bridgelink-ui`; no private data or credentials are committed.
- Print check: one-page signed demo PO and three-page 46-line PO, signatory retained. Browser headers/footers enabled: no browser URL/date/title/page-count margin text. Inline preview uses the same `PoDocument` as the A4 print route.


## 7. PR-08 supplier-return handoff
- Routes: `/procurement/returns` (supplier returns / passes / credit queues), `/new`, `/:id[/edit]`, `/passes/:id`, `/credits/:id`; proof/credit correspondence uses private attachment subroutes. `/print/return-pass/:id` is the A4 outward pass.
- `PurchaseReturn` / lines reserve accepted or rejected posted-GRN lots at draft creation. Reservations share availability with PR-12 issues; rejected return holds also block count adjustments. Cancel/reject releases the hold. Opening/quarantine/held stock cannot be supplier-returned directly.
- `PRT` template: procurement approver, threshold + SoD. After approval store creates a return-specific pass with vehicle/driver/docket/window; unused passes can cancel/reissue. Guard uploads proof and verifies the actual vehicle/driver/outward direction. Under location/lot/return/pass locks, one outbound stock event per line, pass consumption and one `PurchaseReturnCredit` case commit atomically. Replays/parallel writers cannot duplicate them.
- `PCR` template: accounts maker records credit note; finance checker reconciles independently. Normalized duplicate vendor notes are blocked; differences require maker reason + checker note. Rejected notes can be corrected with a reason in the same case, preserving audit/approval history. This operational reconciliation does not post AP/statutory journals (PR-10/Phase E remains pending).
- Expected credit retains original PO material/tax/freight proportions and posted receipt UOM conversion. Supplier return does not silently reduce historical PO received quantity/reopen a PO or commitment. Generic PR-13 gate-pass flows remain pending.
- `web/scripts/check-purchase-return.py` drives all five roles on local seeded demo stock (it deliberately creates a synthetic 0.25-unit return/exit/credit), captures 18 responsive views at 360/768/1440px and a one-page pass PDF under `/tmp/bridgelink-pr08`. Backend acceptance suite is `test_purchase_returns.py` (10 tests), including true parallel reservations/dispatch, expiry/identity/proof, stock-versus-credit separation, SoD/ceilings, duplicate notes, cursor scope, correction history and frozen receipt-UOM basis.
