# Feature Coverage (QA-04)

Status: `Todo` → `In progress` → `Done` (Done only with passing test evidence).


## Procurement & Stores — Phase B

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| PR-01 | Material Request | /procurement/material-requests[/new,/:id] | POST /projects/{id}/material-requests, PATCH/transitions/history | SITE_ENGINEER create/submit; PROJECT_MANAGER approve | procurement/tests/test_material_request.py; `test_issue_partial_return_reconciles_lot_and_wbs`, `test_base_uom_conversion_and_weighted_average_return_cost` | Done |
| PR-02 | Indent | /procurement/indents[/new,/:id,/:id/edit] | GET /projects/{id}/indent-demand, POST /projects/{id}/indents (Idempotency-Key), GET/PATCH /indents/{id}, POST /indents/{id}/transitions (submit/approve/return/reject/cancel), GET /indents/{id}/history; MR lines expose indentedQty/openToIndent | PROCUREMENT_BUYER create/edit/submit/cancel (project); PROCUREMENT_APPROVER approve (entity); PM/mgmt/auditor read | procurement/tests/test_indent.py (4): two_requests_merge_and_keep_individual_balances, cancel_and_reject_release_demand, only_approved_same_project_lines, scope_idempotency_and_stale_version | Done |
| PR-03 | Request For Quotation | /procurement/rfqs[/new,/:id] | GET /projects/{id}/rfq-sources, POST /projects/{id}/rfqs (Idempotency-Key), GET/PATCH /rfqs/{id}, POST /rfqs/{id}/actions (publish/amend/invite/open/cancel), POST /rfqs/{id}/quotes (offline), POST /rfqs/{id}/late/{quoteId}, GET /rfqs/{id}/history | PROCUREMENT_BUYER create/edit/publish/amend/record/open/cancel (project); PROCUREMENT_APPROVER open + late-bid decision (entity); mgmt/auditor read | procurement/tests/test_rfq.py (4): sealed_bids_and_vendor_isolation, late_bid_goes_to_exception_queue, amendment_only_extends_deadline_and_is_audited, eligibility_balance_and_cancel_release | Done |
| PR-04 | Quotation Comparison | /procurement/comparison, /procurement/rfqs/:id/award, /procurement/comparison/:awardId | GET /rfqs/{id}/comparison (403 while sealed), POST /rfqs/{id}/award (create/replace draft, expectedVersion), GET /awards, GET /awards/{id}, POST /awards/{id}/transitions (submit/approve/return/reject/cancel), GET /awards/{id}/history; quotes accept currency/fxRate and per-line quoteUomId/uomFactor | PROCUREMENT_BUYER award draft/submit (project); PROCUREMENT_APPROVER approve via `AWD` template (entity); mgmt/auditor read | procurement/tests/test_award.py (3): split_award_rules_and_approval, partial_award_releases_balance_and_return_flow, currency_and_uom_normalised_before_ranking | Done |
| PR-05 | Purchase Order | /procurement/purchase-orders[/new,/:id,/:id/edit], /print/po/:id, /portal-orders[/:id] | GET /projects/{id}/po-sources, POST /projects/{id}/purchase-orders (Idempotency-Key), GET/PATCH /purchase-orders/{id}, POST /purchase-orders/{id}/transitions (submit/approve/return/reject/amend/discard_amendment/cancel), POST /purchase-orders/{id}/dispatch, GET /purchase-orders/{id}/history, GET /portal/purchase-orders[/{id}], POST /portal/purchase-orders/{id}/acknowledge | PROCUREMENT_BUYER draft/submit/amend/dispatch/cancel (project); PROCUREMENT_APPROVER sign & release via `PO` template (entity); VENDOR_EXTERNAL own released revisions; mgmt/auditor read | procurement/tests/test_po.py (3): po_release_commitment_and_vendor_view, concurrent_releases_cannot_overcommit, amendment_versioning_and_cancel | Done (budget check pending Phase C budgets) |
| PR-06 | MIN / GRN / DC | `/procurement/grn[/new,/:id,/gate/new,/gate/:id/attachments/*]`; vendor `/portal-orders/:id` | `/gate-entries`, `/gate-entries/:id/ocr-proposals`, `/goods-receipts[/sources,/:id/arrival-sources,/:id/transitions]`, `/receipt-policy?entity=`, `/purchase-orders/:id/close` | GATE_OPERATOR arrival/photos; STORE_KEEPER count/submit; STORE_CHECKER independent approval; PROCUREMENT_APPROVER tolerance config; buyer/checker close | `test_partial_receipt_quarantine_and_duplicate_before_posting`, `test_receipt_invalid_scope_stale_and_short_close`, `test_receipt_flags_and_invalid_inputs`, `test_gate_idempotency_self_approval_and_multiple_batches`, `test_ocr_proposals_never_post_and_are_scoped` | Done |
| PR-07 | Raw Material Quality Check | `/procurement/quality-check[/:id,/attachments/*]` | `/raw-material-qc[/:id,/:id/transitions,/:id/review-hold]`; private file evidence | QA_INSPECTOR edit/submit; QA_LEAD independent disposition | `test_accept_70_of_100_exactly_and_held_review`, `test_qc_split_evidence_scope_stale_and_self_approval` | Done |
| PR-08 | Purchase Return | `/procurement/returns[/new,/:id,/:id/edit,/passes/:id,/credits/:id]`, attachment subroutes, `/print/return-pass/:id` | `/purchase-returns[/sources,/:id/transitions,/:id/passes,/:id/history]`, `/purchase-return-passes[/:id/dispatch,/:id/cancel]`, `/purchase-return-credits[/:id,/:id/transitions]` | STORE_KEEPER reserve/draft; PROCUREMENT_APPROVER purchase approval; GATE_OPERATOR verified exit; AP_AR_MAKER credit maker; FINANCE_CHECKER credit checker | `procurement/tests/test_purchase_returns.py` (10 acceptance/security/concurrency tests) | Done |
| PR-09 | Material Transfers | `/procurement/transfers[/new,/:id/edit,/receipts/:id,/discrepancies/:id]`, private attachments, `/print/transfer/:id` | `/material-transfers[/sources,/:id/transitions,/:id/dispatch,/:id/receipts,/:id/discrepancies]`, `/transfer-receipts`, `/transfer-discrepancies` | Origin/destination STORE_KEEPER and independent STORE_CHECKER; shared two-party read with endpoint-specific actions | `procurement/tests/test_transfers.py` (8 acceptance/security/concurrency tests) | Done |
| PR-10 | Material Billing | `/procurement/billing[/new,/policy,/:id,/:id/edit]` | `/material-bills[/sources,/policy,/extract-upload,/:id/transitions,/:id/extract,/:id/reverse,/:id/reversal-decision]` | AP/AR maker drafts/submits; finance checker approves/configures tolerances; procurement approver, auditor, management view | `procurement/tests/test_material_billing.py` (4 acceptance/security tests) | Done |
| PR-11 | Warehousing | `/procurement/warehousing[/lots/:id,/adjustments/new,/adjustments/:id]` | `/stock-lots[/:id]`, `/stock-adjustments[/sources,/:id/transitions]`, `/stock-rules[/:id]`; foundation bin/warehouse closure guards | STORE_KEEPER opening/count/rules; STORE_CHECKER approval; scoped stock readers | `test_opening_count_and_live_bin_archive`, `test_count_snapshot_stale_scope_invalid_and_closed_bin`, `test_reorder_rule_version_and_fifo_policy`, `test_posted_stock_events_are_append_only` | Done |
| PR-12 | Material Issue / Return | `/procurement/issues[/new,/:id,/returns/:id]`; MR reserve/issue shortcut | `/material-issues[/sources,/:id/transitions,/:id/returns]`, `/material-returns[/:id/transitions]` | STORE_KEEPER reserve/return; named SITE_ENGINEER/PROJECT_MANAGER confirm; STORE_CHECKER inspected return | `test_issue_partial_return_reconciles_lot_and_wbs`, `test_no_quarantine_issue_scope_stale_and_cancel`, `test_concurrent_reservations_cannot_overdraw`, `test_base_uom_conversion_and_weighted_average_return_cost`, `test_assistant_store_records_respect_scope` | Done |
| PR-13 | Gate Pass | `/procurement/gate-pass[/new,/:id/edit,/:id/attachments/*]`, `/print/gate-pass/:id` | `/gate-passes[/sources,/:id/transitions,/:id/verify]` | STORE_KEEPER / ORG_ADMIN draft; STORE_CHECKER activate; independent GATE_OPERATOR verify | `procurement/tests/test_gate_passes.py` (8 acceptance/security/concurrency tests) | Done |
| PR-14 | Stock Statement | `/procurement/stock-statement[/new,/:id]`; legacy `/procurement/stock` redirects | `/stock-statements[/sources,/:id/rows,/:id/movements,/:id/export]` | Scoped storekeeper/checker, procurement, auditor and management; immutable report generation/read/export | `procurement/tests/test_stock_statements.py` (8 acceptance/security/concurrency tests) | Done |
| PR-15 | Document Management | `/procurement/documents`; record documents cards (incl. PO `…/purchase-orders/:id` → Signed copies & documents) | `/documents`, `/files[?history=1]`, `/files/uploads` (docType, supersedesId), `/files/:id` PATCH classify / DELETE withdraw, `/files/:id/download` | Record owners upload/revise; viewers of the owning record read; auditor/management entity-wide read | `files/tests/test_documents.py` (3 acceptance/security/concurrency tests) | Done |
| PR-16 | Pending Transactions | `/procurement/pending[?tab=snapshots]`, `/procurement/pending/snapshots/:id` | `/projects/:id/pending-transactions[/export]`, `/projects/:id/pending-snapshots`, `/pending-snapshots/:id[/export]` | PM (project), buyer/approver, store keeper/checker, AP, finance, management: view/export/snapshot; auditor: view/export; stages scoped by each source's view grant | `procurement/tests/test_pending.py` (3 acceptance/export/scope tests) | Done |
| PR-17 | Vendor-wise Reporting | `/procurement/vendor-report[?vendor=&metric=]` | `/vendor-report`, `/vendor-report/export` | Buyer, approver, AP, finance, management, auditor (entity); PM (project): view/export. Each section is scoped by its own source view grant (award, PO, GRN, QC, bill, return/credit) | `procurement/tests/test_vendor_report.py` (3 drill/currency, filter/export, scope tests) | Done |
| PR-18 | Material-wise Reports | `/procurement/material-report[?item=&tab=movements\|exceptions]` | `/material-report`, `/material-report/export` | Store keeper/checker, PM, PMO planner (project); buyer, management, auditor (entity): view/export; rows filtered by `stock_lot` view scope | `procurement/tests/test_material_report.py` (3 conversion-snapshot, transfer/draft/balance/export, scope tests) | Done |
| PR-19 | Material Rate History | `/procurement/rate-history[?item=]` | `/material-rates`, `/material-rates/export` | Buyer, approver, AP, finance, management, auditor (entity); PMO planner, PM (project): view/export. Quoted rows need RFQ view, ordered rows PO view, invoiced rows bill view | `procurement/tests/test_rate_history.py` (4 sealed-until-opening/separate kinds, invoice-vs-PO, immutability across amendment + master change, scope/export tests) | Done |
| PR-20 | Material Consumption & Costing | `/procurement/consumption[?tab=estimates]`, `/procurement/consumption/estimates/:id` | `/projects/<id>/material-estimates`, `/material-estimates/<id>[/transitions]`, `/projects/<id>/consumption[/export]` | PMO planner: estimate draft/submit (project); PM: approve within ceiling; consumption report view/export for planner, PM, store checker (project) and management, auditor, finance checker (entity) | `procurement/tests/test_consumption.py` (4 transfers/transit ≠ consumption, consumption vs price variance split incl. returns, frozen estimate superseded + not-started lines, scope/export tests) | Done |
| PR-21 | MIS | `/procurement/mis[?tab=snapshots]`, `/procurement/mis/snapshots/:id` | `/projects/<id>/procurement-mis[/export]`, `/projects/<id>/procurement-mis/snapshots`, `/procurement-mis/snapshots/<id>[/export]` | Management, procurement approver (entity) and PM (project): view/export/publish; finance checker, auditor: view/export. Each KPI also needs its source report grant | `procurement/tests/test_mis.py` (3 reconcile-with-filtered-reports, export same basis + immutable idempotent snapshot, scope tests) | Done |
| ⭐ Free-issue | Client free-issue material register | `/procurement/free-issue`, `/procurement/free-issue/:family[?tab=]`, `/procurement/free-issue/schedules/:id`, `/procurement/free-issue/statements/:id` | `/projects/<id>/free-issue`, `/free-issue/schedules/<id>[/transitions|/revise]`, `/free-issue/agreements/<family>[/export|/receipts|/returns|/statements]`, `/free-issue/statements/<id>[/transitions|/export]` | PMO planner / billing engineer draft (project); PM approves (project); storekeeper receive + return to department (project); store checker, QA lead view; management, finance checker, auditor view/export (entity) | `procurement/tests/test_free_issue.py` (3: voucher receipt into QC + separate valuation/FIFO + project-bound + returns + position; statement recovery frozen/stale/incremental + backdating + export; revision rules + duplicate agreement + scope) | Done |

