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
  | PR-01 Material Request (partial) | Create, approve and attachments. Still to do: stock reserve / issue |
  | PR-02 Indent | Buyer queue; per-request balances; held quantity |
  | PR-03 RFQ + VN-04 Vendor portal | Sealed bids; amendments; offline quotes; late-bid queue; vendor portal |
  | PR-04 Quotation Comparison & Award | Normalised landed cost (currency/FX and unit factor); L1/L2/L3 ranking; split award with reasons; `AWD` approval; unawarded quantity released |
  | PR-05 Purchase Order | Delivery lots; CGST+SGST or IGST; retention, LD, inspection, test-certificate (TC) and warranty terms; signatory release with award row-lock (no overcommit); `Commitment` ledger; revision snapshots and amendments; cancel reversal; dispatch record; A4 print/PDF at `/print/po/:id`; vendor portal PO with acknowledgement |

- **Status:** 76 backend tests pass (`docker compose exec -T backend pytest -q`), and the web build passes (`cd web && npx tsc --noEmit -p . && npx vite build`).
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
  - `accounts`
  - `eng.sky`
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
  | Service | `indents.py`, `rfqs.py`, `awards.py`, `purchase_orders.py` |
  | API | `*_api.py` |
  | Tests | `tests/test_*.py` |

- **Service functions:**
  - Wrap in `@transaction.atomic` and lock with `select_for_update`.
  - Call `check_version(obj, expectedVersion)` before changing a record, and `bump` after.
  - Record every change with `audit(...)`; publish events with `emit(...)` (outbox).
  - Raise `DomainError(code, field_errors)` for rule failures.
- **Approvals:** `workflow.engine.submit/decide/cancel/eligible_task/history`.
  - Templates are seeded in `seed_demo.py` (doc types MR, IND, VND, AWD, PO).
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
- **Header context switcher:** does not follow the record's project when you open a deep link (cosmetic).
- **PR-01 stock reserve/issue:** waits for the stock ledger (PR-11/PR-12).
- **Notifications:** outbox events are emitted (`purchase_order.released` etc.), but email/notification delivery for vendors is not wired yet.
- **Not built:** Android (deferred by the client), OCR on challans, malware scanning of uploads.

## 5. Next plan (in order)
1. **PR-06 GRN / MIN / DC.**
   - **Gate entry:** the gate operator records vehicle, delivery challan (DC) number/date and photos against a released PO.
   - **GRN:** the storekeeper picks PO schedule lines and counts the received quantity.
     - Partial receipts are allowed with a reason.
     - Over-tolerance quantity (configurable %), unexpected material and a duplicate vendor + DC number are flagged **before posting**.
     - DC numbers that look like invoice numbers are warned about.
   - **On posting:**
     - Stock goes into quarantine lots per batch/heat number, and a QA task is created for PR-07.
     - Accepted receipts reduce the PO's outstanding quantity (`PurchaseOrderLine.received_qty`).
     - The PO is closed when everything is delivered, or short-closed with a reason. A short-close reverses the commitment for the undelivered value.
   - **New roles to use:** GATE_OPERATOR, STORE_KEEPER, STORE_CHECKER.
   - **Vendor portal:** show GRN status against the vendor's POs.
2. **PR-07 Raw Material QC.**
   - Inspect quarantine lots against a frozen spec.
   - Split each lot into accepted / rejected / held quantities; the split must equal the sampled quantity. Example: accepting 70 of 100 makes exactly 70 issuable.
   - Bridge extras: steel mill test certificate and heat number, cement test certificate, sampling for lab tests.
3. **PR-11 stock ledger and warehouses (bins)**, then **PR-12 Issue/Return** against WBS, then PR-08 Purchase Return, PR-09 Transfers, PR-13 Gate Pass, PR-14 Stock Statement.
4. **PR-10 Material Billing:** 3-way match PO–GRN–invoice, TDS and retention.
5. Remaining vendor items: VN-02/03/05/06 and the debarment register. Then the reports PR-15…21.
6. **Phase C:**
   - Govt contract foundation: tender/LOA, EMD/BG, BOQ/SOR, escalation, EOT/LD.
   - Projects/budget (PL-07 unlocks the PO budget check).
   - Bridge registers: piling, BBS, prestressing, girder launching.
   - Work orders/MB/RA bills, QC.
7. Phases D–F per the plan.
