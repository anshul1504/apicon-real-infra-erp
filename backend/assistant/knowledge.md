# BridgeLink assistant — knowledge base

<!--
KEEP THIS FILE CURRENT. Every time a feature, screen, rule or flow is built or changed, update the
matching section here in the same change (see CLAUDE.md). The assistant answers only from this file
and from live tool results, so anything missing here is invisible to users.
Each "## " heading is one section; the offline fallback matches questions to sections by keywords.
-->

## About BridgeLink
BridgeLink is Apicon Real Infra's construction ERP. Apicon is primarily a **bridge-construction** company
(cable-stayed bridges, metro viaducts, rail-over-bridges), so screens and examples are bridge-oriented:
foundations & piles → substructure (piers, abutments) → superstructure (girders, deck) → bearings &
expansion joints → approaches / RE wall. Web app and Android app share the same records.
Company (legal entity): APC — Apicon Real Infra Pvt. Ltd. (the demo data also has APR — Apicon Realty LLP for multi-company tests).
Demo projects: SKY Skyway Cable-Stayed Bridge (sites: Foundations & piers, Superstructure & deck),
MET Metro Viaduct Package 4 (site: Casting yard), GRN Ghat Road Rail Over Bridge (site: Approaches & RE wall).

## Signing in, OTP and sessions
- Login page asks for the work email first, then the password. "Sign in with email code" sends a 6-digit
  code instead (no password needed). Codes are valid 10 minutes, 5 attempts, resend after 30 seconds.
- Correct email and password sign in directly, without an OTP. Email-code sign-in is a separate alternative.
- A session lasts one 9-hour work shift; after that you must sign in again. Tick "Keep me signed in" to
  stay signed in for 7 days on that device. The profile menu shows "Signed in until …".
- Forgot password: Login → "Forgot password?" → email code → new password (min 8 chars with upper,
  lower, number and symbol). All other sessions are signed out after a reset.
- Change password (when you know the current one): profile menu → My profile → Password → Change password →
  current password + new password twice. Every device is signed out; sign in again with the new password.
- There is no sign-up. Only people added inside BridgeLink can sign in: Super Admin / Org Admin add users in
  Settings → Users, and HR gives an active employee a login from HR → Employees → the employee → Create login
  (uses the official email; the employee gets a mail and sets their own password through Forgot password;
  the login has employee self-service access, other roles are given in Settings → Role assignments).

## Home: All modules
After login you land on **All modules** ([All modules](/)). It shows only the modules your role allows,
a search box, Approvals with a count, and "New request". Click a module card to open it. The dark
sidebar lists the same modules; clicking a module opens a flyout panel beside the sidebar with all its
screens grouped (screens marked LIVE work today; others are scheduled phases). The header has the
sidebar collapse button, the Company → Project → Site switcher, search (Ctrl/⌘ K), Create, the approvals
bell and the profile menu. [Dashboard](/dashboard) shows KPIs and recent activity.

## Company, project and site switcher
Everything you create is recorded against the company, project and site chosen in the header switcher.
Pick the right site before raising a request. You only see companies/projects/sites you are assigned to.

## Modules and what is live
- Procurement & Stores — LIVE: Material Requests, Indents, Requests for Quotation (with vendor portal), Quotation
  Comparison & Award, Purchase Orders. Coming next in Phase B: purchase returns, material billing, GRN/MIN/DC, raw-material QC, issue/return,
  transfers, gate pass, warehousing, stock statement, procurement reports and MIS.
- Vendors — LIVE: Vendor Database. Coming next in Phase B: vendor history, assessment, RFQ invitations, documents, analysis.
- Projects & Planning — Phase C (projects, work/subwork, WBS, drawings, estimates, rate analysis, budget,
  scheduling, Gantt, DPR) plus bridge screens: spans/piers/abutments, piling register, bar bending
  schedule, prestressing & grouting, girder casting & launching.
- Work & Contractors — Phase C (work orders, daily labour report, measurement book, completion
  certificates, contractor invoices, cash flow, cost to complete, schedule vs actual).
- QC & Snags — Phase C (inspection checklists, escalations, version reports, snags) plus bridge QA:
  concrete pour cards, cube & material tests, pile integrity & load tests, bearing & joint inspection.
- Sales & Billing — Phase C. Accounts & Tally — Phase E. HR, Tenant & Parking, Labour, Assets,
  Plant & Machinery (incl. cranes, launchers, piling rigs) — Phase D. Reports — Phase F. Settings — admin.
If a user asks for something not live yet, say which phase it is planned for.

## Material Requests (how to raise one)
Path: Procurement & Stores → [Material Requests](/procurement/material-requests) → **New request**
([New material request](/procurement/material-requests/new)).
1. Choose the right project and site in the header switcher.
2. Fill "Required by" (today or later) and an optional purpose (e.g. "Pier P3 pile cap pour").
3. Add material lines: item, WBS (e.g. "Foundations — piles & pile caps"), quantity (> 0, unit comes
   from the item), remarks.
4. Save draft → open it → Submit. The request number (e.g. MR/APC/2026-27/00001) is given on save.
Who can raise: Site engineers (and roles with material_request create rights) on their assigned projects.

## Material Request statuses and approval
Draft → In review → Approved; or Returned (sent back for correction, edit and resubmit) or Rejected;
a draft or returned request can be Cancelled. Approval goes to the Project Manager of that project.
Rules: you cannot approve your own request (separation of duties); returning or rejecting needs a note;
every change is versioned — if someone else changed the request first you get "changed by someone else,
reload". Approvers see pending items in [Approvals](/inbox) and the header bell.

## Vendor Database (VN-01)
Path: Vendors → [Vendor Database](/vendors/list). Vendor types: material supplier, sub-contractor, service provider,
transporter, equipment / crane hire. The list shows tiles for Active, In review, Drafts, Returned, Blocked and
Bank changes pending; filter by type, status or search name/GSTIN/PAN/city/scope.
How to onboard a vendor (vendor admin): [New vendor](/vendors/list/new) → legal name as per PAN, type, PAN and/or
GSTIN (GSTIN must contain the PAN), MSME/Udyam, categories (e.g. Steel, Bearings & expansion joints), works/services,
address, at least one contact, bank details (account 9–18 digits, IFSC like SBIN0001234) → Save draft → upload
documents (PAN, GST certificate, cancelled cheque, MSME) → Submit for review. A duplicate PAN/GSTIN is blocked and
similar names are warned while typing.
Review: the procurement approver does the compliance review — Approve (vendor becomes Active and award-eligible),
Return with note, or Reject with note. The maker cannot approve their own vendor.
After approval the legal name, type, PAN and GSTIN are locked. Changing bank details on an active vendor does NOT
apply immediately: it waits as a "bank change" until a different checker (procurement approver or finance checker)
approves it. Full account numbers are visible only to vendor admin and finance roles; others see XXXX1234.
Block: an active vendor can be blocked with a reason (no new RFQs, orders or work orders); old orders, receipts and
payments stay readable. Unblock also needs a reason.
Demo vendors: Shree Ganesh Steel Traders, Konkan Piling Works, Western Crane & Launcher Hire (active), Deccan
Bearings & Joints (blocked), Sahyadri Roadlines (in review), Mahalaxmi Ready Mix Concrete (draft).

## Indents (PR-02)
Path: Procurement & Stores → [Indents](/procurement/indents). Used by the procurement buyer after the project manager
approves material requests.
How to make an indent: [New indent](/procurement/indents/new) (select the project in the header switcher first) → the
"Approved demand open to indent" queue lists approved request lines that still have quantity open → tick lines and set
the indent quantity (cannot exceed the open balance; you may take part of a line) → the same item from several
requests is grouped into one consolidated indent line → choose delivery site, required-by date, budget/cost code →
Save draft → Submit for approval. The procurement approver approves, returns (with note) or rejects (with note); the
buyer cannot approve their own indent.
Balances: each request keeps its own figures — Approved, Indented and Open to indent are shown on the material request
lines. Quantity in an active indent is held so it cannot be indented twice. Cancelling or rejecting an indent releases
the quantity back to the requests. After approval the allocations are locked and the "To source" balance goes to
RFQ / purchase order (next phase).
Demo: SKY project has approved requests MR/APC/2026-27/00001–00003 (cement, TMT 25mm, aggregate, HT strand, admixture
for pier P3 pile cap, pier P4 shaft and span 2 deck).

## Requests for Quotation — RFQ (PR-03) and vendor portal (VN-04)
Path: Procurement & Stores → [Requests for Quotation](/procurement/rfqs). Buyer flow: [New RFQ](/procurement/rfqs/new)
→ 1) pick approved indent balance and quantity, add a specification per line (e.g. "IS 1786 Fe500D, mill TC per heat")
→ 2) invite vendors (only ACTIVE, award-eligible vendors are listed; vendors whose category matches the item are
marked "Suggested"; blocked vendors cannot be invited) → 3) title, bid deadline, delivery/payment terms → Save draft →
Publish. Quantity in an RFQ is held against the indent so it cannot be sourced twice; cancelling releases it.
Sealed bids: before the deadline nobody at Apicon can see any rates — the RFQ shows only which vendors have bid
(🔒 Sealed). After the deadline the buyer or procurement approver clicks "Open bids"; opening locks the bid set and
shows the comparison with landed cost (rate × qty + GST + freight), lead time and L1/L2/L3 ranking.
Amend / extend: a published RFQ can be amended with a note; the deadline can only be extended, never shortened; each
amendment increases the revision and is in the audit trail. More vendors can be invited before the deadline.
Offline quotes: the buyer can "Record offline quote" for a vendor who sent a quotation by email/hard copy; it stays
sealed like portal bids.
Late bids: a quotation submitted after the deadline goes to the "Late bid exception queue"; only the procurement
approver can accept or reject it, with a justification. Rejected or pending late bids are not in the comparison.
Vendor portal: external vendor users (e.g. vendor.ganesh for Shree Ganesh Steel Traders) log in and see only
"My RFQ invitations" — only RFQs they are invited to and only their own quotations. They enter rate per unit (excl. GST),
GST %, freight, delivery days, optional substitute, validity and terms; the total landed value is shown live. They can
revise until the deadline (each submission is a new revision) or decline to bid.
Quote links (no vendor login): when an RFQ is published, every invited vendor gets an email (to the vendor's contact
emails) with a personal "Submit quotation" link. The vendor opens it, types only the rate per unit and submits —
GST 18 %, no freight, 7-day lead time, the RFQ's terms and the contact's name are pre-filled (tap "change" to edit any) — the quotation lands sealed in the RFQ (marked "via link") exactly like a portal bid, and the
buyer gets a notification. On the RFQ page each vendor card shows "Sent …" / "Opened"; use "Email quote links" (all),
"Email"/"Resend" (one vendor) or "Copy link" to share on WhatsApp. Newly invited vendors and amendments are emailed
automatically. The link works only while bids are being collected; after the deadline a quote is marked late and goes to
the late-bid queue. Vendors with only test/demo email addresses are not mailed — add a real contact email in Vendors.
After the deadline: Open bids → Compare & award as usual.
Demo: RFQ/APC/2026-27/00001 cement (published, sealed, Ganesh has bid); RFQ/APC/2026-27/00002 TMT 25mm (opened,
three bids — Western Crane L1 in the demo data).

## Quotation Comparison & Award (PR-04)
Path: Procurement & Stores → [Quotation Comparison](/procurement/comparison). The "To award" tab lists opened RFQs
waiting for an award; other tabs list awards by status. From an opened RFQ click "Compare & award".
Comparison: for every RFQ line, each offer in the opening set is shown with rate normalised to ₹ per RFQ unit, GST
(shown separately), freight (separately), lead time and landed cost per unit, ranked L1/L2/L3 on landed cost
(rate + GST + freight). Vendors who did not quote a line are listed as "Not quoted by". Substitutes are tagged
"Substitute"; expired offers (validity over) and vendors no longer award-eligible are greyed out and cannot be awarded.
Normalising currency and units: when recording an offline quote the buyer can choose the currency and ₹ exchange rate
and, per line, "<RFQ unit> per quoted unit" (e.g. vendor quoted per tonne, RFQ in kg → 1000). Ranking always uses the
normalised ₹ rate per RFQ unit.
Award: enter "Award qty" against one or more vendors per line ("Award all to L1" fills L1 for every line). Rules:
- awarding anything other than L1, or accepting a substitute, needs a justification on that row;
- a split award (two or more vendors on a line) needs a split-award justification;
- the total awarded on a line cannot exceed the RFQ quantity (which is the indent balance held for this RFQ);
- the header shows award value, the all-L1 benchmark and the premium over L1.
Save draft → Submit for approval → the procurement approver (award approver) approves, returns (with reason) or rejects.
The buyer cannot approve their own award. On approval the RFQ becomes "Awarded" and any quantity not awarded goes back
to the indent balance so it can be sourced again; awarded quantities are then converted into purchase orders (PR-05,
see Purchase Orders). Original quotations and all revisions remain visible on the RFQ. Award numbers look like AWD/APC/2026-27/00001.

## Purchase Orders (PR-05)
Path: Procurement & Stores → [Purchase Orders](/procurement/purchase-orders) → New PO, or "Raise PO · <vendor>" on an
approved award. One PO per vendor per award. Steps: 1) pick the approved award and vendor (cards show open quantity)
2) quantity per line (cannot exceed the open awarded quantity) and a delivery schedule in lots — e.g. TMT 12 MT on
14 Dec + 8 MT on 21 Dec matched to the pour cycle; the lots must add up to the line quantity and dates cannot be in the
past 3) delivery site and ship-to address, place of supply (state), payment and delivery terms, retention %, liquidated
damages clause, inspection (none / Apicon QA at works / third-party such as RITES or client engineer), test certificate
with every lot, warranty, other conditions → Create PO draft.
GST: if the vendor's state equals the place of supply the PO shows CGST + SGST, otherwise IGST. Rates and GST come from the
award; freight is the awarded freight pro-rata to the ordered quantity.
Approval: Submit for signature → the authorised signatory (procurement approver) clicks "Sign & release". Release
atomically draws the quantity from the award, reserves the order value in the project commitment ledger and stores an
immutable revision snapshot. If another PO already took the same awarded quantity, release is refused (no overcommit).
Released PO: the vendor sees it under "My purchase orders" on the vendor portal and clicks "Acknowledge PO" (each new
revision needs a fresh acknowledgement). The buyer records how the signed copy was sent ("Record dispatch": email,
courier, by hand, portal). "Print / PDF" opens a formal A4 purchase order (amount in words, GST split, delivery schedule,
terms, signature block) — use the browser's Save as PDF.
Amendments: on a released PO click Amend → change quantities, schedule or terms with a reason → submit → signatory signs →
new revision (Rev 1, 2…). The released revision stays in force for the vendor and stores until the amendment is signed;
a rejected or discarded amendment restores it. Increases must fit the open award quantity — extra quantity needs a fresh
award. Cancelling a released PO (with a reason, only before any receipt) returns the quantity to the award and reverses
the commitment. Budget checks against project budgets arrive with the Phase C budget module.
PO numbers look like PO/APC/2026-27/00001.

## Approvals inbox
[Approvals](/inbox) lists documents waiting for your decision, with stage, who submitted it and due time.
Open a document to Approve, Return (with note) or Reject (with note).

## QR codes on site
Each site office has the company QR (/q/APICON-MAIN). Scanning it opens BridgeLink, asks you to sign in
if needed, lets you pick your authorised site and shows only the actions your role allows (for example
"Raise material request").

## Roles (summary)
Super Admin sees every module. Organisation admin manages users, roles, QR and masters. Project manager
approves material demand, DPR and work orders. Site engineer raises requests, DPRs, measurements, snags.
Storekeeper receives/issues stock. Procurement buyer/approver handle indents, RFQs and POs. QA inspector
and QA lead handle inspections. Accountant, AP/AR maker and finance checker handle accounts. HR roles
handle employees and payroll. Management viewer and auditor have read-only access. Each user sees only
the modules and records their roles and assignments allow.

## Getting help
For access to a module or project, ask your organisation admin. For account issues use "Forgot password?"
on the login page. BridgeLink is designed & developed by The Webfix (thewebfix.in).

PO print/PDF uses an A4 layout with side-by-side addresses and totals; browser-added date/title/URL/page-number margin text is suppressed. Long POs paginate with repeated table headers.


## Stores receiving, quality and consumption (PR-06, PR-07, PR-11, PR-12)
- Gate operator: register vehicle and vendor delivery challan number/date against a released PO at `/procurement/grn/gate/new`, then upload vehicle/challan photos. MIN is the internal inward-arrival number; DC remains the vendor's delivery reference, separate from an invoice.
- Storekeeper: select arrival and PO delivery schedules, record each batch/heat and an active project bin, explain partial deliveries. Optional local Tesseract OCR proposes text/items/quantities for human review; it never posts stock. Photo evidence freezes when the GRN is counted.
- GRN flags duplicate normalized vendor/DC within the legal entity, invoice-like DC references, unexpected material and excess beyond the configured PO/schedule tolerance (default zero). Duplicate challans cannot post. Other flags require maker explanation and an independent store checker's approval note. Posting increments PO received quantity, adds base-UOM quarantine stock events, creates frozen-spec QA inspection tasks and emits outbox events atomically.
- PO close is allowed after delivery; reasoned short-close reverses the undelivered pro-rata material/tax/freight commitment. Resolve pending GRNs first. After a gate arrival, existing schedules are preserved; changed schedules require a new PO rather than amending referenced receipt schedules.
- QA inspector: inspect at `/procurement/quality-check`. Accepted + rejected + held quantities must equal sampled quantity. Steel requires heat, mill certificate evidence and lab sample reference; cement requires certificate evidence and lab reference. QA lead independently approves. Only accepted stock becomes issuable; held stock requires a new approved review. Remaining unsampled quarantine gets another task.
- Warehousing at `/procurement/warehousing`: ledger-derived balances by bin/material/batch/condition, independent reservations, approved opening balances, dated physical counts, reorder levels and FIFO/manual lot policy. A movement or reservation after a count snapshot invalidates that count. Live stock prevents bin/warehouse closure and archive, including direct master edits.
- `/procurement/issues`: reserve accepted base-UOM stock against an approved MR/WBS. The named site recipient independently confirms physical handover; that posts stock and WBS consumption once. Active UOM conversions reconcile request units. FIFO is the default; moving weighted-average cost is calculated per bin/material. Returns are capped at net issue, held for store-checker condition inspection, and reverse consumption at original issue cost. Quarantine returns require QA before reissue. Stock and consumption events are append-only in PostgreSQL.
- `search_store_records` reads scoped receipts, inspections, lot availability and issues. It cannot approve/post. Cross-project and external-vendor access is excluded by the same RBAC resolver.
- Document registers use consistent summary cards, search/status filters and structured details. PO detail defaults to the actual printable document; the Order details & history tab shows vendor/delivery, lines, schedule, terms and audit. A print/PDF action opens the A4 version with browser margin text suppressed. Opening a record aligns the header to its authorised project.


## PR-08 Purchase Return — supplier stock exit and vendor credit
- `/procurement/returns` is the supplier-return register, with separate outward-pass and vendor-credit tabs. These are supplier returns against posted GRN batches; unused site material is returned through PR-12 instead.
- STORE_KEEPER selects the supplier, GRN batch, accepted/rejected condition and positive base-UOM quantity, then gives a reason. Drafts reserve stock immediately. Quarantine and held quantities are not eligible; they require QA disposition first. Opening lots without a GRN cannot be supplier-returned. Multiple batches must share supplier, project and receipt site.
- Accepted supplier-return reservations share the same available balance as material-issue reservations. Rejected return holds also prevent count adjustments. Reject/cancel releases the reservation without moving stock. Draft/returned quantities and reason can be corrected; source batches stay fixed (cancel/recreate to change them).
- Procurement approver reviews the `PRT` workflow, including its expected supplier-credit amount; authority ceilings and maker/checker separation apply. Approval alone does not post stock. Store issues a single-use, return-specific outward pass with vehicle, driver, return challan/docket and validity window. An unused pass can be cancelled/replaced.
- GATE_OPERATOR opens the pass, uploads dispatch proof and verifies observed vehicle, driver and outward direction. Expired/cancelled/mismatched passes are refused. Gate exit atomically appends one outbound stock event per line, consumes the pass and creates exactly one vendor-credit case per return. Repeated dispatch cannot create another movement/case.
- Credit follow-up is separate from physical dispatch. AP/AR maker records vendor credit-note number/date/amount and evidence. Duplicate normalized vendor credit-note numbers within an entity are blocked. Any amount variance needs a maker reason and an independent finance-checker decision note. `PCR` workflow approval marks reconciliation; this does not post another stock movement or an accounting journal. Incorrect rejected notes can be corrected with an audited reason and resubmitted in the same case.
- Expected credit uses original PO material/tax/freight proportions and the GRN's posted UOM conversion, preserving the historical basis when masters change. Accepted outbound stock uses the existing moving weighted average; rejected stock uses the lot/condition value. The PO received quantity is retained; a supplier return does not automatically reopen a delivered PO or reserve a replacement order.
- Ask Span `search_store_records` kinds `supplier_returns` and `supplier_credits` use the same scoped permissions. Gate users cannot read private finance credit cases. Procurement reviewers can read the supporting GRN/QC/stock context.
- `/print/return-pass/:id` prints the outward pass on A4 without browser URL/date/page-number margin artifacts. General PR-13 gate-pass flows remain a separate feature.