## Vendor Management — Phase B

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| VN-01 | Vendor Database | /vendors/list[/new,/:id,/:id/edit,/:id/attachments/*] | GET/POST /vendors, GET/PATCH /vendors/{id}, POST /vendors/{id}/transitions (submit/approve/return/reject/block/unblock/approve_bank/reject_bank), GET /vendors/{id}/history, /vendors/summary, /vendors/dedupe, /vendors/categories; files ownerType `vendors.vendor` | VENDOR_ADMIN maker (create/edit/submit/block, view_bank); PROCUREMENT_APPROVER compliance review + block + approve_bank; FINANCE_CHECKER approve_bank; AP_AR_MAKER view_bank; buyer/mgmt/auditor read (bank masked) | vendors/tests/test_vendors.py (7): onboarding_review_and_activation, duplicate_pan_or_gstin_rejected, identity_validation, blocked_vendor_not_award_eligible_but_readable, bank_change_needs_independent_checker, bank_masking_and_scope, stale_version_and_idempotent_create | Done — incl. VENDOR_EXTERNAL binding (portal) and award gate (only active vendors invited/quote) |
| VN-02 | Vendor History | `/vendors/history`, `/print/vendor-report/history` | `vendor-intelligence` and `/export` | Vendor/QA/procurement/contracts/finance/management scoped source reads; sealed bids and financial sources independently checked | `vendors/tests/test_governance.py::test_lifecycle_respects_project_and_finance_sources_and_sealed_bids`; 12 cross-role History/Analysis exports reconcile; responsive/PDF checked | Done |
| VN-03 | Vendor Assessment | `/vendors/assessment[/new,/:id/*]`, nested `/templates`, branded print | `vendor-assessments`, `vendor-assessment-templates` CRUD/transitions/revise/export | Vendor admin template maker → QA lead; buyer/inspector assessment maker → QA lead; frozen scoring and source/evidence snapshots | `test_template_revisions_leave_approved_scores_and_denominators_intact`, `test_empty_kpi_samples_are_unavailable_and_manual_template_validation`; 168-view role journey | Done |
| VN-04 | Request for Quotation (vendor side) | /portal, /portal/rfqs/:id | GET /portal/rfqs, GET /portal/rfqs/{id}, POST /portal/rfqs/{id}/quote, POST /portal/rfqs/{id}/decline | VENDOR_EXTERNAL bound via User.party_type='vendor' + party_id (module `portal` only) | procurement/tests/test_rfq.py::test_sealed_bids_and_vendor_isolation | Done |
| VN-05 | Document Management | `/vendors/documents[/new,/:id/*]`, nested `/policies`, print | `vendor-documents`, `vendor-document-policies`, alerts/revisions/export; hourly expiry job | Vendor admin → independent procurement approver; exact file evidence + approved validity; qualification policy controls missing/expired award restrictions | `test_required_certificate_revision_freezes_evidence_and_blocks_expired_award`, `test_document_scope_idempotency_self_approval_and_invalid_dates`, `test_sync_preserves_accounts_and_configured_routes_and_replay_rechecks_scope` | Done |
| VN-06 | Vendor Analysis | `/vendors/analysis`, `/print/vendor-report/analysis` | `vendor-intelligence/analysis`, `/analysis/export` | Same source-document scope and finance visibility as lifecycle; project/period/vendor type peers; missing samples never zero | `test_delivery_kpis_reconcile_to_source_samples_with_common_event_basis`, `test_empty_kpi_samples_are_unavailable_and_manual_template_validation`; responsive views and scoped CSV/PDF checked | Done |

## Projects, Planning & Estimation — Phase C

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| PL-01 | Project Master | `/projects/master`, `/new`, `/:id`, `/:id/edit`, `/corrections/:id` | `/project-master` (+ `/:id/activate`, `/closure-review`, `/close`, `/calendar`, `/sites`, `/stores`, `/team`, `/team/:aid/revoke`, `/history`, `/corrections`, `/export`), `/project-corrections/:id/transitions` | PMO planner / org admin lifecycle (entity); PM view + correction request (project); org admin approves PCW; mgmt / auditor view + export | `test_project_master.py` (duplicate code per entity + idempotent create, activation readiness gate, calendar versions, scope + settings bypass blocked, open-item closure + freeze + correction window) | Done |
| PL-02 | Work / Subwork Master | `/projects/works[/new,/:id/edit,/:id/*]` | `/work-categories`, `/work-catalogue[/:id/transitions,/:id/copy-to-wbs]` | PMO_PLANNER/CONTRACTS_MAKER entity drafts + archive; PROJECT_MANAGER entity review (WORK); copy needs project `wbs` maker; finance/management/auditor read | `projects/tests/test_work_and_boq.py`: archiving_master_preserves_existing_project_and_blocks_new_selection; catalogue_cycles_scope_and_project_copy_authority; work_revision_does_not_rewrite_approved_definition_or_copy; catalogue_copy_idempotency_category_archive_and_scope_revocation | Done |
| PL-03 | Material, Labour & Manpower Estimate | `/projects/estimates`, `/projects/estimates/:id` | `/project-estimates/:id` (+ `/revisions`), `/estimates/:id` (PATCH, `/lines[/:lid]`, `/lines/:lid/resources`, `/resources/:rid`, `/refresh-rates`, `/import`, `/variance`, `/transitions`) | Planner drafts (project); PM approves; contracts / billing / site view; mgmt / auditor / finance view + export | `test_estimates.py` (bases, missing rate, frozen baseline vs later master rate, refresh + variance note, import all-or-nothing) | Done |
| PL-04 | Resource Requirement & Rate Analysis | `/projects/rate-analysis`, estimate Resource requirement tab | `/resource-rates`, `/estimates/:id/requirements?group=resource|wbs|site`, `/estimates/:id/export` | Planner / buyer maintain rates (entity); PM / contracts / billing / finance view | `test_estimates.py` (10 × 2 = 20 before wastage, rate basis change refused, requirement by WBS, export) | Done |
| PL-05 | Drawing Management | `/projects/drawings`, `/projects/drawings/revisions/:id` | `/project-drawings/:id` (+ `/drawings`), `/drawings/:id` (PATCH, `/revisions`), `/drawing-revisions/:id` (PATCH, `/transitions`, `/acknowledge`, `my-pending`), files ownerType `projects.drawingrevision` | PMO registers / uploads / issues (project); PM reviews; site / QA / contracts / billing / store / measurement view; mgmt / auditor view | `test_drawings.py` (duplicate number, GFC approval ref, PM cannot issue, supersede + single current, ack rules, DPR keeps R0 after R1) | Done |
| PL-06 | Activity Breakdown & DPR | `/projects/dpr`, `/new`, `/:id`, `/:id/edit` | `/project-dprs/:id` (+ `/prefill`, `/reports`, `/summary`), `/dprs/:id` (PATCH, `/transitions`), files ownerType `projects.dpr` | Site engineer drafts (project/site); PM approves; planner / QA / contracts / billing view; mgmt / auditor view | `test_dpr.py` (offline retry ×3 = one DPR + one progress event, prefill, duplicate site/date/shift, PM-only approval, work limit, future date, unknown activity, scope) | Done |
| PL-07 | Budgeting & Forecasting | `/projects/budget`, `/projects/budget/:id`, `/projects/budget/forecasts/:id` | `/project-budgets/:id` (+ `/revisions`, `/controls`, `/forecasts`), `/budgets/:id` (PATCH cells, `/transitions`), `/forecasts/:id` | PMO prepares + forecasts (project); finance checker approves; PM forecasts; mgmt / auditor / org admin / accountant view | `test_budgets.py` (estimate spread, finance approval, commitment mapping + unallocated, baseline unchanged after revision, frozen named forecast, duplicate / future cut-off) | Done |
| PL-08 | Work Breakdown Structure | `/projects/wbs`, `/projects/wbs/changes/:id` | `/project-wbs/:id` (+ `/nodes`, `/publish`, `/versions`, `/changes`), `/wbs-nodes/:id` (PATCH/DELETE, `/history`), `/wbs-changes/:id/transitions` | PMO planner maintains / publishes / raises revisions (project); PM approves WBSC; mgmt / auditor / org admin view | `test_wbs.py` (cycle, cross-project, duplicate, draft delete; publish lock, guard on direct save, approved reparent+recode with old path, stale revision, inactive-parent rule) | Done |
| PL-09 | Planning & Scheduling | `/projects/schedule`, `/projects/schedule/:id` | `/project-schedules/:id` (+ `/revisions`, `/progress`, `/progress-log`), `/schedules/:id` (PATCH, `/activities[/:aid]`, `/links[/:lid]`, `/transitions`) | Planner drafts (project); PM approves + records progress; site / contracts / billing / QA / store view; mgmt / auditor view | `test_schedule.py::test_calendar_cpm_cycles_and_predecessor_roll` | Done |
| PL-10 | Rescheduling | `/projects/reschedule`, `/projects/schedule/:id` (Impact tab) | `/project-schedules/:id/revisions`, `/schedules/:id/impact` | Planner / PM | `test_schedule.py::test_baseline_revision_impact_actuals_and_gantt` | Done |
| PL-11 | Gantt Chart | `/projects/gantt`, schedule Gantt tab | `/schedules/:id/gantt?wbs=` | Anyone with schedule view | `test_schedule.py::test_baseline_revision_impact_actuals_and_gantt` (WBS filter keeps dates + external link indicator) | Done |
| PL-12 | Projects MIS | `/projects/mis` | `/projects-mis`, `/projects-mis/export` | Project Master view scope decides the portfolio (PMO / mgmt / auditor entity; PM / site project) | `test_mis.py` (PM sees only SKY, mgmt totals, closed excluded from totals, vendor empty, CSV) | Done |
| GOV-CA | Contract terms, EOT & LD, IE/AE log, advances, price variation | `/projects/contract-admin` | `/project-contracts/:id` (+ `/terms`, `/eot`, `/hindrances`, `/ld`, `/visits`, `/advances`, `/pv-claims`), `/contract-docs/:kind/:id` (+ `/transitions`, `/recover`), `/inspection-observations/:id/act`, `/price-indices` | Contracts / PMO draft terms & EOT; PM approves terms / EOT / PV; finance confirms advances; billing / contracts recover & claim PV; QA / site record IE visits, QA lead / PM close | `test_contract_admin.py` (PV weights, EOT days / decision cycle, revised completion, LD units + cap, LD over-release; IE closure rules; advance limit, expected recovery, shortfall, backwards / over-recovery / duplicate bill; missing index, duplicate index, PV amount, duplicate period) | Done |
| BR-REG | Bridge structure, piling, BBS, prestressing & grouting, girder launching | `/projects/structures[/:id]`, `/projects/piling`, `/projects/bbs[/:id]`, `/projects/prestressing`, `/projects/launching` | `/project-bridge/:id` (+ `/elements`), `/structure-elements/:id` (+ `/stages`, `/records/:rid/verify|update`, `/bbs`), `/bbs/:id` (+ `/transitions`) | Planner sets up elements; site / QA record; QA lead / PM verify; PM approves BBS | `test_bridge.py` (stage order, founding level & bore log checks, under / over-consumption, duplicate stage, back-dating, self-verification, elongation ±5 %, jack calibration, 28-day launch gate, BBS weights, steel summary) | Done |

## Work Progress & Contractor — Phase C

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| WK-01 | Work Order | `/contracts/work-orders[/new,/:id/edit,/:id/*]`, `/contracts/variations/new`, `/contracts/variations/:id/*`, `/print/work-order/:id` | `work-orders` list/create/detail/patch/transitions/choices/export; `wo-variations` create/detail/patch/transitions | Contracts maker → PM → finance checker; signed release by contracts; engineer/checker/planner/billing read; auditor/management export | Draft → in review → approved → released; WOV writes dated line revision + commitment delta; original scope retained. `SIGNED_COPY_REQUIRED`, `USE_VARIATION`, `VARIATION_REQUIRED`, `BELOW_MEASURED`, `MEASURED_PERIOD`, `STALE_VERSION`. Tests: `contracts/tests/test_work_orders.py` (7 acceptance cases incl. effective-date scope gate, SoD/ceilings, replay revocation and scoped formula-safe CSV) | Done |
| WK-02 | Daily Labour Report | `/contracts/labour-report[/new,/:id/edit,/:id/*]`, `/attendance`, `/print/contract-execution/labour/:id` | `contract-workers`, `worker-attendance` create/list/approve; `labour-reports` CRUD/transitions/choices/export | Site engineer / labour supervisor → independent attendance reviewer (`CATT`) → PM deployment approval (`DLR`) | Draft → review → approved frozen deployment and attendance IDs; roster prefill + reasoned aggregates/claimed differences; approved snapshot visible in DPR. `DOUBLE_COUNT`, `ATTENDANCE_MISMATCH`, `DEPLOYMENT_FROZEN`, duplicates, stale versions. Tests: `test_individual_and_aggregate_reconcile_without_double_count`, `test_manual_aggregate_requires_reason_and_independent_review`, `test_live_catalogue_sync_restores_access_without_resetting_users_or_routes` | Done |
| WK-03 | Daily Progress / Measurement Book | `/contracts/measurements[/new,/:id/edit,/:id/*]`, `/print/contract-execution/measurement/:id` | `measurements` create/list/detail/patch/transitions/choices/export | Engineer → independent measurement checker (`MB`); contracts/planner/PM/finance/auditor scoped read/export | Explicit measured dimensions, applicable WO revision, proof before submit, current scope rechecked at approval; immutable signed records; corrections via linked original-rate adjustment; one active billing allocation. `PROOF_REQUIRED`, `VARIATION_REQUIRED`, `USE_ADJUSTMENT`, `ADJUSTMENT_EXCESS`. Tests: `test_measurement_formula_scope_freeze_and_adjustment`, `test_measurement_revalidates_cumulative_at_checker_approval`, `test_billed_measurement_stays_immutable_and_allocation_is_unique` | Done |
| WK-04 | Work Completion Certificate | `/contracts/completion`, nested certificates/waivers and `/print/completion/:id` | `completion-certificates`, `work-snags`, `snag-waivers` | Engineer → PM, independent snag closure/waiver (WSW); frozen WCC scope/evidence | `contracts/tests/test_certificates.py` 3 tests; 63 role views and signed PDF | Done |
| WK-05 | Document Management | `/contracts/documents` and private attachments | `contract-documents` CRUD/publication/revision/release/export | Contracts maker publishes; internal scopes read; external party gets only own explicitly released revisions | `contracts/tests/test_documents.py` 2 tests; 36 role views, publication/revision history and CSV | Done |
| WK-06 | Contractor Invoice | `/contracts/invoices`, nested settlements, branded bill/settlement print | `contractor-bills`, `contractor-settlements`, scoped exports | AP/contracts maker → billing engineer → finance; settlement separate finance confirmation; financial fields masked | `contracts/tests/test_bills.py` 8 tests incl real concurrent allocation; 42 views, signed AP PDF | Done |
| WK-07 | Project Cash Flow | `/contracts/cash-flow`, print and frozen report snapshot | `projects/:id/contracts-reports/cash-flow`, expectations/revision/export/snapshots | Explicit contract_finance scope, versioned projections only; cash from finance-confirmed settlements | `contracts/tests/test_reports.py` forecast/date-move/snapshot cases; 48 report views and PDFs | Done |
| WK-08 | Cost to Complete | `/contracts/cost-to-complete`, print/snapshots | `contracts-reports/cost-to-complete`, `ctc-inputs`, export/snapshots | Finance-scoped accrued-vs-open exposure; paid portions not counted twice; versioned ETC inputs | `test_reports.py` accrued actual/residual commitment/versioned ETC cases | Done |
| WK-09 | Schedule vs Actual | `/contracts/schedule-vs-actual`, print | `contracts-reports/schedule-vs-actual`, export | Planner/PM/scoped execution read; original/current/actual source basis, projected incomplete variance | `test_reports.py` calendar-day +2 actual and incomplete projected variance cases | Done |
| WK-10 | Contracts MIS | `/contracts/mis`, print and frozen snapshot | `contracts-reports/mis`, export/snapshots | Operational scope; financials only contract_finance and source read; source-partial disclosure | `test_reports.py` totals/masking/source revocation/CSV cases; branded report and frozen snapshot PDFs | Done |

## Issue / Snag — Phase C

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| SN-01 | Issue Creation with Image Upload | `/quality/snags`, `/quality/snags/new`, `/quality/snags/:id`, print `/print/quality-snag/:id` | `quality-snags` (+`/transitions`, `/export`), files owner `snags.snag` | Site engineer / QA inspector / labour supervisor / QA lead / PM draft + submit (project) | `snags/tests/test_snags.py::test_failed_upload_preserves_draft_and_exact_client_retry` | Done |
| SN-02 | Issue Tracking and Assignment | `/quality/snags?view=assignments`, `/quality/snags/:id` (Assignments & history) | `quality-snags/<id>/transitions` (assign / reschedule), scheduler notices `/me/quality-alerts` | PM / QA lead assign (project); assignee works; role-qualified people pickers | `snags/tests/test_snags.py::test_assignment_rejects_outside_project_and_preserves_original_sla`, `::test_repeated_scheduler_dedupes_thresholds_and_exports_match_scope` | Done |
| SN-03 | Issue Status Update | `/quality/snags/:id`, `/quality/snags/waivers/:id` | `quality-snags/<id>/transitions` (acknowledge / start / ready / verify / reopen), `quality-snag-waivers` (workflow SNG / QSW) | Assignee updates; independent verifier (PM / QA lead, not assignee or raiser) closes; waiver approved by PM / QA lead | `snags/tests/test_snags.py::test_assignee_cannot_self_verify_and_prior_photos_survive_reopen`, `::test_blocking_gate_requires_independent_workflow_waiver`; gates `core/tests/test_quality_gates.py` | Done |

## QC & Inspection — Phase C

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| QC-01 | Activity Checklist with Remark | `/quality/checklists` (+ `/templates`, `/new`, `/:id`), print `/print/quality/:kind/:id` | `quality-templates`, `quality-inspections` (+`/transitions`, `/export`), `quality-waivers` | QA inspector / site engineer draft; QA lead / PM approve templates, inspections and waivers (project) | `quality/tests/test_inspections.py::test_failed_mandatory_check_blocks_completion_and_reinspection_clears_hold`, `::test_client_draft_retries_scope_stale_and_numeric_validation`, `::test_independent_waiver_needs_authority_proof_and_current_revision`; `core/tests/test_quality_gates.py::test_quality_blocks_wcc_and_changed_quality_requires_resubmission`, `::test_quality_blocks_activity_finish_and_project_closure_review` | Done |
| QC-02 | Photo Attachment | `/quality/checklists/:id` (per-response photos) | files owner `quality.*` with response-specific revisions | As QC-01 | `quality/tests/test_inspections.py::test_missing_photo_preserves_draft_and_exact_revision_survives_resubmission` | Done |
| QC-03 | Escalation | `/quality/escalations`, `/quality/escalations/:id`, header alerts | `quality-escalations`, `/me/quality-alerts`; Celery threshold scheduler | Configured recipients / alternates; QA lead / PM acknowledge (project) | `quality/tests/test_inspections.py::test_escalation_scheduler_deduplicates_threshold_and_uses_configured_alternate`, `::test_template_recipient_scope_and_csv_formula_masking`; `core/tests/test_quality_gates.py::test_in_app_quality_notices_require_recipient_and_current_project_scope` | Done |
| QC-04 | Version Report | `/quality/versions`, `/quality/versions/:id`, print | `quality-version-reports` | All QC viewers (project); management / auditor (entity) | `quality/tests/test_inspections.py::test_version_report_keeps_original_questions_thresholds_and_signatures` | Done |

## ⭐ Bridge QA registers — Phase C

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| ⭐ BQ-PLAN | Engineering test plans (approved criteria revisions) | `/quality/test-plans` (+`/new`, `/:id`) | `bridge-quality-plans` | QA lead / PM approve; QA inspector / engineer draft | `bridge_quality/tests/test_bridge_quality.py::test_approved_criteria_revision_never_rewrites_existing_pour_and_scheduled_tests` | Done |
| ⭐ BQ-POUR | Concrete pour cards + cube / material test register | `/quality/pour-cards`, `/quality/cube-tests`, `/quality/bridge-records/:id`, print `/print/bridge-quality/:type/:id` | `bridge-quality-records` | Engineer / QA inspector record; independent QA lead / PM sign-off | `bridge_quality/tests/test_bridge_quality.py::test_failed_cube_creates_blocking_ncr_and_passing_retest_requires_independent_disposition`, `::test_preclearance_upload_failure_scope_versions_and_exact_replay` | Done |
| ⭐ BQ-PILE | Pile integrity / load test register | `/quality/pile-tests` | `bridge-quality-records` | As above | `bridge_quality/tests/test_bridge_quality.py::test_pile_and_bearing_configured_results_and_independent_signoff` | Done |
| ⭐ BQ-BRG | Bearing & expansion joint inspection, NCR register | `/quality/bearing-inspection`, `/quality/ncr` | `bridge-quality-records` | As above; NCR disposition independent | `bridge_quality/tests/test_bridge_quality.py::test_pile_and_bearing_configured_results_and_independent_signoff`, `::test_failed_cube_creates_blocking_ncr_and_passing_retest_requires_independent_disposition` | Done |

## Sales & Client Billing — Phase C

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| SL-01 | Sales Order Punching | `/sales/orders` (+`/new`, `/:id`), print `/print/sales-order/:id` | `sales-orders` | Billing engineer / sales exec draft; PM approve | `sales/tests/test_sales.py::test_order_revision_preserves_issued_bill_rates_and_history`, `::test_milestone_order_weights_and_measurement_scope`, `web/scripts/check-sales.py` | Done |
| SL-02 | Running Bills (+ ⭐ joint measurements) | `/sales/running-bills`, `/sales/measurements`, print `/print/measurement/:id` | `ra-bills`, `client-measurements` | Billing engineer draft; measurement checker / PM verify JMR; PM approve bill | `sales/tests/test_sales.py::test_second_running_bill_cannot_consume_same_measurement`, `::test_milestone_order_weights_and_measurement_scope` | Done |
| SL-03 | Abstract Sheet | `/sales/abstract`, print `/print/ra-bill/:id` | `ra-bills/:id` (abstract) | As SL-02; view for finance / management | `sales/tests/test_sales.py::test_abstract_matches_bill_and_client_return_keeps_submitted_packet` | Done |
| SL-04 | Submitted Bills | `/sales/submitted` | `ra-bills/:id/dispatch`, `/acknowledge`, `/client-return`, `/packet` | Billing engineer dispatch / acknowledge | `sales/tests/test_sales.py::test_abstract_matches_bill_and_client_return_keeps_submitted_packet` | Done |
| SL-05 | Client Certified Bills | `/sales/certified` (+`/new`, `/:id`), print `/print/client-certificate/:id` | `client-certificates` | Billing engineer record; finance checker confirm | `sales/tests/test_sales.py::test_partial_certificate_keeps_uncertified_portion_for_follow_up`, `::test_advance_recovery_and_ld_flow_into_contract_admin_on_certification` | Done |
| SL-06 | MIS | `/sales/mis` | `sales-mis`, `sales-mis/export` | PM, PMO, finance, accounts, management, auditor (view) | `sales/tests/test_sales.py::test_receipt_duplicate_reference_posts_once_and_mis_counts_posted_only` | Done |
| SL-07 | Client Payment Collection | `/sales/collections` (+`/new`, `/:id`), print `/print/money-receipt/:id` | `client-receipts` (+`/agreements`, `/choices`, `/check-ref`) | AP/AR maker draft; finance checker post / reconcile / reverse | `sales/tests/test_sales.py::test_receipt_duplicate_reference_posts_once_and_mis_counts_posted_only`, `::test_accounts_user_lists_receipt_agreements_without_measurement_access`, `::test_every_role_with_a_sales_grant_can_open_the_sales_module` | Done |

## HRMS, Tenant & Parking — Phase D

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| HR-01 | Employee Database & Records | | | | | Todo |
| HR-02 | Recruitment & Resume Database | | | | | Todo |
| HR-03 | Travel Reimbursement | | | | | Todo |
| HR-04 | Transfers | | | | | Todo |
| HR-05 | Loans & Advances | | | | | Todo |
| HR-06 | Claims Management | | | | | Todo |
| HR-07 | Insurance | | | | | Todo |
| HR-08 | PF | | | | | Todo |
| HR-09 | Employee Evaluation | | | | | Todo |
| HR-10 | Daily / Monthly Attendance | | | | | Todo |
| HR-11 | Leaves & Permissions | | | | | Todo |
| HR-12 | Automated Payroll & Accounts Update | | | | | Todo |
| HR-13 | Comp Off & OT | | | | | Todo |
| HR-14 | Document Management | | | | | Todo |
| HR-15 | MIS | | | | | Todo |
| HR-16 | Reports & Dashboard | | | | | Todo |
| HR-17 | Redevelopment – Tenant Management | | | | | Todo |
| HR-18 | Parking Management | | | | | Todo |

## Tally Export — Phase E

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| TL-01 | Tally Excel Export | | | | | Todo |

## Mobile App — Phase B–D

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| MB-01 | Material Request | | | | | Todo |
| MB-02 | Approvals on Phone | | | | | Todo |
| MB-03 | Goods Receipt Notes | | | | | Todo |
| MB-04 | Daily Progress Report | | | | | Todo |
| MB-05 | Pre-sales – Lead, Follow-up, Site Visit | | | | | Todo |
| MB-06 | HR – Attendance, Leave & Salary Slip | | | | | Todo |
| MB-07 | Post-sales Dashboard | | | | | Todo |
| MB-08 | Inspection (QC) | | | | | Todo |

## Labour Management — Phase D

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| LB-01 | Labour Master | `/labour/master` (+`/new`, `/:id`), print `/print/labour-card/:id` | `labour-workers` (+`transfer`, `deactivate`, `reactivate`, `compliance`, `duplicates`) | Labour supervisor / HR admin draft; site engineer / PM verify; PM / HR reactivate | `labour/tests/test_labour.py::test_worker_dedupe_activation_transfer_and_inactive_block_with_correction_route`, `web/scripts/check-labour.py` | Done |
| LB-02 | Labour Type | `/labour/types` | `labour-trades` (+`archive`) | Payroll maker / HR admin draft; labour rate checker approve / archive | `labour/tests/test_labour.py::test_archiving_trade_preserves_attendance_and_wages` | Done |
| LB-03 | Labour Rate | `/labour/rates` | `labour-rates` (+`revise`, `preview`) | Payroll maker draft; labour rate checker approve | `labour/tests/test_labour.py::test_overlapping_rates_rejected_at_same_precedence_and_resolved_by_precedence` | Done |
| LB-04 | Labour Attendance | `/labour/attendance`, print `/print/muster-roll/:id` | `labour-attendance` (+`scan`, `prefill`) | Labour supervisor draft / scan; site engineer / PM confirm | `labour/tests/test_labour.py::test_same_worker_cannot_be_confirmed_on_overlapping_shifts_and_qr_retry_is_one_line` | Done |
| LB-05 | Labour Wage Processing | `/labour/wages`, print `/print/wage-register/:id` | `labour-wages` (+`recompute`, `adjust`, `exceptions`) | Payroll maker draft; payroll / finance / rate checker approve | `labour/tests/test_labour.py::test_unrated_worker_is_blocked_into_exception_queue_and_direct_wages_create_payables`, `::test_contractor_paid_wages_are_memo_cost_without_payables` | Done |
| LB-06 | Labour Payment | `/labour/payments`, print `/print/wage-payment/:id` | `labour-payments` (+`outcome`) | Accounts draft / record outcome; finance checker approve | `labour/tests/test_labour.py::test_failed_transfer_never_marks_paid_and_retry_keeps_obligation` | Done |
| LB-07 | Site-wise Contractor Labour Count | `/labour/contractor-count` | `labour-count` (+`export`) | Supervisor / site engineer / PM / planner view | `labour/tests/test_labour.py::test_site_count_is_unique_per_worker_with_aggregates_separate`, `::test_role_scoping_and_module_visibility` | Done |

## Asset Management — Phase D

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| AS-01 | Asset Master | `/assets/register` (+`/new`, `/:id`), print `/print/asset-card/:id` | `assets` (+`commission`, `details`, `archive`, `policy`, `due`, `export`) | Asset custodian draft / commission; finance checker verifies cost | `assets/tests/test_assets.py::test_tag_unique_finance_verification_and_calibration_before_commissioning`, `web/scripts/check-assets.py` | Done |
| AS-02 | Asset Issue | `/assets/issue` (+`/new`, `/:id`), print `/print/asset-issue/:id` | `asset-issues` (+`handover`) | Custodian / store keeper / site engineer draft; PM approves custody; custodian hands over | `assets/tests/test_assets.py::test_one_active_custody_idempotent_return_and_damage_routes_to_maintenance` | Done |
| AS-03 | Asset Return | `/assets/return`, `/assets/issue/:id` | `asset-issues/:id/return` | Custodian / store keeper receive | `assets/tests/test_assets.py::test_one_active_custody_idempotent_return_and_damage_routes_to_maintenance` | Done |
| AS-04 | Asset Sale / Scrap | `/assets/disposal` (+`/new`, `/:id`), print `/print/asset-disposal/:id` | `asset-disposals` | Custodian initiates; finance checker approves | `assets/tests/test_assets.py::test_disposal_freezes_book_value_once_and_retires_asset` | Done |
| AS-05 | Asset Depreciation | `/assets/depreciation` (+`/new`, `/:id`), print `/print/asset-depreciation/:id` | `asset-depreciation` (+`reverse`, `export`) | AP/AR maker / accountant preview; finance checker posts / reverses | `assets/tests/test_assets.py::test_depreciation_posts_once_per_asset_and_period_with_reversal` | Done |
| AS-06 | Asset Maintenance | `/assets/maintenance` (+`/new`, `/:id`), print `/print/asset-job/:id` | `asset-maintenance`, `assets/due` | Custodian / store keeper / site engineer log; maintenance checker verifies | `assets/tests/test_assets.py::test_calibration_expiry_blocks_issue_and_calibration_job_renews`, `::test_one_active_custody_idempotent_return_and_damage_routes_to_maintenance` | Done |
| ⭐ AS-IMP | Asset register import + bulk actions | `/assets/import`, `/assets/register` (bulk) | `assets/import-template`, `assets/import` (`dryRun`), `assets/bulk` | Asset custodian imports / submits; finance checker verifies (bulk) | `assets/tests/test_assets.py::test_import_is_all_or_nothing_and_migrated_assets_continue_depreciation_after_opening`, `web/scripts/check-assets.py` | Done |
| ⭐ AS-QR | QR asset labels | print `/print/asset-labels?ids=` | `assets?ids=` | Anyone with asset view | `web/scripts/check-assets.py` (labels PDF) | Done |
| ⭐ AS-PV | Physical verification (stock-take) | `/assets/verification` (+`/new`, `/:id`), print `/print/asset-verification/:id` | `asset-verifications` (+`lines`, `scan`, `export`) | Custodian / store keeper count; finance checker accepts; PM view | `assets/tests/test_assets.py::test_physical_verification_scan_missing_extra_and_acceptance`, `web/scripts/check-assets.py` | Done |

## Plant & Machinery — Phase D

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| MC-01 | Machine Master | | | | | Todo |
| MC-02 | Machine Specification | | | | | Todo |
| MC-03 | Machine Type – Rent / Owned | | | | | Todo |
| MC-04 | Machine Scheduling | | | | | Todo |
| MC-05 | Machine Fuel Consumption | | | | | Todo |
| MC-06 | Machine Downtime | | | | | Todo |
| MC-07 | Machine Fuel Issue | | | | | Todo |
| MC-08 | Machine Repair & Maintenance | | | | | Todo |
| MC-09 | Machine Servicing | | | | | Todo |
| MC-10 | Machine Work Order | | | | | Todo |

## In-house Accounting — Phase E

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| AC-01 | Chart of Accounts | | | | | Todo |
| AC-02 | Ledger, Grouping & Subgroup Master | | | | | Todo |
| AC-03 | Customer Payment | | | | | Todo |
| AC-04 | Vendor Payment | | | | | Todo |
| AC-05 | Bank Reconciliation | | | | | Todo |
| AC-06 | GSTR-1, GSTR-2 Reference & GSTR-3B | | | | | Todo |
| AC-07 | Profit & Loss | | | | | Todo |
| AC-08 | Trial Balance | | | | | Todo |
| AC-09 | Balance Sheet | | | | | Todo |
| AC-10 | Cash Flow Statement | | | | | Todo |
| AC-11 | Forecasting | | | | | Todo |
| AC-12 | Expense Tracking | | | | | Todo |
| AC-13 | JV Entry | | | | | Todo |

## Cross-cutting (Phase A)

| ID | Contract | Test | Status |
|---|---|---|---|
| ORG-01..04 | Identity & scope | test_cross_project_create_is_concealed, test_list_scoped | In progress |
| RBAC-01..03 | + 38 roles | test_self_approval_blocked, test_qa02_full_approval_journey | In progress |
| WF-01..04 | Workflow engine | test_qa02_full_approval_journey, test_stale_version_conflict | In progress |
| QR-01..07 | Single QR | test_unauthenticated_and_qr | In progress |
| AUTO-01..05 | Data-entry reduction | | Todo |
| DATA-01 | Envelope | envelope in use by MR | In progress |
| API-01..04 | Conventions | test_idempotent_create, test_validation_rejects_* | In progress |
| UI-01/02 | ERP & Android shell | Web browser assistant checks; Android shell tests listed below | In progress |
| NFR-02/03 | Security & audit | | Todo |

## Assistant preview — delivered early by client request

| ID | Surface / API | Scope / tests | Status |
|---|---|---|---|
| AI-01..03 (partial) | Floating web assistant on ERP pages; `/api/v1/assistant/chat`, `/api/v1/assistant/status` | Authenticated, read-only scoped tools; `test_offline_answers_from_knowledge_base`, `test_tools_respect_rbac_scope`, `test_claude_tool_loop`, `test_claude_failure_falls_back_offline` | In progress; Android and full contracted tool registry pending |
| UI-01 (assistant) | Compact idle card, suggestion chips, bounded conversation, per-user browser history | `web/scripts/check-assistant.mjs` at 360/768/1440px | Browser checks passed at all three widths; does not complete UI-01/02 |

Ask Span authentication help: shared auth layout; local guidance only (no unauthenticated assistant endpoint). Browser verification: `web/scripts/check-auth-assistant.mjs` (360/1440px, OTP help, ERP questions redirected to sign-in, no assistant API calls, footer clearance).

## Phase A Android — first increment

| Contract | Native surface / API | Validation | Status |
|---|---|---|---|
| ORG-01..04 / UI-02 | Sign-in, email OTP, resend, password recovery; `/auth/*`, `/me`, `/contexts`; selected entity/project/site shown | PASS: `ShellTest.signInAndRecoveryUseSharedShell`; three device tests on API 37 | In progress |
| QR-01..07 (partial) | QR scan/manual code, same-origin route validation, backend role-filtered action picker; `/qr/{code}` and `/qr/{code}/actions` | PASS: three `LinkPolicyTest` unit tests; `ShellTest.externalQrIsRejectedBeforeNavigation` | In progress; durable opaque resume and release App Links not yet implemented |
| NFR-02 (partial) | Keystore AES-GCM session storage, no password/OTP persistence, no backups, release HTTPS; debug emulator HTTP allowlist | PASS: `VaultTest.tokensAreEncryptedAndCorruptionDoesNotRestoreSession` | In progress; full mobile security acceptance pending |
| UI-02 offline queue | Room/SQLCipher, scoped offline cache, entitlement expiry, WorkManager retries/dependencies and 409 review | Not implemented | Todo |

Android native transaction capture is not yet MB-01..08 delivery. Current approval summaries link to web; decisions are never queued offline. No SRS feature is marked Done by the initial shell.

Android validation (2026-12-06): `assembleDebug`, `testDebugUnitTest` (3 passed), `connectedDebugAndroidTest` (3 passed), `lintDebug` (0 errors; version/target update warnings remain). Login screenshot visually reviewed on API 37 emulator. Full successful OTP sign-in and recovery round trips are not yet covered by Android device tests.

## Phase A web administration — current priority

| Contract / slice | ERP routes | API | Roles / state changes | Verification | Status |
|---|---|---|---|---|---|
| Organisation and legal entities | `/settings/company`, `/settings/entities` and dedicated record pages | `/settings/organisation`, `/settings/entities` | Corporate SUPER_ADMIN profile/entity creation; scoped entity edits. Versioned saves, audit/outbox; deactivate retains history. | `test_company_project_site_create_version_audit_and_idempotency`, `test_profile_validation_and_configured_financial_year` | Implemented increment; full ORG contract remains In progress |
| Project/site setup | `/settings/projects`, `/settings/sites` + `/new`, `/:id`, `/:id/edit`, `/:id/delete` | `/settings/projects`, `/settings/sites` | Entity-bound administrators; no cross-entity moves; project close/site deactivate | `test_company_project_site_create_version_audit_and_idempotency` | Foundation implemented; lifecycle status now owned by PL-01 Project Master (settings cannot change status) |
| Users | `/settings/users` + dedicated CRUD pages | `/settings/users[/id]` | Create, read, edit, deactivate; no staff/superuser field elevation; identity changes revoke sessions | `test_admin_directory_and_roles_are_scoped`, `test_user_cannot_elevate_flags_and_self_deactivate`, `test_identity_changes_invalidate_access_and_refresh_tokens`, `test_record_read_and_delete_preserve_user_history` | Implemented increment |
| Role cards and matrix | `/settings/roles`, `/settings/permissions?role=CODE` | GET `/settings/roles` | Read-only 38 SRS templates + approved SUPER_ADMIN; actual grants, scopes, masks; no fabricated future grants | `test_admin_directory_and_roles_are_scoped`; `web/scripts/check-settings.mjs` | Implemented increment; custom per-org role editing is not implemented |
| Scoped assignments | `/settings/assignments` + dedicated CRUD pages; legacy `/settings/roles?tab=assignments` | `/settings/assignments[/id]`, `/revoke` | Entity/project/site, dates, ceiling, overlap checks, immediate revocation; stale/duplicate/invalid changes rejected | `test_assignment_scope_duplicate_revoke_and_privileged_mfa`, `test_delete_assignment_revokes_live_access` | Implemented increment |
| Delegation | `/settings/delegations` + dedicated CRUD pages | `/settings/delegations[/id]`, `/revoke` | Bounded dates/ceiling, original actor retained, no internal authority for external accounts | `test_delegation_bounds_revocation_and_live_scope` | Implemented increment |
| Password and email-code authentication | `/login`, `/login/verify`, `/forgot-password`, `/reset-password` | `/auth/*` | Password signs in directly; optional email-code sign-in; OTP recovery; existing session boundary retained | `test_password_login_is_direct_without_email_otp`, `test_privileged_user_password_is_direct_without_otp`, auth suite; `web/scripts/check-password-login.mjs` | Implemented client policy; ORG-03 privileged MFA deferred by explicit override |
| Responsive admin UI | Settings routes above | Existing scoped APIs | Role cards, summary cards, resource matrix, dedicated record pages, centered pagination, sticky breadcrumbs; top submenu removed | `web/scripts/check-settings.mjs`, `web/scripts/check-auth-layout.mjs`, `web/scripts/check-auth-assistant.mjs` | Browser verification at 360/768/1440px |

Failure handling: `STALE_VERSION`/`DUPLICATE_ASSIGNMENT`/duplicate keys → 409; invalid dates/relationships/password/version → 422; unauthorised settings → 403; concealed out-of-scope records → 404. Mutations emit versioned audit/outbox entries; creates use idempotency keys from the web.

**Phase A overall acceptance remains open.** The previously missing web settings, approval configuration, QR administration/web resume and attachment UI are implemented in the foundation completion increment below. Remaining release acceptance includes deployed HTTPS/private storage and malware-scanning policy, production security/performance/backup checks, downstream outbox consumers, and remote CI execution. Deferred Android offline/App Links and native resume acceptance remain open. Web Settings completion does not imply delivery of procurement, accounting posting or Android features.

Validation for this web administration increment: 35 backend tests pass; Django system and migration checks clean; web production build passes. Browser checks cover 360/768/1440px for dedicated CRUD routes, profile PDF download, role cards/matrix, centered pagination, sticky breadcrumbs, no submenu and no horizontal page overflow. Live browser password login opens the ERP without calling OTP endpoints.

## Delivered-form audit — 6 December 2026

- Full-width Settings create/edit/read pages; two-column sections and full-row address/reason fields, one-column mobile layout.
- Scoped `/api/v1/settings/{kind}/schema` supplies actual field requirements, formats and bounds. Conditional project selection, start/end dates and coordinate pairs are checked in the form; server field errors appear beside the relevant input. Optional fields remain optional.
- Site forms now expose existing latitude, longitude and geofence-radius fields. `test_form_schema_and_site_location_validation` verifies schema access and invalid-location rejection.
- Material request edits use their own project/site/WBS even when the header selector differs. Required-version checks, cross-project site validation, organisation-bound catalogue validation and global UOM conversion lookup fixed. Regression tests: `test_patch_requires_version_and_rejects_foreign_project_site`, `test_global_uom_conversion_is_accepted_and_foreign_items_rejected`.
- Dirty forms retain their initial version when background data refreshes; concurrent changes still require explicit reload/review.
- Browser audit: `web/scripts/check-form-audit.mjs` covers full-width layouts, required/conditional fields, inline API errors and coordinate validation; it mocks rejected writes and does not create live user records. Existing Settings smoke suite retained.
- Backend suite: 38 tests passed. These fixes do not mark the remaining Phase A feature scope complete.

Form audit validation passed at 360/768/1024/1440px, including Material Request line-layout overflow checks. Settings regression browser suite passed at 360/768/1440px; production build and Django checks passed.

## User profile increment

`/settings/users/:id`: responsive account overview, contact and sign-in activity, unique active roles/entities/assignments, and entity-specific access cards. Create, edit, delete and access actions use dedicated routes and API permissions. Own-account deletion remains unavailable; assignment authority rules are unchanged.

Verification: `test_user_profile_roles_are_unique_and_crud_permissions_are_enforced`; `web/scripts/check-profile.mjs` verifies 360/768/1440px, role de-duplication, entity cards, selected-user prefill, CRUD routing and self-delete protection. No live profile or role records are mutated by the browser checks.

## Organisation workspace, profile and document library

- `/settings/company?tab=projects`: searchable project cards, entity/status filters, nested sites and scoped dedicated CRUD links; create forms accept project/entity prefill. `/settings/organisation/setup` returns actual completion/missing fields and scoped settings history.
- `/settings/company?tab=documents`: company document library. Dedicated `/settings/company/documents/new`, `/:id`, `/:id/edit`, `/:id/replace`, `/:id/delete` pages. API `/api/v1/settings/organisation/documents[/<id>,/<id>/revisions,/<id>/download]`; SUPER_ADMIN writes, scoped settings administrators read. Supports PDF/JPG/PNG/WebP up to 50 MB, checksum, upload operation replay, version checking, retained previous revisions, removal reason and private downloads. PDF acceptance checks its header; malware scanning is not implemented in this increment. Published Apicon profile download remains available, with the header preferring the latest uploaded company-profile document.
- `/profile[/edit]`: self-service personal details and photo upload/change/remove for all authenticated users. `/api/v1/me/profile`, `/me/avatar`, `/users/<id>/avatar`; own profile only, scoped admin photo reads, 2 MB decoded/re-encoded avatar limit, password-gated email changes invalidate older sessions. Role/staff fields cannot be changed through self-service.
- Borderless tables, responsive action menus, centered pagination and viewport footer fit retained across Settings.
- Validation: 21 focused backend tests pass (`files/tests/test_company_documents.py`, `iam/tests/test_profile.py`, `iam/tests/test_settings.py`). Production build passes. Browser `check-organisation.mjs` and `check-settings.mjs` pass at 360/768/1440px, covering project workspace, document file selection, profile/photo controls, CRUD routes, pagination and permissions without mutating live records. Footer regression uses `check-footer.mjs` on assignments, projects and profile. This increment does not close the remaining Phase A scope.


## Web Settings completion and audit — 6 December 2026

| Slice | ERP routes | API / authority | State and failure handling | Passing evidence | Status |
|---|---|---|---|---|---|
| Company/firm setup | `/settings/company`, entity/project/site dedicated pages | Existing scoped Settings API; entity legal structure/registration/website/city/state/postal/country added | Existing versions, field validation and audit retained; actual company information is entered by authorised users, never invented | `test_company_project_site_create_version_audit_and_idempotency`, `check-organisation.mjs`, `check-form-audit.mjs` | Implemented and locally verified |
| Identity/access audit | `/profile`, users, role cards, matrix, assignments, delegations | Self-service whitelist; backend-admin scope; immutable shared role templates | Profile/photo, identity-change session revocation, duplicate-role removal, bounded/revoked assignments/delegations retained; required password login remains direct | Full IAM suite, `check-profile.mjs`, `check-settings.mjs` | Implemented and locally verified |
| Catalogue masters | `/settings/items` with category/UOM/conversion tabs; nested dedicated CRUD routes | `/settings/foundation/{items,categories,uoms,conversions}`; corporate SUPER_ADMIN writes, settings admins read | Positive conversion factors/different units, same-org references, decimal precision 0–6, unique codes, duplicate-safe creates, stale writes, soft deactivation | `test_master_crud_idempotency_validation_and_audit`, `test_hierarchy_conversions_and_numbering`, `check-foundation.mjs`, `check-foundation-writes.mjs` | Done for foundation CRUD |
| Storage masters | `/settings/warehouses[/bins]` and dedicated CRUD routes | `/settings/foundation/{warehouses,bins}`; bounded settings admin | Entity/project/site relationships checked; foreign scope concealed; close blocked until active bins deactivated; records retained | `test_warehouses_bins_and_cross_scope_validation`, `check-foundation.mjs` | Done for foundation CRUD; stock ledger remains Phase B |
| WBS / account skeleton | `/settings/wbs`, `/settings/accounts` + CRUD | `/settings/foundation/{wbs,accounts}`; bounded settings admin | Same-project/entity parents, hierarchy cycles rejected, account type consistency, active-child deactivation guard | `test_hierarchy_conversions_and_numbering`, `check-foundation.mjs` | Done for Phase A skeleton; PL-08 revisions and AC posting remain later phases |
| Numbering configuration | `/settings/numbering` + CRUD | `/settings/foundation/numbering`; entity-scoped settings admin | Prefix/padding, live next-number preview without allocation; sequence never reset or reused; defaults used when no active rule | `test_hierarchy_conversions_and_numbering` | Done for configuration; AUTO-01..05 overall remain broader |
| Approval templates / SLA | `/settings/approvals` + dedicated create/read/edit/deactivate | `/settings/foundation/approvals`; corporate SUPER_ADMIN | MR template revisions, sequential/parallel stages, granted internal roles, thresholds, SoD and SLA; existing instances retain route; reminder event only, never auto-decides | `test_workflow_revision_retains_routes_and_sla`, `test_overdue_approval_reminder_never_decides_and_is_duplicate_safe`; existing procurement self-approval/threshold/journey tests | Done for MR foundation configuration; future document types follow their modules |
| QR administration / web resume | `/settings/qr`, `/q/:code`, `/q/resume?token=…` | `/settings/foundation/qr`, `/qr/resume`, `/qr/:code[/actions]`; corporate writes, fresh scoped site actions | Random aliases, image download, site binding, irreversible revoke, 10-minute hashed opaque pointer, current-org/alias/expiry checks; anonymous landing has no business actions | `test_qr_admin_revocation_site_actions_and_resume`, `check-qr-resume.mjs`, `check-foundation.mjs` | Done for web foundation; Android/App Links/offline remain deferred |
| Record evidence | MR detail + `/:id/attachments/new`, `/:id/attachments/:file/delete` | `/files`, `/files/uploads`, `/files/:id/complete`, `/files/:id/download`, DELETE `/files/:id`; owning-record read/edit authority | 25 MB PDF/images, checksum completion, replay-safe upload, private/no-store downloads, explicit owner registry, wrong-project/approved-record writes rejected, reasoned soft removal | `test_evidence_upload_complete_list_scope_and_remove`, `test_attachment_cannot_be_linked_to_foreign_or_approved_record`, `check-attachments.mjs` | Implemented and locally verified; production malware scanning not included |

All new foundation creates require `Idempotency-Key`; edits/deactivation require the loaded version and emit audit/outbox atomically. API failures use 403/404/409/422 envelopes. Approval template edit creates a new record revision; materialised work never changes retrospectively. Global master writes remain corporate-only to avoid an entity administrator changing another company's shared catalogue.

Local validation: **55 backend tests pass**, Django system/migration checks clean, production web build passes. Foundation pages cover 11 settings types at 360/768/1440px; form audit covers 360/768/1024/1440px. Organisation, profile, settings permissions and attachment UI checks pass; mocked form writes verify payload/idempotency, stale-edit handling and nested-tab navigation without changing live business records. QR scan-to-login-to-current-site resume passes. `.github/workflows/erp-checks.yml` adds backend/migration/build jobs; its remote execution awaits repository CI. Vite retains a large-chunk advisory; it does not block the build.

PR-05 print refinement (2026-12-06): `/print/po/:id` and vendor `?portal=1` preserve A4 columns. Chromium PDF check: demo PO 1 page; 46-line PO 3 pages, signatory retained, no `/print/po/` URL in extracted PDF with browser headers/footers enabled. Full backend regression: 79 passing; TypeScript and Vite build passing.


## Stores acceptance and document UI — 6 December 2026
- PR-06: draft → store-checker review → posted quarantine; batch/heat events, PO received quantity, frozen QA task, audit and outbox commit together. `PHOTO_REQUIRED`, `DUPLICATE_CHALLAN`, `RECEIPT_FLAGS`, `PO_NOT_RELEASED`, `INVALID_SOURCE`, `PENDING_RECEIPTS`, `INCOMPLETE_DELIVERY`, `STALE_VERSION` protect failures. Short-close reverses undelivered commitment once. OCR is local Tesseract for photos with explicit human review; OCR failure never blocks manual counting. MIN is internal inward registration, DC is the supplier reference.
- PR-07: inspection draft → QA lead → posted disposition. `INVALID_SPLIT`, `CERTIFICATE_REQUIRED`, `HEAT_REQUIRED`, `LAB_SAMPLE_REQUIRED`, `INSUFFICIENT_STOCK`, `SELF_APPROVAL`, `NO_HELD_STOCK`, `REVIEW_PENDING` protect quarantine/held balances. 70/100 acceptance releases exactly 70; a subsequent approved held review releases only its accepted portion. Spec is frozen from the receipt; returned quarantine creates another inspection.
- PR-11: checker-approved openings/counts produce stock events; dated snapshots invalidate on intervening movements/reservations (`STALE_COUNT`, `RESERVATIONS_EXIST`). `LIVE_STOCK` blocks direct edits and archive of bins/stores; `LOCATION_CLOSED` blocks receipts, openings and issues. Per-bin item reorder thresholds and FIFO/manual policy are versioned/audited. PostgreSQL triggers refuse stock/consumption event edits/deletes.
- PR-12: reserve → named recipient confirms → stock and WBS consumption; returns → independent physical-condition inspection → stock/cost reversal. `OVER_DEMAND`, `INSUFFICIENT_STOCK`, `LOT_POLICY`, `UOM_CONVERSION_REQUIRED`, `UOM_PRECISION`, `WRONG_RECIPIENT`, `SELF_APPROVAL`, `OVER_RETURN`, `STALE_VERSION` prevent invalid movement. Concurrent 80-unit reservations against 100 yield one success and one conflict; stock remains 20 available + 80 reserved. Request KG versus lot MT and moving weighted average are tested; returns use the original issue cost.
- Creates use idempotency; response caching now uses DRF JSON encoding so approval-history timestamps survive replay. New routes share scoped RBAC, optimistic versions, audit/outbox and workflow templates `GRN`, `RQC`, `SADJ`, `SRET`.
- Browser flows verified as gate operator, storekeeper, store checker, QA inspector, QA lead, named site engineer and external vendor. Desktop/tablet/mobile views checked at 1440/768/360px. Shared UI includes summary cards, register counts/search/status filters, readable document sections, contextual headers, inline printable PO with an operational-details tab and independent A4 print route. `web/scripts/check-document-workspaces.py` checks live scoped list/detail routes, responsive overflow and both PO tabs without changing business records.
- Backend acceptance/regression: **92 tests passed**. TypeScript and production Vite build pass; existing large-bundle advisory remains. Django system and migration checks are clean. Phase C budget validation and concrete activity cube-test registers remain outside these features.

Final UI verification: **59 scoped document views** passed with no page/server errors or page overflow. Existing `check-foundation.mjs` also passed all 11 Settings types (list/create/detail/edit/deactivation) at 360/768/1440px. QA held review was browser-checked with two consecutive saves using the latest saved version.


## PR-08 supplier-return acceptance — 6 December 2026
- Store draft reserves accepted/rejected GRN stock → purchase review → approved outward pass → guard verifies physical exit → one vendor-credit case. Rejected/ cancelled returns release holds. Source batches remain fixed; reasoned draft quantity corrections are allowed. Gate proof, validity, vehicle/driver/direction and independent verification protect dispatch.
- Physical exit is independent of credit receipt: one immutable stock event per return line and one unique credit case per return. Return-specific passes remain separate from the later generic PR-13 module. Returns do not decrement PO received quantity or automatically reopen/replace a PO.
- Acceptance: `test_repeat_dispatch_posts_one_movement_and_one_credit_workflow`; reservation/issue competition: `test_reservation_shares_issue_balance_edit_cancel_and_count_guard`; actual parallel reservation and dispatch writers: `test_concurrent_supplier_return_reservations_and_dispatch`.
- Security/validation: `test_return_scope_stale_sod_threshold_and_rejection_release`, `test_gate_identity_proof_expiry_cancellation_and_stale_guard`, `test_credit_variance_and_finance_separation`, `test_supplier_return_rejects_non_grn_and_duplicate_credit_note`, `test_return_list_cursor_and_rejected_reservation_blocks_count`, `test_expected_credit_keeps_the_posted_receipt_uom_basis`, `test_rejected_credit_correction_retains_one_case_and_independent_history`.
- Failures include `INSUFFICIENT_STOCK`, `GRN_REQUIRED`, `WRONG_VENDOR`, `DUPLICATE_LINE`, `INVALID_SOURCE`, `NOT_APPROVED`, `ACTIVE_PASS`, `INVALID_WINDOW`, `PASS_IDENTITY_MISMATCH`, `PASS_EXPIRED`, `PASS_NOT_ACTIVE`, `DISPATCH_PROOF_REQUIRED`, `SELF_DISPATCH`, `CREDIT_VARIANCE`, `DUPLICATE_CREDIT_NOTE`, `CORRECTION_REASON_REQUIRED`, `STALE_VERSION`, workflow SoD/ceiling failures and `RESERVATIONS_EXIST`. Lists use signed keyset cursors after RBAC scope; every record includes permissions and transitions.
- Browser journey (`web/scripts/check-purchase-return.py`): store → procurement approver → outward authority → gate proof/dispatch → AP/AR maker → finance checker. 18 responsive role views at 360/768/1440px passed without page/server errors or page overflow. One-page A4 outward pass verified with browser headers/footers enabled and no URL margin text. Browser script mutates only the explicitly seeded local demo flow; artifacts remain under `/tmp/bridgelink-pr08`.

PR-08 final validation: **102 backend tests passed** (92 existing + 10 supplier-return tests); TypeScript and production Vite build pass, Django system/migration checks clean. The existing Vite large-bundle advisory remains. The reproducible five-role browser journey and 18 responsive views pass; local outward-pass PDF has one page and no browser URL/footer artifacts.

### PR-09 material transfers — acceptance evidence
- Web: `/procurement/transfers`, `/new`, `/:id[/edit]`, `/receipts/:id/*`, `/discrepancies/:id/*`; inline shipment preview and `/print/transfer/:id`. Registers share summary cards, search, status filters, keyset pagination and responsive document patterns.
- API: `/api/v1/material-transfers` with `sources`, `transitions`, `dispatch`, `receipts`, `discrepancies`; `/api/v1/transfer-receipts/:id` and `/api/v1/transfer-discrepancies/:id` correction and workflow commands. Creates are idempotent; writes version-check, lock, audit and emit atomically.
- Authority: origin STORE_KEEPER / STORE_CHECKER release and dispatch; destination STORE_KEEPER / STORE_CHECKER count and post actual stock; joint source-then-destination discrepancy approval. Both parties read shared shipment records through one scope contract, without gaining unrelated inventory access. Same legal entity; cross-entity tax/accounting is outside this internal movement.
- SRS p17 acceptance: `test_twenty_shipped_eighteen_received_two_transit_and_investigated_close` verifies 20 dispatched, 18 posted at destination, 2 open transit; closure fails until jointly approved reconciliation. Append-only transit stays separate from source reservations and on-hand stock.
- `test_transfer_reservation_competes_cancel_and_inbound_location_guard`: draft holds share accepted availability; excess reservations fail; counts and either endpoint closure (including an emptied origin) cannot bypass pending movement; cancel releases stock.
- `test_endpoint_scope_undispatched_overreceipt_and_private_evidence`: same resolver query/object parity, dual-party read/context lists, endpoint-specific commands, no destination access to source inventory, undispatched/excess/duplicate actual receipt guards and pending receipt transit holds.
- `test_quarantine_receiving_and_return_to_origin_reconciles_at_dispatch_cost`: observed quarantine produces a QA task and no issuable stock; verified return reconciles transit and restores origin at frozen dispatch cost.
- `test_version_proof_independent_approval_corrections_and_dispatch_retry`: stale versions, shipment/receiving proof, maker/checker separation, corrected source/actual counts, dispatch replay, and investigation withdrawal without silent loss.
- `test_transferred_grn_lot_retains_supplier_credit_provenance_without_source_access`: destination supplier returns retain root supplier/GRN and frozen commercial conversion without leaking a source GRN link.
- `test_parallel_transfer_reservations_and_receipts_cannot_overbook`: real concurrent requests cannot reserve/receive the same free stock twice; one writer succeeds, the other gets conflict.
- `test_site_scope_query_parity_and_origin_approval_ceiling`: site-limited all-project assignments remain site-limited in both object checks and list filters; workflow amount ceilings still apply.
- `web/scripts/check-transfers.py`: four scoped store/checker identities, partial actual receipt, two-party shortage approval and closure; 15 responsive views at 360/768/1440px, one A4 shipment PDF with browser margin artifacts suppressed. Artifacts remain under `/tmp/bridgelink-pr09`, outside git. No browser exceptions or API 5xx responses observed.

### Live dashboard and original module layout
- `/dashboard` uses scoped `/workspace/overview` database totals, contextual quick actions, recent records, approval work and posted stock by condition/UOM; counts are not limited to one register page. Existing PageHeader, summary cards, tables, status tags and brand styles keep the UI consistent.
- `/` retains the original module tile layout per client correction. Only delivered-screen badges and permitted New request availability were updated; no alternate module-overview layout remains.
- `core/tests/test_workspace.py`: 125-record total beyond list pagination, cross-project/external concealment, malformed context handling, destination shared-transfer visibility without source stock, posted per-UOM stock and checker/maker shortcut separation.
- Browser audit `web/scripts/check-workspace.py` checks six operational roles, the original module tiles and dashboard at 360/768/1440px, plus module search/navigation. Local screenshots remain outside the public repository.
- Dashboard density audit additionally asserts desktop header-to-summary gap ≤20px, KPI card height ≤150px and no empty breadcrumb strip; dashboard-only CSS prevents these changes from altering document/module layouts.

### PR-13 physical gate passes — acceptance evidence
- Routes `/procurement/gate-pass[/new,/:id/edit,/:id/attachments/*]`, `/print/gate-pass/:id`; scoped API `/gate-passes[/sources,/:id/transitions,/:id/verify]`. STORE_KEEPER / authorised ORG_ADMIN drafts and amends; STORE_CHECKER activates independently; GATE_OPERATOR checks physical identity/direction/window/evidence and consumes. Read queues use existing entity/project/site RBAC.
- Registry binds an existing released PO inward, approved transfer outward, dispatched transfer inward, or active supplier-return authority outward. Future assets require the asset-register source adapter; no unapproved free-text movement is claimed. Snapshot direction/location/materials/amount come from the authorised source, not client role or quantity assertions.
- `procurement/tests/test_gate_passes.py`: used pass cannot repeat stock effect; one MIN and copied photo evidence for PO inward; observed identity/window/direction and out-of-scope refusal; amendment returns to draft with fresh approval and retained audit; cancelled/stale/used authority guards; destination entry separated from actual/QC inventory; supplier-return adapter preserves one exit/credit; maker/checker/guard separation and ceilings; real concurrent guards yield one immutable movement/stock dispatch.
- Gate stock adapters call the existing locked services using an explicitly validated server-side pass. Direct transfer dispatch retains its original permission requirement. Gate consume is idempotent and versioned; `GateMovementEvent` has unique pass/authority keys and a PostgreSQL append-only trigger.
- `web/scripts/check-gate-passes.py`: six source/destination store/checker/guard identities, physical transfer exit and separate arrival, 36 responsive register/detail views, one-page inward/outward A4 PDFs without browser margin URLs; no page exceptions/API 5xx observed. Screenshots/PDFs stay under `/tmp/bridgelink-pr13`.

### Shared system spacing refinement
- Screen-only density rules remove duplicated header/summary margins in vertical workspaces, standardise content/card/description/form spacing, compact summary cards and table rows, and reduce navigation/header chrome. Original module tile layout and print styles remain intact.
- Read-only `web/scripts/check-document-workspaces.py` audits existing PO/MR/indent/RFQ/award/vendor/receiving/stock/issue/QC views at desktop/tablet/mobile widths; dashboard/original launcher have their existing six-role density/responsive audit.
- Final shared-density evidence: 59 operational document views, 36 original-launcher/dashboard views and 36 settings/profile/forms/gate views pass at 360/768/1440px with no overflow, page exceptions or API 5xx. `check-system-spacing.py` measures the screenshot's gate register at 87px header / 75px summary / 16px section gap and asserts single-page pagination is absent. Shared RegisterOverview uses compact numeric cards, wrapping long monetary values; redundant register helper text and duplicate eyebrow labels were removed. Multi-page controls and explicit page-size options remain available.

### PR-14 stock statement implementation evidence
- Web `/procurement/stock-statement[/new,/:id]`; API `/stock-statements[/sources,/:id/rows,/:id/movements,/:id/export?kind=balances|movements]`. IST period/warehouse/item/lot/batch/heat/condition filters, zero balances option, paginated frozen rows, per-UOM reconciliation and stock/reservation/transit drill-down.
- Generation is an idempotent repeatable-read transaction; signed cursor membership belongs to the saved report/filter. Balances and copied movement identities are immutable and fingerprinted. CSV exports read the same immutable rows, retain exact decimal precision and escape formula-like text. Linked original documents still require current source RBAC.
- `procurement/tests/test_stock_statements.py`: exact exported quantity/value equations; export/drill-down unaffected by later stock; database immutability; IST day boundaries and future-period refusal; append-only reservation amendment/release snapshots; destination transit separated from on-hand/source inventory; signed cursors, formula safety, scope/revocation and replay checks; cross-site manifest re-authorisation; a genuinely concurrent writer cannot mix into the repeatable-read report; lot/batch/heat/UOM filters and retained zero-quantity value residuals.
- Current holds are migrated into a signed reservation baseline; full hold history begins at that immutable epoch. Older as-of holds/availability are explicitly unavailable, while posted stock/transit history remains reportable. This records the existing-data limitation instead of inventing historical quantities.
- Browser `web/scripts/check-stock-statements.py`: storekeeper/checker/auditor/management/buyer/destination store, 36 responsive views and 12 balance/movement CSV downloads, with exact quantity/value reconciliation and no page exceptions/API 5xx. Legacy `/procurement/stock` navigation redirects to the live statement register. Artifacts remain outside git.

### PR-10 material billing implementation evidence
- Backend: `procurement/material_billing.py` (match, transitions, AP posting, reversal), `billing_api.py`, `invoice_ocr.py`, `billing_entitlements.py`; migrations 0018–0020; templates MBIL/MBREV.
- Web: `web/src/pages/billing/` (list, form with upload + OCR + GRN allocation, detail with match table / decisions / AP entries / reversal, policy).
- Verified 2026-12-06: `accounts` uploaded a PDF, OCR proposed the invoice no., allocated an accepted GRN line, matched clean and submitted; `finance.checker` approved and the AP event balanced (₹2,40,872.33 Dr = Cr). Full backend suite: 132 passed; TypeScript + Vite build pass.
- System-wide dynamic tab titles: `web/src/lib/title.ts`, used by `PageHeader` (heading / document number) with a nav-based fallback in `Shell`.

### PR-15 document management implementation evidence
- Backend: `files/models.py` (`is_current`, `owner_revision`, `scan_status/engine`, `ApprovalEvidence`), `files/api.py` (scan, revisions, classify, evidence lock), `files/documents.py` (scoped register), `workflow/engine.py` (`_freeze_evidence` at submit, `evidence` in history); migrations files 0005–0006.
- Web: `components/RecordAttachments.tsx` (type, revisions, history, evidence tag), `pages/documents/DocumentRegister.tsx`, PO detail documents tab, approval history evidence line.
- Acceptance verified: signed copy at PO rev 0 → amendment approved (rev 1, evidence frozen with checksum) → re-signed copy supersedes → auditor still lists/downloads the original. Browser: buyer upload + revision on a released PO; auditor register with history (2026-12-06).

### PR-16 pending transactions implementation evidence
- Backend: `procurement/pending.py` (stage builder, owner, ageing basis, bands, summary, fingerprint), `procurement/pending_api.py`, model `PendingSnapshot` (immutable, migration 0021), grants `pending_report`; `core.services.business_date()` (IST) used by procurement date rules and numbering.
- Web: `web/src/pages/pending/Pending.tsx` (live report, ageing matrix, filters, export, snapshots list/detail).
- Verified 2026-12-07: buyer on SKY sees 12 open items in 6 stages; matrix cell filter; snapshot PTS/APC/2026-27/00001 saved and opened; AP clerk sees no demand rows; vendor/site engineer 404.

### PR-17 vendor-wise report implementation evidence
- `procurement/vendor_report.py` builds one scoped pass: approved award lines → released/amending/closed POs → posted GRNs → posted GRN-sourced QC → posted / in-process supplier invoices → dispatched returns and their credit cases.
- Each row carries the metric keys it contributes to; `totals()` recomputes every headline from those rows, so `?metric=` returns exactly the contributing records (test asserts sum equality for every money metric).
- PO / award rows show the vendor quotation currency and the FX rate stored on that quotation at bid next to the INR base value; mixed-currency POs are labelled, never re-rated.
- Quantities are reported per item and UOM only (`qualityByItem`); never summed across units.
- Vendor list and detail come from the same entity build, so list totals equal the vendor detail (asserted).
- Balance before payments = posted net payable − reconciled supplier credit; payments arrive with Phase E AP.

### PR-18 material-wise report implementation evidence
- `procurement/material_report.py` reads only the append-only `StockEvent` ledger (drafts and reservations never reach it) for lots in the caller's `stock_lot` scope, grouped by material × project × site in the item base UOM.
- Columns: opening, purchases (`grn:`), returned to supplier (`purchase_return:`), transfers in (`transfer_in:`, `transfer_back:`), transfers out (`transfer_out:`), issued (`issue:`), returned from site (`return:`), adjustments (`adjustment:`); QC re-classification is not a movement. Every row asserts opening + movements = closing (`balanced`).
- `GoodsReceiptLine.base_factor` / `base_qty` freeze the conversion at posting (migration 0022 backfills existing lines from their GRN stock event). A later master edit keeps the report unchanged and raises a `conversion_changed` exception (tested).
- In-transit quantity comes from `TransferTransitEvent` and stays with the source site, outside both sites' on-hand stock.
- Totals are per base UOM; values (INR) sum across materials.

### Client free-issue material register implementation evidence
- Models (migration 0026): `StockLot.ownership` (own / client); `FreeIssueSchedule` (+lines; workflow FIS, PM; `family` groups revisions, one approved per family), `FreeIssueReceipt` (department voucher, unique normalised voucher per family + material), `FreeIssueReturn`, `FreeIssueReconciliation` (+lines with frozen figures and fingerprint; workflow FIRC, PM).
- Receipts post a client lot into quarantine at zero cost with a `QualityInspection` (`source_kind='free_issue'`); QC must accept before issue. Issue valuation and FIFO are per bin + material + ownership; transfers carry ownership and refuse other projects; supplier returns already require a GRN origin.
- Position identity: received − net consumed (issue/return `ConsumptionEvent`s on the agreement's client lots incl. in-project transfer descendants) − returned to department − on hand (`StockEvent`s, all conditions) − in transit = unaccounted.
- Statement: allowable = theoretical × (1 + wastage %); recovery = (max(consumed − allowable, 0) + unaccounted) × penal rate; incremental vs previous approved statement; figures frozen at submit and re-computed on approval (`STALE_STATEMENT`); cannot be dated before the last approved statement.

### PR-21 procurement MIS implementation evidence
- `procurement/mis.py` computes every KPI by calling its source report with the same filters and the reader's scope: spend / PO released / QC rejections / invoices in process from the PR-17 vendor report (project + period); open commitment from the vendor report (open POs, "as at now"); deliveries overdue, receipts awaiting GRN, shortages and invoice ageing from PR-16 pending transactions (cutoff = period end); consumption variance from PR-20.
- Each KPI carries label, definition, basis (Period / As at now / Cutoff), unit, value, ageing bands where relevant, source report and a drill link with the exact filter; KPIs whose source the reader cannot open are returned as not visible (never partial).
- Default period = current financial year (org FY start month). Dashboard shows metric period, last refresh and drill-down filter.
- `MisSnapshot` (migration 0025, doc type MIS) freezes KPIs, period and fingerprint; `save()` refuses updates; publishing is idempotent. CSV export (live or snapshot) lists value, basis, definition, source and drill link.
- Drill targets (vendor report, pending transactions, consumption) now accept their filters from the URL.

### PR-20 material consumption & costing implementation evidence
- `MaterialEstimate` / `MaterialEstimateLine` (migration 0024): WBS × material × base-UOM qty × INR rate, revisioned; one approved estimate per project (DB constraint). Workflow `MEST` (PM stage, amount ceiling applies).
- Approved estimates are frozen (`NOT_EDITABLE`); a new revision copies lines, and on approval the previous one becomes `superseded` — never edited. Only one open revision at a time (`OPEN_REVISION`).
- Actual = `ConsumptionEvent` (posted issues − posted returns at posted valuation), scoped through the material-issue grant. Transfers and in-transit stock never write consumption events.
- Variance per line: consumption `(net − est qty) × est rate`, price `(avg − est rate) × net`, total = cost − estimate. Lines with no posting are `not_started` (balance to consume, no variance) so an untouched estimate is not shown as a saving.
- Stock position per material: committed (latest released PO revision from the PR-19 rate ledger), received, transfers in/out, in transit, consumed, on hand (PR-18 ledger).
- CSV export carries the estimate revision, period and basis lines; formula-injection safe.

### PR-19 material rate history implementation evidence
- `MaterialRate` (migration 0023) is append-only: `save()` refuses updates; each row has a unique `source_key` so replays are no-ops.
- Writers in `procurement/rates.py`: `record_quote` at RFQ `open` and accepted late bids (never while sealed), `record_po` at every release including amendments (`po:<line>:rev:<n>`), `record_bill` at AP posting (normalised with the GRN conversion snapshot).
- Each row freezes source rate + UOM, base factor, INR-per-base rate, currency, FX rate and the time that FX was fixed (quote submission), GST %, freight and commercial basis.
- Invoice rows are matched to the PO line (via GRN schedule) and the PO revision in force on the invoice date to show variance.
- Migration backfills existing opened quotes, released POs and posted bills using today's masters (documents created before the ledger).


## Government contract foundation — Phase C

| ID | Feature | UI route | API | Role grant | Test | Status |
|---|---|---|---|---|---|---|
| GOV-TND (plan addition) | Tender register and signed client agreement | `/projects/tenders[/new,/:id/edit,/:id/attachments/*,/:id/agreement/new]`, `/projects/agreements[/:id/edit,/:id/attachments/*]` | `/tenders` scoped keyset GET/idempotent POST, GET/PATCH detail, `/transitions`, idempotent `/:id/agreement`; `/client-agreements` scoped GET, GET/PATCH detail and `/transitions` | PMO_PLANNER/CONTRACTS_MAKER project maker; PROJECT_MANAGER independent approval with ceiling; management/auditor/finance entity read | `projects/tests/test_tenders.py`: tender_to_signed_agreement_is_independent_and_frozen; duplicate_nit_scope_stale_and_closed_project; no_unauthorised_bid_or_false_submission_result_and_evidence_lock; approval_sod_ceiling_and_deadline; agreement_value_variance_dates_duplicate_case_and_idempotency. `web/scripts/check-tenders.py`: planner→PM journey, 4 roles / 48 responsive views, dynamic document titles | Done (163 full-suite tests; 8 final tender/document tests; four roles / 48 responsive views) |

Tender transitions: draft/returned/rejected → in_review → approved bid authority → observed bid_submitted → won/lost. Cancellation is pre-bid only. Approved bid terms are frozen; a PM-returned draft may be corrected. The actual acknowledgement timestamp must lie between publication and the deadline and cannot be in the future. Result date cannot precede submission. Only won tenders create the one agreement case; rejected/returned agreement drafts may be corrected in that case. Agreement approval requires signed evidence; terms freeze on approval. Contract value differences need maker explanation and checker note.

NIT deduplication is legal entity + normalized authority + NIT (uppercase ASCII alphanumeric); agreement number deduplication is per legal entity. Root entity locks serialize competing normalized references across projects. Bid/result proof retains the exact file revision and checksum retained on the tender and in the audit trail, preventing withdrawal without changing approval-time evidence. All values are INR; tender/LOA does not post stock, commitments or AP. PL-01 project lifecycle, EMD/BG/security, BOQ, advances, escalation and EOT remain separate pending features.


### Government security instruments (GOV-SEC)

| Feature | UI / API | Authority | Evidence / effects | Tests | Status |
|---|---|---|---|---|---|
| EMD / Performance BG / security deposit | `/projects/securities[/new,/:id/edit,/:id/change/new,/:id/attachments/*]`, `/projects/securities/actions/:id[/edit,/attachments/*]`; `/contract-securities[/sources,/alerts,/:id/transitions,/:id/changes]`, `/security-actions[/:id/transitions]` | AP_AR_MAKER entity and PMO_PLANNER/CONTRACTS_MAKER project makers; FINANCE_CHECKER entity confirmation through SEC/SECCH; PM project read, management/auditor entity read | Approval evidence; append-only SecurityEvent / SecurityAlert; activation − releases − invocations = confirmed exposure; renewal preserves original history; outbox expiry alerts | `projects/tests/test_securities.py` (6): partial_release_invocation_and_immutable_exposure_reconcile; renewal_retains_original_terms_and_alerts_are_idempotent; renewal_invalid_dates_pending_request_and_stale_guard; security_scope_duplicate_reference_and_finance_sod; performance_security_requires_approved_agreement_and_correct_form; parallel_security_changes_cannot_overbook_exposure. `web/scripts/check-securities.py`: 7 roles / 84 views at 360/768/1440; maker→finance initial / partial release / renewal | Done (169 full-suite tests + 8 final security/workspace tests; 7 roles / 84 responsive views) |
| GOV-BOQ (plan addition) | Schedule of Rates and client BOQ with agreement rates | `/projects/rate-schedules[/new,/:id/edit,/:id/*]`, `/projects/boq[/new,/:id/edit,/:id/*]` | `/rate-schedules[/:id/transitions]`, `/client-boqs[/:id/transitions]` | PMO_PLANNER/CONTRACTS_MAKER draft (SOR entity, BOQ project); PROJECT_MANAGER approves (SOR, BOQ); finance/management/auditor read | `projects/tests/test_work_and_boq.py`: sor_and_boq_rates_stay_frozen_across_rate_revision; boq_variance_duplicate_invalid_units_and_archive_source; boq_invalid_units_overflow_and_master_approval_sod; boq_new_revision_retains_original_baseline | Done (8 work/BOQ tests; full suite) |

Models/migrations: ContractSecurity, SecurityAction, immutable SecurityEvent and SecurityAlert (`projects/0004`–`0005`). One pending action; unique legal-entity normalized bank/reference and per-instrument action reference; expectedVersion/idempotency and replay scope checks. EMD links a tender; BG/deposit requires that tender's approved agreement. Renewal cannot shorten validity/claim/expected-return cover or change the amount. Release/invocation cannot exceed remaining confirmed exposure. Original documents and exact approval evidence stay retained.

Expiry alerts: hourly idempotent task; validity, claim and contractual return dates independently considered; 90/60/30/7-day/due-today buckets and daily overdue history. Source keys include deadline/bucket (and overdue business date); renewal/closure changes applicability without deleting history. Live register risk is current even before the scheduled job runs. No automatic discharge/invocation, bank debit or statutory GL entry is generated.

Security failure codes include `APPROVED_AGREEMENT_REQUIRED`, `DUPLICATE_SECURITY`, `OPEN_SECURITY_ACTION`, `DUPLICATE_SECURITY_REFERENCE`, `INVALID_RENEWAL`, `EXCESS_SECURITY_MOVEMENT`, `CLAIM_DEADLINE_REQUIRED`, `PROOF_REQUIRED`, `STALE_VERSION` and workflow `SELF_APPROVAL` / authority-limit denial. Bank guarantees require an explicit claim deadline; no missing claim window is silently assumed.

| ⭐ Vendor debarment | Government/internal restrictions and revocation | `/vendors/debarment`, nested `/revocations`, print | `vendor-debarments`, `vendor-debarment-revocations` | Vendor admin → independent procurement approver; evidence and prior history retained; new-award eligibility checked centrally | `vendors/tests/test_governance.py::test_government_debarment_and_independent_revocation_preserve_prior_records` | Done |

Release gate (2026-12-09): Vendor VN-01–06 + debarment and Work & Contractors WK-01–10 verified: 238 full-suite + 13 focused backend tests; role/browser/PDF/export checks and production web build pass. Both module tiles are Live.
