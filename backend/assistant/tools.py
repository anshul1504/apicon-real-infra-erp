"""Assistant tools (AI-03). Every tool runs as the signed-in user through the same RBAC resolver the API
uses, so the assistant can never reveal a record the user could not open themselves."""
from django.db.models import Q

from iam.authz import Authz
from procurement.models import MaterialRequest
from workflow import engine

from . import contracts as C

_SCOPE = {'type': 'object', 'description': 'Optional project / site filter (codes from list_contexts).',
          'properties': {'projectCode': {'type': 'string'}, 'siteCode': {'type': 'string'}}, 'additionalProperties': False}
CONTRACT_TOOLS = [
    {'name': 'list_contexts', 'description': 'AI-03: companies, projects and sites the user may work in, plus the record types, KPI keys and draft types the other contract tools accept. Call first when the project / site is ambiguous.',
     'input_schema': {'type': 'object', 'properties': {}, 'additionalProperties': False}},
    {'name': 'search_records', 'description': 'AI-03: scoped search of ERP records of one type. Returns refs and short summaries (document no., status, project, site, last updated, deep link) — only fields this user may see. Page with nextCursor.',
     'input_schema': {'type': 'object', 'properties': {
         'type': {'type': 'string', 'enum': C.TYPES}, 'scope': _SCOPE,
         'filters': {'type': 'object', 'properties': {'status': {'type': 'string'}, 'text': {'type': 'string', 'description': 'document no. or words'},
                                                     'from': {'type': 'string', 'description': 'created on/after YYYY-MM-DD'}, 'to': {'type': 'string', 'description': 'created on/before YYYY-MM-DD'}},
                     'additionalProperties': False},
         'cursor': {'type': 'string'}}, 'required': ['type'], 'additionalProperties': False}},
    {'name': 'get_record', 'description': 'AI-03: one record by id or document no.: allowed fields only (sensitive fields are redacted), lastUpdated, approval history and deep link. "Not visible" means the user cannot see it — do not claim it does not exist.',
     'input_schema': {'type': 'object', 'properties': {'type': {'type': 'string', 'enum': C.TYPES}, 'id': {'type': 'string', 'description': 'record id or document no.'}},
                      'required': ['type', 'id'], 'additionalProperties': False}},
    {'name': 'get_kpi', 'description': 'AI-03: a current KPI value with unit, as-of time and source record refs to cite. Only current values (asOf = today).',
     'input_schema': {'type': 'object', 'properties': {'key': {'type': 'string', 'enum': sorted(C.KPIS)}, 'scope': _SCOPE, 'asOf': {'type': 'string', 'description': 'YYYY-MM-DD; today only'}},
                      'required': ['key'], 'additionalProperties': False}},
    {'name': 'find_sop', 'description': 'AI-03: search the approved BridgeLink guide / SOPs. Returns versioned excerpts with section names — cite section and version in the answer.',
     'input_schema': {'type': 'object', 'properties': {'query': {'type': 'string'}, 'scope': {'type': 'string', 'description': 'optional module word, e.g. "procurement"'}},
                      'required': ['query'], 'additionalProperties': False}},
    {'name': 'prepare_draft', 'description': 'AI-03 / AI-06: prepare (not save) a material request from what the user said, e.g. "kal 20 bags cement ka draft bana do". Matches items to the catalogue, checks project / site / WBS / date / quantity and returns a draft ref, field suggestions with provenance and validation errors. Ask the user only for fields in errors, then call again. Nothing is saved in the ERP.',
     'input_schema': {'type': 'object', 'properties': {
         'type': {'type': 'string', 'enum': C.DRAFT_TYPES}, 'context': _SCOPE,
         'fields': {'type': 'object', 'properties': {
             'needBy': {'type': 'string', 'description': 'YYYY-MM-DD, "today" or "tomorrow"'}, 'purpose': {'type': 'string'},
             'lines': {'type': 'array', 'items': {'type': 'object', 'properties': {'item': {'type': 'string', 'description': 'item code or name words'}, 'qty': {'type': 'number'},
                                                                                  'uom': {'type': 'string'}, 'wbs': {'type': 'string', 'description': 'WBS code'}, 'remarks': {'type': 'string'}},
                                                  'required': ['item', 'qty'], 'additionalProperties': False}}},
             'additionalProperties': False},
         'evidenceIds': {'type': 'array', 'items': {'type': 'string'}, 'description': 'ids of files the user uploaded'}},
         'required': ['type', 'fields'], 'additionalProperties': False}},
    {'name': 'create_review_link', 'description': 'AI-03: short-lived (30 min) link, valid only for this user, that opens the ERP form prefilled from an error-free draft. The user reviews and saves there; never say the request is saved or submitted.',
     'input_schema': {'type': 'object', 'properties': {'draftId': {'type': 'string'}, 'version': {'type': 'integer'}}, 'required': ['draftId', 'version'], 'additionalProperties': False}},
]

MR_STATUSES = ["draft", "in_review", "returned", "approved", "rejected", "cancelled"]