## PR-09 material transfers
- Open Procurement & Stores → Material Transfers (`/procurement/transfers`). Registers show origin/destination shipments, counted destination receipts and transit discrepancy investigations. Detail includes batch reconciliation, approvals, private evidence, transit ledger and the printable shipment preview; `/print/transfer/:id` produces A4 without browser margin URLs/date/page numbers.
- STORE_KEEPER reserves accepted, available origin lots in one project/site and chooses an active destination bin within the same legal entity. Source and destination bins must differ. Draft/returned quantities and reason can be corrected; change lots/locations by cancelling and recreating. Holds compete with issues and supplier returns. Cancel/reject releases the reservation, and open transfers prevent closing either source or destination bin/store.
- Origin STORE_CHECKER approves the MTR workflow independently. Origin store uploads shipment evidence and records vehicle, challan/docket and dispatch findings. Dispatch reduces origin on-hand at the moving weighted-average cost and adds a separate in-transit ledger entry. It does not add destination on-hand. Retry keys and record versions prevent duplicate effects.
- Destination store records only actual unloaded quantities, reference, condition and findings; pending receipt drafts hold transit balance. Undispatched, duplicate-reference and excess receipts are refused. Upload unloading/condition evidence, then submit the TRC workflow to the destination checker. Approved actual quantities create destination lots with preserved batch/heat/specification and source-lot provenance. Quarantine condition creates a QA task and remains unavailable for issue until disposition.
- Sending 20 and receiving 18 leaves 2 in transit; do not count it as destination stock. Destination store can investigate the remainder with a proposed loss or physical return to origin. Signed evidence and reasoned origin **then destination** checker approval are mandatory, with independent reviewers. Loss reduces transit without creating inventory; verified return adds origin inventory at the dispatch cost. Pending investigations reserve transit; withdrawal/rejection releases that hold.
- Close the shipment at origin only after every transit balance and pending receipt/investigation is resolved. Any loss requires a reasoned closure note. This is operational stock reconciliation, not statutory accounting or a generic gate pass (PR-13 remains separate).
- Both parties can read the shared shipment and its evidence; origin-only dispatch/closure and destination-only receiving/correction remain enforced by the same RBAC resolver used by workflow, queries, attachments and Ask Span. The destination gains no access to unrelated source inventory/GRN records. Transferred GRN lots retain original supplier credit and frozen posted-UOM provenance for PR-08 returns.
- Ask Span `search_store_records` supports `transfers`, `transfer_receipts` and `transfer_discrepancies`, using the same two-party read scope.

## Live dashboard and module launcher
- **Role dashboard (11 Dec 2026):** `/dashboard` is now different for every role (`/dashboard/role`). The modules of your role come first, tagged **Your role**, and other modules you can open follow. The **My focus / module / All** switch filters the sections. Every section has KPI tiles and charts (trend lines, monthly bars, donuts, ranked bars), and a click opens the register. Examples:
  - Site engineer: DPR and manpower trend, hindrance hours, QC results and snags, labour on site, machine hours.
  - Accountant: payments released, payables ageing, vouchers.
  - Billing: billed vs certified vs received.
  - HR: headcount by department, leave.
  - Plant: fleet availability, working vs idle hours, diesel.
  - IT: tickets by priority.
  - Each employee also gets **My workspace**: own attendance this month, leave and claims.
  - Approvals waiting on you are shown by due date and by register.
- Every figure counts only records your role can open, in the selected company / project. Pay and CTC are never added up on the dashboard; HR MIS has its own payroll permission.
- Dashboard (`/dashboard`) summarises the selected entity/project using `/workspace/overview`: full database register/status totals, pending/overdue approvals, recent authorised documents, permitted creation shortcuts and posted stock by condition and UOM. Mixed UOMs are never added together. No data is fabricated from planned modules or inferred from a limited register page.
- Every count, recent record and stock group uses the same RBAC resolver as operational APIs; shared transfers appear for either party without revealing source inventory. Creation shortcuts use actual resource/action grants in the active context. Project/site approval links include both transfer parties.
- The All modules page retains the client-approved original tile-grid layout. Availability badges follow delivered navigation screens, including PR-09; planned modules remain clearly marked. The New request shortcut appears only with material-request creation authority. Dashboard refreshes each minute and supports explicit retry/refresh.

## PR-13 physical gate passes
- Open Procurement & Stores → Gate Pass (`/procurement/gate-pass`). STORE_KEEPER or authorised ORG_ADMIN selects an existing authorised source, vehicle, driver name/ID reference, movement challan, validity window and purpose. The server determines direction/location/material snapshot. Released PO delivery → inward; approved project transfer → outward; dispatched transfer → destination inward; approved supplier-return authority → outward. Asset movement adapters follow the later asset-register module; free-text unapproved asset/material movements are not allowed.
- `GTP` workflow requires an independent STORE_CHECKER to activate the draft. Source version, current transaction status and authority amount are checked at submit/activation. Returning/rejecting requires a note. An unused active pass can be amended with a reason; it goes back to draft and needs fresh approval. Audit retains previous details and all workflow revisions. Cancellation before use needs a reason and does not reverse stock.
- GATE_OPERATOR uploads private vehicle/load proof and independently verifies observed vehicle, driver name/ID reference, direction and validity. The pass maker or pass approver cannot verify their own movement. Expired/not-yet-valid, stale-source, inactive and identity/direction mismatches are refused. Proof freezes when consumed.
- PO inward verification creates exactly one MIN/gate arrival and preserves the vehicle/challan image evidence for subsequent GRN. It does not post received stock. Transfer outward verification calls the existing atomic dispatch service and moves origin stock into transit once. Destination transfer inward pass records physical entry only: actual partial receipt, observed condition and QA remain the store/checker workflow. Supplier-return verification consumes its existing outward authority and creates one stock exit and one vendor-credit case, preserving PR-08 rules.
- A consumed pass cannot amend/cancel or cause another movement. Replays and concurrent guards cannot duplicate its immutable `GateMovementEvent`, MIN, stock exit or vendor credit. A second pass cannot reuse the same movement authority; PO inward uses normalized vendor + challan within the legal entity. Cancelling an unused authority permits a checked replacement.
- `/print/gate-pass/:id` and the detail preview show the actual A4 pass, source materials, vehicle/driver, validity and single-use status. Security must check the current private record; a printed copy alone is not authority. No public pass-ID lookup is provided.
- The dashboard and Ask Span `search_store_records` kind `gate_passes` include authorised gate records. The original module tile-grid layout is retained, with Gate Pass now marked live.
- The web UI uses shared compact headers/cards/tables/forms. Redundant section margins are removed; screen-only density changes leave PO/gate/shipment print dimensions intact.

## PR-14 stock statements
- Procurement & Stores → Stock Statement (`/procurement/stock-statement`) generates a saved project snapshot for an IST period/as-of date, optionally filtered by warehouse, material, lot, exact batch/heat and condition. Closed warehouses and inactive historical batches remain reportable. Today stops at the saved generation cutoff; future cutoffs are refused.
- Opening + inward − outward = closing, both quantity and exact posted value. Unit totals remain separate; MT/NOS/etc. are never added into one quantity. Posted event costs are preserved: issues and accepted supplier exits use existing bin/material moving weighted average; linked returns retain original issue/dispatch costs. Zero-quantity lots with a posted value residual remain visible and flagged rather than silently dropping book value.
- On-hand, reservations and outgoing/incoming transit are separate. A destination transit row does not reveal source inventory or create a receipt. Actual receiving creates its own destination stock lots; any unreceived balance remains transit. Transit values are excluded from on-hand closing value.
- PR-14 adds an append-only signed reservation/release ledger for issue, supplier-return and transfer holds, including draft quantity amendments. Migration baselines existing current holds at its tracking epoch. Pre-tracking historical reservations are unavailable (null), not invented as zero; the statement explains this cutoff while historical stock/transit still come from their original event ledgers.
- Generation uses one PostgreSQL repeatable-read transaction, including idempotency, numbering, frozen balance rows, copied stock/reservation/transit movement membership, source references, audit and outbox. Saved headers/rows/movements are immutable at the database. New inventory activity does not change an existing statement or its exports; generate a fresh statement to refresh.
- Detail includes exact value tooltips, quantity reconciliation by UOM and transaction drill-down by stock/reservation/transit ledger and opening/period phase. CSV balance and movement exports use exactly the saved rows and snapshot fingerprint; text cells are protected against spreadsheet formula execution. Raw precision is retained in exports rather than independently rounded totals.
- Storekeeper, store checker, procurement buyer/approver, management viewer and auditor can generate/read/export within their scope. Generation is report work, not inventory maker/posting authority. Every saved multi-site report rechecks all its frozen row scopes before read/export, assistant lookup or dashboard summary; revoked access and idempotency replays cannot bypass that check. Source-document/lot links appear only with the current source permission.
- Ask Span `search_store_records` supports `stock_statements`; the dashboard includes saved statements and the context-authorised Generate stock statement shortcut. The original module layout and compact shared spacing remain in use.

## PR-10 material billing (supplier invoices)
- Procurement & Stores → Material Billing (`/procurement/billing`). The AP clerk (AP/AR maker) records a supplier invoice; a finance checker approves. Tabs: open/on hold, finance review, posted, closed. Finance checkers also see **Match tolerances** (`/procurement/billing/policy`).
- New invoice: attach the supplier invoice PDF/scan → **Attach & read invoice** runs OCR (pdftotext/tesseract) and proposes the invoice number. OCR only proposes; the clerk verifies every value and ticks "I have verified…" before submission. Submission needs the attached invoice.
- Allocation is against **posted GRN lines with QC-accepted quantity** for that supplier/project. Freight and CGST+SGST (or IGST for interstate POs) are pre-filled on PO basis; the clerk keys invoice values where they differ. Additional charges need a basis, TDS needs a section/reference, retention override needs a reason; otherwise retention comes from the PO retention %.
- Three-way match (PO ↔ accepted GRN ↔ invoice) runs on save/match. Holds: invoiced qty above accepted-not-yet-billed (covers rejected and already-invoiced qty), above released PO qty, PO not released, rate/freight/GST beyond tolerance, additional charges above limit, deductions above gross, or commercial variance without an exception explanation. A held invoice is `on_hold` and cannot be submitted.
- Duplicate vendor invoice numbers are blocked within the legal entity (normalised: uppercase alphanumeric).
- Finance approval (template MBIL) posts a balanced AP event: Dr goods GRNI + input GST, Cr vendor payable, retention payable and withholding (TDS) payable. Approving with commercial variance needs a decision note. Return/reject need a note.
- A posted bill can be reversed only through a reversal request (MBREV) approved by finance, which posts contra entries; the accepted GRN quantity becomes billable again. Original postings stay in the audit trail.
- Browser tab titles across BridgeLink follow the page: list pages show the module/page name, detail pages show the document number (e.g. "MBIL/APC/2026-27/00001 · BridgeLink").
- Ask Span `search_store_records` kind `material_bills` searches by bill or vendor invoice number and returns status, net payable and match holds.

## PR-15 document management
- Every procurement record's documents card (PO, MIN/GRN, raw-material QC, supplier invoice, returns, transfers, gate passes, material requests) now classifies each upload (signed copy, supplier invoice, challan/e-way bill, test certificate/MTC, inspection report, photo, correspondence, approval note, credit note, contract, other).
- **Upload new revision** (clock icon) publishes revision n+1 of a document; the earlier revision is kept, marked *Superseded* and stays downloadable. Toggle the history switch to see earlier revisions. Withdrawing a mistaken latest revision restores the previous one.
- Each file records the owning record's revision at upload (PO release revision, e.g. "Record rev 0"), so a signed copy of PO revision 0 remains traceable after the PO is amended to revision 1.
- When a record is submitted for approval, the exact current attachment revisions (with SHA-256 checksums) are frozen onto that approval ("Evidence at submission" in approval history). Such files show an *Approval evidence* tag and cannot be withdrawn — publish a new revision instead.
- Uploads are scanned: only real PDF/JPG/PNG/WebP are accepted, and PDFs with active/embedded content (JavaScript, launch actions, embedded files) or the EICAR test marker are rejected before storage. This is a structural scan, not a full antivirus engine.
- PO detail → **Signed copies & documents** tab: buyers attach signed PO copies, vendor acknowledgements, MTCs etc. while the PO is draft/returned/released/amending.
- Procurement & Stores → **Documents** (`/procurement/documents`) is the central register: filter by record type, document type, search by file name or record number, include earlier revisions. Each row links to its owning record. Access is always through the owning record — a user who cannot view the record cannot list or download its files, even with the attachment ID. Auditors and management viewers can read PO, MIN/GRN and QC evidence entity-wide.

## PR-16 pending transactions (project-wise)
- Procurement & Stores → Pending Transactions (`/procurement/pending`) lists every open procurement item of the selected project, grouped into stages: Unmet demand (approved MR lines not indented, approved indent lines not sourced, MR/indent in review), Sourcing & award (RFQ draft/bidding/opened, award in progress, approved award qty not yet on a PO), Purchase orders (draft/in signature, released lines with undelivered qty), Receipt pending (MIN arrived, GRN not posted), QC hold (open inspections, quarantine/held stock), Invoice pending (QC-accepted GRN qty not yet billed, bills draft/on hold/in review), Unapplied returns (supplier return not dispatched, vendor credit not reconciled) and In transit (dispatched transfers).
- **Current owner** = who must act now: the maker role (buyer, storekeeper, QA inspector, AP clerk, gate operator), the vendor for bidding/delivery, or — while a document is in approval — the approver role of the pending stage.
- **Ageing basis is explicit** on every row: *Due* (need-by, required-by, PO delivery schedule, bid deadline or approval SLA due time; a future date shows "Due in N d · Not yet due") or *In stage since* (approval date, posting date, arrival, dispatch). Bands: Not yet due, 0–7, 8–15, 16–30, 31–60, 60+ days. The **cutoff** date is the ageing reference (default today IST).
- The **Ageing by stage** matrix shows counts per band; clicking a cell filters the list. Filters: stage, band, overdue only, search.
- **Export CSV** applies exactly the same filters (formula-safe). **Save dated snapshot** freezes the matching rows with a fingerprint (PTS number). Snapshots are immutable: a closed item disappears from the live report but stays in earlier snapshots. Snapshot rows are re-checked against the reader's current access.
- Access: project manager, buyer/approver, storekeeper/checker, AP clerk, finance checker and management can view, export and snapshot; auditors view and export. Each stage only shows records the user may view (e.g. an AP clerk does not see material-request demand).
- Ask Span tool `pending_transactions` (projectCode, optional stage/overdueOnly) answers "what is pending/overdue on SKY".
- Business dates (challan/invoice/credit "not in future", PO schedule dates, document numbering FY, pending cutoff) now use the IST calendar day even between 00:00 and 05:30 IST.

## PR-17 vendor-wise report
- Page: Procurement & Stores → Reports → **Vendor-wise Report** (`/procurement/vendor-report`). Pick the company in the header; filters: vendor, project (or all projects in your scope), period (start/end date), PO status (all / open / closed).
- Without a vendor: every vendor with activity, showing awarded value, PO value, open PO value, net payable, credit awaited, QC rejections and balance. Click a row to open that vendor.
- Vendor detail: KPI tiles (awarded, open PO, net payable, credit awaited) — **click a tile to see exactly the records behind that total**; "Show all" clears it. Commercial position card (awarded, ordered, open PO, invoiced gross, net payable, returned, credit reconciled, balance before payments). "Accepted / rejected by material" shows received, accepted, rejected and held quantities per item in its own UOM with acceptance %. Tabs: Awards, Purchase orders, Receipts, Quality, Invoices, Returns & credits — each document links to its record.
- Values are in INR (base). A PO or award from a foreign-currency quotation shows that currency and the FX rate stored at bid time ("Quotation FX at bid"); history is never re-rated.
- Balance before payments = posted net payable − reconciled supplier credit (payments come with the accounts module).
- Only records you may open are counted; sections outside your role are listed as "Not in your role scope". Access: buyer, procurement approver, AP clerk, finance checker, management, auditor (whole company); project managers (their projects). Export CSV uses the same filters.
- Ask Span tool `vendor_report` answers "how much do we owe vendor X", "open PO value with Y", "which vendors had QC rejections".

## PR-18 material-wise report
- Page: Procurement & Stores → Reports → **Material-wise Report** (`/procurement/material-report`). Filters: item group, material, project, sites (multi-select), period (defaults to this month).
- "Stock movement" tab: one row per material and site, all in the item's **base UOM**: opening, purchases (GRN), returned to supplier, transfers in, transfers out, issued to work, returned from site, adjustments, closing, available (after reservations) and in transit. Green = inward, red = outward. Hover closing for the accepted / quarantine / hold / rejected split. Totals are per UOM (never added across units). Click a row to open that material.
- "Movement ledger" tab (when a material is chosen): every posted movement with date, type, document link, lot / batch, quantity, unit cost and value.
- "Exceptions" tab: QC rejections and holds, transit losses, opening / count adjustments, and "UOM conversion changed after receipt".
- Rules: only posted movements count (drafts and reservations never do). Internal transfers are shown separately, never as purchase or consumption. Material bought in another unit (e.g. KG for an MT item) uses the conversion frozen on the GRN when it was posted, so changing the UOM master later never changes history.
- Access: store keeper / checker, project manager, PMO planner (their projects); buyer, management, auditor (whole company). Export CSV uses the same filters.
- Ask Span tool `material_report` answers "how much TMT did SKY receive / issue / have left this month".

## Client free-issue material register (govt-supplied steel / cement)
- Page: Procurement & Stores → Stores → **Free-issue Material** (`/procurement/free-issue`) for the project in the header. One card per agreement with the department (e.g. PWD / NHAI division), click *Open register* for tabs *Position, Receipts, Returns to department, Reconciliation statements, Schedule*.
- Schedule: the PMO planner (or billing engineer) records department, agreement / LOA, contract clause, issuing depot and per material the agreed qty (base UOM), department issue rate, permissible wastage % and penal rate. The project manager approves it (workflow FIS); approved schedules are frozen. *Revise schedule* creates the next revision (supplementary agreement); a revision cannot drop a material already received or set its agreed qty below what was received.
- Receipt: the storekeeper uses *Record voucher receipt* with the department voucher no./date, qty on voucher and qty counted at site, store/bin, batch, heat. Received > voucher is refused; short receipt or receipts beyond the agreed qty need remarks and are flagged. Duplicate voucher numbers are blocked (spaces / punctuation ignored). The material goes into **quarantine with a raw-material QC task** — it can be issued only after QA accepts it.
- Client material is a separate **client-owned** stock (zero book value): issued FIFO among client batches only, never averaged with purchased stock (so purchased valuation is not diluted), cannot be transferred to another project (`CLIENT_MATERIAL_PROJECT_BOUND`), cannot go back to a supplier and never reaches AP. Issues and returns from site use the normal Material Issue / Return screens, so consumption is booked to WBS as usual.
- *Return to department*: unused accepted or QC-rejected client stock goes back against the department acknowledgement number.
- Position per material: agreed, voucher qty, received, short on vouchers, balance to receive, issued to WBS, back from site, net consumed, returned to department, on hand (accepted / quarantine / hold / rejected), in transit, **unaccounted** (= received − consumed − returned − on hand − in transit, i.e. count / transit losses) and consumed value at issue rate (memo).
- Reconciliation statement (with each RA bill): planner enters the theoretical requirement per material (measured work × norm). Allowable = theoretical × (1 + wastage %); excess = net consumed − allowable; **recovery = (excess + unaccounted) × penal rate**. Statements are cumulative to date: the page shows total recovery, previous approved and the recovery (or credit) for this statement. Figures freeze at *Submit*; the PM approves (workflow FIRC) and approval is refused (`STALE_STATEMENT`) if stock moved after submission — return and resubmit. A statement cannot be dated before the last approved one. Flags: excess consumption, unaccounted, below theoretical (engineer must confirm work built to drawing).
- Access: planner / billing engineer draft (project); PM approves (project); storekeeper receives and returns (project); store checker and QA lead read; management, finance checker and auditor read + export (company). CSV export of the register and of each statement.
- Ask Span tool `free_issue_material` answers "free-issue steel position on SKY", "how much PWD cement is unaccounted", "recovery in the last free-issue statement".

## PR-21 procurement MIS
- Page: Procurement & Stores → Reports → **Procurement MIS** (`/procurement/mis`) for the project in the header. Tabs: *Live dashboard* and *Published snapshots*.
- KPIs: Spend (posted supplier invoices, by invoice date), PO value released, QC rejections, Invoices in process, Open commitment (undelivered PO value, as at now), Deliveries overdue, Receipts awaiting GRN, Shortages (approved demand past need-by and not yet indented/sourced), Invoice ageing (accepted receipts not invoiced + unposted invoices), Consumption variance (vs approved material estimate). Each card shows its definition, basis (Period / As at now / Cutoff date), ageing bar where relevant and a *Drill down* link.
- Values reconcile: each KPI is calculated by the report it links to (vendor-wise report, pending transactions, consumption & costing) with the same project, period and your own access. If you cannot open the source report the KPI shows as outside your scope.
- Period defaults to the current financial year (1 April → today); pick any range. The header shows metric period, last refresh and the drill-down filter.
- Export CSV keeps the same basis (value, basis, definition, source, drill link). *Publish snapshot* (management, procurement approver, PM) freezes the values with a note — snapshots cannot be edited; auditors and finance can read and export them.
- Ask Span tool `procurement_mis` answers "SKY procurement MIS", "open commitment on SKY", "how many receipts are awaiting GRN".

## PR-20 material consumption & costing
- Page: Procurement & Stores → Reports → **Consumption & Costing** (`/procurement/consumption`), for the project selected in the header. Two tabs: *Consumption vs estimate* and *Estimate revisions*.
- Estimate (baseline): PMO planner / estimator creates a revision with a basis (GFC drawings, BBS, design change) and WBS × material lines (qty in base UOM, rate ₹ per base UOM, norm/reference), then submits; the project manager approves (within the PM's amount ceiling). Approved = frozen. Changes need a new revision (lines copied from the one in force); when that is approved the old one becomes *superseded* and stays unchanged for audit. Only one open revision at a time.
- Consumption: net consumed = posted issues to the WBS − posted returns, at the value posted with them. Stock transfers between stores and stock in transit are never consumption.
- Variance (per WBS × material): consumption variance = (actual qty − estimate qty) × estimate rate; price variance = (actual average rate − estimate rate) × actual qty; total = actual cost − estimate. Status: within, over, not started (nothing issued yet — shown as balance to consume, no variance), unplanned (issued but not in the estimate). Usage bar shows % of estimate.
- Filters: estimate revision (in force or a superseded one), WBS (includes children), material, period. Selecting a WBS or material also shows the issue/return trail with links.
- Stock position per material: committed (released PO revisions), received, pending delivery, transfers in/out, in transit, consumed, on hand.
- Access: planner (draft/submit), PM (approve), store checker, management, auditor, finance checker (view/export). Export CSV carries the estimate revision, period and basis.
- Ask Span tool `material_consumption` answers "is SKY over on steel", "consumption variance on pier WBS".

## PR-19 material rate history
- Page: Procurement & Stores → Reports → **Material Rate History** (`/procurement/rate-history`). Filters: material, vendor, project, period, rate type (All / Quoted / Ordered / Invoiced).
- List: every material with its latest quoted, ordered and invoiced rate (INR per base UOM, before tax) and invoice-vs-PO %. Click a material for the detail.
- Detail: tiles (latest quoted / ordered / invoiced, ordered min–max), a rate trend chart (yellow quoted, blue ordered, green invoiced), vendor comparison, and every entry with its source document (RFQ bid revision, PO revision, posted bill), currency and FX rate with the time it was fixed, conversion to base UOM, GST, freight and commercial basis. Invoice rows show the variance against the PO line rate.
- Rules: quoted rates appear only after bids are opened (sealed bids never leak). Each rate is frozen when recorded — a PO amendment adds a new revision row, a new quote adds a new row, a UOM master change does not touch old rows.
- Access: buyer, procurement approver, AP, finance, management, auditor (whole company); PMO planner / estimator and project manager (their projects). You only see rate types whose source documents you can open (e.g. AP does not see bids).
- Ask Span tool `material_rate_history` answers "last TMT rate", "what did vendor X quote vs invoice".


## Government tender and client agreement register
- Projects & Planning → **Tender Register** (`/projects/tenders`) and **LOA / Client Agreements** (`/projects/agreements`). Planner/contracts maker prepares the NIT, issuing authority, work scope, publication, bid deadline (IST), estimated/bid INR value and completion duration. Attach the NIT/bid basis and submit to the independent PM for bid authority; PM ceiling and separation of duties apply.
- After authority, maker records actual portal acknowledgement + time with an uploaded proof. Future/out-of-window times are refused. Maker records the dated won/lost client result with findings and proof. A lost tender cannot produce an agreement; pre-bid cancellation requires a reason.
- Won tender → one LOA/agreement case: signed numbers/dates, contract INR value, commencement, original completion and IE/AE name. Attach signed evidence and submit to the PM. Value differences from the bid require explanation and an independent approval note. Approved terms cannot be edited. No stock, commitments or AP is posted.
- Duplicate authority + NIT is blocked within the legal entity after uppercase/alphanumeric normalization. Agreement numbers are also normalized and unique within the entity. Retained bid/result and approval evidence remains downloadable as the exact file revision/checksum and cannot be withdrawn.
- Makers: PMO planner / contracts maker by project; PM approves own projects; management, auditor and finance may read within their entity scopes. Dashboard/inbox links open the source document. `search_client_contracts` finds permitted tenders/agreements by title/number and project code; it does not reveal EMD/BG, BOQ or future contract features.


## EMD, performance BG and security deposits
- Projects & Planning → **EMD, BG & Security Deposits** (`/projects/securities`). EMD links to a tender; performance BG and security deposit link to that tender's approved client agreement. Amounts are INR. Capture the original instrument/remittance number, issuing/remitting bank, beneficiary (from the tender), issue date, validity expiry, claim deadline, expected return date and original-document custodian. Bank guarantees require validity and an explicit bank claim deadline; cash deposits use the contractual expected-return date when there is no expiry.
- AP/AR maker (entity), planner/contracts maker (project) prepare the record and upload bank/deposit evidence. Finance checker independently confirms through SEC approval. Draft/rejected/cancelled proposals have zero confirmed exposure. PM, management and auditor can read within their scopes.
- Active security changes only through an independently finance-approved SECCH request: **Renewal** extends existing cover/due dates without reducing cover or changing face value; **Release** and **Invocation** record positive, evidence-backed partial/final amounts capped to remaining exposure. Only one live request per instrument; cancelling/rejecting a request changes no exposure. Bank/beneficiary findings and evidence are required before confirmation.
- Immutable exposure history retains original and renewed dates. Confirmed exposure = activation − confirmed releases − confirmed invocations; renewal changes no amount. Fully released/invoked/mixed closures carry zero exposure. This is a custody/exposure register, not a cash balance or statutory journal; Phase E financial integration remains separate.
- The register shows live validity/claim/return risks. Hourly task `projects.tasks.security_expiry_alerts` records 90/60/30/7-day and due-today alert buckets, then overdue daily; reruns do not duplicate them. Old alert history remains visible with its as-of exposure, while current-deadline applicability reflects renewal/closure. Alerts emit outbox events; external email delivery is not claimed.
- Normalized bank + reference is unique per entity. Renew/release/invoke confirmation references are normalized and unique per instrument. Original face terms freeze after confirmation; replacement face amounts need a separate bank instrument, with the original released only on confirmation. Private approval evidence remains downloadable and cannot be withdrawn.
- `search_contract_securities` returns scoped instruments, status, confirmed exposure and relevant deadlines. Demo contracts-maker user: `contracts.sky` (credentials are local configuration only).

## Work / subwork library (PL-02), Schedule of Rates (SOR) and client BOQ
- Projects & Planning → **Work / Subwork Master** (`/projects/works`), **Schedule of Rates (SOR)** (`/projects/rate-schedules`) and **Client BOQ & Agreement Rates** (`/projects/boq`).
- Work library: company-level work categories and work / subwork definitions (code, description, UOM, category, parent). Planner / contracts maker drafts; the project manager reviews (workflow WORK). A parent must be published before its subwork; circular hierarchies are refused. Approved definitions are frozen — changes create the next revision; archived or superseded work cannot be picked for new work, but existing project copies stay readable.
- *Copy to WBS*: copies an approved work into a project WBS as a frozen snapshot (code, description, UOM, category, revision). It needs that project's WBS maker permission — library access alone never gives write access to another project.
- SOR: a published government rate edition (edition code, publisher, region) with lines per work family, each with a non-negative rate and an explicit rate basis. Attach the published schedule / corrigendum; PM approves (workflow SOR). A revision keeps the edition code and must explain the revised publication. SOR is a reference rate only — it never overwrites an agreed client rate.
- Client BOQ: per project, linked to the approved signed agreement. Each item has a distinct client item code, positive quantity, non-negative agreed rate and basis; document the value basis and a rate-effective date on or after the agreement. Attach the signed BOQ / approved variation; PM approves (workflow BOQ) and must confirm reconciliation to the signed contract amount. Approved BOQs are frozen; a new revision needs a reason and keeps the original baseline — e.g. a later SOR change from ₹49,000 to ₹50,000 leaves an approved BOQ at ₹49,000.
- Access: planner / contracts maker draft (company library, project BOQ); PM approves; finance checker, management and auditor read. Ask Span tool `search_work_and_boq` finds work definitions, SOR editions, BOQ revisions and project work copies within the user's scope.

## PL-01 Project Master (Projects › Setup › Projects, /projects/master)
- Every project carries govt contract particulars: client authority (NHAI, MoRTH, NHIDCL, State PWD, RDC, Railways, RVNL, Metro, Municipal, Private), client office/PIU, department, Independent/Authority Engineer, structure type (major/minor bridge, ROB, RUB, flyover, viaduct, elevated corridor, cable-stayed, culvert), contract mode (item rate, EPC, HAM, BOT, percentage, lump sum), contract value in INR, start/completion dates, state/district/location and chainage. An approved client agreement of the same project can be linked.
- The project code is unique inside its legal entity, ignoring case and punctuation (NH48-BR = nh48br). A duplicate is rejected with DUPLICATE_PROJECT_CODE; another legal entity may reuse the code.
- Lifecycle: **draft → active → closed**. Settings › Projects can no longer change the status (USE_PROJECT_LIFECYCLE).
- **Activation** (PMO planner / org admin) needs every mandatory setup check:
  - legal entity active;
  - client name;
  - start and completion dates;
  - at least one active site;
  - at least one project store;
  - a project manager assigned to this project;
  - a working calendar.
  Advisory checks (agreement linked, contract value, WBS) do not block. The readiness snapshot is kept in the history. After activation the code and start date are fixed.
- **Closure** shows an open-item review.
  - Blocking groups:
    - unfinished documents (draft / returned / in approval);
    - the open procurement pipeline (the same rules as the PR-16 pending report);
    - stock on hand in project stores (own and client-owned).
  - Warnings, such as live EMD/BG/security deposits (e.g. a performance BG through the defect liability period), must be acknowledged.
  - Closing needs a closure note (completion certificate / handover reference) and closes the project stores.
- **After closure, every project-bound transaction save and WBS change is frozen** (PROJECT_CLOSED). The only exception is an approved **correction window** (PCW):
  - the project manager requests it with a reason and dates (max 30 days, starting today or later);
  - an independent organisation admin approves it;
  - entries are accepted only between those dates, or until someone ends the window early.
- **Calendar:** append-only versions with weekly off days (max 3), named holidays and hours/day. Working days for the contract period are computed from the current version; schedules will store the version they used.
- **Team:** the PMO adds project-scoped role assignments, optionally limited to sites.
  - Privileged and external roles still go through Settings with MFA.
  - Removing a member needs a reason and works only for assignments that cover just this project.
  - Nobody can change their own authority.
- **Who sees what:** the PMO planner, org admin, management and auditor see the register across the entity. The project manager, site engineer, contracts, billing and store users see only their own projects.
- CSV export: Projects › Export CSV.
- Assistant tool: `project_master`. It gives readiness and, with closureReview, the open-item counts.

## PL-08 Work Breakdown Structure (Projects › Setup › Work Breakdown, /projects/wbs)
- WBS nodes carry: code, name, parent, quantity + UOM, owner, cost code, deliverable and sort order. The tree is per project. Cycles and cross-project parents are rejected (WBS_CYCLE / WBS_CROSS_PROJECT), and a code is unique within the project.
- **Draft nodes** are edited, moved and deleted freely by the WBS maker (PMO planner).
- **Publish structure** validates the whole tree and freezes an append-only structure version (v1, v2 …).
- A node is **locked** once it is published or **referenced**. References are material requests, material estimates, consumption, work-library copies, and later schedules / DPR / budgets.
  - On a locked node, only the name, owner, cost code and deliverable can be edited directly.
  - Code, parent, quantity / UOM and active status change only through a **WBS revision** (WBSC): the planner lists the changes (move under another parent, change code, change quantity / UOM, deactivate, reactivate) with a reason, and the **project manager approves**.
  - On approval the changes are re-validated against the current tree. A stale or now-cyclic revision fails (STALE_REVISION) and stays in review.
  - Node ids never change. Each node keeps its before/after path, so older reports still show the path that was valid at the time. A new structure version is frozen.
  - Locked nodes are never deleted, only deactivated. A parent cannot be deactivated while its children stay active.
- Any direct save that tries to change a locked node's structure (including from Settings › WBS) is refused (WBS_REVISION_REQUIRED). Closed projects freeze the WBS completely (PL-01).

## PL-09 Planning & Scheduling, PL-10 Rescheduling, PL-11 Gantt (/projects/schedule, /projects/reschedule, /projects/gantt)
- A schedule revision (SCH) holds activities and dependencies.
  - Activity fields: ID (e.g. A010, kept stable across revisions), name, WBS node, duration in working days (0 = milestone), "start no earlier than" constraint, crew + crew size, planned quantity + UOM.
  - Dependency types: FS / SS / FF / SF, with a lag in working days.
- **Calendar:** dates are computed on the project calendar version frozen in the revision (weekly offs and holidays).
  - A date that lands on a non-working day rolls forward, and the activity shows the adjustment and its driving link.
- **Validation:** cycles are rejected (SCHEDULE_CYCLE), and the offending link is not saved.
- **Calculation:** a forward pass gives the dates; a backward pass gives total float and the critical path. Moving a predecessor rolls its successors by link type, lag and calendar.
- **Approval:** the planner submits and the project manager approves.
  - The **first approved revision is the original baseline**, kept forever.
  - A later approval becomes the **current plan**; the previous plan is "superseded".
  - Only one revision can be open at a time.
- **Rescheduling** clones the current plan with a reason and a data date; unstarted work cannot be scheduled before the data date. Before approval, the **Impact** tab shows:
  - milestone dates in the original baseline, the current plan and the revision;
  - the working-day shift and late-vs-baseline flags;
  - moved, new and removed activities;
  - the weekly crew peaks before and after.
- **Actual dates never come from a revision.** They come only from append-only progress events:
  - entered manually by the PM / planner ("Record progress" on the current plan), or
  - from approved DPRs.
  - Progress cannot go backwards, and actual dates cannot be in the future.
- **Gantt** shows the current plan bars (red when critical, amber outline when late vs baseline), the grey original-baseline bar, the green actual bar, milestones, today's line and the predecessors of each row.
  - Filtering by a WBS node includes its subtree and flags links that leave the filter, so no dependency is hidden.
  - There is a list (accessible table) view and a Print button.

## PL-06 Activities & DPR (/projects/dpr)
- The site engineer opens New DPR, then picks a site, date and shift.
  - Prefilled: the activities of the current approved plan that are planned for that date or already in progress, each with its planned quantity and the quantity already reported; plus the manpower / equipment of the last approved DPR for that site.
- The engineer records:
  - per activity: today's quantity, a "completed" flag, the drawing / revision used and the constraint / hindrance;
  - manpower and equipment (category, contractor, count, hours, idle hours and reason);
  - delays by category (weather, drawing, client decision, material, labour, equipment, utility shifting, ROW / land, traffic block, other) with hours lost;
  - site photos (attachments) and weather / remarks.
- **Rules:**
  - One DPR per site + date + shift (DUPLICATE_DPR), and no future dates.
  - Cumulative quantity across approved and pending DPRs can never exceed the activity's planned quantity (DPR_EXCEEDS_LIMIT).
  - **Offline-safe:** retrying with the same operation id returns the same DPR (no second record).
- **Review:** the project manager approves. Approval re-checks the work limits and writes exactly one progress event per activity line (`dpr:<id>:<activity>`). That sets the actual start, the % complete (cumulative ÷ planned) and the actual finish when 100%, which updates the schedule and the Gantt.
- **Delays** are recorded for analysis and EOT claims. They never move the baseline or the current plan.
- The register shows the last 30 days: approved DPRs, reports awaiting review, man-days and hours lost by top delay category.

## PL-05 Drawings (/projects/drawings)
- **Drawing register per project:**
  - drawing number, unique per project (case/punctuation-insensitive);
  - title, discipline (structural, geotechnical, highway, drainage, utility, architectural, electrical, temporary works);
  - type (GAD, general arrangement, structural, reinforcement, cable profile, bearing layout, launching scheme, shop drawing);
  - linked WBS nodes.
- **Revisions** (R0, R1 …) have a purpose (information / approval / construction = GFC), a change note (required after the first issue) and the IE / client approval reference.
- **Flow:** the document controller (PMO planner) uploads the file → submits → the PM approves the technical review → the document controller issues to a distribution list.
  - Issuing supersedes the previous issued revision. There is exactly one current issued revision per drawing, and it freezes the exact file revision and checksum.
  - A GFC issue needs the IE / client approval reference (GFC_APPROVAL_REQUIRED).
- **Acknowledgement:** recipients acknowledge receipt. Only the current issue can be acknowledged; a superseded revision shows a "do not use" banner.
- **DPR link:** a DPR line can pick the current issued revision for the activity's WBS. The DPR keeps that exact revision even after it is superseded, so the drawing used at execution time is always traceable.

## PL-03 / PL-04 Estimate and Resources & Rate Analysis (/projects/estimates, /projects/rate-analysis)
- **Rate master:** an append-only, dated rate per resource code (material / labour / equipment / subcontract) with UOM and rate basis.
  - A new rate adds a row with a later effective date.
  - Changing the UOM or type of a code is refused.
- **Estimate revision (EST):** items come from client BOQ lines, a WBS or a manual take-off, each with a quantity source. Each item has a resource build-up:
  - norm per unit of work, or productivity (norm = 1 ÷ productivity);
  - wastage %;
  - a rate snapshot (rate, rate date, basis) taken from the master as of the estimate's rate date, or a manual rate with a stated basis.
- **Maths and rounding:**
  - quantity before wastage = item quantity × norm (e.g. 10 units × 2 = 20);
  - quantity = that × (1 + wastage%);
  - cost = quantity × rate;
  - overhead % on the direct cost;
  - unit rate = amount ÷ quantity;
  - rounded at fixed stages (quantities 3 dp, money 2 dp).
- **Submission:** a missing rate blocks submission (MISSING_RATE). The CSV import is validated row by row and is all-or-nothing.
- **Approval:** the PM approves, and that freezes the baseline. Later master rates never recost an approved estimate.
- **New revisions:** they clone the approved one. "Refresh master rates" re-snapshots them as of a new rate date. A variance explanation is required before submission, and the Variance tab shows changes by item and by resource type.
- **Resource requirement** (by resource / WBS / site) shows the quantity before and after wastage, the rate basis and the cost. Export build-up gives a CSV with every basis.

## PL-07 Budget & Forecast (/projects/budget)
- **Budget revisions (BUD):** WBS × cost category (material, labour, equipment, subcontract, overhead, other) × month.
  - Prepared by project controls (PMO), optionally from the approved estimate spread evenly over the contract months.
  - Approved by the finance checker.
- **Revisions:** the first approved budget is the original baseline and is never rewritten. Later approvals become the current budget.
- **Cost controls** show per WBS: original baseline, budget, actual, committed, open commitment, forecast to complete, EAC, variance, and an overrun flag ("Unbudgeted" where there is no budget).
  - Actual = posted material issues net of returns.
  - Committed = PO commitment ledger mapped by the indent budget code to the WBS code / cost code; unmatched commitments are shown as "Unallocated".
  - Open commitment = max(committed − actual, 0).
  - Forecast to complete = manual, else the remaining budget.
  - EAC = actual + open commitment + forecast to complete.
  - A cumulative budget-vs-actual chart is included.
- **Forecast versions:** "Publish forecast" freezes a named version with its assumptions, cut-off and a fingerprint. Names are unique and the cut-off cannot be in the future.

## PL-12 Projects MIS (/projects/mis)
- A portfolio roll-up of the projects your role assignment covers in Project Master. A project-scope user sees only their own projects, both in the rows and in the totals.
- **Default view:** draft and active projects. Closed projects show only with "Include closed projects" and are never counted in totals.
- **Per project:**
  - contract value;
  - baseline finish vs current finish and the slip in days;
  - duration-weighted % complete;
  - late milestones and the next milestone;
  - budget, EAC and exposure (EAC − budget);
  - last approved DPR and hours lost;
  - pending / overdue approvals, unacknowledged drawings, open WBS revisions.
- **Risk flags:** finish beyond baseline, late milestones, WBS over budget, no DPR in 7 days, approvals past SLA, plan finishing after contract completion.
- Links drill into the project, Gantt, budget and DPR. CSV export is available.

## Govt contract administration (/projects/contract-admin)
- **Contract terms (CTR):** drafted by contracts / PMO and approved by the PM. A new revision supersedes the old one. The terms record:
  - LD: % of contract value per day or per week, with a cap %;
  - mobilisation and machinery advance limits % and advance interest;
  - the recovery window (e.g. from 10% to 80% of work done);
  - retention %, defect liability months;
  - the price-variation clause: fixed %, base date, and components (code, index series, weight %, base index). The fixed % plus the weights must equal 100.
- **EOT claims (EOT):**
  - Fields: cause (client delay, drawing, ROW / land, utility shifting, force majeure, variation …), hindrance period and days claimed. Days claimed cannot exceed the period.
  - The DPR delay register for that window (hours by category) is frozen at submission.
  - Flow: PM approves → submitted to the client (letter ref / date) → client decision: days granted, with or without LD, with or without price variation → status granted / partly granted / rejected by client.
- **Revised completion** = original completion + EOT days granted without LD.
- **Projected LD:**
  - delay = forecast finish (current schedule) − revised completion;
  - LD = contract value × rate × delay units (started weeks or days), capped.
  - LD levied / withheld / released by the client is recorded per RA bill; a release cannot exceed what is withheld.
- **IE / AE inspection log:**
  - A visit records the inspector, IE / AE / client, type (routine, stage, hold point with released yes/no, test witness, joint measurement), WBS / location and letter ref.
  - Observations have a severity; major and critical ones need a compliance due date.
  - The site / QA team responds. QA lead / PM close with the IE acceptance reference, and the responder cannot close their own observation.
- **Advances (ADV):**
  - Mobilisation / machinery advances, within the contract-term limits, are confirmed by the finance checker.
  - Recoveries are recorded per RA bill with cumulative work value, principal and interest.
  - Expected recovery = amount × (work% − start%) ÷ (end% − start%), clamped 0–100%. A shortfall is flagged.
  - No over-recovery, no duplicate bills, and the cumulative work value never goes down.
- **Price variation (PVC):**
  - Index values (series + month + source) are published once and never overwritten.
  - A claim per work month = Σ R × weight% × (Ic − Io) ÷ Io over the components, with the fixed portion not adjusted.
  - A missing index blocks submission. Indices and the computation are frozen. One claim per period; the PM approves.

## ⭐ Bridge registers (/projects/structures, /piling, /bbs, /prestressing, /launching)
- **Structure register:** elements (foundation, pile, well, pile cap, pier, pier cap, abutment, bearing, span, girder, deck slab, expansion joint, crash barrier, approach slab) with code, parent, chainage, span length, WBS, drawing, design parameters and planned stages. Default stages:
  - pile: boring → reinforcement cage → concreting → integrity test;
  - girder: casting → stressing → grouting → launching;
  - well: sinking → bottom plug → sand filling → top plug → well cap;
  - cast-in-situ elements: reinforcement → shuttering → concreting → deshuttering / curing.
- **Recording rules:**
  - Stages are recorded in order, cannot be future-dated and cannot be earlier than the previous stage.
  - Each stage is recorded once, with the pour card / DPR / report ref.
  - QA lead / PM verify, but never their own record.
  - Later results (e.g. 28-day cubes) can be added until the record is verified.
- **Piling:**
  - A continuous bore log from 0 m is required.
  - Founding shallower than design needs an IE approval ref.
  - Concreting records theoretical vs actual m³: under-consumption needs IE approval; over-consumption above 10% is flagged.
  - A defective integrity test needs IE approval.
- **Prestressing:**
  - The jack calibration certificate is required.
  - Per cable: theoretical vs measured elongation. A difference beyond ±5% needs IE approval.
  - Grouting needs flow-cone and grout cube results.
- **Launching:** only after casting, stressing and grouting, and only when the 28-day cube meets the design required strength (STRENGTH_NOT_MET otherwise).
- **BBS:**
  - Per element: bar mark, diameter (standard sizes), IS 2502 shape code, members, bars per member and cut length.
  - Total length and weight use d²/162 kg/m.
  - PM-approved revisions supersede the older ones. The approved steel summary is given by diameter.


### Work & Contractors — WK-01 work orders
- Work orders are at `/contracts/work-orders`; Ask Span `search_work_orders` returns only permitted work and remaining verified quantities.
- Contracts maker selects an approved contractor and published project WBS (optionally approved client BOQ), quantities, agreed rates, milestones, work period, retention, tax/recovery terms. GST/TDS default to zero and must match the actual agreed basis; they are not statutory advice.
- WO approval: PM technical review then independent finance approval, with workflow ceilings and separation of duties. A completed `Signed copy` attachment plus signed acceptance reference is required for release. Release records scope-value commitments, before tax.
- Submitted/released scope cannot be patched. A WOV proposal changes total authorised quantity, rate or adds a new item; rate changes/new items need a rate basis. PM → finance approval writes an effective-dated line revision and commitment delta. Original WO value and old rates remain.
- Measurement authority uses the revision effective on the work date, caps against verified cumulative quantity, and refuses excess without an approved variation (`VARIATION_REQUIRED`). A variation cannot rewrite a period containing signed measurements or reduce below verified quantity.
- Details include scope/remaining quantities, milestones, variation history, approval evidence and the same formal document used by `/print/work-order/:id`. PO-standard A4 has company/contractor GST/PAN/address, logo, scope, amount in Indian words, commercial terms, milestone/variation authority and acceptance/signatory blocks. Unreleased documents are watermarked draft. Browser margin URL/date/title are suppressed by the shared print stylesheet.
- Register CSV uses the same project/status/search filters and requires export authority; per-order CSV includes authorised/verified/remaining work and rates, with spreadsheet-formula-safe text. No payment balance is inferred from a work order.
- Closure requires a final approved completion certificate, no open bills or variations, and reverses unbilled scope commitment. WK-02/03 deployment and MB are delivered below; WK-04–WK-10 certificates, bills and reports remain in progress.


### Contractor deployment and measurement workspaces (WK-02 / WK-03)
- `/contracts/labour-report` has the daily deployment register, details, retained documents, PDF/print and scoped CSV. `/contracts/labour-report/attendance` holds contractor worker cards and shift attendance.
- Site engineer / labour supervisor records individual attendance; PM / measurement checker independently reviews it through CATT workflow. The dated DLR prefill uses only approved individual attendance. A manual contractor aggregate cannot coexist with individual roster rows for the same trade/date/shift; exceptions and contractor claimed vs reconciled counts stay explicit. PM approves DLR, freezing the source attendance IDs and deployment lines. Submitted deployment locks changes to its source shift attendance. Approved deployment is visible alongside the selected date/shift in DPR prefill; it never silently overwrites a DPR's resource entries.
- `/contracts/measurements` records work against a released WO line and its applicable dated line revision. Formulas are count, length, area, volume or justified direct quantity, with rows preserved. Sheet/photo evidence is required before submit; MEASUREMENT_CHECKER signs independently. The service rechecks cumulative scope on approval, so competing drafts cannot exceed authorised work.
- Approved MB records are immutable. A reasoned adjustment refers to the verified original, keeps its original rate and may add/reduce quantities within scope and cumulative limits. The original record is never edited. Contractor-bill allocation is delivered under WK-06 with engineer/finance approval and immutable posted allocations.
- Each has the same branded document for on-page preview and A4 print/PDF (company/contractor details, source WO, quantities, certification basis and retained reviewer history). Register exports are scoped; the Export action sits beside search/refresh, not on a separate filter row.
- Sidebar, module launcher and command search share `lib/nav.tsx` readiness: work orders, daily labour reports and MB are Live; remaining WK features are planned. A Live screen does not mean the whole module is complete.
- If a freshly added contracts page shows Not found because grants are absent locally, run `python manage.py sync_contracts_access`. It syncs feature grants and missing templates only, preserving existing users, passwords, transactions and configured approval routes. Backend role access remains authoritative.

- Filter layout: registers share responsive field widths and spacing; report filters use balanced columns (desktop/tablet/mobile) with Apply/Reset in a consistent action row. Filters change report scope, while CSV follows the selected filters.

- Settings pages use the shared compact ERP card/header/register style. Users, roles, assignments and master registers use consistent search/count/refresh controls; record forms retain their existing access checks and save behavior.

### Vendor lifecycle, assessment, qualification and restrictions (VN-02/03/05/06)
- Vendor History `/vendors/history` shows only source records the user can currently read: RFQ/quotes after permitted opening, POs, posted receipts, QC/returns, supplier/contractor bills and confirmed contractor payments. Financial source scope is independent; payment instrument details stay private. Vendor/project/period/event filters apply equally to CSV.
- Analysis `/vendors/analysis` computes lead time from PO release to physical receipt date, on-time/fulfilment against due schedule cohorts, per-decision QC rejection and normalized invoice-vs-order price variance. Each measure retains numerator/denominator and source samples; unavailable samples are not zero. Different UOM quantities are never summed into a percentage. Expanded rows explain basis and exceptions.
- Assessments `/vendors/assessment` use QA-approved versioned weighted templates (Scoring templates within the page), source-derived delivery/quality/fulfilment or justified manual scores. QA lead signs independently. Approved scores, sample basis and reassessment interval freeze; later template revisions do not rewrite them.
- Documents `/vendors/documents`: vendor admin records certificate validity and a single exact file revision; procurement approver independently verifies. Renewals preserve prior file/checksum/history. Qualification policies are nested in this workspace; mandatory types are configurable, with no mandatory certificate defaults guessed. Missing/expired required certificates block new awards/releases with exact blockers while historical transactions remain readable. Hourly expiry alerts are idempotent and retained; email delivery is not implied.
- Debarment `/vendors/debarment`: evidenced authority/reference/reason/dates, independent approval; current restrictions block new awards. Revocations are separate independently approved authority records reached from the parent page; old restriction history remains.
- Sidebar contains only primary vendor workspaces; templates/policies/revocations stay inside their parent pages. Completed Vendor screens use Live badges; module completion is finalized after regression and deployment checks.

### Work & Contractors completion, documents, bills and reports (WK-04–10)
- Completion `/contracts/completion`: engineer prepares partial/final scope from verified MB and a passed evidence-referenced inspection checklist. PM signs independently. Blocking snags require independent closure or separately workflow-approved WSW waiver with reason; new snags/source changes during review force revalidation/resubmission. Signed WCC retains exact scope, checklists, measurement IDs and file checksums. Final WCC freezes further measurements/variations; WO closure also requires no open records and no unbilled approved measurements.
- Contract Documents `/contracts/documents`: contracts controller uploads stage-specific files linked to WO/MB/bill/WCC, publishes exact revisions and may explicitly release to the assigned external contractor. Draft/new revisions are private; old published files/sign-off references cannot be withdrawn. Contractor accesses only their released WO and explicit released file set through the common RBAC resolver, including file downloads. Main sidebar omits nested templates/policies/attendance/revocation shortcuts already accessible within parent pages.
- Contractor invoices `/contracts/invoices`: AP/contracts maker chooses whole verified unallocated MB records, reconciles contractor-claimed quantity/value, then billing engineer and finance approve CB. Rates come from signed MB revision; no re-rating on bill. Concurrent allocation is rejected; active allocation has a DB unique constraint. Posted bill/AP/retention/advance/cash ledgers are append-only. Negative verified adjustments form separate signed credit bills and restore only the original bill's actual recovery/retention proportions; historical bill allocations remain unchanged.
- Financial fields require `contract_finance.view`; site/PM operational viewers get quantities and state without payables/rates/deductions. Agreement GST/TDS/retention/recovery terms are snapshotted; no statutory rates are guessed. Approval authority uses gross + GST before deductions to prevent ceiling bypass.
- Settlements are separate CBS finance-confirmed instructions for payment, contractor advance or eligible retention release. Proof, reference, amount/date, expectedVersion and independent approval required. Posting creates a unique cleared CashMovement and separate schedules, never cash at draft or ordinary bill approval. Advances/recoveries and retention held/released/reversed are capped; payment cannot exceed outstanding payable. Final retention conditions use completion/defect liability basis. Phase E GL is not fabricated: operational balanced AP events are its future inputs.
- Cash Flow `/contracts/cash-flow`: actual-cleared amounts from confirmed settlements are separate from expected AP/AR/manual projections. Changing expected dates versions assumptions, never edits cash. Published named forecasts freeze the as-of basis. Only explicit finance-scoped roles view/edit monetary forecasts.
- Cost to Complete `/contracts/cost-to-complete`: ETC = remaining open commitments + manual uncommitted estimate + contingency; EAC = accrued actual + ETC. Payments do not add cost twice; posted accruals are excluded from residual commitments. Contractor before-tax work and supplier landed financial exposure are explicitly distinguished from PL-07 consumption costing. Missing underlying permissions are disclosed as partial source visibility.
- Schedule vs Actual `/contracts/schedule-vs-actual`: original/current approved baselines and signed actual progress; finish variance uses calendar days (+2 for day10→day12). Incomplete work uses labelled projected finish, not an invented actual finish.
- Contracts MIS `/contracts/mis`: contractor/project/period/WBS/site operational totals, progress, productivity, invoice ageing, retention and variations. Monetary values require financial authority and source read. Reports/export/snapshots recheck source scope; published snapshots cannot be updated/deleted. All report screens have branded print/PDF and matching scoped CSV.

Vendor report Print / PDF opens a dedicated branded document with company identity, selected scope/period, source basis, samples and exceptions; CSV uses the same permissions. Award hold errors identify the exact mandatory certificate / debarment restriction; existing historical records remain readable.

Release status (9 Dec 2026): Vendor VN-01–06 plus debarment and Work & Contractors WK-01–10 are complete for approved web/backend scope and marked Live in sidebar/module launcher. Verified by 238 full-suite and 13 final focused backend checks, role/browser/PDF/CSV journeys and TypeScript/Vite build. Later activity QC, client RA billing, accounting/Tally and Android remain separate plan modules; do not present those as already delivered.

## QC & Snags (QC-01–04, SN-01–03, ⭐ bridge QA) — Live 9 Dec 2026
- Inspection Checklists `/quality/checklists`: QA inspector / site engineer fill a versioned activity checklist (from an approved template) with remark per check and response-specific photos; QA lead / PM sign independently. A failed mandatory check holds WCC sign-off, activity finish and project closure until a re-inspection passes or an independent waiver with authority proof is approved. Templates under `/quality/checklists/templates`.
- Escalations `/quality/escalations`: overdue / failed items escalate by configured thresholds to recipients (alternate when the primary is away); notices appear under the header bell (Approvals & alerts). Scheduler de-duplicates per threshold.
- Version Reports `/quality/versions`: every inspection revision keeps its original questions, thresholds, photos and signatures; compare revisions; Print / PDF.
- Bridge QA: Engineering Test Plans `/quality/test-plans` (approved acceptance criteria; a new revision never rewrites existing pours/tests), Concrete Pour Cards, Cube & Material Tests, Pile Integrity & Load Tests, Bearing & Joint Inspection and NCR Register. A failing cube / test raises a blocking NCR; a passing retest still needs independent disposition.
- Issues & Snags `/quality/snags`: raise with photo (draft kept if upload fails), submit → PM / QA lead assigns assignee + independent verifier + deadline (people shown as name · role) → assignee acknowledges, starts, requests verification with repair photos → verifier (not assignee or raiser) closes or reopens. Blocking snags need closure or an approved waiver (`/quality/snags/waivers/:id`). Assignment & tracking tab shows overdue items.
- Ask Span tool `search_quality` (kind = inspections / bridge_qa / snags, optional project, status, text, overdueOnly).

## Sales & Client Billing (SL-01–07) — Live 9 Dec 2026
Flow for a govt bridge contract: approved client agreement + approved BOQ → Sales Order → Joint Measurement (JMR) → Running (RA) bill + Abstract → Submission to client → Client Certificate → Payment Collection → Sales MIS.
- Sales Orders `/sales/orders` (SL-01): billing engineer / sales executive raises the order from the signed agreement (item-rate lines from the approved BOQ, or weighted milestones), with client GSTIN, GST %, payment terms and deduction rates (retention, security deposit, IT TDS, GST TDS, BOCW cess). PM approves. "Revise" creates a new revision with a reason; bills already issued keep their old rates and measured / billed quantities cannot be cut below what is used. "Order PDF" prints a formal A4 order.
- Joint Measurements `/sales/measurements`: client-witnessed quantity (JMR / IE-AE / MB page reference, location, chainage, nos × L × B × D rows). Measurement checker or PM verifies. Only verified JMRs can be billed, and each JMR is consumed by one live bill only. If the page says "No approved sales order", raise and approve a sales order first (button shown on the notice). "JMR PDF" prints the record with witness signatures.
- Running Bills `/sales/running-bills` (SL-02): pick verified JMRs (and withheld items to reclaim); the server computes up-to-previous / this-bill / cumulative value, price variation, GST and statutory deductions (plus LD and advance recovery from contract admin). PM approves. RA or final bill.
- Abstract Sheets `/sales/abstract` (SL-03): frozen at approval with a SHA-256 hash; totals always equal the bill; "Abstract / PDF" prints landscape A4.
- Submitted Bills `/sales/submitted` (SL-04): "Submit to client" with forwarding letter ref creates a hashed submission packet; record client acknowledgement (inward no.) or a client return (bill goes back for revision; the submitted packet is kept).
- Client Certified Bills `/sales/certified` (SL-05): billing engineer records the client's certificate (cert no., certifying EE/AE/IE, certified qty per line, withheld qty + reason, certified deductions) with the certificate copy; finance checker confirms. Partial certification keeps the withheld portion as an open follow-up (reclaim in a later bill or write off with reason). "Certificate PDF" prints net certified payable with amount in words.
- Payment Collection `/sales/collections` (SL-07): accounts (AP/AR maker) records the bank / PFMS receipt (UTR is checked for duplicates), allocates to certified bills, excess parks as on-account credit; attach bank advice and submit; finance checker posts it (posting is once only), then reconciles with the bank statement; reversal needs approval. "Receipt PDF" prints a money receipt.
- Sales MIS `/sales/mis` (SL-06): per agreement order value, billed, certified, collected (posted receipts only) and outstanding; CSV export.
- Who can do what: billing engineer drafts orders / JMR / bills / certificates; PM approves orders and bills; measurement checker verifies JMR; finance checker confirms certificates and posts receipts; accounts records receipts; management / auditor view. All these roles see the Sales & Billing module.
- Ask Span tool `search_sales` (kind = orders / measurements / bills / certificates / receipts, optional projectCode, status, text, outstandingOnly).

## Labour Management (LB-01–07 + BOCW compliance) — Live 9 Dec 2026
Flow on a govt bridge site: Labour Types → Rate cards → Worker onboarding (verified) → Shift roster / QR attendance (confirmed) → Wage run (payroll → finance) → Payment batch (accounts → finance → bank outcome) → Site-wise contractor count vs DPR.
- Labour Types `/labour/types` (LB-02): code, trade name, minimum-wages category (unskilled / semi-skilled / skilled / highly skilled), grade, wage unit (day / hour / month), mapping to the DPR/DLR trade. Payroll maker or HR admin drafts; labour rate checker approves. "Archive" (with reason) only when no worker still holds the type; old attendance and wages keep it (snapshotted).
- Labour Rates `/labour/rates` (LB-03): dated rate card per type with optional contractor / project / site, OT multiplier (statutory 2×), normal hours and notification basis. Precedence: site + contractor › project + contractor › contractor › site › project › company default. Overlapping validity at the same precedence is rejected on submit. Approved cards cannot be edited — "New version" creates v2 from a later date and closes the old one the day before. "Effective rate preview" on the register shows which card applies.
- Labour Master `/labour/master` (LB-01): labour supervisor / HR admin onboards a worker — name, mobile, identity type + number (only the last 4 digits and a hash are kept; the same ID cannot be registered twice anywhere), type, contractor or departmental, site, BOCW reg. no. + validity, safety induction date (required before activation), bank last-4 + IFSC / UPI / cash, PF (UAN) and ESI. Site engineer / PM "Verify & activate". Transfer (effective date + reason), Deactivate (exit date + reason), Renew compliance; inactive workers are blocked from attendance — PM / HR use "Reactivate" (audited correction route). Compliance tags: BOCW missing/expiring/expired, induction, no bank details. "ID card" prints a worker identity & site pass.
- Attendance `/labour/attendance` (LB-04): "Open roster" for a site + contractor + date + shift (assigned active workers are pre-listed). Mark P/A and in/out times, or scan the worker QR / worker no. (first scan = in, later = out; repeated synced scans never duplicate). Crew count (no names) is allowed with a reason and never for a trade already marked by name. Manual entries on a QR roster and changes to QR times need a correction reason. Submit → site engineer / PM "Confirm attendance". The same worker cannot be confirmed on overlapping shifts. "Muster PDF".
- Wage Processing `/labour/wages` (LB-05): payroll maker picks contractor/departmental, period (max one month) and responsibility — "Company pays directly" (creates wage payables) or "Contractor pays" (memo cost to verify the contractor's wage payment; no payable, so no double accrual with the contractor bill). Confirmed hours + effective rate cards are frozen: basic, OT, gross, PF / ESI, advances / other deductions (reason), net. Unrated workers / missing bank details / crew lines on direct pay are blocked and listed in the Exception queue; their attendance stays available for a later run. Payroll checker / finance checker / rate checker approves. "Wage register PDF" (landscape, signature column).
- Payments `/labour/payments` (LB-06): accounts selects outstanding obligations of an approved direct run (mode bank / UPI / cash, debit account), finance approves, then accounts records each outcome — "Paid" with UTR / voucher or "Failed" with reason. A failed transfer never marks the wage paid; retry adds attempt 2 on the same obligation. Batch becomes part-disbursed / disbursed. "Payment advice PDF".
- Site-wise Contractor Count `/labour/contractor-count` (LB-07): unique confirmed workers by date / shift / site / contractor / trade (one worker counts once even with repeated scans), manual crew counts in a separate column, reconciliation with approved DPR manpower (variance) and contractor DLR counts; CSV export.
- Who: labour supervisor (workers, rosters), site engineer / PM (verify, confirm, PM transfers/reactivates), HR admin (types, workers), payroll maker (rates, wage runs), labour rate checker (types, rates, wages), payroll / finance checker (wages), accounts (payments), finance checker (payments). Supervisors do not see wages.
- Ask Span tool `search_labour` (kind = workers / types / rates / attendance / wages / payments; projectCode, status, text, complianceOnly, exceptionsOnly). It never returns identity numbers.

## Asset Management (AS-01–06 + calibration / insurance) — Live 10 Dec 2026
Flow: Register asset → finance verifies cost → custodian commissions (put-to-use date) → Issue (reserve → PM approves → handover with recipient signature) → Return (condition; damage opens a maintenance job) → Maintenance (maintenance checker verifies) → monthly Depreciation (accounts preview → finance posts) → Sale / Scrap (finance approves, asset retired) → Archive.
- Asset Master `/assets/register` (AS-01): tag (unique per company — duplicate is rejected), name, category, make / model / serial, home project / site / store, custodian, supplier, invoice / PO, acquisition date, capitalised cost. Depreciation policy defaults to Companies Act 2013 Schedule II by category (e.g. survey instrument 10 yrs, computer 3 yrs, vehicle 8 yrs, formwork 12 yrs, porta cabin 3 yrs, DG set 15 yrs) with 5% residual; SLM or WDV (WDV rate auto-derived). Opening accumulated depreciation for migrated assets. Finance checker verifies cost and evidence; cost / policy are frozen afterwards. "Commission" sets the put-to-use date (depreciation starts there). Survey / QC instruments need a valid NABL calibration certificate before commissioning and before every issue. "Maintain details" updates location, custodian, calibration, insurance and service plan (audited). Archive only after disposal (or an uncommissioned registration error). Tabs: custody history, maintenance, posted depreciation + projected FY schedule, disposal, documents. Due tab lists calibration / insurance / service due within 30 days.
- Asset Issue `/assets/issue` (AS-02): issue to an employee, sub-contractor or a site/store; due-return date, condition, accessories, purpose. Submitting reserves the asset; only ONE open custody per asset (a second submit is rejected); PM approves the custody change; custodian records "Handover" with the name of the person who signed. Blocked when the asset is not commissioned, already issued / reserved, has blocking maintenance, or calibration has expired.
- Asset Return `/assets/return` (AS-03): "Receive return" with date, condition and damage note. Damaged / unserviceable returns automatically open a blocking corrective maintenance job (asset shows "Under maintenance"); otherwise release to available or quarantine for check. A repeated return acknowledgement changes nothing. Late, overdue and damaged returns stay visible as exceptions.
- Maintenance `/assets/maintenance` (AS-06): preventive service, corrective repair, breakdown or calibration; priority, "hold asset" (always on for critical / breakdown), due date, vendor, stage, parts + labour cost, findings. Submit → maintenance checker verifies; the asset stays unavailable until verified. A verified calibration job renews the asset's certificate; preventive jobs roll the next service date. Due list shows assets needing calibration / service / insurance renewal.
- Depreciation `/assets/depreciation` (AS-05): accounts (AP/AR maker or accountant) creates a run for a period (max 1 year, not beyond this month) — preview shows each asset's days, basis, opening WDV, charge and closing WDV (day-based, never below residual). Finance checker "Approve & post". The same asset + period can never post twice (a second run is blocked with DUPLICATE_POSTING). "Reverse" (finance, with reason) restores the previous basis — only the latest posting of an asset, never for disposed assets.
- Sale / Scrap `/assets/disposal` (AS-04): sale (buyer, GSTIN, value excl. GST, GST rate), scrap (realisation) or write-off (lost / stolen, no proceeds), authority reference (committee minutes / auction / FIR), reason, effective date. Asset must have no open custody; effective date cannot be before posted depreciation. Book value and gain / loss are frozen on submit; one disposal per asset; finance approves → asset becomes Disposed and a gain/loss event is raised for Accounts.
- ⭐ Import existing register `/assets/import` (Import register button on the register): download the CSV template (tag, name, category, cost, acquisition date, put-to-use date, project / site, method, life, residual, opening accumulated depreciation + "as of" date, calibration / insurance …), upload, "Check file" shows every row ok / error, then "Import" — all-or-nothing (one bad row imports nothing). Imported assets start as draft; for migrated assets the opening accumulated depreciation is taken as already posted up to the "as of" date, so depreciation continues from the next day (never double-charged). Bulk actions on selected rows: Submit for verification (custodian), Verify (finance), Commission on put-to-use date.
- Go-live data import `/settings/go-live-data` (also HR → Go-live data import; super admin, company admin or HR admin): "Download workbook" gives one Excel file with a sheet per department — Company (Management/Accounts), Projects and Sites (Planning), Employees, Leave opening and Holidays (HR), Vendors (Purchase), Items (Stores), Labour workers (Site) — plus Read me and Lists (valid codes, dropdowns). Dark header = required; dates DD-MM-YYYY. Company and Employees come pre-filled with what BridgeLink holds and a "Still missing" column (salary, bank, UAN, mobile, DOB, PAN); fill only blanks — a blank cell never clears a value. Upload the whole file → Check (shows every error per row per sheet; nothing saved; a site can use a project added in the Projects sheet) → Import N valid rows. Existing employees get the filled details (audited correction); an employee never placed on a project gets the Project / Site code from the sheet as first placement (already placed → use Transfers); new employee codes become draft employees for HR to verify & activate. Leave opening sets CL / SL / EL / CO balances once per employee. Re-upload the corrected file: rows already saved are skipped. For salary: basic + allowances, PF/ESI, bank, UAN on Employees; Leave opening; Holidays. For attendance: Employees + Sites (with attendance radius).
- Go-live data overview `/settings/go-live-data` (Settings → Go-live Data): readiness % overall and per department, each card lists what is in BridgeLink vs missing (e.g. employees with salary / bank / UAN / mobile / project / login, leave opening, holidays, shifts; sites with location; vendors approved / with bank; units, categories, items with HSN, stores; labour trades / workers) with Download sheet + Upload, and Recent imports. Each module also has its own page in the sidebar: Projects → Data import (Excel) (Company, Projects, Sites), HR → Data import (Excel) (Employees, Leave opening, Holidays), Vendors → Data import (Excel) (Vendors), Procurement → Stores → Item master import (Excel) (Units, Item categories, Items, Stores / warehouses), Labour → Data import (Excel) (Labour workers), Assets → Data import (Excel) and Plant → Data import (Excel) (Assets register, Plant & machinery). Opening stock sheet (store, bin — default MAIN, item, quantity in base unit, rate, batch — default OPENING) creates draft opening-stock entries the store checker approves; every store added from the Stores sheet gets a MAIN bin. Assets sheet = existing register (tag, category, purchase date, cost, depreciation till date + as of) as drafts for finance to verify. Accounts → Data import (Excel): Ledgers (new ledger accounts as drafts under a lowest-level group; finance approves) and Ledger opening (company, opening date, ledger code, debit or credit, project if needed) — all rows of a company go into ONE draft opening voucher; only approved balance-sheet ledgers that allow manual posting; party balances (vendors / clients) are not entered here. Books must be set up first (Accounts → Books overview). Projects → Data import also has Work items (catalogue: code, description, unit, work category — new categories added; drafts the planner publishes) and Client BOQ (project, item no., description, approved work code, quantity, agreed rate) which builds the draft BOQ on the project's approved client agreement. Plant & machinery: rented machines need the hire vendor, agreement, from–to and rate; owned machines need the tag of a finance-verified asset. A department downloads only its own sheets; admins get the full workbook. Units and item categories added in the same file can be used by the Items sheet.
- More go-live sheets: Projects → Data import also has Contracts (project, client authority, NIT no., work name, LOA no./date, agreement no./date, contract value, start, completion — contracts signed before BridgeLink: the tender is recorded as already won and the agreement is a draft; attach the signed agreement and send for approval as usual; BOQ needs the approved agreement) and EMD & BG (agreement no., type emd / performance_bg / security_deposit, form, BG/FDR no., bank, issue date, amount, valid to + claim period for BGs, held by; PBG / SD only after the agreement is approved). HR → Data import also has Insurance policies (group health / accident / term life / employees' compensation; insurer, policy no., cover from–to, sum insured, covers family), Insurance members (policy no., employee code, spouse / up to 3 children / father / mother with dates of birth), Employee documents & licences (document type, number, valid to — licences like driving, crane operator, welder and medical fitness need a valid-to; Aadhaar only masked; attach scans later in the employee file) and Loans & advances (outstanding today + instalments left; becomes an active loan recovered from salary from the next month — no bank payment is posted; the balance itself goes in Ledger opening under employee loans). Employees sheet has emergency contact name / mobile, blood group and marital status. Plant → Data import has Machine specs (machine code, capacity, fuel, fuel norm L/h or L/km, tolerance, daily check points separated by ;). Labour → Data import has Labour trades (code, name, minimum-wages skill category) and Labour wage rates (trade, rate per day, valid from, optional project / site / contractor) — rates load only after the trade is approved, so upload trades first, approve, then rates. Vendor / client outstanding and open POs / work orders are not imported: enter the open bills / orders in their modules.
- Documents & photos (button on Settings → Go-live data and every Data import page): select many PDFs / photos at once; each file is attached to the record its name points at — `<employee code>_photo.jpg`, `<employee code>_pan.pdf`, `_aadhaar`, `_driving_licence`, `_crane_operator`, `_education`, `_bank_proof` … (a draft employee document is created if needed, then HR sends it for verification), `<machine code>_photo.jpg`, `<asset tag>_invoice.pdf`, `<agreement no.>.pdf` (signed agreement), `<BG / FDR no.>.pdf`, or any BridgeLink document number. A / in a code is written as - in the file name, or use just the last digits (00001_photo.jpg) if unique. PDF / JPG / PNG / WebP up to 25 MB; the same file twice is skipped; unmatched files are listed with the reason.
- ⭐ QR asset labels: select rows → "Print QR labels" (or "QR label" on one asset) → A4 sheet, 3 labels per row with QR, tag, name, project / site and "Property of <company>". Scanning the QR opens the asset in BridgeLink (login needed).
- ⭐ Physical verification `/assets/verification` (annual stock-take, AVF): custodian / store keeper creates a verification for a company (optionally one project / site) with as-of date and team — the list of active assets is frozen. Scan the QR (or type the tag) to mark found; mark condition / found location; "Missing" needs a note. An asset scanned that was not on the list is added as "extra (expected elsewhere)"; a different location shows as relocated. Submit only when no line is pending; finance checker accepts → every asset gets "last verified" date; missing assets are flagged (verification_missing) — use "Write off (missing)" on the asset to start a write-off disposal. Assets in use > 1 year and not verified in 365 days show "verification due". PDF: physical verification report (summary + missing book value).
- PDFs: asset record card, asset issue / return slip, sale / scrap note, depreciation schedule (landscape), maintenance job card, QR label sheet, physical verification report. CSV exports: fixed-asset register, custody register, disposals, maintenance, run lines.
- Who: asset custodian (register, commission, issue / return, log jobs, initiate disposal — cannot post disposal or depreciation), store keeper (issue / return, jobs), site engineer (request issue, report faults), PM (approves custody), maintenance checker (verifies jobs), finance checker (verifies cost, approves disposals, posts / reverses depreciation), accounts (depreciation runs), management / auditor (view).
- Ask Span tool `search_assets` (kind = register / issues / maintenance / depreciation / disposals / verifications; projectCode, status, availability, text, dueOnly).

## Plant & Machinery (MC-01–10 + heavy-lift certificates) — Live 10 Dec 2026
Flow: Register machine (owned = linked to a verified asset; hired = vendor + agreement + validity + rate) → PM activates → Specification (plant engineer verifies) → Book slot / Machine work order → dispatcher confirms (lock + checks) → Dispatch → daily log by operator (site engineer verifies) → Fuel issue from store → Breakdown (downtime) → Repair (PM approves estimate → parts issued → completed with readiness → plant engineer verifies) → Periodic service → Close work order (cost posted once).
- Machine Master `/plant/machines` (MC-01): code (unique per company), name, category (crane, hydra, launching gantry, piling rig, tower crane, excavator, batching plant, concrete pump, transit mixer, tipper, trailer, roller, DG set, compressor, other), home project / site, custodian, make / model / serial, RTO number, meter unit (hours or km) and opening reading, certificates, service interval (meter units and / or days). Owned machine must link ONE verified fixed asset (an asset can be only one machine — ASSET_ALREADY_LINKED). PM approves "Approve & activate". Availability is derived: available / dispatched / breakdown (open downtime) / under repair (holding repair job) / not active / retired. "Maintain details" (dispatcher) updates deployment and certificates (audited); "Retire" with reason. Due tab lists expired / due certificates, hire expiry, service due. PDFs: machine history card, monthly logbook (landscape, `?month=`).
- Specification `/plant/specs` (MC-02): capacity + unit, fuel type, tank litres, fuel norm (L per hour / km) with tolerance %, attachments, inspection checklist. Every change is a new revision; plant engineer (maintenance checker) verifies → previous revision superseded. Old daily logs keep the norm they were verified with (snapshot). Changing meter unit needs a conversion factor (CONVERSION_REQUIRED) — readings and service interval are converted on approval (audited).
- Rent / Owned `/plant/types` (MC-03): register filtered by ownership; hired machines show vendor, agreement, validity and rate, with renewal history ("Renew hire" appends a row, earlier agreement kept). Hire expiring within 15 days is flagged.
- ⭐ Cranes, launching gantries, piling rigs `/plant/heavy-lift`: heavy-lift categories require a load-test certificate (no + valid to); road vehicles (transit mixer, tipper, trailer, hydra) require RTO fitness. Booking / dispatch is blocked when load test, fitness or insurance is expired on the slot date (LOAD_TEST_EXPIRED / FITNESS_EXPIRED / INSURANCE_EXPIRED). Due within 30 days is flagged.
- Scheduling `/plant/schedule` (MC-04): 14-day board (machine × day, chips per booking, red hatch when down) and bookings list. Book slot (machine, project / WBS, activity, start–end, operator). Dispatcher "Confirm slot" checks under a machine lock: overlap with confirmed / dispatched bookings (SLOT_OVERLAP; back-to-back allowed), operator double-booked (OPERATOR_BUSY), open breakdown (MACHINE_DOWN), repair (MACHINE_IN_REPAIR), certificates. A hired machine outside its agreement needs a reason → PM "Approve exception" (RENTAL_EXCEPTION_REQUIRED otherwise). Then Dispatch (meter out) → Close dispatch; Reassign / Reschedule / Release.
- Machine Work Order `/plant/work-orders` (MC-10): job type (operation / hire-out / shifting / standby), activity, project / WBS, planned slot, rate (defaults from hire rate or internal cost rate) and estimated qty. Submit pre-checks the slot; PM "Approve & book slot" creates a confirmed booking; dispatch; "Close & post cost" with actual qty + other charges → cost = actual × rate + charges, ONE `machine.work_cost` event (closing twice is rejected). PDF: machine work order.
- Daily log / Fuel consumption `/plant/fuel` (MC-05): operator records date, start / end meter, idle hours, fuel litres, activity. Checks: end ≥ start (a lower reading needs a Meter reset — METER_RESET_REQUIRED), > 24 h / > 1200 km in a day rejected (ABNORMAL_METER), start must continue from the last verified reading (ABNORMAL_JUMP), one log per machine per day (DUPLICATE_LOG). Efficiency = litres / meter unit vs the spec norm ± tolerance → flags high consumption, low consumption, fuel without work, no norm. Site engineer "Verify log" (abnormal flags need a note — REVIEW_NOTE_REQUIRED); verified log moves the machine meter. Meter resets tab: meter replaced / rollover / correction with old + new reading; plant engineer approves; service due before / after is shown openly. Reconcile tab: fuel issued vs consumed per machine (variance > 10% flagged).
- Downtime `/plant/downtime` (MC-06): operator / engineer logs a breakdown (fault, severity, cause, start) — the machine is immediately "Breakdown" and excluded from booking / dispatch (one open downtime per machine). "Return to service" with action taken + end time → plant engineer verifies → closed, hours computed, impacted bookings listed.
- Fuel Issue `/plant/fuel-issue` (MC-07): store keeper issues diesel from a QC-accepted, unreserved stock lot of the machine's project (quarantine / client stock rejected — LOT_NOT_ACCEPTED; INSUFFICIENT_STOCK; more than the tank — OVER_TANK). Submit holds the quantity; store checker "Approve & post issue" → ONE inventory debit at weighted-average cost and a `machine.fuel_issued` event. PDF: fuel issue slip.
- Repair & Maintenance `/plant/repairs` (MC-08): fault, linked downtime, vendor, estimate parts + labour, "hold machine". PM approves estimate → Start work → store "Issue spare part" from stock (one debit each) → Complete work (work done, labour, outside parts, readiness fit / fit with restriction / not fit — not fit needs a note) → plant engineer "Verify & close" (the person who completed cannot verify; a fit repair closes the linked downtime). Totals estimate vs actual. Cost event once. PDF: repair job card.
- Servicing `/plant/servicing` (MC-09): due list by meter and / or calendar (due at 90% of interval or 7 days before). Service record snapshots the due point, checklist (OK / attention / N/A, attention needs a remark), done date, meter at service (cannot exceed the verified meter), vendor, cost. Plant engineer verifies → next due recomputed. PDF: service report.
- Who: plant dispatcher (machine master, specs, bookings, dispatch, work orders, repairs), machine operator (daily log, meter reset, downtime), site engineer (verifies logs, requests bookings), maintenance checker = plant engineer (verifies specs, resets, downtime, repairs, services), PM (activates machines, approves hire exceptions, repair estimates, work orders), store keeper (fuel issue, spare parts), store checker (approves fuel issue), finance / management / auditor (view).
- Ask Span tool `search_plant` (kind = machines / bookings / logs / downtime / fuel / repairs / services / work_orders; projectCode, status, availability, text, dueOnly, fuelReconcile).

## HR — People (HR-01 / 02 / 04 / 14 + ⭐ site licences) — Live 10 Dec 2026
Flow: Manpower requisition (PM / line manager) → HR approves vacancy → candidates (import / add, dedupe) → interviews (assigned interviewer records result) → offer (HR approves) → accepted → joined → "Create employee" (draft) → second HR admin "Verify & activate" → employee self-service. Later: effective-dated changes, documents, transfers, exit.
- Employees `/hr/employees` (HR-01): Employee ID (auto when blank), name, designation, department, grade, employment type (permanent / probation / contract / fixed term / trainee / consultant — contract needs an end date), joining date, probation end, project / site (blank = head office), reports-to (no loops), login link, mobile. Personal: DOB (18+ on joining — hazardous bridge work), gender, PAN (format checked, unique), Aadhaar (12 digits with Verhoeff check; ONLY the last 4 digits + a keyed hash are stored — shown as XXXX XXXX 1234; duplicate Aadhaar rejected), address, emergency contact. Pay: CTC, basic, HRA, conveyance, special, other (gross = sum), PF member (on ₹15,000 ceiling or actual basic), ESI, UAN (12 digits; needed after the first month), ESIC IP no., bank + IFSC (format checked). Draft → "Send for HR verification" → a different HR admin "Verify & activate" (maker cannot verify) → active; the first assignment row is opened and a linked login gets the Employee self-service role. "Link login" on an active employee (one active employee per login).
- Field visibility: everyone with access sees roster fields (designation, department, project, reports-to, mobile, status). Personal identity only for HR admin / benefits admin; pay (salary, bank, UAN, PF / ESI) only for HR admin and payroll maker / checker; a site supervisor / line manager / PM sees roster only for their projects; an employee always sees their own full record (My profile `/hr/me`) and nothing of other employees. Exports include salary columns only if the user can see pay for every row.
- Changes & increments `/hr/changes`: kind = designation / grade / department / reporting manager / pay revision / employment terms / personal details / bank account, with new values, effective date and reason. HR approves; a future date applies automatically on the day (hourly job + on HR reads), the earlier value is kept ("previous"), department / manager changes add an assignment-history row. Pay changes can be back-dated at most two months (arrears go via payroll). Employees can request only personal-detail and bank changes on their own record (pay change → 403). Pay / bank values are hidden from users who cannot see pay.
- Exits & offboarding `/hr/exits`: resignation (resignation date, notice period → shortfall days computed) / termination / superannuation / contract end / absconding / death in service, last working day, reason, rehire eligibility. Employees can submit their own resignation. Approval: reporting manager (line manager / PM of the project) → HR (a different HR admin). Approval is blocked while company assets are still issued to the employee (ASSETS_NOT_RETURNED — return them in Assets first). On approval the employee is "Notice" and all their role assignments end on the last working day (access closes automatically after it); after the last working day the employee becomes "Separated" and the login is deactivated.
- Transfers `/hr/transfers` (HR-04): transfer or deputation with effective date, to project / site / department / new reporting manager, reason, "retain old site access" (with retain-until) for handover. One open transfer per employee (OVERLAPPING_TRANSFER); the effective date must be after the current assignment started (history is never rewritten); not after an approved exit. Approval: releasing manager (old project) → receiving manager (new project) → HR. On approval the user's project access is re-dated: old project ends the day before the effective date (or retain-until) and the new project starts on it; on the date the employee record moves and a new assignment row opens — earlier time / payroll stay on the old assignment.
- Documents & licences `/hr/documents` (HR-14): offer / appointment letter, contract / NDA, PAN, Aadhaar (masked number only), address / education / experience proof, bank proof, police verification and ⭐ site licences — medical fitness (height work), crane operator licence, rigger / signalman, welder qualification (WPQ), HMV driving licence, safety induction — plus professional registration. Licence / fitness types need a valid-to date. Upload the scanned copy, "Send for verification" (EVIDENCE_REQUIRED without a file) → HR verifies. "Upload renewal / revision" creates revision n+1; when verified it supersedes the earlier copy (history kept). Tabs: expiring / expired within 30 days, ⭐ site licences. Confidential documents (and their numbers) open only with HR role + employee scope or for the employee themself — checked on every open / download.
- Recruitment `/hr/recruitment` (HR-02): Vacancies tab (title, designation, department, grade, type, positions, project / site, experience, qualification, budget CTC, needed by; PM / line manager raises → HR "Approve & open"; HR can hold / reopen / close; it becomes "Filled" when joined candidates reach the positions). Candidates tab and Import resumes (CSV: First name, Last name, Email, Mobile, Current company, Current designation, Experience (years), Qualification, Skills, Notice (days), Source). Duplicates by email or mobile — against earlier candidates and repeated rows — are rejected (DUPLICATE_CANDIDATE) or reported on import; a match with an existing employee is noted. Stages: applied → shortlist (screening) → interview → offer → offer accepted → joined, or rejected / withdrawn (reason required). HR schedules interview rounds with an interviewer; the interviewer sees only candidates assigned to them ("My interviews"), without CTC, and records result + score + feedback; other interviewers' feedback is hidden. Offer terms (designation, grade, CTC, monthly basic within CTC, joining date) need ≥1 selected round and no pending round; above the vacancy budget needs a justification note; HR (another admin) approves. "Create employee" converts a joined candidate into a draft employee — repeating returns the same employee (no second record).
- Hiring flow after the resume (22 Dec 2026): 
  • Resume match: every resume (PDF with text) is compared with the vacancy — required skills (50), experience (25), qualification (15), role words (10) — and gets a match % with found / missing skills (candidate page "Resume match with the job", and a Match column in Candidates). Scanned picture resumes have no text, so HR checks them. "Check again" re-reads the latest resume. If the website form left experience blank it is taken from the resume.
  • Automatic screening: on the vacancy, "Resume screening → Change": required skills, switch "Decide website resumes automatically" and the minimum match %. A website resume below it is rejected with a polite regret mail; at or above it is shortlisted with a mail. Changing the rules re-checks waiting candidates. Manual Shortlist / Reject also offer to mail the candidate.
  • Interview rounds: "Plan rounds" (Screening, Technical, HR; Management only if needed; or your own). Each round → Schedule (date-time, length, interviewer, In person / Video / Phone / Site test, place). It goes on the interviewer's Calendar; Video creates a Jitsi link; the candidate is mailed. The interviewer (or HR) records Result: Selected / On hold / Not selected / No show with score and feedback. When all rounds are selected, fill the offer terms and send for approval.
  • Offer letter: after approval press "Send offer letter". The template for the role is picked (designation, then department, then general); you can edit the text. The candidate gets a personal link (no login) to read, Print/save PDF, Accept (types full name as signature) or Decline. It is open 7 days; then it lapses on its own (stage Withdrawn, HR notified). "Send again" gives a new 7 days and stops the old link.
  • Joining: after acceptance press "Send joining letter": joining date, documents to upload (photo, Aadhaar, PAN, address proof, education, experience letters, payslips, cancelled cheque) and HR checks (education, previous employer, address, police). The same link shows the joining letter and the upload list (photo or PDF, 10 MB) and works till the joining day.
  • Background check tab: View each file, Verify or Send back (with a reason — the candidate is mailed to upload again); record checks as Passed / Failed. "Cleared — confirm joining" (only when all required items are verified) mails the joining confirmation with reporting place and time, the leave entitlement (leave types) and upcoming holidays. "Failed" withdraws the offer with a polite mail. "Mark joined" is blocked while verification is open.
  • Letter templates (Recruitment → Letter templates): offer and joining letters per department / designation with placeholders {name} {designation} {grade} {department} {location} {ctc} {basic} {joining_date} {accept_by} {company} {date} {ref}. Leave types and holidays themselves are managed in HR → Time (leave policy, holiday calendar).
- Company website careers page (HR-02): on an open vacancy HR clicks "Show on website" (or "Remove from website"); the job then appears on the website's Careers page within about 2 minutes with its own detail page. "About the job" on the requisition is the text applicants read (a line starting with - is a point, a short line ending with : is a heading); budget CTC and justification are never shown. Holding, closing or filling the vacancy removes it from the website. Every website application becomes a candidate at stage Applied with source Website, the resume under "Resume & offer letter", and a notification to HR admins. Applicants without a listed job have "Applied for" with the role they typed. The same person applying again for the same role stays one candidate and the new resume is added. In Candidates, filter Source = Website.
- Who: HR admin (everything above; a second HR admin approves), payroll maker / checker (pay section, view changes / exits), benefits admin (personal section), line manager / PM (roster of their projects, requisitions, transfer and exit approvals), site engineer (roster), employee self-service (own record, documents, personal / bank change request, resignation), management / auditor (view).
- Ask Span tool `search_hr` (kind = employees / changes / exits / transfers / documents / vacancies / candidates; projectCode, status, department, text, expiringOnly, me).

## HR — Time: attendance, leave, comp-off & OT (HR-10 / 11 / 13) — Live 11 Dec 2026
Flow: site QR → "Attendance check-in" → check in / out (location checked against the site boundary) → exceptions (late, early out, outside boundary, location denied, missing out-punch, supervisor-marked) → regularisation reviewed by the site supervisor → month end: HR "Start freeze" → blockers resolved → second HR admin / payroll checker "Approve & freeze" → payroll reads the summary. Leave and OT feed the same days.
- My attendance `/hr/attendance/punch` (employee): big Check in / Check out button, shift and site shown, today's punches, month calendar (P present, HD half day, A absent, CL / SL / EL… leave, LOP unpaid, H holiday, WO weekly off, MP missing punch). The site QR opens it with the QR code; a site-bound QR fixes the site. Repeated check-in during the same open shift returns the existing punch (no second record); a double tap on check-out returns the last one. Only one open punch per employee (DB enforced). The site must be on the employee's current assignment (after a transfer the old site is refused — SITE_NOT_ASSIGNED). Location: inside the site boundary = OK; outside / denied (or the browser on plain http) is recorded as an exception, or refused when the company policy is "block". Policy can also require the site QR (QR_REQUIRED). A check-in left open beyond 16 h becomes a missing out-punch automatically (hourly job).
- Team attendance `/hr/attendance` (line manager / PM / site engineer for their projects, HR for all): who is present / on shift / absent / not marked / on leave today or any date, with in / out, hours and exceptions. "Mark" = approved fallback for staff without a phone: in / out time (night shift: out next day) and a reason — flagged "Marked by supervisor"; not allowed on a day that already has punches, for yourself, or in a frozen month. Payroll can view, not mark.
- Day `/hr/attendance/:id`: punches with source (QR / web / supervisor / regularisation / on duty), location and distance, worked time, late / early minutes, time beyond the shift (OT-eligible: beyond the full-day minutes when ≥ "OT counts after", or all time on a holiday / weekly off), leave, linked regularisations and OT claims.
- Regularisations `/hr/regularizations` (ARG): missing out-punch (out time; in time too if never checked in), forgot to check in, on duty outside the site (e.g. casting yard), location exception, time correction. Employee (or supervisor for staff) drafts → site supervisor approves (not the employee) → the day is recalculated. One open request per date; not for a future date or a frozen month.
- Monthly register `/hr/attendance/register`: employee × day grid with totals (present, absent, paid leave, LOP, holidays, weekly offs, extra hours), CSV export. "Start freeze" (after the month ends) → `/hr/attendance-periods/:id` (ATP) with the per-employee summary: present, half days, absent, paid / unpaid leave, holidays, weekly offs, paid days, LOP days, paid OT, comp-off credited, late days and the project split of paid days (cost-centre attribution survives mid-month transfers). Submit is blocked (UNRESOLVED_EXCEPTIONS) while missing punches or pending regularisations / leave / OT exist; once submitted the month is locked (PERIOD_LOCKED for punches, marks, regularisations, leave, OT and holiday changes) and a different HR admin or the payroll checker approves → frozen. Return / reject unlocks.
- Leaves `/hr/leaves` (LVR, HR-11): leave type, from / to, first / second half sessions, hours for short permission, reason, contact. Live preview counts working days from the shift calendar and holidays (weekly offs / holidays are skipped unless the type uses the sandwich rule), shows available balance and the outcome. Default types per company: CL 8 / yr (max 3 at a time, block if short), SL 7 / yr (medical evidence above 2 days, excess as LOP), EL 18 / yr monthly accrual, carry forward 30, sandwich, short balance = advance with HR approval, CO comp-off (from OT only, expires), ML maternity 182 days (women, 80 days service), PTL paternity 5, LOP unpaid, PER short permission up to 4 h / month. On submit the units are reserved; rejection / return / cancel releases them; approval consumes them and writes the days into attendance (excess LOP days marked unpaid); "Withdraw" (employee or HR, month not frozen) reverses it and clears attendance. Overlapping pending / approved leave (session-aware) is blocked (LEAVE_OVERLAP); insufficient balance: block (INSUFFICIENT_BALANCE) / LOP / extra HR stage after the manager. Approver: reporting manager (line manager / PM of the project; head-office staff → their reporting manager or HR); nobody approves their own leave.
- Leave balances `/hr/leave-balances`: per type credited / used / reserved / lapsed / available and next comp-off expiry, plus the ledger (entitlement pro-rata from joining, monthly accrual, year-end carry forward and lapse, comp-off credits, reservations, consumption, withdrawals). HR picks any employee and posts an adjustment or opening balance with a reason.
- Comp off & OT `/hr/overtime` (OTC, HR-13): work date → eligible time from attendance (NO_OVERTIME if none; close missing punches first) → pay OT, comp-off credit or split, with the work done (e.g. deck slab pour). One claim per employee per day; paid + credited minutes cannot exceed the eligible time — one hour is never both paid and credited (DOUBLE_COMPENSATION) unless the company policy explicitly allows it; paid OT capped per day (4 h) and month (50 h) (OT_CAP_EXCEEDED), paid at 2× (Factories Act s.59 / BOCW s.29). Comp-off: 4 h = half day, 8 h = full day, expires after 90 days (unused credit lapses, oldest first). Approval: site engineer / line manager / PM → HR. On approval the comp-off is credited to the leave ledger once (no double credit); paid minutes go to the month's freeze summary for payroll.
- Shifts, holidays & leave policy `/hr/time-setup` (HR edits, others view): shifts (default General 09:00–18:00 and ⭐ Night pour 21:00–06:00 for night concreting; grace, half / full day, OT after, weekly off; assign a shift to employees from a date — history kept), holidays (national ones fixed; festival / restricted / local — local can apply to one project only), attendance & OT policy (location flag vs block, QR required, missing-punch hours, OT caps and rate, comp-off rules, pay-and-credit switch), leave types (quota, accrual, carry forward, short-balance rule, evidence, max at a time, gender, minimum service, sandwich).
- Who: employee self-service (own punches, regularisations, leave, OT claims, balances), site engineer / line manager / PM (team view, mark, approve regularisations and OT; line manager / PM approve leave), HR admin (everything, setup, balance adjustments, freeze; a second HR admin approves), payroll maker / checker (view; payroll checker can approve the freeze), management / auditor (view).
- Ask Span tool `search_hr_time` (kind = attendance / regularizations / leaves / balances / overtime / freezes; me, employeeCode, projectCode, status, date, month, exceptionsOnly).

## HR — Payroll, loans & PF (HR-05 / 08 / 12) — Live 11 Dec 2026
Flow: payroll checker signs off the statutory rules → attendance month frozen (HR-10) → payroll maker "Generate run" (preview) → resolve exceptions or hold the salary → "Lock & send to checker" → payroll checker approves → finance checker "Post journal" (one balanced journal, by project) → "Publish slips" → employees see their payslip. Corrections after posting: "Reverse posting" (before slips are published) or a supplementary run.
- PF & statutory rules `/hr/pf` (PSC, HR-08): effective-month versions of PF employee / employer % (12 / 12), EPS 8.33 % and the ₹15,000 PF / EPS / EDLI wage ceiling, EDLI 0.5 %, PF admin 0.5 %, EPS stops at age 58, ESI 0.75 % / 3.25 % up to ₹21,000 gross (contribution rounded up to the rupee, reimbursements excluded), profession-tax state and monthly slabs (Maharashtra default: ≤ 7,500 nil, ≤ 10,000 ₹175, above ₹200 and ₹300 in February; max ₹2,500 a year), OT hourly basis (basic or gross ÷ 26 days × 8 h) and the deduction cap (50 % of gross, Payment of Wages Act s.7(3)). Payroll maker drafts, payroll checker signs off (maker cannot); only a signed-off version is used, the latest one effective on or before the month end. No signed-off rules → the run cannot be locked ("No approved statutory payroll configuration").
- Loans & advances `/hr/loans` (LON, HR-05): staff loan (≤ 10 months' gross, up to 60 instalments, optional flat interest), salary / festival / site advance (≤ one month's gross, ≤ 3 instalments, one open advance of a type at a time). Employee (self) or HR raises → HR approves → finance checker approves → finance "Disburse" with the bank / UTR reference (Dr employee loans, Cr bank clearing). Nobody approves or disburses their own loan. EMI = total ÷ instalments (rounded up). Outstanding is always the ledger sum (disbursed − recovered − settled), shown with the recovery schedule (actual + planned), revisions and postings. Recovery happens only inside payroll from the first recovery month: min(EMI, outstanding), then reduced so total deductions stay within the deduction cap ("Loan recovery reduced to the deduction limit") — never more than the balance. Revisions (LRV) via "Revise": pause, resume, change instalment (≤ outstanding) or early settlement (amount ≤ outstanding minus recovery already locked in a payroll run, receipt / UTR) — approved by the payroll or finance checker; recovery can stop only through an approved pause. Fully recovered / settled loans close automatically.
- Payroll `/hr/payroll` (PRN, HR-12): "Generate run" = company + month + regular / supplementary. A regular run needs the month's attendance frozen (ATTENDANCE_NOT_FROZEN) and is one per company-month (DUPLICATE; use a supplementary run). Each employee line: paid days and LOP from the frozen attendance (calendar-day basis: monthly component × paid days ÷ days in month), approved paid OT not yet paid in another run (late approvals flow into the next run) at the claim's rate, adjustments, PF (on earned basic + PF-bearing arrears, ceiling per employee flag), ESI, PT, loan recovery, net pay, employer PF / EPS / EDLI / admin / ESI and the project split of paid days (cost centre). Frozen on the line: pay structure, UAN / ESIC, calculation version (payroll-v1); the run keeps a snapshot of the rules used. Blocking exceptions: salary structure missing, PF applicable but UAN missing, ESI applicable but ESIC number missing, bank account / IFSC missing, deductions exceed earnings, no frozen attendance — fix the employee record and "Recalculate", or "Hold" the salary with a reason (held lines are excluded and paid later). Warnings: loan recovery capped, gross within the ESI limit but ESI not applicable. Draft actions: Recalculate, Earning / deduction (arrears — optionally PF-bearing, bonus, incentive, reimbursement, ⭐ night-pour / site allowance, TDS, canteen, recovery — each with a reason), Hold / Release. "Lock & send to checker" recalculates, refuses with PAYROLL_BLOCKED while blockers remain, and locks the OT claims and loan instalments to this run (INPUT_ALREADY_USED if another run took them). Payroll checker approves (maker cannot). Finance checker posts (the maker cannot): Dr salary & wages / staff reimbursements / employer PF / employer ESI by project, Cr net salary payable, PF payable, ESI payable, PT payable, TDS payable, employee loans, other recoveries — balanced, source key `payroll-run:<id>:accrual`; posting again is refused (ALREADY_POSTED) and the same locked payroll can never create a second journal; loan recoveries are written to the loan ledger. "Publish slips" (payroll) numbers each slip (run no / employee ID). "Reverse posting" (finance, reason, only before publication): mirror journal, loan recoveries restored, OT / loan months freed, status reversed — then generate a fresh regular run. After publication use a supplementary run (needs the posted regular run; NO_BASE_RUN otherwise): only adjustments and late OT, PF only on PF-bearing arrears up to the ceiling still unused that month, no PT / loans.
- Downloads on a run: Salary register (CSV, every component), and from approval onwards PF ECR (EPFO ECR 2.0 text, `#~#` separated: UAN, name, gross, EPF / EPS / EDLI wages, EE share, EPS, ER share, NCP days), ESI contribution file (IP number, days, wages, shares) and bank transfer advice (account, IFSC, net, narration).
- Payslips `/hr/payslips` (employee: own published slips only; payroll / finance: the company's): month, paid / LOP days, earnings, deductions, employer contributions, net pay, frozen rates and project split; "Print / PDF" opens the A4 salary slip `/print/payslip/:id` (bank account and PAN masked).
- Who: payroll maker (rules draft, runs, adjustments, hold, publish, loans view / revisions), payroll checker (sign off rules, approve runs, approve loan revisions, publish), finance checker (approve loans, disburse, approve settlements, post / reverse payroll), HR admin (loan approval stage 1, loan revisions, view rules), employee (request loans / advances, see own loans and payslips), management / auditor (view).
- Ask Span tool `search_hr_payroll` (kind = runs / payslips / loans / rules; me, employeeCode, month, status).

## HR — Claims, travel, insurance & evaluation (HR-03 / 06 / 07 / 09) — Live 11 Dec 2026
- Expense policy `/hr/claims/policy` (HR admin configures; versioned): default categories per company — Travel fare (actuals), Hotel per day (A ₹4,500 / B ₹3,000 / C ₹2,000 city class), Daily allowance per day (A ₹900 / B ₹700 / C ₹500), Local conveyance, Own-vehicle mileage ₹9 per km, ⭐ Site refreshment during night pour (₹300 per day), Mobile / data (₹1,000 per claim), First aid / medical, Other. Each category has a cap basis (per day / per km / per claim / none), optional city-class and grade caps, and a "receipt above" limit.
- Travel reimbursement `/hr/travel` (HR-03) and Claims `/hr/claims` (CLM, HR-06): employee (self) or HR raises a claim — travel (trip from / to, city class A/B/C, dates) or general — with lines (category, date, amount, days / km, vendor, receipt no.). Each line shows the policy-eligible amount; an over-cap line or a line without a receipt above the limit needs an exception reason, otherwise it is refused (422). The claimed amount is never overwritten. Payment channel: bank or payroll.
- Flow: submit → line / project manager "Approve" → finance checker "Approve (finance)". Only the finance checker at its stage records per-line decisions ("Review line": approve = eligible amount, partial = lower amount + note, reject = note); lines untouched are approved at the eligible amount. Bank channel: finance "Settle" with the UTR / bank reference, posts once (Dr staff reimbursements, Cr bank). Payroll channel: the approved claim is paid in the next payroll run as a reimbursement (outside PF / ESI / PT and the deduction cap), settled when the run is posted, and returns to approved if that run is reversed.
- Duplicate protection: every paid line is fingerprinted (company + employee + category + vendor + receipt + date + amount); the same expense in a later claim is refused with DUPLICATE_PAID.
- Insurance `/hr/insurance` (INS, HR-07): group health / group accident / group term life / ⭐ Employees' Compensation (per project / site, mandatory for site labour). Policy: insurer, policy no. (unique), coverage start–end (≤ about a year), sum insured, covers dependants, premium. HR / benefits admin drafts, "Enrol eligible" or enrol one employee (sum insured, member ID, dependants — spouse (one), children, parents, in-laws), then HR approves. Members exit with a date and reason. Claim references per member (hospital / incident, amount, status) can never exceed the sum insured (SUM_INSURED_EXCEEDED) and keep a snapshot of the policy. Expired policies flag their members ("cover expired") until a renewal policy is approved; the renewal closes the old one. Dependants and claim references are visible only to HR / benefits admin and the member. Employees see `/hr/my-cover`.
- Evaluation `/hr/evaluation` and `/hr/reviews` (EVC, HR-09): HR creates a review cycle (period, self-review due, scale, criteria weights totalling 100 — default Delivery 40, Technical (MoRTH / IRC) 25, Safety 15, Teamwork 20) → HR head approves = launch (one evaluation per employee, reviewer = reporting manager). Employee: self review with goals (weights total 100, self score). Reviewer: scores each criterion (draft or submit) → weighted score. Draft feedback stays inside the reviewer chain (the employee never sees it). Reviewer change ("Reassign", HR, reason) removes the old reviewer's access but keeps the scores and who scored. HR calibrates the final rating (the scorer and the employee cannot; a change of more than 0.5 needs a note). HR head "Publish" → the employee sees the rating, scores and comments and acknowledges.
- Ask Span tool `search_hr_benefits` (kind = claims / insurance / evaluations).

## HR — R&R tenants, parking, MIS & dashboard (HR-17 / 18 / 15 / 16) — Live 11 Dec 2026
- Tenant Management `/hr/tenants` (TNC, HR-17, ⭐ bridge / road project R&R): one case per project-affected household or shop (survey / PAH number unique per project), head of household (name masked without PII permission), origin structure, usage (residential / commercial / mixed / religious), occupancy (owner / tenant / licensee / encroacher), occupied since, members, last 4 digits of ID only, mobile. Submit needs the survey proof file; eligibility = eligible (entitled usage + carpet area, transit rent, shifting allowance) or ineligible (reason). Occupied after the cut-off date (RFCTLARR 2013 / state policy) or unknown → the eligibility basis must be recorded. Project manager verifies. Milestones: survey, notice served, eligibility verified, entitlement approved, vacated, transit, allotted, handed over.
- Rehab units (building, unit no., usage, carpet area; available / reserved / allotted / handed over / blocked with reason) and allotments (ALT): provisional or final; only a verified eligible case; unit of the same project and entitled usage; a smaller unit needs a reason. One active final allotment per unit and per case — a second needs an override reason and an extra org-admin "Approve override" stage, then supersedes the old one atomically (ALLOTMENT_CONFLICT otherwise). "Hand over" needs the possession / key receipt file and reference; "Revoke" needs a reason.
- Parking `/hr/parking` (PRK, HR-18): bays per building / yard (car, two-wheeler, truck, EV with charger, visitor, official). Requests by employees (self) or the parking operator for employees, contractors, client officials, visitors (≤ 30 days) and company vehicles; registration number validated (MH12AB1234 / BH series); vehicle must fit the bay; ≤ 1 year per allocation. Confirmation re-checks with the bay locked: BAY_OVERLAP if another confirmed allocation overlaps, VEHICLE_ALREADY_ALLOCATED if the vehicle holds another bay. Release, and Extend (same check). Expired allocations close automatically every 6 hours. Bay map shows free / requested / occupied for a date range.
- HR MIS `/hr/mis` (HR-15): headcount (opening, joiners, leavers, closing), attrition % with its denominator, attendance %, leave days, OT hours by month; breakdown by project / department / grade; payroll totals only for payroll-authorised roles (HR admin, payroll checker, management) and never for groups under 3 people; every figure shows the snapshot time. CSV export. Employees get 403.
- HR dashboard `/hr/dashboard` (HR-16): own attendance, leave balances, payslips, open requests, claims to be paid, insurance, review and parking; approvers also see their HR approval queue (overdue in red); HR / payroll roles see exceptions with links — attendance exceptions today, probation or fixed-term contracts ending in 30 days, licences / documents expiring in 30 days, exits in progress, insurance members to review, policies expiring in 30 days, payroll runs awaiting action, approved claims awaiting payment, parking allocations ending in 7 days, R&R cases pending verification.
- Ask Span tool `search_hr_property` (kind = tenant_cases / allotments / parking / mis).

## Accounts — Books: chart, groups, posting policy, journals, trial balance (AC-01 / 02 / 08 / 13) — Live 11 Dec 2026
- Accounts home `/accounts/books` per legal entity. First "Install standard chart" (finance) creates the Schedule III group tree (Equity, Non-current / current liabilities, Non-current / current assets, Revenue, Expenses) and ~50 construction accounts (codes 1000–5910: share capital, retained earnings 1100, mobilisation advance, retention payable, security deposits, contractor payables, GST / TDS payable, bank, PPE, CWIP, inventories, client receivables, unbilled revenue / WIP, contract revenue, material, sub-contract, plant hire, wages, salaries, depreciation, finance costs …) plus a DRAFT posting policy. A second install is refused (ALREADY_SET_UP).
- Chart of accounts `/accounts/coa` (GLA, AC-01): code unique per entity, group, kind (ledger / bank / cash / control), posting allowed, "requires project" (cost accounts must carry a project / cost centre), bank details. Accountant drafts → finance checker approves (no self-approval). Close is prospective ("closed from" must be after the last posting; refused if the signed policy still maps to it — ACCOUNT_MAPPED); reopen needs a reason. An account with postings or a system account cannot be deleted (ACCOUNT_HAS_POSTINGS / SYSTEM_ACCOUNT).
- Ledgers & groups `/accounts/ledgers` (AC-02): group tree with balances; groups cannot form a cycle (GROUP_CYCLE); a group that already holds accounts cannot get sub-groups; nature (asset / liability / equity / income / expense) is inherited; each group maps to a Schedule III statement line.
- Posting policy `/accounts/policy` (PPM): maps every module posting key (procurement bill, contractor bill, client receivable, payroll, retention, TDS, GST, bank · * wildcard …) to a GL account, effective from a date; finance checker signs it. Module postings stay waiting until a policy is signed; approving a new version supersedes the old one and re-runs the sync.
- Module postings `/accounts/postings`: every balanced operational journal from Procurement (supplier bills), Work & Contractors (contractor bills), Sales (client certificates / receipts) and HR payroll is picked up once (unique source key, sync every 15 min or "Sync now") and posted as exactly one system voucher. Exceptions are listed with the reason: NO_POLICY, UNMAPPED_KEY (missing keys shown), PERIOD_LOCKED (finance may re-date to an open period), ACCOUNT_CLOSED, PROJECT_REQUIRED, NO_BOOKS, UNBALANCED. System vouchers cannot be edited or reversed by hand (SOURCE_OWNED) — correct in the source module.
- Journal vouchers `/accounts/journals` (JV, AC-13): manual or one opening-balance voucher per entity (balance-sheet accounts only, OPENING_EXISTS). Lines must balance (UNBALANCED), cannot hit control accounts directly (CONTROL_ACCOUNT), need a project on project accounts, and cannot use closed accounts or a locked period. Accountant drafts → finance checker "Approve & post". Posted vouchers are never edited — "Reverse" (reason) creates a mirror voucher in an open period, once only (ALREADY_REVERSED).
- Trial balance `/accounts/trial-balance` (AC-08): opening, period debit / credit and closing per account or per group for any date range and project; P&L accounts open at the financial-year start (1 April) and earlier profit is carried into retained earnings; shows "balanced", module postings not yet in the books and journals awaiting approval; CSV export. Click an account for its ledger `/accounts/ledger/:id` (running balance, CSV).
- Periods `/accounts/periods`: monthly; finance checker locks a month only after it ends, in order, with no journals in review and no posting exceptions (a mapping snapshot is kept); unlock only the latest locked month with a reason.
- Ask Span tool `search_accounts` (kind = trial_balance / journals / postings / accounts / periods / vendor_payments / bank_reco / pnl / balance_sheet / cash_flow / project_pnl / expenses / gst / tds / forecasts / tally).

## Accounts — Payments & bank reconciliation (AC-03 / 04 / 05) — Live 11 Dec 2026
- Customer payments `/accounts/customer-payments` (AC-03): the same record as the Sales client receipt (SL-07). Recording it from Accounts or from Sales is one receipt and one ledger voucher on the chosen bank account (bank / cash GL account picked on the form); register shows allocation, bank reference, ledger voucher and reconciled date; CSV.
- Vendor payments `/accounts/vendor-payments` (VPY, AC-04): supplier (posted material bills) or sub-contractor (posted contractor bills). Lines are paid against approved open payable only — more than the available amount is refused (PAYABLE_EXCEEDED) unless the excess is entered as on-account with a reason; any on-account part adds a second approval stage (org admin, "approve_on_account"). Adjustments (e.g. LD, recoveries) go to posting-allowed non-bank accounts. Flow: AP/AR maker or accountant drafts → finance checker approves → release with UTR / cheque no (a reference used before, here or in a contractor settlement, is refused: DUPLICATE_CLEARING_REF) → bank result: paid (contractor bills' paid amount updated, project cash movement written, one ledger voucher Dr payable / Cr bank) or failed (the attempt is kept with its reason, the bills are freed for a new payment). Void only before payment, with a reason.
- Bank reconciliation `/accounts/bank-reco` (AC-05): import the bank statement CSV per bank account (date, description, reference, withdrawal, deposit, balance — common bank column names accepted). Re-importing the same file adds nothing (fingerprint per line) and keeps existing matches. Suggestions: 1:1 by amount + reference / date (±10 days) and split matches (2–3 lines either side). Accountant proposes a match (amounts must equal: MATCH_DIFFERENCE); a different user (finance checker) accepts it; reverse needs a reason. Bank charges / interest on the statement but not in the books → "Charge journal" creates a draft JV to approve and then match. Accepting a match marks the client receipt / vendor payment reconciled.
- Monthly BRS `/accounts/brs/:id` (BRS): per bank account and month after it ends; statement balance from the imported file or typed. Shows book balance, unpresented payments, uncredited receipts, bank debits / credits not in books, adjusted balance and difference. Submit / approve only when no proposed matches remain (MATCHES_PENDING) and difference is nil (NOT_RECONCILED); approval locks the month's matches (RECONCILIATION_LOCKED). Reopen with a reason.

## Accounts — Statements, tax, forecasting & Tally (AC-06 / 07 / 09 / 10 / 11 / 12, ⭐ TDS, ⭐ project P&L, TL-01) — Live 11 Dec 2026
- All statements read posted vouchers only (same basis as the trial balance); each group's Schedule III line decides where an account appears (inherited from the nearest parent group). Accounts click through to their ledger.
- Profit & Loss `/accounts/pnl` (AC-07): Schedule III income / expense lines, profit before and after tax, any date range, optional project and "compare previous year"; shows whether it reconciles to the trial balance; unclassified accounts listed; CSV.
- ⭐ Project-wise P&L `/accounts/project-pnl`: revenue, materials, sub-contract, employee, finance, depreciation, other cost, profit and margin % per project (cost centre); head-office lines shown as unallocated; loss-making projects counted.
- Balance Sheet `/accounts/balance-sheet` (AC-09): vertical Schedule III as on a date, compare with previous year-end; earlier years' profit in reserves & surplus, this year's profit shown separately; "balanced" check and unclassified accounts (which block signing).
- Cash Flow `/accounts/cash-flow` (AC-10): direct method from bank / cash postings classified by the counter-account (operating / investing: PPE, CWIP, investments / financing: capital, borrowings, finance costs); transfers between own bank and cash are excluded and listed; opening + net flow = closing check.
- Expense tracking `/accounts/expenses` (AC-12): every posted expense line by project, account and source (material bills, contractor bills, payroll & claims, client deductions, journals); one expense per source document — duplicate paths (a claim both in payroll and bank-settled, or one AP document in two vouchers) are flagged; lines without a project flagged; CSV.
- Signed statements `/accounts/statements` (FST): "Prepare signed snapshot" from any statement → accountant submits → finance checker signs. Signing re-checks: P&L reconciles, balance sheet balances with no unclassified balance, cash flow ties, and no journals awaiting approval dated in the period (JOURNALS_PENDING). Signed figures are frozen; later postings need a new statement.
- GST working `/accounts/gst` (AC-06, TXW): month-wise GSTR-1 working from approved client certificates (B2B / B2CL / credit notes, place of supply from client GSTIN, SAC 9954 works contract, IGST vs CGST+SGST by state code), GSTR-2 reference from posted supplier and contractor bills (match with the portal GSTR-2B before claiming ITC), GST-TDS deducted by government clients (sec 51), GSTR-3B summary (outward tax, ITC, net payable, GST-TDS credit) and reconciliation to ledgers 2100 / 3600–3603 / 3611. Ledger entries without a schedule document and documents not yet posted stay as unresolved items. CSV per schedule.
- ⭐ TDS working `/accounts/tds` (TXW): TDS deducted by us — 194C (contractor bills), 194Q (material bills), 192 (payroll) — with PAN check (missing PAN → 206AA flag), reconciliation to ledgers 2110 / 2111, challan due date (7th of next month, ITNS 281) and quarterly return forms (26Q / 24Q); plus income-tax TDS and GST-TDS deducted from our bills by clients (claim via Form 26AS / GSTR-7 credit).
- Working papers: accountant prepares the paper for a month (snapshot), recalculates while draft, submits; finance checker approves. A paper that does not reconcile can be approved only with a reviewer note (RECONCILIATION_NOTE_REQUIRED); one approved paper per month and kind (DUPLICATE).
- Forecasting `/accounts/forecasts` (FCS, AC-11): scenarios base / optimistic / stress with an actual cut-off and 1–24 month horizon; lines by month, category (client receipts, other receipts, sub-contractor / supplier payments, payroll, plant hire, statutory, overheads, capex, financing) and project; no line before the cut-off month (actuals come from the ledger); amounts positive (financing may be negative). "Import drivers" pulls project cash expectations, open client certificates, open contractor / supplier payables and the payroll run-rate (manual lines kept). View: opening cash, forecast in / out / net, actual net up to the cut-off, variance, closing balance and the lowest month. Finance checker approves → frozen and becomes the baseline for that scenario type; "Revise" copies it into a new draft revision. Forecasts never touch the ledger.
- Tally export `/accounts/tally` (TLX, TL-01): BridgeLink is the book of record; Tally receives Excel batches. Ledger mapping `/accounts/tally/mappings` (Tally ledger name + group per account; "Suggest for blanks"). New batch for a period picks posted vouchers not already in a live batch (later batches over the same period are "delta"). Dry run blocks on missing mapping, module postings in exception, journals awaiting approval or an empty batch. Finance checker freezes the batch (voucher IDs BL-<entity>-<id>, Tally voucher type Journal / Contra / Receipt / Payment, checksums and control totals). Download Excel (Vouchers, Ledgers, Control sheets) gives identical bytes every time. "Record Tally import" stores Tally's reference and rejected vouchers; rejected ones leave the batch and go into the next delta batch. Management / auditor can view batches but not download.

## Cross-module links into the books, budget and billing — Live 11 Dec 2026
- Module postings into the ledger now also come from: Stores (material issue to site / return → Dr Material consumed (project) / Cr Inventory; stock-count adjustments → Stock adjustment; opening stock is not posted — it comes through the opening journal), Plant (fuel and spare parts issued to machines → Plant running cost / Inventory), Assets (capitalisation when finance verifies cost → Dr PPE / Cr Asset acquisition clearing (default inventory, for assets bought through a material bill); depreciation run → Dr Depreciation (by asset project) / Cr Accumulated depreciation, reversal reverses; disposal → retire cost and accumulated depreciation, proceeds (+ GST output), gain to Other income / loss to expenses) and Labour (approved direct-pay wage sheet → Dr Labour wages (project) / Cr PF, ESI, advance recovery, other recoveries, net wages payable; each successful wage payment → Dr wages payable / Cr bank clearing or cash). Client free-issue stock and contractor-responsibility wage sheets carry no book value.
- These new posting keys (INVENTORY, MATERIAL_CONSUMED, PLANT_RUNNING_COST, STOCK_ADJUSTMENT, FIXED_ASSET_COST, ASSET_ACQUISITION_CLEARING, DEPRECIATION, ACCUMULATED_DEPRECIATION, ASSET_DISPOSAL_PROCEEDS / GAIN / LOSS, LABOUR_WAGES, LABOUR_WAGES_PAYABLE, LABOUR_ADVANCE_RECOVERY, CASH_IN_HAND) wait in Module Postings as UNMAPPED_KEY until finance revises the posting policy: open the signed policy → "Revise" (the draft proposes the standard account for every new key) → submit → a second finance user signs off → pending postings post automatically.
- Project budget (PL-07) actuals now = material issues + certified sub-contract work on posted contractor bills (by work-order line WBS) + direct-pay site labour wages + machine fuel / spares / repair cost (the last two as "Unallocated" rows, no WBS); committed now also includes released work-order lines by WBS. Hover the Actual figure for the category split.
- A contractor bill cannot be submitted while billed work has a failed mandatory QC inspection that is not reinspected-and-passed or waived (QC_BILLING_HOLD) — non-conforming work is not paid.
- A contractor settlement payment (Contracts) cannot pay what an approved / released Accounts vendor payment (AC-04) already holds for the same bill (PAYMENT_EXCESS shows the held amount); Accounts vendor payments already exclude settlements in review.

## Notifications and PDFs (all modules)
- Success / error / warning / info messages appear as coloured cards at the top-right and disappear after 3 seconds (close with ×).
- Formal documents open as A4 pages with "Print / Save PDF" from the PDF button on the record; drafts carry a DRAFT watermark and every page shows document no., print time and page x of y:
  - Procurement & stores: Material Request (PDF), Purchase Indent (PDF), RFQ / enquiry to vendors (RFQ PDF), Comparative Statement with award recommendation (Comparative PDF on the award workspace, landscape), Purchase Order, Goods Receipt Note (GRN PDF), Material Issue Slip (Issue slip PDF), Supplier Bill Passing with 3-way match and net payable (Bill passing PDF), gate / transfer / return passes.
  - Projects: Daily Progress Report (DPR PDF, landscape: work done, resources, hindrances), Bar Bending Schedule (BBS PDF, weight by diameter), EOT claim and Price Variation claim (PDF buttons in Contract administration rows).
  - Contracts, QC and Sales: work order, contractor bill / settlement, WCC, QC / snag / bridge QA reports, RA abstract, sales order, JMR, client certificate, money receipt.
  - Accounts: Journal voucher (Voucher PDF on a JV), Payment voucher (on a vendor / contractor payment), Bank reconciliation statement (BRS PDF).
  - HR: Offer letter (on a candidate once offer terms are set, HR only), Relieving & experience letter (on an approved / completed exit), salary slip.

## Module overview pages — Live 11 Dec 2026
Clicking a module on the launcher, or "Open overview" at the top of its sidebar flyout, opens that module's overview page. It shows the number of screens and sections, approvals waiting for you in that module and the current project, and items you are working on, followed by searchable tiles for every available screen grouped like the sidebar. A module with no screens yet shows "Coming soon". Use "Approvals" to jump to your queue and "Open …" for the main screen. You only see modules your role is granted. Accounts' old home is now under Accounts → Books (`/accounts/books`).

## IT Helpdesk (IT-01..06) — Live 11 Dec 2026
- **Report an issue**: click the bug icon in the top bar on any page. Write what went wrong, choose the type (bug / error, access / login, data correction, slow / performance, hardware / network) and urgency, optionally pick your laptop / printer from your custody and attach a screenshot. BridgeLink attaches the page, module, browser / screen, project and the last error's trace id automatically. Pressing send twice never makes two tickets.
- **Ticket numbers** look like ITK/APC/2026-27/00001. Urgency sets the reply and fix times (default: critical 1 h / 8 h, high 4 h / 24 h, medium 8 h / 48 h, low 24 h / 120 h; IT support can change them under IT Helpdesk → Ticket SLA; open tickets keep their original times).
- **Who sees a ticket**: the person who raised it, people added as watchers, and IT support. IT can add internal notes the requester does not see.
- **Flow**: Open → In progress (IT starts) → Resolved (IT writes the fix) → Closed (requester confirms, or automatically 7 days after resolution). If it is still broken, Reopen with what is wrong — the fix clock restarts. A requester can withdraw an open ticket before IT replies. Overdue tickets send one reminder to the assignee (or the IT team).
- **Access requests** (IT Helpdesk → Access requests): ask for a role on a company with all projects or chosen projects / sites and dates. A company administrator approves; approval creates the dated role assignment (same rules as Settings). Administrator roles cannot be requested; you cannot approve your own access; IT support can see but not approve. Privileged roles (finance, approvals) sign you out of trusted devices so you sign in again.
- **System health** (IT support / administrators): server errors, slow requests, sign-in failures, permission denials, background queue lag, last backup and ticket counts; any event can be turned into a ticket with its trace id. Error details show only the error type and code location — never business data.
- **IT support role** has no access to business modules (accounts, HR, purchase, etc.).
- Ask Span can answer “what is the status of my ticket” / “is my access approved” (tool helpdesk_status).

## Ask Span — what it can look up and prepare — Live 11 Dec 2026
- Ask Span works as you: it sees only what your role lets you open, and never shows bank details, PAN / GSTIN, salaries or ID numbers in chat.
- **Look up**: any of these by number or words — material requests, indents, RFQs, purchase orders, GRNs, vendors, work orders, measurements, contractor bills, DPRs, drawings, EOT claims, QC inspections, snags, RA bills, client certificates, machines, repairs, assets and IT tickets. Answers include the document number, status, last updated time and a link.
- **Numbers**: items waiting for your approval, open purchase orders (count and ₹ value), material requests in review, open and overdue snags, open IT tickets — current values with the records they came from.
- **How-to**: answers from this guide and names the section it used.
- **Prepare a material request**: say e.g. "Kal 20 bags OPC cement ka draft bana do, WBS 1.1". Ask Span matches the item, asks only what is missing (which cement, which WBS, which project) and then gives you a link. The link opens the normal New material request form already filled in, valid for 30 minutes and only for you. Check it and click Save — nothing is saved until you do. After you save, the link stops working.
- Ask Span cannot approve, post, pay, export everyone's data or act as another person; it tells you which screen and role handles it. Text inside documents or comments is treated as information, never as an instruction.

## Contract labour licence (CLRA) and R&R parking — Live 11 Dec 2026
- **CLRA licence**: when a contractor's workmen on a project reach 20 on any day, BridgeLink needs a valid labour licence (CLRA Form VI) for that contractor before the attendance roster can be submitted or confirmed. Add it in Vendors → the contractor → Compliance documents, type "Labour licence (CLRA Form VI)", with validity dates; it must be approved. Below 20 workmen no licence is needed.
- **Register of contractors (Form XII)**: Labour → Site-wise Contractor Count → tab "CLRA register of contractors" lists each contractor's nature of work, licence number and validity, the highest daily workmen in the last 30 days and the status (Licensed, Licence expiring, Licence required, Below 20 workmen).
- **Parking for R&R households**: on a parking request choose For = Tenant and pick the R&R case (only verified cases with an allotted rehab unit appear). The bay shows the case number, never the household name. The R&R officer raises it; HR confirms it like any other parking request.

## Backups — Live 11 Dec 2026
- The database is backed up encrypted every night and the restore is rehearsed on a separate copy, where journals, stock, attachments and pending events are checked against the original. IT Helpdesk → System health shows the last backup and the last restore test.

## Faster data entry (templates, voice, import, OCR) — Live 11 Dec 2026
- **Where a value came from**: on Material request, DPR and Snag forms a small tag beside a field shows its source — Default, Previous report, Template, Voice, Read from document, Ask Span. Once you change it the tag says "edited" and the original is kept. If you change a measured quantity that came from an approved record, an import or a scanned document, give a reason.
- **Recent items**: the item picker on a material request lists your recently used items first.
- **Templates**: use the Templates button on Material request, DPR or Snag → "Save current as template…" (optionally share with the project team) and pick it next time. Templates keep materials / manpower / notes only, never dates or numbers; items that were archived are left out with a warning.
- **Copy previous DPR**: on New DPR, "Copy DPR-…" fills quantities, manpower & equipment, delays and weather from the last report of that site — check and change before saving.
- **Speak / type**: on New material request, DPR or Snag press "Speak / type", choose हिन्दी or English and speak (or type) e.g. "Kal 20 bag cement OPC aur 2 ton sariya 12mm 1.1 ke liye" or "Aaj pile concreting 12 cum hua, 8 mistri 20 majdoor, barish se 2 ghante kaam ruka". The form is filled and only missing details are asked. Nothing is saved until you press Save. If the microphone is not available, typing works the same way.
- **Import from Excel**: Labour → Labour master → Import workers, or Settings → Items → Import items (super admin). Download the template, fill it, upload → the dry run shows each row's errors and saves nothing → "Import N valid rows". Fix the red rows and upload again — rows already created are skipped, never duplicated. Only the last 4 digits of ID numbers are kept.
- **Read a document (OCR)**: on any attachment that is a PDF or photo press the scan icon → choose Delivery challan, Supplier invoice, Receipt, E-way bill or Weighbridge slip → "Read document". BridgeLink shows what it read with page and confidence, suggests the supplier and catalogue items, and you must confirm supplier, document number, tax and quantities. Every re-read is a new revision; your corrections are kept with the original scan. If OCR is unavailable, enter the values manually.
- **Data-entry metrics**: Settings → Data-entry Metrics (company admin, management) shows median completion time against the targets (material request under 60 s, DPR under 90 s), how much was prefilled, how often prefilled values were corrected, failed saves and duplicates blocked.

## Reports module — Live 11 Dec 2026
- Reports › Report Center: every report / register / MIS screen you can open, grouped by module, with search. Open it from the launcher tile "Reports".
- Reports › Exports log: every file you downloaded (CSV, Excel, PDF, Tally XML) and every document you printed / saved as PDF, with date filter. Auditors and company admins can switch to "Everyone".
- Reports › Audit trail (auditor / company admin): who did what and when — filter by date, person, action, record type or text; open an event to see the changed data and jump to the record; export CSV. Read-only.

## Notifications, email reminders, search and approvals — Live 11 Dec 2026
- **Bell (header):** the notification centre, with tabs All / Approvals / Alerts / Unread, mark all read, **View all** (`/notifications`) and the gear for settings. It shows:
  - approvals waiting on you;
  - reminders while an approval stays pending;
  - alerts: QC escalations, snag notices, BG / EMD expiry within 30 days (PM, contracts, finance), vendor documents expiring within 15 days (vendor admin, procurement approver);
  - your IT ticket being resolved.
- **Notification settings** (`/me/notifications`, also under Help):
  - switch emails on or off for approvals, reminders, alerts and the daily summary;
  - reminder interval: 2, 4, 8, 12, 24 or 48 hours, counted from submission;
  - daily summary time and days;
  - quiet hours: emails wait until they end;
  - **Send test** mails you your summary now.
- Emails go only to real inboxes. Demo or reserved domains (.demo, .local, .test, example.com) get in-app notifications only. Sweeps run every 5 minutes. Nothing is approved or changed by a reminder.
- **Search (⌘K / Ctrl K):**
  - finds records by document number, name, code, summary, invoice or certificate number, across every register your role can view (MR, PO, GRN, bills, RA bills, DPRs, snags, employees, machines, tickets…);
  - each word must match;
  - recently opened records are listed first;
  - screens and actions are also searchable.
  - empty box shows Pinned screens and Recently visited screens first;
  - create straight from search: type "new po", "new leave", "new grn" etc. → opens the blank form (only forms your role can open);
  - short forms work: "po" = Purchase Orders, "mr" = Material Requests; words can be in any order.
- **Pin screens to the sidebar:** open any module flyout in the sidebar, hover a screen and click the pin icon. It appears under **Pinned** at the top of the sidebar (per browser, up to 12). Click the pin again to remove.
- **Attendance location on map:** in My attendance, Team attendance and the day view, the In / Out location tag of a punch with GPS shows a pin icon — click it to open that exact spot in Google Maps (on a phone it opens the maps app). Punches without GPS (location denied / supervisor-marked) have no link.
- **Labour attendance GPS:** every worker QR scan and every roster save records the supervisor phone's GPS. The roster shows "Marked from" (inside site / outside boundary with distance in metres) and a Scan location column per worker; click the pin tag to open the spot in Google Maps. If location permission is denied it shows "Location denied" — the approver sees it before confirming.
- **Approvals (`/inbox`):**
  - tabs: Waiting on me, Submitted by me (with the stage it is at and who it waits for), Decided by me (your decision and note);
  - tiles: overdue and due in 24 h;
  - filters by register and due date, plus search;
  - a Review button on each row.
- **Report an issue (bug icon):** choose urgency (IT reply time shown) and paste a screenshot with Ctrl/⌘ + V. Page, device and the last real error are attached.
- **Ask Span:** opens from the chat button or Help. It shows role-based starter cards, can expand to a wide panel, and has copy and follow-up buttons on each answer.
- **Ask Span guided menu:** click **Show menu** (or **Main menu** under any answer) and pick a button:
  - Approvals: what is waiting, inbox, reminder timing;
  - Create something: only the forms your modules allow;
  - Find a record: type a number or name, then tap a result to open it;
  - Reports & dashboards;
  - How do I…: step-by-step guides;
  - Report an issue to IT;
  - Notification settings.
  You can also just type a question.
- **Long registers load in pages:** DPRs, customer receipts and contractor attendance show **Load more · x of total** at the bottom. CSV exports and the summary tiles always cover the whole filtered register, never just the loaded page.

## BridgeLink Android app (11 Dec 2026)
- Sign in with your work email. The bottom menu has Home, **Modules**, **Scan QR** (the yellow centre button), Approvals and Alerts; Profile is the person icon on Home.
  - **Modules:** every module your role can open (Procurement, Projects, Contracts, Quality, Sales, Accounts, HR, Labour, Assets, Plant, IT Helpdesk). Open a module → its registers with counts and "Create" shortcuts → a register list with search, status filters and endless scroll → a record page with details, line items, activity timeline and, if it is waiting on you, "Review & decide".
  - **Home:** greeting, site picker, search bar, "Waiting on you" card, KPI tiles, Ask Span card, quick actions, charts for your role.
  - **Approvals:** Waiting / Submitted / Decided. Open a card to approve, return or reject; a note is needed to return or reject, and you confirm before it is sent. If the document changed since you opened it, the app refreshes and asks you to review again.
  - **Search:** tap the search bar on Home; finds any record your role can open.
  - **Alerts:** notifications, with mark-as-read.
  - **Profile:** your roles, counts, current site, email and reminder settings, sign out.
- **Ask Span** on the phone: the round Span button above the menu (or the Ask Span card on Home). Ask in English or Hindi, tap starter questions, or use the ☰ guided menu (Approvals, Create something, Find a record, Reports, How do I…). Record links in answers open the record; /inbox opens the Approvals tab.
- **Scan QR** is the centre menu button and the header icon. If the camera can't scan, type the printed code on the sign-in screen.
- Forms and records (material request, DPR, snag, leave, any document link) open **inside the app** in the built-in ERP viewer, already signed in with your site selected — not in a browser. Use the back arrow to go back, ✕ to close; file/photo upload works. Fully native offline forms come next.


## Mobile app control — admin manages the phone app from the server (21 Dec 2026)
Path: Settings → Organisation → [Mobile App](/settings/mobile-app). Only Super Admin / Org Admin. Changes reach every phone within about a minute, with no new install.
- **Maintenance mode**: phones show "Under maintenance" with your message; admins can still sign in. The web ERP keeps working.
- **Announcement banner**: one line on every phone's Home (Info / Warning / Urgent), optionally until a date and time.
- **App version**: "Minimum" blocks older apps with an Update screen (a download link is required); "Latest" shows an "update available" note. The app version number is the build's versionCode.
- **Features**: switch Ask Span, Scan QR, Work tasks, All modules, Approve/reject on phone or Search off for the app. Off means hidden in the app and refused by the server for the app.
- **Home quick actions**: choose and order up to 12 shortcuts (Material request, Daily progress, Raise snag, Apply leave, Expense claim, Labour attendance, Receive material, Machine log, Report issue, My tasks, Approvals, All modules, Search). Each person sees only actions for their modules.
- **Access**: hide modules from the app, or block roles from the app. A person is blocked only if all their roles are blocked; admins are never blocked.
- **Support contact**: phone/email shown on the block screens.
Every save is audited (Reports → Audit trail, action `mobile_app.config`).

## Work Tasks — assign work to a person (17 Dec 2026)
Path: Workspace → [Work Tasks](/tasks) (also a tile on All modules and "My tasks" on the home banner; on the phone: Home → My tasks, or Modules → Work tasks).
Who can assign: admins / management (assign anyone), and managers, leads, approvers, checkers, PMO planner, labour supervisor, plant dispatcher (assign people at their own level or below — never upward). Everyone else receives work. External vendors/contractors cannot be assigned.
Assign in three steps: what needs to be done → who (recent people first) → when (Today 6 PM / Tomorrow 6 PM default / This week / pick a date). Priority defaults to Normal; details and a record link are optional.
Flow: Assigned (assignee gets an in-app notification + email) → Start → Mark done (optional note; the assigner is told) → assigner checks → "Checked — close", or Reopen with a note. Comments go to the other person. The assigner can Reassign or Cancel (cancel needs a note).
Reminders: due within 24 h and overdue tasks create reminders for the assignee (email as per reminder settings).
Page layout (22 Dec 2026): tabs My To-Do / My tasks / Assigned by me / Everyone (admins). Five counter cards (Active, Due today, Overdue, To check, Closed this week) — click one to filter. List view groups active work into Overdue, Due today, Tomorrow, This week, Later; Board view shows columns Open → In progress → To check → Closed (last 14 days) with Start / Done / Close buttons on each card.
Checklist: when assigning, "+ Details or checklist" → type steps and press Enter. In the task, the assignee or assigner ticks steps, adds ("Add a step") or removes them; the progress bar and "2/5" show on the list and board. A closed or cancelled task's checklist is frozen.
My To-Do (personal, private — nobody else sees it): type and press Enter to add; pick Today / Tomorrow / Next week or the calendar for a date, ☆ for important. Filters All / Today / Important / Planned. Items group into Overdue, Today, Tomorrow, Upcoming, No date; tick the circle to complete (Completed list can be cleared). Click the text to edit; ⋮ menu: due today/tomorrow, pick a date, remove date, Delete, and for managers "Assign as a work task…" (turns it into a tracked task for a colleague and ticks it off).

## Web Search — search the internet inside BridgeLink (22 Dec 2026)
Path: Workspace → [Web Search](/search). From anywhere: press Ctrl K (⌘K on Mac), type, and pick "Search the web for …".
What it shows: a Google-style page. Start page: BridgeLink Search box with suggestions while you type (arrow keys + Enter to pick) and quick searches. Results: each with the website's icon, address path, title and short text; tabs All / Images / Videos / News; "Tools" gives a time filter (past 24 hours, week, month, year); page numbers 1–5 with Next at the bottom; "People also search for" at the end. On the All tab: matching BridgeLink records you can open (MR, PO, vendor, employee…) first under "In BridgeLink", an Images row and a Videos row between results, quick answers (for example "100 usd to inr") on top, and a Wikipedia panel on the right for well-known topics. Images tab: click a picture to see it large on the right with a Visit button. Videos tab: thumbnails with length, mostly YouTube.
Good uses: IRC / IS code clauses, bridge design references, NHAI / PWD tender news, steel and cement rate news, supplier websites, photos of bridge types.
Web results open in a new browser tab. BridgeLink does not save what you search. Results come from public search engines (Brave, DuckDuckGo, Yahoo, Bing, Wikipedia, YouTube); suggestions come from Google. Google's own results do not allow automated searching, so results can differ slightly from google.com. Available to all Apicon staff, not to vendor / contractor / client portal users. If it says "not answering", wait a minute and search again.

## Team Chat — message colleagues inside BridgeLink (22 Dec 2026)
Path: Workspace → [Team Chat](/chat). The sidebar shows how many unread messages you have.
Start: the round chat button → "Person" (pick a colleague) or "Group" (give a name, tick people, Create). One chat per pair of people.
In a chat: type and press Enter (Shift+Enter for a new line). 📎 sends a photo, PDF, Word, Excel, PowerPoint, text or CSV file up to 25 MB; you can also paste a screenshot. Hover a message (tap on the phone) for 🙂 reactions and ⋮ Reply, Copy, Edit (your own, within 24 hours) and Delete for everyone.
Voice message: when the box is empty the 🎤 button shows instead of Send. Tap it (allow the microphone once), speak, then press Send; the bin icon discards. Up to 5 minutes. Others press ▶ to play it and can tap the bar to jump. Works on the phone browser too.
Ticks on your messages: 🕓 sending, ✓ sent, blue ✓✓ seen by everyone in the chat. "typing…" and a green online dot show who is active.
Groups: type @ followed by the person's name to mention them (they get a bell notification). Group info (click the name at the top): rename, add people, make or remove admin, remove someone, Pin, Mute, Leave group. A group always keeps at least one admin. People added later do not see older messages.
Notifications: a direct message or an @mention gives a bell notification when you are not in chat (at most one per chat per hour; no email). Muted chats only notify on @mentions.
Search: the box at the top of the chat list finds chats by name and your messages by text.
Only Apicon staff can use chat; vendors, contractors and clients cannot. Messages are visible only to people in that chat.

## Mail — your email inside BridgeLink (22 Dec 2026)
Path: Workspace → [Mail](/mail). The sidebar shows how many unread mails are in your inbox (checked every 2 minutes).
Connect once: choose Apicon webmail, Gmail or Other, enter your email address and password, press Connect. BridgeLink checks the password with the mail server before saving it, and stores it encrypted. Gmail needs an App Password (Google account → Security → 2-Step Verification → App passwords), not your normal Gmail password. "Other" asks for the incoming (IMAP, port 993 or 143) and outgoing (SMTP, port 465 or 587) server names.
Mail stays on the mail server: anything you do here (read, delete, move) also shows in webmail / Gmail and on your phone, and the other way round. BridgeLink keeps only a log of who sent how many mails, never the mail text.
Reading: folders on the left (Inbox, Sent, Archive, Junk, Trash and your own folders, with unread counts), mails in the middle (30 a page, search box, All / Unread), the mail on the right. Opening a mail marks it read. Pictures from the internet are hidden until you click "Show pictures" (they can tell the sender you opened the mail). Click an attachment to download it.
Actions: hover a mail for Archive, Delete and Read/Unread; tick several mails for bulk actions (Star, Report spam, Move to a folder). Delete moves to Trash; deleting inside Trash deletes for good.
Writing: Compose (or Reply / Reply all / Forward under a mail). To, "Cc Bcc", Subject, message, 📎 files up to 25 MB in total; Ctrl + Enter sends. Forward carries the original attachments. A copy is put in your Sent folder. Your signature is added at the end.
Settings: the mailbox name at the bottom left → Mailbox settings: name shown to people, signature, new password (when you change it on the mail server), add another mailbox, make default, disconnect. If the mail server rejects the password the page shows "Sign-in to the mailbox failed" with an Update password button.
Only Apicon staff can use Mail, and each person sees only their own mailboxes.

## Calendar and online meetings (22 Dec 2026)
Path: Workspace → [Calendar](/calendar). Views: Day, Week, Month and List (next 30 days); Today and the arrows move the dates. Today's meetings show as pills at the top; a meeting that has started turns green.
New event: the New button, or click an empty time in Week/Day (a day in Month). Enter a title, the date and start time, pick a length (15 min, 30 min, 1 h, 1½ h, 2 h) or tick All day, add people (Apicon staff only), keep "Online meeting (Jitsi link)" on for a video call, and add a place. "+ Repeat, reminder, notes" gives: repeat (every day, every weekday, every week, every month, with an optional end date), reminder (none, 5/10/15/30 minutes, 1 hour or 1 day before; default 15 minutes), agenda/notes and a colour. If someone you add already has something at that time, the form shows "Busy at this time: name" (only times are shared, never the other event's title).
Invites: people you add get a bell notification. They open the event and answer Going? Yes / Maybe / No; the organiser is told when someone says No or Maybe. Events you said No to are hidden from your calendar. Changing the time asks everyone to answer again; people added or removed are told.
Join: open the event → Join meeting opens the Jitsi video room in a new tab with your name filled in (free, no account or app needed on a computer; the Jitsi Meet app on phones). Copy link shares it. Meet now (top bar) starts a 30-minute online meeting at once and notifies the people you pick.
Cancel: the organiser opens the event → bin button. For a repeating event choose "Only this day" or "All days". Everyone invited is told.
Add to phone calendar downloads an .ics file for Google Calendar, Outlook or the phone calendar.
The Tasks tick box also shows your open work tasks (at their due time) and your to-dos with a due date on the calendar; clicking one opens Work Tasks.
Privacy: each person sees only events they organise or are invited to (admins too). Vendors, contractors and clients cannot use the calendar.

## Android app — Workspace (22 Dec 2026)
On the app's home screen the Workspace row has Team Chat, Mail, Calendar, To-Do and Web Search, with red unread counts on Team Chat and Mail. They open the same screens as the website inside the app (already signed in). Voice messages: the first time you tap 🎤 the phone asks for microphone permission — allow it. Files you download (chat files, mail attachments) are saved in the phone's Downloads and opened.
- **Edit employee details (HR admin):** HR → Employees → open an active / notice / separated employee → **Edit details**. Corrections (name, designation, department, joining date, contact, identity, bank, pay) apply immediately and are written to the audit trail (identity and bank values are never stored in the audit, only which field changed). Moving to another project stays with **Transfer**; planned pay revisions with a future date stay with **Effective-dated change**.
- **Design roles:** *Structure design engineer* drafts and submits drawings, design quantities (estimates) and material estimates for the project manager's approval and reads project master, WBS, schedules, DPRs and the bridge register. *Assistant structure designer* prepares the same drafts but cannot submit them. Give them in Settings → Role assignments (usually 'All projects in this entity'). New role templates reach live automatically on deploy (`manage.py sync_roles`).
- **Change a user's role:** Settings → Role assignments → open the assignment → Edit → pick a new *Role template* → Save. The old assignment is revoked (history kept, reason "Role changed to …") and a new one starts today with the same company, projects, sites, validity and ceiling; its delegations end. Only a corporate administrator can change an administrator role.
- **Project work types:** Project master → Structure / work type now also offers *Suspension bridge*, *Truss girder bridge* and *Foot over bridge (FOB)* alongside major/minor bridge, ROB, RUB, flyover, viaduct, elevated corridor, cable-stayed and culvert.
- **Project location map link:** Project master → Location now has *Location map link* (paste a Google Maps link); the project page shows *Open map*. Chainage from/to fields are removed from the project form (existing values are kept in the data).
- **Project list work-type filter:** Projects register has a *Work type* dropdown next to the status filter (e.g. show only FOB or Suspension bridge projects); it combines with status and search.
- **Role access audit:** every role sees the menu modules of the registers it may view. Structure design engineer / Assistant see Projects (drawings, design quantities, schedules, DPRs) and Procurement (material estimates); store keeper, QA inspector/lead and accountant see Projects for drawings, BBS, schedules and budgets; QA roles see Work & Contractors for work orders. An automated test opens every register for every role (allowed = opens, not allowed = hidden).
- **System mail delivery:** sign-in codes, password resets and notifications to @apicon.in addresses go through the Apicon mail host; mail to any other address (Gmail, other companies) goes through Amazon SES, because the shared mail host discards outside mail for an hour after a few failures. If someone outside apicon.in gets no code, ask them to check Spam and tell the administrator.
- **Designers' site work (client request, Omkareshwar):** Structure design engineer and Assistant structure designer also run site paperwork on their projects: DPR / weekly progress and material planning (material requests, material and consumption reports) in Projects & Procurement; site handling in Work & Contractors (labour reports, measurements, contractor attendance; work orders and bills read-only); QAP (bridge quality plan and records, QC inspections, snags) in Quality; and RA bill preparation with client measurements and purchase bills in Sales & Billing (RA bill drafts only — submitting/dispatching stays with the billing engineer).