TOOLS = [
    {'name':'helpdesk_status','description':'⭐ IT helpdesk (IT-01..06): the user\'s IT tickets (own and watched; IT support sees the company desk) with ticket no., summary, category, priority, status open / in progress / resolved / closed, assignee, first-response and resolution due times, overdue flags and link; plus the user\'s access requests (role, status, approver). text filters by ticket no. or words; openOnly limits to open / in-progress tickets. Use for "what happened to my ticket", "is my access approved". To raise a new ticket, tell the user to use the Report issue button (top bar).',
     'input_schema':{'type':'object','properties':{'text':{'type':'string'},'openOnly':{'type':'boolean'}},'additionalProperties':False}},
    {'name':'search_contract_execution','description':'Scoped daily contractor deployment snapshots or measurement-book records, with work authority, status, quantities/hours and source links. Drafts are not verified work. This does not report posted contractor invoices or cash.',
     'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['labour','measurement']},'projectCode':{'type':'string'},'text':{'type':'string'}},'required':['kind'],'additionalProperties':False}},
    {'name':'search_work_orders','description':'Scoped signed work orders and current authorised contractor scope: original/current INR value, dated rate revisions and verified/remaining quantities. Released scope changes require approved variations.',
     'input_schema':{'type':'object','properties':{'projectCode':{'type':'string'},'text':{'type':'string'}},'additionalProperties':False}},
    {'name':'project_schedule','description':'Scoped planning status for one project: original baseline vs current plan finish, critical path, late (vs baseline) activities and milestones, latest actual progress, open schedule revision and the last 30 days of approved DPRs (quantities, man-days, hours lost by delay category).',
     'input_schema':{'type':'object','properties':{'projectCode':{'type':'string'}},'required':['projectCode'],'additionalProperties':False}},
    {'name':'search_quality','description':'QC & Snags in the user scope: activity QC inspections (QC-01–04), bridge QA records (pour cards, cube/material tests, pile tests, bearing & joint inspections, NCRs) and snags (SN-01–03). Returns document no., status, location and link; snags add severity, blocking flag, assignee and deadline. overdueOnly lists snags past their deadline that are still open. Blocking snags / failed mandatory checks / open NCRs hold WCC sign-off and completion until independently closed or waived.',
     'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['inspections','bridge_qa','snags']},'projectCode':{'type':'string'},'status':{'type':'string'},'text':{'type':'string'},'overdueOnly':{'type':'boolean'}},'required':['kind'],'additionalProperties':False}},
    {'name':'search_sales','description':'Sales & client billing (SL-01–07) in the user scope: sales orders, joint measurements (JMR), running / final RA bills, client certificates and client receipts. Returns document no., project, agreement, status, key amounts and link. Bills add RA no., value of work, net receivable and submission state; certificates add net certified, withheld and outstanding; receipts add amount, UTR / bank ref, on-account and reconciliation. outstandingOnly lists approved certificates still awaiting payment.',
     'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['orders','measurements','bills','certificates','receipts']},'projectCode':{'type':'string'},'status':{'type':'string'},'text':{'type':'string'},'outstandingOnly':{'type':'boolean'}},'required':['kind'],'additionalProperties':False}},
    {'name':'search_labour','description':'Labour management (LB-01–07) in the user scope: workers (masked ID, trade, contractor, site, BOCW / induction compliance flags), labour types, rate cards (scope precedence, validity), attendance rosters (date, shift, headcount, hours), wage runs (period, responsibility direct / contractor-memo, gross / net, blocked exception lines) and payment batches (paid vs total). complianceOnly lists active workers with BOCW / induction / payment-detail gaps; exceptionsOnly lists wage runs with blocked lines. Identity numbers are never returned.',
     'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['workers','types','rates','attendance','wages','payments']},'projectCode':{'type':'string'},'status':{'type':'string'},'text':{'type':'string'},'complianceOnly':{'type':'boolean'},'exceptionsOnly':{'type':'boolean'}},'required':['kind'],'additionalProperties':False}},
    {'name':'search_assets','description':'Asset management (AS-01–06) in the user scope: fixed-asset register (tag, category, availability available / reserved / issued / maintenance / disposed, current holder, cost, accumulated depreciation, book value, calibration / insurance / service due flags), custody issues (recipient, due return, overdue / late / damaged exceptions), maintenance jobs (kind, stage, blocking, cost), depreciation runs (period, total, posted / reversed) disposals (type, proceeds, book value, gain / loss) and physical verifications (stock-take as-of date, found / missing / relocated / damaged / extra counts, missing book value; register rows also show last verified date and verification due / missing flags). dueOnly lists assets with calibration, insurance or service due within 30 days or overdue custody.',
     'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['register','issues','maintenance','depreciation','disposals','verifications']},'projectCode':{'type':'string'},'status':{'type':'string'},'availability':{'type':'string'},'text':{'type':'string'},'dueOnly':{'type':'boolean'}},'required':['kind'],'additionalProperties':False}},
    {'name':'search_plant','description':'Plant & machinery (MC-01–10) in the user scope: machine master (code, category incl. cranes / launching gantries / piling rigs, owned vs hired with vendor, agreement and hire validity, availability available / dispatched / breakdown / maintenance, current meter, load-test / fitness / insurance / hire / service due flags, next service), bookings (slot, activity, outside-hire exception), daily logs (meter, hours, fuel, L/h efficiency vs norm snapshot, high / low consumption flags), downtime (fault, cause, hours, open / closed), fuel issues (lot, litres, ₹, posted), repairs (fault, estimate vs actual, readiness, verified), services (due basis, done on, meter, next due) and machine work orders (job, planned slot, rate, actual qty, cost posted). dueOnly lists active machines with expired / due certificates, hire or service, or a breakdown. fuelReconcile=true (kind machines) adds issued vs consumed fuel for the last 30 days.',
     'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['machines','bookings','logs','downtime','fuel','repairs','services','work_orders']},'projectCode':{'type':'string'},'status':{'type':'string'},'availability':{'type':'string'},'text':{'type':'string'},'dueOnly':{'type':'boolean'},'fuelReconcile':{'type':'boolean'}},'required':['kind'],'additionalProperties':False}},
    {'name':'search_hr','description':'HR (HR-01 / 02 / 04 / 14) in the user scope, field sections enforced: employees (code, designation, department, grade, employment type, project / site, reports-to, joined, status active / notice / separated, last working day; salary and PF / ESI flags only when the user may see pay — employees see only their own record), changes (effective-dated promotion / pay / bank / manager changes, approved vs applied), exits (resignation / termination, last working day, notice shortfall), transfers (from → to project, effective date, releasing / receiving / HR approval, applied), documents (type incl. ⭐ site licences — crane operator, rigger, welder, height-work fitness, HMV licence — validity and expiring / expired state; expiringOnly lists the next 30 days), vacancies (positions, filled, pipeline) and candidates (stage applied → screening → interview → offer → joined; interviewers see only assigned candidates, no pay). me=true returns the signed-in employee record.',
     'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['employees','changes','exits','transfers','documents','vacancies','candidates']},'projectCode':{'type':'string'},'status':{'type':'string'},'department':{'type':'string'},'text':{'type':'string'},'expiringOnly':{'type':'boolean'},'me':{'type':'boolean'}},'required':['kind'],'additionalProperties':False}},
    {'name':'search_hr_time','description':'HR time (HR-10 / 11 / 13) in the user scope: attendance (employee-days with status present / half day / absent / leave / holiday / weekly off / missing punch, first in, last out, worked and beyond-shift minutes, exceptions late / early out / outside site boundary / location denied / supervisor marked / missing out-punch; date or month filter; me=true for the signed-in employee), regularizations (missing punch / on duty / location / correction requests and their supervisor review), leaves (type, dates, days from balance, LOP days, advance needing HR approval, status), balances (per leave type: credited, used, reserved, lapsed, available, comp-off expiry — me=true or employeeCode), overtime (eligible minutes from attendance, paid minutes at the policy rate, comp-off credit and expiry) and freezes (monthly attendance freeze: paid days, LOP days, OT hours; approved = locked).',
     'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['attendance','regularizations','leaves','balances','overtime','freezes']},'me':{'type':'boolean'},'employeeCode':{'type':'string'},'projectCode':{'type':'string'},'status':{'type':'string'},'date':{'type':'string','description':'YYYY-MM-DD'},'month':{'type':'string','description':'YYYY-MM'},'exceptionsOnly':{'type':'boolean'}},'required':['kind'],'additionalProperties':False}},
    {'name':'search_hr_payroll','description':'HR payroll (HR-05 / 08 / 12) in the user scope: runs (monthly regular / supplementary payroll: month, status draft preview / in_review locked / approved / posted journal / published slips / reversed, employees, held, gross, deductions, net, employer cost, PF / ESI / PT / TDS / loan recovery / OT totals, blocking exceptions), payslips (published slips only — employees see only their own; paid and LOP days, gross, deductions, net and components; me=true for the signed-in employee), loans (staff loan / salary / festival / site advance: amount, EMI, instalments, first recovery, outstanding, paused, status; me=true for own) and rules (statutory PF / EPS / EDLI / ESI / PT configuration versions: effective month, rates, ceilings, signed-off status).',
     'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['runs','payslips','loans','rules']},'me':{'type':'boolean'},'employeeCode':{'type':'string'},'month':{'type':'string','description':'YYYY-MM'},'status':{'type':'string'}},'required':['kind'],'additionalProperties':False}},
    {'name':'search_hr_benefits','description':'HR claims, insurance and evaluation (HR-03 / 06 / 07 / 09) in the user scope. claims: travel / general expense claims (purpose, trip, dates, claimed vs approved amount, payout channel payroll or bank, status draft / in_review / approved / settled, settlement ref, duplicate and over-limit flags; employees see only their own; me=true for own). insurance: group health / accident / term life / Employees\' Compensation policies (insurer, policy no, coverage period and state active / expiring / expired, sum insured, member count, members flagged for review) — dependants and insurance claims are never returned; me=true lists only the signed-in employee\'s own cover. evaluations: performance reviews the user may see (own, the ones they review now, or all for HR): cycle, status self_review / manager_review / calibration / published, reviewer, final rating only after publication (HR sees it during calibration).',
     'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['claims','insurance','evaluations']},'me':{'type':'boolean'},'employeeCode':{'type':'string'},'status':{'type':'string'}},'required':['kind'],'additionalProperties':False}},
    {'name':'search_hr_property','description':'HR-15 / 17 / 18 in the user scope. tenant_cases: R&R (resettlement & rehabilitation) cases of households / shops affected by the alignment — case no, survey / PAH no, structure, chainage, usage, occupancy, eligibility, entitlement area, status and milestones; the head-of-household name is masked unless the user may see tenant PII (members, contact and ID are never returned). allotments: rehab unit allotments (provisional / final, override of an earlier allotment, approved / handed over / superseded). parking: bay allocations (bay, building, party, vehicle no, dates, status; employees see only their own). mis: HR MIS headcount / joiners / leavers / attrition % with denominator, attendance %, leave and OT for a month (HR / management only; payroll totals only for payroll-authorised roles and suppressed for small groups).',
     'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['tenant_cases','allotments','parking','mis']},'status':{'type':'string'},'month':{'type':'string','description':'YYYY-MM (mis)'},'search':{'type':'string'}},'required':['kind'],'additionalProperties':False}},
    {'name':'search_accounts','description':'Accounts books (AC-01 / 02 / 08 / 13) per legal entity the user may view. trial_balance: opening / period Dr-Cr / closing per GL account for a date range (default financial year to date), totals, balanced flag, module postings not yet in the books and journals awaiting approval. journals: journal vouchers (manual / opening / system from module postings / reversal) with date, totals, status, source and reversal link. postings: module source events (procurement bills, contractor bills, client receivables, payroll) waiting or in exception (NO_POLICY, UNMAPPED_KEY, PERIOD_LOCKED, ACCOUNT_CLOSED, PROJECT_REQUIRED) and the missing posting keys. accounts: chart of accounts with group, nature and status. periods: monthly periods and lock status. vendor_payments: AC-04 supplier / sub-contractor payments with bills, on-account part, UTR, status. bank_reco: AC-05 monthly BRS per bank account (book vs statement, difference, status) and proposed matches. pnl / balance_sheet / cash_flow / project_pnl / expenses: AC-07 / 09 / 10 / ⭐ project-wise P&L / AC-12 statements live from posted vouchers (reconciled / balanced / ties flags). gst / tds: AC-06 GSTR-1/2/3B working and ⭐ TDS (192 / 194C / 194Q) + GST-TDS for a month (use from=YYYY-MM-01) with ledger reconciliation and unresolved items. forecasts: AC-11 cash forecast scenarios with month-wise closing and lowest balance. tally: TL-01 Tally export batches with dry-run, control totals and Tally acknowledgement.',
     'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['trial_balance','journals','postings','accounts','periods','vendor_payments','bank_reco','pnl','balance_sheet','cash_flow','project_pnl','expenses','gst','tds','forecasts','tally']},'entity':{'type':'string','description':'Legal entity code (optional)'},'from':{'type':'string','description':'YYYY-MM-DD'},'to':{'type':'string','description':'YYYY-MM-DD'},'status':{'type':'string'},'search':{'type':'string'}},'required':['kind']}},
    {'name':'project_master','description':'PL-01 project master in the user scope: client authority, work type, contract mode/value, dates, chainage, sites, stores, team, current calendar, setup readiness (mandatory checks before activation) and, for one project with close/export authority, the open-item closure review (unfinished documents, procurement pipeline, stock on hand, live securities). Status is draft → active → closed; closed projects accept entries only during an approved correction window.',
     'input_schema':{'type':'object','properties':{'projectCode':{'type':'string'},'status':{'type':'string','enum':['draft','active','closed']},'closureReview':{'type':'boolean'}},'additionalProperties':False}},
    {'name':'search_work_and_boq','description':'Shared work/subwork definitions, published SOR editions, signed client BOQ revisions or frozen project WBS work copies. Every result is scoped. projectCode filters BOQs/project copies; shared library/SOR are entity-level. Prices are frozen per approved revision, never silently recalculated from a newer master.',
     'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['work','sor','boq','project_work']},'text':{'type':'string'},'projectCode':{'type':'string'}},'required':['kind'],'additionalProperties':False}},
    {'name':'search_contract_securities','description':'Scoped EMD, performance BG and security deposit custody register: INR outstanding exposure, confirmed released/invoked amounts and validity/claim/expected-return dates. Includes pending finance status; no GL or cash balance is inferred.',
     'input_schema':{'type':'object','properties':{'text':{'type':'string'},'projectCode':{'type':'string'}},'additionalProperties':False}},
    {'name':'search_client_contracts','description':'Scoped government tender register and signed client agreements; NIT, authority, bid authority/submission/result, LOA, original completion date and INR contract value. No EMD/BG balances or BOQ yet.',
     'input_schema':{'type':'object','properties':{'text':{'type':'string'},'projectCode':{'type':'string'}},'additionalProperties':False}},
    {
        'name':'free_issue_material',
        'description':'Client free-issue material register for one project (govt-supplied steel / cement issued free by the client department '
                      'against the agreement). Per agreement and material: agreed qty, issue rate, permissible wastage %, penal rate, department '
                      'voucher qty vs received (short receipts), balance to receive, issued to WBS, returned from site, net consumed, returned to '
                      'the department, on hand by QC condition, in transit and unaccounted quantity; plus the latest approved reconciliation '
                      'statement (theoretical requirement, allowable, excess, penal recovery). Client stock carries zero book value. Scoped to the user.',
        'input_schema':{'type':'object','properties':{'projectCode':{'type':'string'},'itemText':{'type':'string','description':'Optional material name or code fragment'}},
                        'required':['projectCode'],'additionalProperties':False},
    },
    {
        'name':'procurement_mis',
        'description':'PR-21 procurement MIS for one project: spend (posted invoices), PO value released, open commitment, invoices in process, '
                      'QC rejections, deliveries overdue, receipts awaiting GRN, shortages (approved demand past need-by not yet sourced), invoice ageing and '
                      'consumption over estimate. Each KPI has its definition, period basis and the report link that reconciles it. Default period is '
                      'the current financial year. Scoped to the user.',
        'input_schema':{'type':'object','properties':{'projectCode':{'type':'string'},'dateFrom':{'type':'string','description':'YYYY-MM-DD'},
                        'dateTo':{'type':'string','description':'YYYY-MM-DD'}},'required':['projectCode'],'additionalProperties':False},
    },
    {
        'name':'material_consumption',
        'description':'PR-20 material consumption & costing for one project: the approved (frozen) WBS × material estimate vs net consumption '
                      '(posted issues − posted returns, at posted valuation; transfers and in-transit stock are never consumption). Per line: '
                      'estimate qty/rate/amount, issued, returned, net, actual cost and average rate, consumption variance ((actual−estimate qty)×estimate rate), '
                      'price variance ((actual rate−estimate rate)×actual qty), usage % and status (within / over / not started / unplanned), plus '
                      'committed vs received vs consumed vs on-hand stock per material. Scoped to the user.',
        'input_schema':{'type':'object','properties':{'projectCode':{'type':'string'},'itemText':{'type':'string','description':'Optional material name or code fragment'},
                        'onlyOver':{'type':'boolean','description':'Only lines over estimate or unplanned'}},'required':['projectCode'],'additionalProperties':False},
    },
    {
        'name':'material_rate_history',
        'description':'PR-19 material rate history in INR per base UOM, kept separate as quoted (after bid opening), ordered (each PO revision) '
                      'and invoiced (posted bills, with variance vs the PO line rate). Gives latest / min / max / weighted average per kind, '
                      'vendor-wise latest rates and recent entries with source documents, currency and FX fixed time. Scoped to the user.',
        'input_schema':{'type':'object','properties':{'itemText':{'type':'string','description':'Material name or code fragment'},'vendorName':{'type':'string'},
                        'dateFrom':{'type':'string','description':'YYYY-MM-DD'}},'required':['itemText'],'additionalProperties':False},
    },
    {
        'name':'material_report',
        'description':'PR-18 material-wise stock movement report in base UOM: opening, purchases (GRN), returns to supplier, transfers in/out '
                      '(kept separate), issues to work, returns from site, adjustments, closing, accepted/quarantine/hold/rejected split, available '
                      'and in-transit quantities per material and site, plus exceptions (QC rejections, transit loss, adjustments, UOM conversion '
                      'changed after receipt). Scoped to the user. Use for "how much cement did SKY buy / issue / have left".',
        'input_schema':{'type':'object','properties':{'itemText':{'type':'string','description':'Material name or code fragment'},'projectCode':{'type':'string'},
                        'dateFrom':{'type':'string','description':'YYYY-MM-DD'},'dateTo':{'type':'string','description':'YYYY-MM-DD'}},'additionalProperties':False},
    },
    {
        'name':'vendor_report',
        'description':'PR-17 vendor-wise procurement report for one legal entity: awarded value, PO value, open PO value, QC accepted/rejected '
                      'quantities per item, posted invoices / net payable, supplier returns and credit awaited/reconciled, and balance before payments. '
                      'Without vendorName lists every vendor with activity. Scoped to the user; values in INR with the PO quotation currency/FX.',
        'input_schema':{'type':'object','properties':{'vendorName':{'type':'string'},'projectCode':{'type':'string'},
                        'dateFrom':{'type':'string','description':'YYYY-MM-DD'},'dateTo':{'type':'string','description':'YYYY-MM-DD'}},'additionalProperties':False},
    },
    {
        'name':'pending_transactions',
        'description':'PR-16 project pending procurement items (unmet demand, sourcing, open PO, receipt, QC hold, invoice pending, unapplied returns, transit) '
                      'with current owner, ageing basis/days and links. Use for "what is pending / overdue on project X". Scoped to the user.',
        'input_schema':{'type':'object','properties':{'projectCode':{'type':'string'},'stage':{'type':'string','enum':['demand','sourcing','po','receipt','qc','invoice','returns','transit']},
                        'overdueOnly':{'type':'boolean'}},'required':['projectCode'],'additionalProperties':False},
    },
    {
        'name':'search_store_records',
        'description':'Read scoped supplier material bills (kind material_bills: invoice no., net payable, match holds), GRN, raw material QC, stock lots, material issues, supplier returns, supplier-credit cases, material transfers, destination receipts, transit investigations and physical gate passes and immutable stock statements. Includes quarantine / accepted / held balances; never posts or approves.',
        'input_schema':{'type':'object','properties':{'kind':{'type':'string','enum':['receipts','quality','stock','issues','supplier_returns','supplier_credits','transfers','transfer_receipts','transfer_discrepancies','gate_passes','stock_statements','material_bills']},'text':{'type':'string'}},'required':['kind'],'additionalProperties':False},
    },
    {
        "name": "list_my_approvals",
        "description": "List documents currently waiting for the signed-in user's approval decision "
                       "(document number, stage, submitted by, due time). Use for 'what do I need to approve'.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "search_material_requests",
        "description": "Search material requests the user is allowed to see. Optional filters: status, "
                       "project code (e.g. SKY, MET, GRN), free text matched against item names/purpose. "
                       "Returns up to `limit` newest first.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": MR_STATUSES},
                "project_code": {"type": "string"},
                "text": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_material_request",
        "description": "Full detail of one material request by its document number (e.g. MR/APC/2026-27/00001): "
                       "status, project, site, need-by date, lines (item, qty, unit, WBS) and approval history.",
        "input_schema": {
            "type": "object",
            "properties": {"document_no": {"type": "string"}},
            "required": ["document_no"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_vendors",
        "description": "Search the vendor database the user may see: by text (name, GSTIN, PAN, city, scope), status "
                       "(draft, in_review, returned, active, blocked, rejected) or type (supplier, contractor, service, "
                       "transporter, equipment). Returns name, number, status, award eligibility, contact and link.",
        "input_schema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "status": {"type": "string", "enum": ["draft", "in_review", "returned", "active", "blocked", "rejected"]},
                "vendor_type": {"type": "string", "enum": ["supplier", "contractor", "service", "transporter", "equipment"]},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "search_rfqs",
        "description": "List RFQs the user may see with status, deadline, invited and received bid counts, and the award "
                       "(PR-04: status, value, vendors). Normalised landed rates are returned only after the bids are "
                       "opened (sealed bidding).",
        "input_schema": {"type": "object", "properties": {
            "status": {"type": "string", "enum": ["draft", "published", "opened", "awarded", "cancelled"]},
            "text": {"type": "string"}}, "additionalProperties": False},
    },
    {
        "name": "search_purchase_orders",
        "description": "List purchase orders (PR-05) the user may see: number, revision, status, vendor, order value, "
                       "next delivery date, outstanding quantity and whether the vendor acknowledged it.",
        "input_schema": {"type": "object", "properties": {
            "status": {"type": "string", "enum": ["draft", "in_review", "returned", "released", "amending", "cancelled"]},
            "text": {"type": "string", "description": "PO number, vendor or item"}}, "additionalProperties": False},
    },
    {
        "name": "list_my_projects",
        "description": "Companies, projects and sites the user is assigned to (what they can pick in the switcher).",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]
TOOLS = CONTRACT_TOOLS + TOOLS


def _mr_q(authz: Authz) -> Q:
    return authz.scope_q("material_request", "view")


def _mr_row(m):
    return {"documentNo": m.document_no or "(draft, not numbered yet)", "status": m.status,
            "project": f"{m.project.code} {m.project.name}", "site": m.site.name if m.site_id else "",
            "needBy": str(m.need_by), "purpose": m.purpose,
            "items": [f"{l.item.name} {l.qty.normalize():f} {l.uom.code}" for l in m.lines.all()],
            "link": f"/procurement/material-requests/{m.pk}"}


def run(user, name: str, args: dict):
    if name in C.DISPATCH:  # AI-03 contract tools: only the schema's keys are passed through
        spec = next(t for t in CONTRACT_TOOLS if t['name'] == name)['input_schema']
        args = {k: v for k, v in (args or {}).items() if k in spec['properties']}
        missing = [k for k in spec.get('required', []) if k not in args]
        if missing: return {'error': 'INVALID_ARGS', 'missing': missing}
        return C.DISPATCH[name](user, **args)
    if name == 'project_schedule':
        from datetime import timedelta
        from core.models import Project
        from core.services import business_date
        from projects import schedule as sch, dpr as dprs
        from projects.models import Schedule
        authz=Authz(user)
        p=Project.objects.filter(org=user.org,code__iexact=str(args.get('projectCode',''))[:30]).first()
        if not p or not authz.check('schedule','view',entity_id=p.entity_id,project_id=p.pk).allowed:return {'error':'No such project in your scope'}
        cur,base=sch.current(p),sch.baseline(p)
        out={'project':p.code,'baselineFinish':str(base.finish_date) if base else None,'currentFinish':str(cur.finish_date) if cur else None,
             'openRevision':(lambda o:o.document_no if o else None)(Schedule.objects.filter(project=p,status__in=sch.OPEN).first()),'link':'/projects/gantt'}
        if cur:
            g=sch.gantt(cur)
            out['criticalPath']=[r['key'] for r in g['rows'] if r['critical']]
            out['late']=[{'key':r['key'],'name':r['name'],'baselineFinish':r['baselineFinish'],'forecastFinish':str(r['finish'])} for r in g['rows'] if r['late']][:20]
            out['progress']=[{'key':r['key'],'percent':r['percent'],'actualStart':str(r['actualStart']) if r['actualStart'] else None,'actualFinish':str(r['actualFinish']) if r['actualFinish'] else None} for r in g['rows'] if r['actualStart']][:30]
        if authz.check('dpr','view',entity_id=p.entity_id,project_id=p.pk).allowed:
            to=business_date();out['dprLast30Days']=dprs.summary(p,to-timedelta(days=30),to)
        return out
    if name == 'search_quality':
        from django.utils import timezone
        from quality.models import Inspection
        from bridge_quality.models import QualityRecord
        from snags.models import Snag
        authz=Authz(user);kind=args['kind']
        model,res,path={'inspections':(Inspection,'qc_inspection','/quality/checklists/'),'bridge_qa':(QualityRecord,'bridge_quality_record','/quality/bridge-records/'),'snags':(Snag,'quality_snag','/quality/snags/')}[kind]
        qs=model.objects.filter(org=user.org).filter(authz.scope_q(res,'view')).select_related('project')
        if args.get('projectCode'):qs=qs.filter(project__code__iexact=str(args['projectCode'])[:30])
        if args.get('status'):qs=qs.filter(status=str(args['status'])[:30])
        if args.get('text'):
            t=str(args['text'])[:200];from django.db.models import Q
            qs=qs.filter(Q(document_no__icontains=t)|Q(location__icontains=t)|(Q(summary__icontains=t) if kind=='snags' else Q(title__icontains=t) if kind=='bridge_qa' else Q(activity_key__icontains=t)))
        if kind=='snags' and args.get('overdueOnly'):qs=qs.filter(due_at__lt=timezone.now()).exclude(status__in=['closed','waived','cancelled','draft'])
        out=[]
        for o in qs.order_by('-created_at')[:30]:
            row={'documentNo':o.document_no,'project':o.project.code if o.project_id else None,'status':o.status,'location':o.location,'link':path+str(o.pk)}
            if kind=='snags':row.update(summary=o.summary,severity=o.severity,blocking=o.blocking,assignee=(o.assignee.get_full_name() or o.assignee.username) if o.assignee_id else None,dueAt=o.due_at.isoformat() if o.due_at else None)
            elif kind=='bridge_qa':row.update(kind=o.kind,title=o.title,reference=o.reference)
            else:row.update(activity=o.activity_key,inspectedOn=str(o.inspected_on),revision=o.revision)
            out.append(row)
        return out
    if name == 'search_sales':
        from django.db.models import Q
        from sales.models import SalesOrder, ClientMeasurement, RaBill, ClientCertificate, ClientReceipt
        from sales import services as ssvc
        authz=Authz(user);kind=args['kind']
        model,res,path={'orders':(SalesOrder,'sales_order','/sales/orders/'),'measurements':(ClientMeasurement,'client_measurement','/sales/measurements/'),'bills':(RaBill,'ra_bill','/sales/running-bills/'),
                         'certificates':(ClientCertificate,'client_certificate','/sales/certified/'),'receipts':(ClientReceipt,'client_receipt','/sales/collections/')}[kind]
        qs=model.objects.filter(org=user.org).filter(authz.scope_q(res,'view')).select_related('project','agreement')
        if args.get('projectCode'):qs=qs.filter(project__code__iexact=str(args['projectCode'])[:30])
        if args.get('status'):qs=qs.filter(status=str(args['status'])[:30])
        if args.get('text'):
            t=str(args['text'])[:200];q=Q(document_no__icontains=t)|Q(agreement__agreement_no__icontains=t)
            q|={'orders':Q(client_name__icontains=t),'measurements':Q(location__icontains=t)|Q(joint_ref__icontains=t),'bills':Q(order__client_name__icontains=t),'certificates':Q(cert_no__icontains=t),'receipts':Q(bank_ref__icontains=t)|Q(payer__icontains=t)}[kind]
            qs=qs.filter(q)
        if kind=='certificates' and args.get('outstandingOnly'):qs=qs.filter(status='approved')
        out=[]
        for o in qs.order_by('-created_at')[:40]:
            row={'documentNo':o.document_no,'project':o.project.code,'agreement':o.agreement.agreement_no,'status':o.status,'link':path+str(o.pk)}
            if kind=='orders':row.update(client=o.client_name,revision=o.revision,billingModel=o.billing_model,orderValueINR=str(o.total))
            elif kind=='measurements':row.update(location=o.location,chainage=o.chainage,qty=str(o.qty),jointRef=o.joint_ref,measuredOn=str(o.measured_on))
            elif kind=='bills':row.update(raNo=o.ra_no,revision=o.revision,billKind=o.kind,billDate=str(o.bill_date),workValueINR=str(o.gross),netReceivableINR=str(o.net_receivable))
            elif kind=='certificates':
                out_amt=ssvc.outstanding(o)
                if args.get('outstandingOnly') and out_amt<=0:continue
                row.update(clientCertNo=o.cert_no,certDate=str(o.cert_date),netCertifiedINR=str(o.net_certified),withheldINR=str(o.withheld_gross),outstandingINR=str(out_amt),dueDate=str(o.due_date or ''))
            else:row.update(receivedOn=str(o.received_on),amountINR=str(o.amount),mode=o.mode,bankRef=o.bank_ref,onAccountINR=str(o.on_account),reconciled=bool(o.reconciled_on))
            out.append(row)
        return out[:30]
    if name == 'search_labour':
        from django.db.models import Q
        from labour.models import LabourWorker, LabourTrade, LabourRate, AttendanceSheet, WageRun, PaymentBatch
        from labour import services as lsvc
        authz=Authz(user);kind=args['kind']
        model,res,path={'workers':(LabourWorker,'labour_worker','/labour/master/'),'types':(LabourTrade,'labour_trade','/labour/types/'),'rates':(LabourRate,'labour_rate','/labour/rates/'),
                         'attendance':(AttendanceSheet,'labour_attendance','/labour/attendance/'),'wages':(WageRun,'labour_wage','/labour/wages/'),'payments':(PaymentBatch,'labour_payment','/labour/payments/')}[kind]
        qs=model.objects.filter(org=user.org).filter(authz.scope_q(res,'view')).select_related('project')
        if args.get('projectCode'):qs=qs.filter(project__code__iexact=str(args['projectCode'])[:30])
        if args.get('status'):qs=qs.filter(status=str(args['status'])[:30])
        if args.get('text'):
            t=str(args['text'])[:200];q=Q(document_no__icontains=t)
            q|={'workers':Q(name__icontains=t)|Q(bocw_reg_no__icontains=t),'types':Q(code__icontains=t)|Q(name__icontains=t),'rates':Q(trade__code__icontains=t)|Q(contractor__legal_name__icontains=t),
                'attendance':Q(contractor__legal_name__icontains=t)|Q(work_area__icontains=t),'wages':Q(contractor__legal_name__icontains=t),'payments':Q(run__document_no__icontains=t)}[kind]
            qs=qs.filter(q)
        if kind=='wages' and args.get('exceptionsOnly'):qs=qs.filter(blocked_lines__gt=0)
        out=[]
        for o in qs.order_by('-created_at')[:60]:
            row={'documentNo':o.document_no,'project':o.project.code if o.project_id else None,'status':o.status,'link':path+str(o.pk)}
            if kind=='workers':
                fl=lsvc.compliance_flags(o)
                if args.get('complianceOnly') and (o.status!='active' or not fl):continue
                row.update(name=o.name,idMasked='XXXX'+o.id_last4,trade=o.trade.code,contractor=o.contractor.legal_name if o.contractor_id else 'Departmental',site=o.site.code if o.site_id else None,
                           bocwRegNo=o.bocw_reg_no,bocwValidTo=str(o.bocw_valid_to or ''),inductionValidTo=str(o.induction_valid_to or ''),flags=fl)
            elif kind=='types':row.update(code=o.code,name=o.name,category=o.category,wageUnit=o.wage_unit)
            elif kind=='rates':row.update(trade=o.trade.code,scope=lsvc.PRECEDENCE_LABEL[o.precedence],contractor=o.contractor.legal_name if o.contractor_id else None,rateINR=str(o.rate),unit=o.unit,validFrom=str(o.valid_from),validTo=str(o.valid_to or ''),version=o.rate_version)
            elif kind=='attendance':row.update(date=str(o.work_date),shift=o.shift,site=o.site.code if o.site_id else None,contractor=o.contractor.legal_name if o.contractor_id else 'Departmental',**{k:v for k,v in lsvc.sheet_totals(o).items() if k in ('named','crew','headcount','hours','otHours')})
            elif kind=='wages':row.update(period=f'{o.period_from} → {o.period_to}',contractor=o.contractor.legal_name if o.contractor_id else 'Departmental',responsibility=o.responsibility,grossINR=str(o.gross),netINR=str(o.net),blockedLines=o.blocked_lines)
            else:row.update(run=o.run.document_no,mode=o.mode,payDate=str(o.pay_date),totalINR=str(o.total),paidINR=str(o.paid_total))
            out.append(row)
            if len(out)>=30:break
        return out
    if name == 'search_assets':
        from django.db.models import Q
        from assets.models import Asset, AssetIssue, MaintenanceJob, DepreciationRun, AssetDisposal, AssetVerification
        from assets import services as asvc
        authz=Authz(user);kind=args['kind']
        model,res,path={'register':(Asset,'asset','/assets/register/'),'issues':(AssetIssue,'asset_issue','/assets/issue/'),'maintenance':(MaintenanceJob,'asset_maintenance','/assets/maintenance/'),
                         'depreciation':(DepreciationRun,'asset_depreciation','/assets/depreciation/'),'disposals':(AssetDisposal,'asset_disposal','/assets/disposal/'),'verifications':(AssetVerification,'asset_verification','/assets/verification/')}[kind]
        qs=model.objects.filter(org=user.org).filter(authz.scope_q(res,'view')).select_related('project')
        if args.get('projectCode'):qs=qs.filter(project__code__iexact=str(args['projectCode'])[:30])
        if args.get('status'):qs=qs.filter(status=str(args['status'])[:30])
        if kind=='register':
            qs=qs.exclude(status='cancelled')
            if args.get('availability'):qs=qs.filter(availability=str(args['availability'])[:20])
            if args.get('dueOnly'):qs=asvc.due_list(qs=qs)|qs.filter(issues__status='issued',issues__due_return__lt=asvc.business_date())
        if args.get('text'):
            t=str(args['text'])[:200];q=Q(document_no__icontains=t)
            if kind=='register':q|=Q(tag__icontains=t)|Q(name__icontains=t)|Q(serial_no__icontains=t)|Q(make__icontains=t)
            elif kind in ('issues','maintenance','disposals'):q|=Q(asset__tag__icontains=t)|Q(asset__name__icontains=t)
            qs=qs.filter(q)
        out=[]
        for o in qs.distinct().order_by('-created_at')[:60]:
            row={'documentNo':o.document_no,'project':o.project.code if o.project_id else 'Head office','status':o.status,'link':path+str(o.pk)}
            if kind=='register':
                c=asvc.open_custody(o)
                row.update(tag=o.tag,name=o.name,category=o.category,availability=o.availability,holder=c.recipient_name if c else None,dueReturn=str(c.due_return or '') if c else None,
                           costINR=str(o.cost),accumulatedINR=str(o.accumulated),bookValueINR=str(o.book_value),calibrationValidTo=str(o.calibration_valid_to or ''),lastVerifiedOn=str(o.last_verified_on or ''),flags=asvc.flags(o))
            elif kind=='issues':row.update(asset=o.asset.tag,recipient=o.recipient_name,issueDate=str(o.issue_date),dueReturn=str(o.due_return or ''),returnedOn=str(o.returned_on or ''),conditionIn=o.condition_in,exceptions=asvc.issue_exceptions(o))
            elif kind=='maintenance':row.update(asset=o.asset.tag,kind=o.kind,task=o.task,stage=o.stage,priority=o.priority,blocksIssue=o.blocks_issue,dueDate=str(o.due_date or ''),totalCostINR=str(o.total_cost))
            elif kind=='depreciation':row.update(period=f'{o.period_start} → {o.period_end}',totalINR=str(o.total),assets=o.lines.count())
            elif kind=='verifications':row.update(asOf=str(o.as_of),team=o.team,**asvc.verification_summary(o))
            else:row.update(asset=o.asset.tag,type=o.disposal_type,effectiveDate=str(o.effective_date),proceedsINR=str(o.value),bookValueINR=str(o.book_value_at),gainLossINR=str(o.gain_loss))
            out.append(row)
            if len(out)>=30:break
        return out
    if name == 'search_plant':
        from datetime import timedelta
        from django.db.models import Q
        from plant.models import Machine, MachineBooking, MachineLog, MachineDowntime, FuelIssue, RepairJob, ServiceRecord, MachineWorkOrder
        from plant import services as psvc
        authz=Authz(user);kind=args['kind']
        model,res,path={'machines':(Machine,'machine','/plant/machines/'),'bookings':(MachineBooking,'machine_booking','/plant/schedule/'),'logs':(MachineLog,'machine_log','/plant/fuel/'),
                         'downtime':(MachineDowntime,'machine_downtime','/plant/downtime/'),'fuel':(FuelIssue,'machine_fuel','/plant/fuel-issue/'),'repairs':(RepairJob,'machine_repair','/plant/repairs/'),
                         'services':(ServiceRecord,'machine_service','/plant/servicing/'),'work_orders':(MachineWorkOrder,'machine_work_order','/plant/work-orders/')}[kind]
        qs=model.objects.filter(org=user.org).filter(authz.scope_q(res,'view')).select_related('project')
        if kind!='machines':qs=qs.select_related('machine')
        if args.get('projectCode'):qs=qs.filter(project__code__iexact=str(args['projectCode'])[:30])
        if args.get('status'):qs=qs.filter(status=str(args['status'])[:30])
        if kind=='machines':
            qs=qs.exclude(status='cancelled').select_related('vendor')
            if args.get('availability'):qs=qs.filter(availability=str(args['availability'])[:20])
        if args.get('text'):
            t=str(args['text'])[:200];q=Q(document_no__icontains=t)
            if kind=='machines':q|=Q(code__icontains=t)|Q(name__icontains=t)|Q(registration_no__icontains=t)|Q(make__icontains=t)|Q(category__icontains=t)
            else:q|=Q(machine__code__icontains=t)|Q(machine__name__icontains=t)
            qs=qs.filter(q)
        out=[];due=bool(args.get('dueOnly')) and kind=='machines'
        for o in qs.distinct().order_by('-created_at')[:300 if due else 60]:
            row={'documentNo':o.document_no,'project':o.project.code if o.project_id else 'Head office','status':o.status,'link':path+str(o.pk)}
            if kind=='machines':
                f=psvc.flags(o)
                if due and not [x for x in f if x!='no_spec']:continue
                st=psvc.service_state(o)
                row.update(code=o.code,name=o.name,category=o.category,ownership=o.ownership,vendor=o.vendor.legal_name if o.vendor_id else None,agreement=o.agreement_ref or None,
                           hireValidTo=str(o.rental_to or ''),availability=o.availability,meter=f'{psvc.mtr(o.current_meter)} {o.meter_unit}',loadTestValidTo=str(o.load_test_valid_to or ''),
                           fitnessValidTo=str(o.fitness_valid_to or ''),insuranceValidTo=str(o.insurance_valid_to or ''),nextServiceMeter=st['nextMeter'],nextServiceOn=str(st['nextOn'] or ''),flags=f)
            else:
                row['machine']=o.machine.code
                if kind=='bookings':row.update(activity=o.activity,startAt=o.start_at.isoformat(),endAt=o.end_at.isoformat(),operator=o.operator_name or None,outsideHire=o.outside_rental)
                elif kind=='logs':row.update(date=str(o.log_date),meter=f'{psvc.mtr(o.start_meter)} → {psvc.mtr(o.end_meter)} {o.meter_unit}',hours=str(o.hours),fuelLitres=str(o.fuel_litres),
                                            efficiency=str(o.efficiency) if o.efficiency is not None else None,norm=str(o.norm) if o.norm is not None else None,flags=o.flags)
                elif kind=='downtime':row.update(fault=o.fault,cause=o.cause,severity=o.severity,startAt=o.start_at.isoformat(),endAt=o.end_at.isoformat() if o.end_at else None,
                                                hours=str(psvc.hours_between(o.start_at,o.end_at)) if o.end_at else None,actionTaken=o.action_taken or None)
                elif kind=='fuel':row.update(date=str(o.issue_date),litres=str(o.qty),amountINR=str(o.amount),item=o.lot.item.name if o.lot_id else None)
                elif kind=='repairs':row.update(fault=o.fault,readiness=o.readiness or None,**{k+'INR':v for k,v in psvc.repair_totals(o).items()})
                elif kind=='services':row.update(serviceType=o.service_type,dueBasis=o.due_basis,dueMeter=psvc.mtr(o.due_meter) if o.due_meter is not None else None,dueOn=str(o.due_on or ''),
                                                doneOn=str(o.done_on or ''),meterAtService=psvc.mtr(o.meter_at_service) if o.meter_at_service is not None else None,
                                                nextMeter=psvc.mtr(o.next_meter) if o.next_meter is not None else None,nextOn=str(o.next_on or ''))
                else:row.update(jobType=o.job_type,activity=o.activity,plannedStart=o.planned_start.isoformat(),plannedEnd=o.planned_end.isoformat(),rateINR=str(o.rate),rateBasis=o.rate_basis,
                                estQty=str(o.est_qty),actualQty=str(o.actual_qty) if o.actual_qty is not None else None,costINR=str(o.cost),costPosted=bool(o.cost_event_key))
            out.append(row)
            if len(out)>=30:break
        if kind=='machines' and args.get('fuelReconcile'):
            end=psvc.business_date();ms=[m for m in qs.filter(status='active')[:100]]
            return {'machines':out,'fuelReconcile':{'from':str(end-timedelta(days=30)),'to':str(end),'rows':psvc.fuel_reconcile(ms,end-timedelta(days=30),end)}}
        return out
    if name == 'search_hr':
        from django.db.models import Q
        from hr import access as hacc, services as hsvc
        from hr.models import Employee, EmployeeChange, Separation, Transfer, EmployeeDocument, Vacancy, Candidate, DOC_TYPES
        authz=Authz(user);kind=args['kind']
        model,res,path={'employees':(Employee,'employee','/hr/employees/'),'changes':(EmployeeChange,'employee_change','/hr/changes/'),'exits':(Separation,'employee_separation','/hr/exits/'),
                         'transfers':(Transfer,'employee_transfer','/hr/transfers/'),'documents':(EmployeeDocument,'employee_document','/hr/documents/'),
                         'vacancies':(Vacancy,'vacancy','/hr/vacancies/'),'candidates':(Candidate,'candidate','/hr/candidates/')}[kind]
        qs=model.objects.filter(org=user.org).filter(hacc.visible_q(authz,res,'view')).select_related('project').distinct()
        if kind=='employees':qs=qs.filter(hacc.employee_q(authz))
        if kind=='employees' and args.get('me'):qs=qs.filter(user=user)
        if args.get('projectCode'):qs=qs.filter(project__code__iexact=str(args['projectCode'])[:30])
        if args.get('status'):qs=qs.filter(status=str(args['status'])[:30])
        else:qs=qs.exclude(status__in=['cancelled'])
        if args.get('department') and kind in ('employees','vacancies'):qs=qs.filter(department=str(args['department'])[:30])
        if kind=='documents':
            qs=qs.exclude(status='superseded')
            if args.get('expiringOnly'):qs=hsvc.expiring_documents(qs)
        if args.get('text'):
            t=str(args['text'])[:200];q=Q(document_no__icontains=t)
            if kind=='employees':q|=Q(code__icontains=t)|Q(first_name__icontains=t)|Q(last_name__icontains=t)|Q(designation__icontains=t)
            elif kind=='vacancies':q|=Q(title__icontains=t)|Q(designation__icontains=t)
            elif kind=='candidates':q|=Q(first_name__icontains=t)|Q(last_name__icontains=t)|Q(skills__icontains=t)|Q(current_company__icontains=t)
            else:q|=Q(employee__code__icontains=t)|Q(employee__first_name__icontains=t)|Q(employee__last_name__icontains=t)
            qs=qs.filter(q)
        out=[]
        for o in qs.order_by('-created_at')[:60]:
            row={'documentNo':o.document_no,'project':o.project.code if o.project_id else 'Head office','status':o.status,'link':path+str(o.pk)}
            if kind=='employees':
                sec=hacc.sections(authz,o)
                row.update(code=o.code,name=o.name,designation=o.designation,department=o.department,reportsTo=o.supervisor.name if o.supervisor_id else None,self=hacc.is_self(authz,o))
                if hacc.is_self(authz,o) or hacc.is_hr_for(authz,o):row.update(grade=o.grade,employmentType=o.employment_type,joined=str(o.date_of_joining),lastWorkingDay=str(o.exit_date or ''))
                if sec['pay']:row.update(grossMonthlyINR=hsvc.s(o.gross_monthly),ctcAnnualINR=hsvc.s(o.ctc_annual),pf=o.pf_applicable,esi=o.esi_applicable)
            elif kind=='vacancies':row.update(title=o.title,designation=o.designation,positions=o.positions,filled=hsvc.filled(o),neededBy=str(o.required_by or ''))
            elif kind=='candidates':row.update(name=o.name,stage=o.stage,experienceYears=str(o.experience_years),vacancy=o.vacancy.title if o.vacancy_id else None,
                                              currentCompany=o.current_company or None,offerApproved=o.status=='approved')
            else:
                row.update(employee=f'{o.employee.code} · {o.employee.name}',effectiveDate=str(o.effective_date or ''))
                if kind=='changes':row.update(kind=o.kind,fields=list(o.changes),applied=bool(o.applied_at))
                elif kind=='exits':row.update(exitType=o.exit_type,noticeShortfallDays=o.notice_shortfall_days,completed=bool(o.applied_at))
                elif kind=='transfers':row.update(toProject=o.to_project.code if o.to_project_id else 'Head office',toDepartment=o.to_department,applied=bool(o.applied_at),retainOldAccess=o.retain_old_access)
                else:row.update(docType=DOC_TYPES.get(o.doc_type,(o.doc_type,))[0],siteLicence=DOC_TYPES.get(o.doc_type,(0,0,0,False))[3],revision=o.revision,validTo=str(o.valid_to or ''),validity=hsvc.doc_state(o))
            out.append(row)
            if len(out)>=30:break
        return out
    if name == 'search_hr_time':
        from datetime import date as _date, datetime as _dt
        from hr import access as hacc, time_services as tsv
        from hr.models import Employee, AttendanceDay, Regularization, LeaveRequest, OvertimeClaim, AttendancePeriod, LeaveType
        authz=Authz(user);kind=args['kind']
        def emp_of():
            if args.get('me') or not args.get('employeeCode'):return tsv.my_employee(user) if args.get('me') or kind=='balances' else None
            e=Employee.objects.filter(org=user.org,code__iexact=str(args['employeeCode'])[:30]).first()
            return e if e and (e.user_id==user.pk or authz.check('leave_request' if kind=='balances' else 'attendance','list',entity_id=e.entity_id,project_id=e.project_id,site_id=e.site_id).allowed) else None
        if kind=='balances':
            e=emp_of()
            if not e:return {'error':'No employee in your scope (or your login is not linked to an employee record).'}
            return {'employee':f'{e.code} · {e.name}','balances':[{k:b[k] for k in ('code','name','credited','used','reserved','lapsed','available','nextExpiry')} for b in tsv.balances(e)],'link':f'/hr/leave-balances?employee={e.pk}'}
        res={'attendance':'attendance','regularizations':'attendance_regularization','leaves':'leave_request','overtime':'overtime','freezes':'attendance_period'}[kind]
        model={'attendance':AttendanceDay,'regularizations':Regularization,'leaves':LeaveRequest,'overtime':OvertimeClaim,'freezes':AttendancePeriod}[kind]
        qs=model.objects.filter(org=user.org).filter(hacc.visible_q(authz,res,'view')).distinct()
        e=emp_of() if (args.get('me') or args.get('employeeCode')) else None
        if (args.get('me') or args.get('employeeCode')) and not e:return []
        if e and kind!='freezes':qs=qs.filter(employee=e)
        if args.get('projectCode') and kind!='freezes':qs=qs.filter(project__code__iexact=str(args['projectCode'])[:30])
        if args.get('status'):qs=qs.filter(status=str(args['status'])[:30])
        try:
            d=_date.fromisoformat(args['date']) if args.get('date') else None
            m=_dt.strptime(args['month'],'%Y-%m').date() if args.get('month') else None
        except ValueError:return {'error':'Use date YYYY-MM-DD and month YYYY-MM'}
        field={'attendance':'date','regularizations':'date','overtime':'work_date','leaves':'from_date','freezes':'period_start'}[kind]
        if d:qs=qs.filter(from_date__lte=d,to_date__gte=d) if kind=='leaves' else qs.filter(**{field:d})
        if m:
            a,b=tsv.month_bounds(m);qs=qs.filter(from_date__lte=b,to_date__gte=a) if kind=='leaves' else qs.filter(**{f'{field}__range':(a,b)})
        if kind=='attendance' and args.get('exceptionsOnly'):qs=qs.exclude(exceptions=[])
        out=[]
        for o in qs.order_by(f'-{field}')[:40]:
            if kind=='attendance':
                out.append({'employee':f'{o.employee.code} · {o.employee.name}','date':str(o.date),'status':o.status,'code':tsv.day_code(o),'project':o.project.code if o.project_id else 'Head office',
                            'firstIn':tsv.local(o.first_in).strftime('%H:%M') if o.first_in else None,'lastOut':tsv.local(o.last_out).strftime('%H:%M') if o.last_out else None,
                            'workedMinutes':o.worked_minutes,'beyondShiftMinutes':o.extra_minutes,'exceptions':o.exceptions,'leave':o.leave_code or None,'frozen':bool(o.period_id),'link':f'/hr/attendance/{o.pk}'})
            elif kind=='freezes':
                out.append({'documentNo':o.document_no,'month':f'{o.period_start:%b %Y}','status':o.status,'locked':bool(o.locked_at),'totals':o.totals,'link':f'/hr/attendance-periods/{o.pk}'})
            else:
                row={'documentNo':o.document_no,'employee':f'{o.employee.code} · {o.employee.name}','status':o.status}
                if kind=='regularizations':row.update(date=str(o.date),kind=o.kind,inTime=str(o.in_time or ''),outTime=str(o.out_time or ''),reason=o.reason,link=f'/hr/regularizations/{o.pk}')
                elif kind=='leaves':row.update(type=o.leave_type.code,fromDate=str(o.from_date),toDate=str(o.to_date),days=str(o.units),lopDays=str(o.lop_units),advanceDays=str(o.shortfall),hours=str(o.hours or ''),link=f'/hr/leaves/{o.pk}')
                else:row.update(workDate=str(o.work_date),eligibleMinutes=o.eligible_minutes,compensation=o.compensation,paidMinutes=o.pay_minutes,rate=str(o.rate_multiplier),compOffDays=str(o.credit_units),compOffExpires=str(o.credit_expires or ''),link=f'/hr/overtime/{o.pk}')
                out.append(row)
        return out
    if name == 'search_hr_payroll':
        from datetime import datetime as _dt
        from django.db.models import Q
        from hr import access as hacc, payroll_services as psv
        from hr.models import PayrollRun, PayrollLine, EmployeeLoan, PayrollConfig
        authz=Authz(user);kind=args['kind']
        try:m=_dt.strptime(args['month'],'%Y-%m').date() if args.get('month') else None
        except ValueError:return {'error':'Use month YYYY-MM'}
        code=str(args.get('employeeCode') or '')[:30]
        if kind=='payslips':
            runs=PayrollRun.objects.filter(org=user.org).filter(authz.scope_q('payroll_run','view'))
            qs=PayrollLine.objects.filter(run__org=user.org,run__status='published').exclude(status='hold').filter(Q(run__in=runs)|Q(employee__user=user)).select_related('employee','run')
            if args.get('me'):qs=qs.filter(employee__user=user)
            if code:qs=qs.filter(employee__code__iexact=code)
            if m:qs=qs.filter(run__period_start=m.replace(day=1))
            return [{'month':f'{L.run.period_start:%b %Y}','slipNo':L.slip_no,'kind':L.run.kind,'employee':f'{L.employee.code} · {L.employee.name}','paidDays':str(L.paid_days),'lopDays':str(L.lop_days),
                     'grossINR':psv.s2(L.gross),'deductionsINR':psv.s2(L.total_deductions),'netINR':psv.s2(L.net),'earnings':[{x['label']:x['amount']} for x in L.earnings],
                     'deductions':[{x['label']:x['amount']} for x in L.deductions],'link':f'/hr/payslips/{L.pk}'} for L in qs.order_by('-run__period_start','employee__code')[:30]]
        res={'runs':'payroll_run','loans':'employee_loan','rules':'payroll_config'}[kind]
        model={'runs':PayrollRun,'loans':EmployeeLoan,'rules':PayrollConfig}[kind]
        qs=model.objects.filter(org=user.org).filter(hacc.visible_q(authz,res,'view')).distinct()
        if args.get('status'):qs=qs.filter(status=str(args['status'])[:30])
        if kind=='runs':
            if m:qs=qs.filter(period_start=m.replace(day=1))
            return [{'documentNo':r.document_no,'month':f'{r.period_start:%b %Y}','kind':r.kind,'status':r.status,'totals':r.totals,'postedAt':r.posted_at.isoformat() if r.posted_at else None,
                     'publishedAt':r.published_at.isoformat() if r.published_at else None,'link':f'/hr/payroll/{r.pk}'} for r in qs.order_by('-period_start','-created_at')[:24]]
        if kind=='loans':
            if args.get('me'):qs=qs.filter(employee__user=user)
            if code:qs=qs.filter(employee__code__iexact=code)
            return [{'documentNo':l.document_no,'employee':f'{l.employee.code} · {l.employee.name}','type':l.kind,'amountINR':psv.s2(l.principal),'emiINR':psv.s2(l.emi),'instalments':l.installments,
                     'firstRecovery':f'{l.first_recovery:%b %Y}','outstandingINR':psv.s2(psv.outstanding(l)),'paused':l.paused,'status':l.status,'link':f'/hr/loans/{l.pk}'} for l in qs.select_related('employee').order_by('-created_at')[:30]]
        return [{'documentNo':c.document_no,'effectiveFrom':str(c.effective_date),'status':c.status,**{k:v for k,v in psv.config_snapshot(c).items() if k not in ('id','documentNo')},'link':f'/hr/pf/{c.pk}'}
                for c in qs.order_by('-effective_date')[:10]]
    if name == 'search_hr_benefits':
        from django.db.models import Q
        from hr import access as hacc, benefits_services as bsv
        from hr.models import ExpenseClaim, InsurancePolicy, InsuranceEnrollment, Evaluation
        authz=Authz(user);kind=args['kind'];code=str(args.get('employeeCode') or '')[:30];st=str(args.get('status') or '')[:30]
        if kind=='claims':
            qs=ExpenseClaim.objects.filter(org=user.org).filter(hacc.visible_q(authz,'expense_claim','view')).distinct().exclude(status='cancelled').select_related('employee')
            if args.get('me'):qs=qs.filter(employee__user=user)
            if code:qs=qs.filter(employee__code__iexact=code)
            if st:qs=qs.filter(status=st)
            return [{'documentNo':c.document_no,'employee':f'{c.employee.code} · {c.employee.name}','type':c.kind,'purpose':c.purpose[:120],'trip':f'{c.trip_from} → {c.trip_to}' if c.kind=='travel' else '',
                     'from':str(c.start_date),'to':str(c.end_date),'claimedINR':bsv.s2(c.claimed_total),'approvedINR':bsv.s2(c.approved_total),'channel':c.channel,'status':c.status,
                     'settlementRef':c.settlement_ref,'duplicates':c.lines.exclude(duplicate_of='').count(),'exceptions':c.lines.exclude(exception_reason='').count(),'link':f'/hr/claims/{c.pk}'}
                    for c in qs.order_by('-created_at')[:30]]
        if kind=='insurance':
            if args.get('me'):
                return [{'policyNo':e.policy.policy_no,'type':e.policy.kind,'insurer':e.policy.insurer,'tpa':e.policy.tpa,'coverage':f'{e.policy.coverage_start} → {e.policy.coverage_end}',
                         'sumInsuredINR':bsv.s2(e.sum_insured),'memberId':e.member_id,'dependantsCovered':len(e.dependants),'link':'/hr/my-cover'}
                        for e in InsuranceEnrollment.objects.filter(employee__user=user,status='enrolled',policy__status='approved').select_related('policy')]
            qs=InsurancePolicy.objects.filter(org=user.org).filter(hacc.visible_q(authz,'insurance_policy','view')).distinct().exclude(status='cancelled')
            if st:qs=qs.filter(status=st)
            from core.services import business_date as _bd
            t=_bd();out=[]
            for p in qs.order_by('-coverage_end')[:30]:
                en=p.enrollments.filter(status='enrolled')
                out.append({'documentNo':p.document_no,'type':p.kind,'insurer':p.insurer,'policyNo':p.policy_no,'coverage':f'{p.coverage_start} → {p.coverage_end}',
                            'state':'expired' if p.coverage_end<t else 'expiring' if (p.coverage_end-t).days<=30 else 'active','status':p.status,'sumInsuredINR':bsv.s2(p.sum_insured),
                            'members':en.count(),'flaggedForReview':en.exclude(review_flag='').count(),'link':f'/hr/insurance/{p.pk}'})
            return out
        hr_e=[g.entity_id for g in authz.grantables if authz.check('review_cycle','approve',entity_id=g.entity_id).allowed]
        qs=Evaluation.objects.filter(cycle__org=user.org).filter(Q(employee__user=user)|Q(reviewer=user)|Q(cycle__entity_id__in=hr_e)).exclude(cycle__status='cancelled').select_related('cycle','employee','reviewer')
        if args.get('me'):qs=qs.filter(employee__user=user)
        if code:qs=qs.filter(employee__code__iexact=code)
        if st:qs=qs.filter(status=st)
        return [{'cycle':e.cycle.name,'employee':f'{e.employee.code} · {e.employee.name}','status':e.status,'reviewer':(e.reviewer.get_full_name() or e.reviewer.username) if e.reviewer else None,
                 'finalRating':str(e.final_rating) if e.final_rating is not None and (e.status=='published' or e.cycle.entity_id in hr_e) else None,
                 'selfDue':str(e.cycle.self_due),'managerDue':str(e.cycle.manager_due),'link':f'/hr/evaluations/{e.pk}'} for e in qs.order_by('-cycle__period_end','employee__code')[:40]]
    if name == 'search_hr_property':
        from django.db.models import Q
        from hr import access as hacc
        from hr.models import TenantCase, TenantAllotment, ParkingAllocation
        authz=Authz(user);kind=args['kind'];st=str(args.get('status') or '')[:30];term=str(args.get('search') or '')[:60].strip()
        if kind=='mis':
            from datetime import datetime as _dt
            from core.models import LegalEntity
            from hr import insights
            try:m=_dt.strptime(args['month'],'%Y-%m').date() if args.get('month') else None
            except ValueError:return {'error':'Use month YYYY-MM'}
            from core.services import business_date as _bd
            m=m or _bd().replace(day=1)
            ent=next((e for e in LegalEntity.objects.filter(org=user.org,is_active=True) if authz.check('hr_mis','view',entity_id=e.pk).allowed),None)
            if not ent:return {'error':'HR MIS is restricted to HR managers and management'}
            d=insights.mis(user,authz,ent,m,m)
            return {'asOf':d['asOf'],'entity':d['entity']['name'],'population':d['population'],'month':d['months'][0],'notes':d['notes'],'link':'/hr/mis'}
        if kind=='tenant_cases':
            qs=TenantCase.objects.filter(org=user.org).filter(hacc.visible_q(authz,'tenant_case','view')).distinct().exclude(status='cancelled').select_related('project')
            if term:qs=qs.filter(Q(document_no__icontains=term)|Q(survey_ref__icontains=term)|Q(origin_structure__icontains=term)|Q(chainage__icontains=term))
            if st:qs=qs.filter(status=st)
            mask=lambda s:(s[:1]+'•'*max(len(s)-2,1)+s[-1:]) if s else ''
            return [{'documentNo':c.document_no,'project':c.project.code if c.project_id else '','surveyRef':c.survey_ref,'headName':c.head_name if hacc.can(authz,'tenant_case','view_pii',c) else mask(c.head_name),
                     'structure':c.origin_structure,'chainage':c.chainage,'usage':c.usage,'occupancy':c.occupancy,'eligibility':c.eligibility,'entitledAreaSqm':str(c.entitled_area),
                     'status':c.status,'milestones':sorted(c.milestones),'link':f'/hr/tenants/{c.pk}'} for c in qs.order_by('-created_at')[:30]]
        if kind=='allotments':
            qs=TenantAllotment.objects.filter(org=user.org).filter(hacc.visible_q(authz,'tenant_allotment','view')).distinct().select_related('case','unit','override_of')
            if st:qs=qs.filter(status=st)
            return [{'documentNo':a.document_no,'case':a.case.document_no,'surveyRef':a.case.survey_ref,'unit':str(a.unit),'kind':a.kind,'status':a.status,
                     'overrideOf':a.override_of.document_no if a.override_of_id else None,'handedOver':a.handed_over_at.isoformat() if a.handed_over_at else None,'link':f'/hr/allotments/{a.pk}'} for a in qs.order_by('-created_at')[:30]]
        qs=ParkingAllocation.objects.filter(org=user.org).filter(hacc.visible_q(authz,'parking_allocation','view')).distinct().exclude(status='cancelled').select_related('bay')
        if term:qs=qs.filter(Q(vehicle_no__icontains=term.replace(' ','').upper())|Q(party_name__icontains=term)|Q(bay__code__icontains=term))
        if st:qs=qs.filter(status=st)
        return [{'documentNo':a.document_no,'bay':a.bay.code,'building':a.bay.building,'party':a.party_name,'vehicleNo':a.vehicle_no,'from':str(a.start_date),'to':str(a.end_date),
                 'status':a.status,'link':f'/hr/parking/{a.pk}'} for a in qs.order_by('-start_date')[:30]]
    if name == 'search_accounts':
        from datetime import date as _d
        from django.db.models import Q
        from core.models import LegalEntity
        from core.services import business_date as _bd
        from accounting import services as asv
        from accounting.models import Voucher, SourceEvent, GlAccount, FiscalPeriod
        authz=Authz(user);kind=args['kind'];st=str(args.get('status') or '')[:30];term=str(args.get('search') or '')[:60].strip()
        res={'trial_balance':'ledger','postings':'ledger','periods':'fiscal_period','journals':'journal','accounts':'gl_account','vendor_payments':'vendor_payment',
             'bank_reco':'bank_reconciliation','pnl':'financial_statement','balance_sheet':'financial_statement','cash_flow':'financial_statement','project_pnl':'financial_statement',
             'expenses':'financial_statement','gst':'tax_working','tds':'tax_working','forecasts':'cash_forecast','tally':'tally_export'}[kind]
        ents=[e for e in LegalEntity.objects.filter(org=user.org,is_active=True).order_by('code') if authz.check(res,'view',entity_id=e.pk).allowed]
        if args.get('entity'):ents=[e for e in ents if e.code.lower()==str(args['entity']).lower()]
        if not ents:return {'error':'No legal entity whose books you may view'}
        e=ents[0]
        if not asv.books_ready(e):return {'entity':e.code,'error':'Books are not set up yet for this entity (Accounts → Chart of accounts → Install).'}
        try:
            end=_d.fromisoformat(args['to']) if args.get('to') else _bd()
            start=_d.fromisoformat(args['from']) if args.get('from') else asv.fy_start(e,end)
        except ValueError:return {'error':'Use dates YYYY-MM-DD'}
        if kind=='trial_balance':
            tb=asv.trial_balance(e,start,end)
            return {'entity':e.code,'from':str(start),'to':str(end),'balanced':tb['balanced'],'totals':tb['totals'],'unpostedModuleEvents':tb['unpostedEvents'],
                    'journalsAwaitingApproval':tb['pendingJournals'],'rows':[{k:r[k] for k in ('code','name','group','closingDr','closingCr','debit','credit')} for r in tb['rows'][:60]],'link':'/accounts/trial-balance'}
        if kind=='journals':
            qs=Voucher.objects.filter(entity=e).exclude(status='cancelled').select_related('reversal_of')
            if st:qs=qs.filter(status=st)
            if term:qs=qs.filter(Q(document_no__icontains=term)|Q(narrative__icontains=term)|Q(source_ref__icontains=term))
            return [{'documentNo':v.document_no,'date':str(v.voucher_date),'kind':v.kind,'status':v.status,'debitINR':str(v.debit_total),'creditINR':str(v.credit_total),
                     'narration':v.narrative[:120],'source':f'{v.source_type} {v.source_ref}'.strip() or None,'reversalOf':v.reversal_of.document_no if v.reversal_of_id else None,
                     'reversedBy':getattr(getattr(v,'reversed_by',None),'document_no',None),'link':f'/accounts/journals/{v.pk}'} for v in qs.order_by('-voucher_date','-created_at')[:30]]
        if kind=='postings':
            qs=SourceEvent.objects.filter(entity=e)
            qs=qs.filter(status=st) if st else qs.filter(status__in=['pending','exception'])
            return {'entity':e.code,'unmappedKeys':asv.unmapped_keys(e.pk),'events':[{'source':ev.source_type,'ref':ev.doc_ref,'on':str(ev.on),'status':ev.status,'error':ev.error_code or None,
                    'missingKeys':ev.missing_keys or [],'voucher':ev.voucher.document_no if ev.voucher_id else None} for ev in qs.select_related('voucher').order_by('-on')[:40]],'link':'/accounts/postings'}
        if kind=='periods':
            return [{'period':f'{p.start} → {p.end}','status':p.status} for p in FiscalPeriod.objects.filter(entity=e).order_by('-start')[:24]]
        from accounting import statements as ast, tax as atx, forecast as afc
        from accounting.models import VendorPayment, BankReconciliation, ForecastScenario, TallyBatch
        if kind=='vendor_payments':
            qs=VendorPayment.objects.filter(entity=e).select_related('vendor').prefetch_related('lines')
            if st:qs=qs.filter(status=st)
            if term:qs=qs.filter(Q(document_no__icontains=term)|Q(vendor__legal_name__icontains=term)|Q(clearing_ref__icontains=term))
            return [{'documentNo':p.document_no,'party':p.party,'vendor':p.vendor.legal_name,'payDate':str(p.pay_date),'amountINR':str(p.amount),'againstBillsINR':str(p.allocated),
                     'onAccountINR':str(p.on_account),'utr':p.clearing_ref or None,'status':p.status,'failure':p.failure_reason or None,'link':f'/accounts/vendor-payments/{p.pk}'} for p in qs.order_by('-pay_date','-created_at')[:30]]
        if kind=='bank_reco':
            return [{'documentNo':o.document_no,'account':f'{o.account.code} {o.account.name}','month':f'{o.period_start:%b %Y}','bookINR':str(o.book_balance),'statementINR':str(o.statement_balance),
                     'differenceINR':str(o.difference),'proposedMatches':(o.snapshot or {}).get('proposedMatches'),'status':o.status,'link':f'/accounts/brs/{o.pk}'}
                    for o in BankReconciliation.objects.filter(entity=e).select_related('account').order_by('-period_start')[:24]]
        if kind=='pnl':
            d=ast.pnl(e,start,end);return {'entity':e.code,'from':str(start),'to':str(end),'incomeINR':d['income'],'expensesINR':d['expenses'],'profitBeforeTaxINR':d['profitBeforeTax'],'profitINR':d['profit'],
                    'reconciledToTB':d['reconciled'],'lines':[{'line':l['label'],'amountINR':l['amount']} for l in d['lines'] if l['amount']!='0.00'],'unclassified':len(d['unclassified']),'link':'/accounts/pnl'}
        if kind=='balance_sheet':
            d=ast.balance_sheet(e,end);return {'entity':e.code,'asOf':str(end),'balanced':d['balanced'],'totalAssetsINR':d['totalAssets'],'equityAndLiabilitiesINR':d['totalEquityLiabilities'],
                    'profitForPeriodINR':d['profitForPeriod'],'sections':[{'section':x['label'],'totalINR':x['total']} for x in d['sections']],'unclassified':len(d['unclassified']),'link':'/accounts/balance-sheet'}
        if kind=='cash_flow':
            d=ast.cash_flow(e,start,end);return {'entity':e.code,'from':str(start),'to':str(end),'openingINR':d['opening'],'closingINR':d['closing'],'ties':d['ties'],
                    'activities':[{'activity':a['key'],'netINR':a['total']} for a in d['activities']],'internalTransfersExcluded':len(d['internalTransfers']),'link':'/accounts/cash-flow'}
        if kind=='project_pnl':
            d=ast.project_pnl(e,start,end);return {'entity':e.code,'from':str(start),'to':str(end),'rows':[{k:r[k] for k in ('project','revenue','cost','profit','marginPct')} for r in d['rows']],'totals':d['totals'],'link':'/accounts/project-pnl'}
        if kind=='expenses':
            d=ast.expenses(e,start,end);return {'entity':e.code,'from':str(start),'to':str(end),'totalINR':d['total'],'withoutProject':d['withoutProject'],'byProject':d['byProject'],'bySource':d['bySource'],
                    'duplicateSourcePaths':[x['message'] for x in d['duplicates']],'link':'/accounts/expenses'}
        if kind in ('gst','tds'):
            m=start.replace(day=1) if args.get('from') else end.replace(day=1)
            d=atx.gst(e,m) if kind=='gst' else atx.tds(e,m)
            base={'entity':e.code,'month':f'{m:%b %Y}','reconciled':d['reconciled'],'reconciliation':[{k:r[k] for k in ('item','schedule','ledger','difference')} for r in d['reconciliation']],
                  'unresolved':[u['issue'] for u in d['unresolved']][:10],'link':f'/accounts/{kind}'}
            if kind=='gst':return {**base,'gstr3b':d['gstr3b'],'outwardDocs':len(d['gstr1']),'inwardDocs':len(d['gstr2']),'ledgerOnly':len(d['ledgerOnly'])}
            return {**base,'bySection':d['bySection'],'totalTdsINR':d['total'],'challanDue':str(d['challanDue']),'returnForms':d['returnForms'],'deductedFromUs':len(d['deductedFromUs'])}
        if kind=='forecasts':
            out=[]
            for s in ForecastScenario.objects.filter(entity=e).exclude(status='cancelled').order_by('-created_at')[:10]:
                v=afc.view(s);out.append({'documentNo':s.document_no,'name':s.name,'scenario':s.kind,'status':s.status,'baseline':s.is_baseline,'cutoff':str(s.actual_cutoff),
                    'openingINR':v['opening'],'months':[{'month':r['label'],'netINR':r['forecastNet'],'closingINR':r['closing']} for r in v['months']],'lowest':v['lowest'] and {'month':v['lowest']['label'],'closingINR':v['lowest']['closing']},'link':f'/accounts/forecasts/{s.pk}'})
            return out
        if kind=='tally':
            return [{'documentNo':b.document_no,'period':f'{b.period_start} → {b.period_end}','kind':b.kind,'status':b.status,'dryRunOk':(b.dry_run or {}).get('ok'),
                     'dryRunErrors':[x['message'] for x in (b.dry_run or {}).get('errors',[])],'control':b.control or None,'downloads':b.export_count,'tallyRef':b.ack_ref or None,
                     'reconciliation':b.reconciliation or None,'link':f'/accounts/tally/{b.pk}'} for b in TallyBatch.objects.filter(entity=e).order_by('-created_at')[:20]]
        qs=GlAccount.objects.filter(entity=e).exclude(status='cancelled').select_related('group')
        if st:qs=qs.filter(status=st)
        if term:qs=qs.filter(Q(code__icontains=term)|Q(name__icontains=term))
        return [{'code':a.code,'name':a.name,'group':a.group.name,'nature':a.group.nature,'kind':a.kind,'status':a.status,'closedFrom':str(a.closed_from) if a.closed_from else None,
                 'requiresProject':a.requires_project,'link':f'/accounts/coa/{a.pk}'} for a in qs.order_by('code')[:80]]
    if name == 'project_master':
        from core.models import Project
        from projects import project_master as pmx
        authz=Authz(user)
        qs=Project.objects.filter(org=user.org).filter(authz.scope_q('project_master','view',entity_field='entity_id',project_field='id',site_field=None,owner_field=None)).select_related('entity')
        if args.get('status'):qs=qs.filter(status=args['status'])
        if args.get('projectCode'):qs=qs.filter(code__iexact=str(args['projectCode'])[:30])
        out=[]
        for p in qs.order_by('code')[:30]:
            pr=pmx.profile_of(p);cal=pmx.current_calendar(p);r=pmx.readiness(p)
            row={'code':p.code,'name':p.name,'status':p.status,'entity':p.entity.code,'clientAuthority':pr.client_authority,'client':p.client_name,
                 'workType':pr.work_type,'contractMode':pr.contract_mode,'contractValueINR':None if pr.contract_value is None else f'{pr.contract_value.normalize():f}',
                 'start':str(p.start_date or ''),'completion':str(p.end_date or ''),'chainage':f'{pr.chainage_from}–{pr.chainage_to}'.strip('–'),
                 'calendarVersion':cal.version_no if cal else None,'workingDays':pmx.working_days(cal,p.start_date,p.end_date) if p.start_date and p.end_date else None,
                 'readiness':{'ready':r['ready'],'score':r['score'],'missing':[i['label'] for i in r['items'] if not i['ok']]},
                 'openCorrection':bool(pmx.active_correction(p.pk)),'link':f'/projects/master/{p.pk}'}
            if args.get('closureReview') and qs.count()==1 and (authz.check('project_master','close',entity_id=p.entity_id,project_id=p.pk).allowed or authz.check('project_master','export',entity_id=p.entity_id,project_id=p.pk).allowed):
                cr=pmx.closure_review(p);row['closureReview']={'blocking':cr['blocking'],'warnings':cr['warnings'],'groups':{g['key']:g['count'] for g in cr['groups']}}
            out.append(row)
        return out
    if name == 'search_contract_execution':
        from decimal import Decimal
        from contracts.models import LabourReport,Measurement
        authz=Authz(user);labour=args.get('kind')=='labour';model=LabourReport if labour else Measurement;resource='labour_report' if labour else 'measurement'
        qs=model.objects.filter(org=user.org).filter(authz.scope_q(resource,'view'))
        if args.get('projectCode'):qs=qs.filter(project__code=args['projectCode'])
        if args.get('text'):qs=qs.filter(document_no__icontains=str(args['text'])[:200])
        out=[]
        for r in qs.order_by('-created_at')[:50]:
            data={'documentNo':r.document_no,'status':r.status,'project':r.project.code,'link':f'/contracts/{"labour-report" if labour else "measurements"}/{r.pk}'}
            if labour:data.update({'date':str(r.report_date),'shift':r.shift,'contractor':r.vendor.legal_name,'headcount':sum(l.approved_count for l in r.lines.all()),'manHours':f'{sum((l.man_hours for l in r.lines.all()),Decimal(0)):f}'})
            else:data.update({'date':str(r.measured_on),'workOrder':r.wo.document_no,'scope':r.line.description,'qty':f'{r.qty.normalize():f}','uom':r.line.uom,'kind':r.kind,'verifiedAt':r.verified_at.isoformat() if r.verified_at else None})
            out.append(data)
        return out
    if name == 'search_work_orders':
        from contracts.models import WorkOrder
        from contracts.common import verified_qty
        authz=Authz(user)
        qs=WorkOrder.objects.filter(org=user.org).filter(authz.scope_q('work_order','view')).select_related('vendor','project')
        if args.get('projectCode'):qs=qs.filter(project__code=args['projectCode'])
        if args.get('text'):
            term=str(args['text'])[:200];qs=qs.filter(Q(document_no__icontains=term)|Q(title__icontains=term)|Q(vendor__legal_name__icontains=term))
        return [{'documentNo':o.document_no,'contractor':o.vendor.legal_name,'project':o.project.code,'status':o.status,'revision':o.revision,
                 'totalINR':f'{o.total.normalize():f}','originalTotalINR':f'{o.original_total.normalize():f}','link':f'/contracts/work-orders/{o.pk}',
                 'scope':[{'description':l.description,'uom':l.uom,'authorisedQty':f'{l.qty.normalize():f}','verifiedQty':f'{verified_qty(l).normalize():f}',
                           'remainingQty':f'{max(l.qty-verified_qty(l),0):f}','rate':f'{l.rate.normalize():f}'} for l in o.lines.all()]} for o in qs.order_by('-created_at')[:50]]
    if name == 'search_work_and_boq':
        from projects.models import WorkItem,ScheduleOfRates,BillOfQuantities
        from projects.work_catalogue import work_snapshot
        authz=Authz(user);text=str(args.get('text','')).strip()[:200]
        if args.get('kind')=='project_work':
            from projects.catalogue_api import bindings,binding_out
            qs=bindings(authz)
            if args.get('projectCode'):qs=qs.filter(wbs__project__code=args['projectCode'])
            if text:qs=qs.filter(Q(wbs__code__icontains=text)|Q(work__code__icontains=text))
            return [binding_out(b) for b in qs.order_by('-at')[:50]]
        opt={'work':(WorkItem,'work_catalogue','works'),'sor':(ScheduleOfRates,'schedule_of_rates','rate-schedules'),'boq':(BillOfQuantities,'client_boq','boq')}.get(args.get('kind'))
        if not opt:return []
        model,resource,path=opt;qs=model.objects.filter(authz.scope_q(resource,'view'))
        if args.get('kind')=='boq' and args.get('projectCode'):qs=qs.filter(project__code=args['projectCode'])
        if text:
            field='code' if model is WorkItem else 'edition_code' if model is ScheduleOfRates else 'agreement__agreement_no'
            qs=qs.filter(Q(document_no__icontains=text)|Q(**{field+'__icontains':text}))
        out=[]
        for o in qs.order_by('-created_at')[:50]:
            data={'id':str(o.pk),'documentNo':o.document_no,'revision':o.revision,'status':o.status,'link':f'/projects/{path}/{o.pk}'}
            if model is WorkItem:data['definition']=work_snapshot(o)
            elif model is ScheduleOfRates:data.update({'edition':o.edition_code,'publisher':o.publisher,'effectiveFrom':str(o.effective_from),'rates':[{'work':r.work_snapshot,'rate':f'{r.rate.normalize():f}','basis':r.rate_basis} for r in o.lines.all()[:100]]})
            else:data.update({'project':o.project.code,'agreementNo':o.agreement.agreement_no,'total':f'{o.total.normalize():f}','valueBasis':o.value_basis,'reconciliation':o.reconciliation_note})
            out.append(data)
        return out
    if name == 'search_contract_securities':
        from projects.models import ContractSecurity
        from projects.securities import held,deadlines,q
        qs=ContractSecurity.objects.filter(Authz(user).scope_q('contract_security','view')).select_related('project')
        if args.get('projectCode'):qs=qs.filter(project__code=args['projectCode'])
        text=str(args.get('text','')).strip()[:200]
        if text:qs=qs.filter(Q(instrument_no__icontains=text)|Q(document_no__icontains=text)|Q(bank__icontains=text)|Q(beneficiary__icontains=text))
        return [{'id':str(o.pk),'documentNo':o.document_no,'status':o.status,'kind':o.kind,'reference':o.instrument_no,'bank':o.bank,
                 'project':o.project.code,'heldAmount':q(held(o)),'releasedAmount':q(o.released_amount),'invokedAmount':q(o.invoked_amount),
                 'deadlines':deadlines(o),'currency':'INR','link':f'/projects/securities/{o.pk}'} for o in qs.order_by('-created_at')[:50]]
    if name == 'search_client_contracts':
        from projects.models import Tender,ClientAgreement
        authz=Authz(user);out=[];text=str(args.get('text','')).strip()[:200]
        for model,resource,path in [(Tender,'tender','tenders'),(ClientAgreement,'client_agreement','agreements')]:
            qs=model.objects.filter(authz.scope_q(resource,'view')).select_related('project')
            if args.get('projectCode'):qs=qs.filter(project__code=args['projectCode'])
            if text:
                qs=qs.filter(Q(document_no__icontains=text)|Q(**({'title__icontains':text} if model is Tender else {'agreement_no__icontains':text})))
            for obj in qs.order_by('-created_at')[:25]:
                out.append({'id':str(obj.pk),'documentNo':obj.document_no,'status':obj.status,'project':obj.project.code,
                    'authority':obj.authority if model is Tender else obj.tender.authority,
                    'value':f'{(obj.bid_value if model is Tender else obj.contract_value).normalize():f}','currency':'INR',
                    'link':f'/projects/{path}/{obj.pk}'})
        return out
    authz = Authz(user)
    if name == "list_my_approvals":
        return [{"documentNo": d.document_no, "stage": t.stage_name, "status": d.status,
                 "submittedBy": t.instance.submitted_by.get_full_name() or t.instance.submitted_by.username,
                 "dueAt": t.due_at.isoformat() if t.due_at else None,
                 "link": engine.record_link(t.instance.resource, d.pk)} for t, d in engine.inbox(user)]

    if name == "search_material_requests":
        qs = (MaterialRequest.objects.filter(_mr_q(authz)).select_related("project", "site")
              .prefetch_related("lines__item", "lines__uom").order_by("-created_at"))
        if args.get("status") in MR_STATUSES:
            qs = qs.filter(status=args["status"])
        if args.get("project_code"):
            qs = qs.filter(project__code__iexact=args["project_code"].strip())
        if args.get("text"):
            t = args["text"].strip()
            qs = qs.filter(Q(purpose__icontains=t) | Q(lines__item__name__icontains=t) | Q(document_no__icontains=t)).distinct()
        limit = min(max(int(args.get("limit") or 10), 1), 20)
        return {"count": qs.count(), "items": [_mr_row(m) for m in qs[:limit]]}

    if name == "get_material_request":
        m = (MaterialRequest.objects.filter(_mr_q(authz), document_no__iexact=str(args.get("document_no", "")).strip())
             .select_related("project", "site").prefetch_related("lines__item", "lines__uom", "lines__wbs").first())
        if not m:  # not found and not visible are indistinguishable (no existence leak)
            return {"error": "No material request with that number is visible to you."}
        row = _mr_row(m)
        row["lines"] = [{"item": l.item.name, "qty": f"{l.qty.normalize():f}", "uom": l.uom.code,
                         "wbs": f"{l.wbs.code} {l.wbs.name}", "remarks": l.remarks} for l in m.lines.all()]
        row["history"] = engine.history(m)  # JSON-encoded by the gateway (DjangoJSONEncoder)
        return row

    if name == "search_vendors":
        from vendors.models import Vendor
        qs = Vendor.objects.filter(authz.scope_q("vendor", "view", project_field=None, site_field=None)).prefetch_related("contacts")
        if args.get("status"):
            qs = qs.filter(status=args["status"])
        if args.get("vendor_type"):
            qs = qs.filter(vendor_type=args["vendor_type"])
        if args.get("text"):
            t = args["text"].strip()
            qs = qs.filter(Q(legal_name__icontains=t) | Q(gstin__icontains=t) | Q(pan__icontains=t) | Q(city__icontains=t)
                           | Q(services__icontains=t))
        return {"count": qs.count(), "items": [
            {"name": v.legal_name, "documentNo": v.document_no, "status": v.status, "type": v.get_vendor_type_display(),
             "awardEligible": v.award_eligible, "city": v.city, "blockReason": v.block_reason,
             "contact": next(({"name": c.name, "phone": c.phone} for c in v.contacts.all()), None),
             "link": f"/vendors/list/{v.pk}"} for v in qs[:15]]}

    if name == "search_rfqs":
        from procurement.models import Rfq
        from procurement.awards import landed
        from procurement.rfqs import counts_for_opening, sealed
        qs = Rfq.objects.filter(authz.scope_q("rfq", "view")).prefetch_related(
            "invites", "quotations__vendor", "quotations__lines__rfq_line", "quotations__lines__quotation", "awards__lines__vendor")
        if args.get("status"):
            qs = qs.filter(status=args["status"])
        if args.get("text"):
            qs = qs.filter(Q(title__icontains=args["text"]) | Q(document_no__icontains=args["text"]))
        out = []
        for r in qs.order_by("-created_at")[:10]:
            row = {"documentNo": r.document_no or "(draft)", "title": r.title, "status": r.status,
                   "deadline": r.bid_deadline.isoformat(), "invited": r.invites.count(),
                   "received": len({q.vendor_id for q in r.quotations.all()}), "link": f"/procurement/rfqs/{r.pk}"}
            if not sealed(r):  # rates only after authorised opening
                row["bids"] = sorted(({"vendor": q.vendor.legal_name, "landedInr": str(sum(
                    landed(l, l.rfq_line.qty)[3] for l in q.lines.all()))}
                    for q in r.quotations.all() if counts_for_opening(q)), key=lambda b: float(b["landedInr"]))
            a = next((x for x in r.awards.all() if x.status not in ("cancelled", "rejected")), None)
            if a:
                row["award"] = {"documentNo": a.document_no or "(draft)", "status": a.status, "landedInr": str(a.total),
                                "vendors": sorted({l.vendor.legal_name for l in a.lines.all()}),
                                "link": f"/procurement/rfqs/{r.pk}/award"}
            out.append(row)
        return out

    if name == "search_purchase_orders":
        from procurement.models import PurchaseOrder
        qs = (PurchaseOrder.objects.filter(authz.scope_q("purchase_order", "view")).select_related("vendor")
              .prefetch_related("lines__item", "lines__uom", "lines__schedule"))
        if user.party_type == "vendor":
            return {"error": "Vendors see their POs under My purchase orders"}
        if args.get("status"):
            qs = qs.filter(status=args["status"])
        if args.get("text"):
            t = args["text"]
            qs = qs.filter(Q(document_no__icontains=t) | Q(vendor__legal_name__icontains=t) | Q(lines__item__name__icontains=t)).distinct()
        return [{"documentNo": p.document_no or "(draft)", "revision": p.revision, "status": p.status, "vendor": p.vendor.legal_name,
                 "orderValueInr": str(p.total), "acknowledged": bool(p.acknowledged_at),
                 "nextDelivery": min((s.due_date.isoformat() for l in p.lines.all() for s in l.schedule.all()), default=None),
                 "lines": [f"{l.item.name}: ordered {l.released_qty.normalize():f}, outstanding {l.outstanding.normalize():f} {l.uom.code}" for l in p.lines.all()],
                 "link": f"/procurement/purchase-orders/{p.pk}"} for p in qs.order_by("-created_at")[:10]]

    if name == 'search_store_records':
        from procurement.models import GoodsReceipt, QualityInspection, StockLot, MaterialIssue, PurchaseReturn, PurchaseReturnCredit, MaterialTransfer, TransferReceipt, TransferDiscrepancy, MaterialGatePass, StockStatement, MaterialBill
        from procurement.stock import available
        from procurement.receipts import balance
        options={'material_bills':(MaterialBill,'material_bill','/procurement/billing/'),
                 'stock_statements':(StockStatement,'stock_statement','/procurement/stock-statement/'),
                 'gate_passes':(MaterialGatePass,'gate_pass','/procurement/gate-pass/'),
                 'receipts':(GoodsReceipt,'goods_receipt','/procurement/grn/'),
                 'quality':(QualityInspection,'raw_material_qc','/procurement/quality-check/'),
                 'stock':(StockLot,'stock_lot','/procurement/warehousing/lots/'),
                 'issues':(MaterialIssue,'material_issue','/procurement/issues/'),
                 'supplier_returns':(PurchaseReturn,'purchase_return','/procurement/returns/'),
                 'transfers':(MaterialTransfer,'material_transfer','/procurement/transfers/'),
                 'transfer_receipts':(TransferReceipt,'transfer_receipt','/procurement/transfers/receipts/'),
                 'transfer_discrepancies':(TransferDiscrepancy,'transfer_discrepancy','/procurement/transfers/discrepancies/'),
                 'supplier_credits':(PurchaseReturnCredit,'purchase_return_credit','/procurement/returns/credits/')}
        if args.get('kind') not in options:return {'error':'Choose a supported store record kind'}
        model,resource,path=options[args['kind']]
        qs=model.objects.filter(authz.scope_q(resource,'view'))
        if args.get('text'):
            t=str(args['text'])[:100];qs=qs.filter(Q(document_no__icontains=t)|Q(invoice_no__icontains=t)) if model is MaterialBill else qs.filter(document_no__icontains=t)
        out=[]
        for obj in qs.order_by('-created_at')[:20]:
            if isinstance(obj,StockStatement):
                from procurement.stock_statements import can_read
                if not can_read(authz,obj):continue
            row={'documentNo':obj.document_no,'status':obj.status,'link':path+str(obj.pk)}
            if isinstance(obj,StockLot):
                row.update(item=obj.item.name,batch=obj.batch,heat=obj.heat,uom=obj.uom.code,
                    available=f'{available(obj).normalize():f}',balances={c:f'{balance(obj,c).normalize():f}' for c in ['quarantine','accepted','rejected','hold']})
            if isinstance(obj,MaterialBill):
                row.update(vendor=obj.vendor.legal_name,invoiceNo=obj.invoice_no,netPayable=f'{obj.net_payable.normalize():f}',holds=sorted({f['code'] for f in obj.match_flags or []}))
            out.append(row)
        return out

    if name == 'procurement_mis':
        from datetime import date as _date
        from core.models import Project
        from core.services import business_date
        from procurement import mis
        p = Project.objects.filter(org=user.org, code__iexact=str(args.get('projectCode') or '')[:20]).select_related('entity__org').first()
        if not p or not authz.check('procurement_mis', 'view', entity_id=p.entity_id, project_id=p.pk).allowed:
            return {'error': 'Project not found or MIS not permitted'}
        try:
            end = min(_date.fromisoformat(args['dateTo']), business_date()) if args.get('dateTo') else business_date()
            start = _date.fromisoformat(args['dateFrom']) if args.get('dateFrom') else mis.fy_start(end, p.entity.org.financial_year_start_month or 4)
        except ValueError:
            return {'error': 'Dates must be YYYY-MM-DD'}
        d = mis.build(authz, p, start=start, end=end)
        return {'project': p.code, 'period': d['period'], 'page': '/procurement/mis',
                'kpis': [{k: x[k] for k in ('label', 'value', 'count', 'unit', 'basis', 'definition', 'link', 'visible')} for x in d['kpis']]}

    if name == 'free_issue_material':
        from core.models import Project
        from procurement import free_issue as fi
        from procurement.models import FreeIssueSchedule, FreeIssueReconciliation
        p = Project.objects.filter(org=user.org, code__iexact=str(args.get('projectCode') or '')[:20]).first()
        if not p or not authz.check('free_issue', 'view', entity_id=p.entity_id, project_id=p.pk).allowed:
            return {'error': 'Project not found or free-issue register not permitted'}
        text = str(args.get('itemText') or '').strip().lower()
        out, seen = [], set()
        for sch in FreeIssueSchedule.objects.filter(project=p).exclude(status='cancelled').order_by('-revision'):
            if sch.family in seen:continue
            seen.add(sch.family)
            cur, rows = fi.position(sch.family)
            rows = [{k: v for k, v in r.items() if k != '_d'} for r in rows if not text or text in r['item'].lower() or text in r['itemCode'].lower()]
            last = FreeIssueReconciliation.objects.filter(family=sch.family, status='approved').order_by('-as_of', '-approved_at').first()
            out.append({'department': sch.department, 'agreementRef': sch.agreement_ref, 'schedule': f'{cur.document_no} rev {cur.revision} ({cur.status})',
                        'materials': rows, 'lastApprovedStatement': {'documentNo': last.document_no, 'asOf': str(last.as_of), 'totalRecovery': f'{last.total_recovery:f}',
                                                                     'lines': [{'item': l.item.name, **l.figures} for l in last.lines.select_related('item')]} if last else None})
        return {'project': p.code, 'agreements': out, 'basis': 'Client-owned stock at zero book value; consumption = posted issues − site returns; '
                'recovery = (excess over theoretical × (1 + wastage %) + unaccounted) × penal rate', 'page': '/procurement/free-issue'}

    if name == 'material_consumption':
        from django.db.models import Q as _Q
        from core.models import Project
        from masters.models import Item
        from procurement import consumption
        p = Project.objects.filter(org=user.org, code__iexact=str(args.get('projectCode') or '')[:20]).first()
        if not p or not authz.check('consumption_report', 'view', entity_id=p.entity_id, project_id=p.pk).allowed:
            return {'error': 'Project not found or consumption report not permitted'}
        item = None
        if args.get('itemText'):
            t = str(args['itemText']).strip()
            item = Item.objects.filter(org=user.org).filter(_Q(name__icontains=t) | _Q(code__icontains=t)).first()
            if not item:return {'error': 'Material not found'}
        d = consumption.report(authz, p, item=item)
        rows = [r for r in d['rows'] if not args.get('onlyOver') or r['status'] in ('over', 'unplanned')]
        keep = ('wbsCode', 'wbs', 'item', 'uom', 'estQty', 'estRate', 'estAmount', 'issuedQty', 'returnedQty', 'netQty', 'balanceQty', 'actualCost', 'actualRate',
                'consumptionVariance', 'priceVariance', 'totalVariance', 'usagePct', 'status')
        return {'project': p.code, 'estimate': d['estimate'], 'totals': d['totals'], 'rows': [{k: r[k] for k in keep} for r in rows[:40]],
                'stock': d['items'][:20], 'basis': 'Net issues less returns at posted valuation; variance only on started lines',
                'page': '/procurement/consumption'}

    if name == 'material_rate_history':
        from datetime import date as _date
        from django.db.models import Q as _Q
        from core.models import LegalEntity
        from procurement.models import MaterialRate
        from procurement import rate_history_api as rh
        text = str(args.get('itemText') or '').strip()
        entities = [e for e in LegalEntity.objects.filter(org=user.org) if authz.check('rate_history', 'view', entity_id=e.pk).allowed]
        if not entities:return {'error': 'Rate history not permitted'}
        qs = rh.scoped(authz, MaterialRate.objects.filter(entity__in=entities)).filter(_Q(item__name__icontains=text) | _Q(item__code__icontains=text))
        if args.get('vendorName'):qs = qs.filter(vendor__legal_name__icontains=str(args['vendorName']))
        if args.get('dateFrom'):
            try:qs = qs.filter(effective_date__gte=_date.fromisoformat(args['dateFrom']))
            except ValueError:return {'error': 'dateFrom must be YYYY-MM-DD'}
        rows = list(qs.select_related('item__base_uom', 'vendor', 'project', 'source_uom', 'base_uom')[:300])
        if not rows:return {'items': [], 'note': 'No rates in your scope for that material'}
        ordered = rh.ordered_for_invoices(rows)
        items = {}
        for r in rows:items.setdefault(r.item_id, []).append(r)
        return {'basis': 'INR per base UOM before tax; quoted only after bid opening', 'items': [
            {'item': rs[0].item.name, 'baseUom': rs[0].item.base_uom.code, 'stats': rh.stats(rs),
             'recent': [{k: v for k, v in rh.row(r, ordered.get(r.pk)).items() if k in ('kindLabel', 'vendor', 'documentNo', 'revision', 'date', 'currency', 'fxRate', 'rateBase', 'varianceVsOrderPct', 'link')} for r in rs[:12]]}
            for rs in items.values()][:5], 'page': '/procurement/rate-history'}

    if name == 'material_report':
        from datetime import date as _date
        from core.models import LegalEntity, Project
        from core.services import business_date
        from procurement import material_report
        p = None
        if args.get('projectCode'):
            p = Project.objects.filter(org=user.org, code__iexact=str(args['projectCode'])[:20]).first()
            if not p:return {'error': 'Project not found'}
        entities = [p.entity] if p else list(LegalEntity.objects.filter(org=user.org))
        entities = [e for e in entities if authz.check('material_report', 'view', entity_id=e.pk, project_id=p.pk if p else None).allowed]
        if not entities:return {'error': 'Material report not permitted'}
        try:
            start = _date.fromisoformat(args['dateFrom']) if args.get('dateFrom') else None
            end = min(_date.fromisoformat(args['dateTo']), business_date()) if args.get('dateTo') else business_date()
        except ValueError:
            return {'error': 'Dates must be YYYY-MM-DD'}
        data = material_report.build(authz, entities[0], project=p, start=start, end=end)
        text = str(args.get('itemText') or '').strip().lower()
        rows = [r for r in data['rows'] if not text or text in r['item'].lower() or text in r['itemCode'].lower()]
        keep = ['item', 'itemCode', 'uom', 'project', 'site', 'opening', 'purchase', 'supplier_return', 'transfer_in', 'transfer_out', 'issue',
                'issue_return', 'adjustment', 'closing', 'available', 'inTransitOut', 'closingValue']
        ex = [e for e in data['exceptions'] if not text or text in e['item'].lower()][:10]
        return {'basis': 'Posted movements only, base UOM; transfers separate from purchases and consumption', 'rows': [{k: r[k] for k in keep} for r in rows[:25]],
                'exceptions': [{k: e[k] for k in ('label', 'item', 'qty', 'uom', 'documentNo', 'note')} for e in ex], 'page': '/procurement/material-report'}

    if name == 'vendor_report':
        from datetime import date as _date
        from core.models import LegalEntity, Project
        from procurement import vendor_report
        p = None
        if args.get('projectCode'):
            p = Project.objects.filter(org=user.org, code__iexact=str(args['projectCode'])[:20]).first()
            if not p:return {'error': 'Project not found'}
        entities = [p.entity] if p else [e for e in LegalEntity.objects.filter(org=user.org) if authz.check('vendor_report', 'view', entity_id=e.pk).allowed]
        entities = [e for e in entities if authz.check('vendor_report', 'view', entity_id=e.pk, project_id=p.pk if p else None).allowed]
        if not entities:return {'error': 'Vendor report not permitted'}
        try:
            start = _date.fromisoformat(args['dateFrom']) if args.get('dateFrom') else None
            end = _date.fromisoformat(args['dateTo']) if args.get('dateTo') else None
        except ValueError:
            return {'error': 'Dates must be YYYY-MM-DD'}
        data = vendor_report.build(authz, entities[0], project=p, start=start, end=end)
        text = str(args.get('vendorName') or '').strip().lower()
        vendors = [v for v in data['vendors'] if not text or text in v['vendor'].lower()]
        if text and len(vendors) == 1:
            vid = vendors[0]['vendorId']
            pick = lambda key: [{k: r.get(k) for k in ('documentNo', 'status', 'project', 'date', 'description', 'values', 'currency', 'link')}
                                for r in data['rows'][key] if r['vendorId'] == vid][:15]
            return {'vendor': vendors[0], 'orders': pick('orders'), 'invoices': pick('invoices'), 'returns': pick('returns'),
                    'qualityByItem': [q for q in data['qualityByItem'] if q['vendorId'] == vid], 'page': f'/procurement/vendor-report?vendor={vid}'}
        return {'entity': entities[0].name, 'vendors': vendors[:25], 'page': '/procurement/vendor-report'}

    if name == 'pending_transactions':
        from core.models import Project
        from core.services import business_date
        from procurement import pending
        p = Project.objects.filter(org=user.org, code__iexact=str(args.get('projectCode', ''))[:20]).first()
        if not p or not authz.check('pending_report', 'view', entity_id=p.entity_id, project_id=p.pk).allowed:
            return {'error': 'Project unavailable or pending report not permitted'}
        rows = pending.apply_filters(pending.build(authz, p, business_date()), stage=args.get('stage'), overdue=bool(args.get('overdueOnly')))
        keep = ['stageLabel', 'documentNo', 'action', 'description', 'ownerRoles', 'qty', 'uom', 'value', 'basis', 'basisDate', 'ageDays', 'bandLabel', 'link']
        return {'summary': pending.summarize(rows), 'items': [{k: r[k] for k in keep} for r in sorted(rows, key=lambda r: -r['ageDays'])[:25]],
                'page': f'/procurement/pending'}

    if name == 'helpdesk_status':
        from django.db.models import Q
        from helpdesk import services as hsv
        from helpdesk.models import Ticket, AccessRequest, CATEGORY_LABELS
        authz = Authz(user)
        qs = Ticket.objects.filter(org=user.org).filter(hsv.visible_q(user, authz)).select_related('assignee')
        if args.get('openOnly'): qs = qs.filter(status__in=['open', 'in_progress'])
        if args.get('text'):
            t = str(args['text'])[:120]
            qs = qs.filter(Q(document_no__icontains=t) | Q(summary__icontains=t))
        rows = []
        for o in qs.order_by('-created_at')[:20]:
            f = hsv.flags(o)
            rows.append({'documentNo': o.document_no, 'summary': o.summary, 'category': CATEGORY_LABELS.get(o.category, o.category), 'priority': o.priority,
                         'status': o.status, 'assignee': hsv.who(o.assignee), 'responseDueAt': o.response_due_at.isoformat() if o.response_due_at else None,
                         'resolveDueAt': o.resolve_due_at.isoformat() if o.resolve_due_at else None, 'responseOverdue': f['responseOverdue'],
                         'resolveOverdue': f['resolveOverdue'], 'resolution': o.resolution, 'link': f'/helpdesk/tickets/{o.pk}'})
        reqs = [{'documentNo': a.document_no, 'role': a.role.name, 'status': a.status, 'approvedBy': hsv.who(a.approved_by), 'link': f'/helpdesk/access/{a.pk}'}
                for a in AccessRequest.objects.filter(org=user.org).filter(Q(for_user=user) | Q(created_by=user)).select_related('role', 'approved_by').order_by('-created_at')[:10]]
        return {'tickets': rows, 'accessRequests': reqs, 'page': '/helpdesk/tickets'}

    if name == "list_my_projects":
        return authz.contexts()

    return {"error": f"Unknown tool {name}"}


# ---- AI-05: allowlisted, logged tool calls ---------------------------------------------------------------------------------
import re as _re
import time as _time

ALLOWED = {t['name'] for t in TOOLS}


def _mask(v):
    if isinstance(v, dict): return {k: _mask(x) for k, x in v.items()}
    if isinstance(v, list): return [_mask(x) for x in v[:20]]
    if isinstance(v, str):
        v = _re.sub(r'[\w.+-]+@[\w-]+\.[\w.]+', '[email]', v)
        return _re.sub(r'\d{6,}', lambda m: '*' * (len(m.group()) - 2) + m.group()[-2:], v)[:200]
    return v


def _ids(out):
    found = []
    def walk(o):
        if len(found) >= 20: return
        if isinstance(o, dict):
            for k in ('id', 'draftId', 'documentNo'):
                if isinstance(o.get(k), str): found.append(o[k]); break
            for x in o.values():
                if isinstance(x, (dict, list)): walk(x)
        elif isinstance(o, list):
            for x in o: walk(x)
    walk(out)
    return found[:20]


def call(user, name, args, provider=''):
    """Run one tool as the user and write the AI-05 log row (tool, actor, record ids, outcome, latency, trace id; masked args)."""
    from core.middleware import trace_id_var
    from .models import ToolCall
    t0, out, outcome = _time.monotonic(), None, 'ok'
    try:
        if name not in ALLOWED:
            out, outcome = {'error': 'UNKNOWN_TOOL'}, 'invalid'
        else:
            out = run(user, name, dict(args or {}))
            if isinstance(out, dict) and out.get('error'):
                outcome = 'denied' if out['error'] in ('NOT_VISIBLE', 'NOT_ALLOWED') else 'invalid'
            elif not out or (isinstance(out, dict) and out.get('count') == 0):
                outcome = 'empty'
        return out
    except Exception:
        outcome = 'error'
        raise
    finally:
        ToolCall.objects.create(org_id=user.org_id, user=user, tool=name[:60], args=_mask(dict(args or {})), record_ids=_ids(out) if out else [],
                                outcome=outcome, latency_ms=int((_time.monotonic() - t0) * 1000), trace_id=trace_id_var.get()[:64], provider=provider)
