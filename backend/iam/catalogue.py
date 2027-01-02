"""Seed role catalogue (SRS pp. 11–13). Grants grow as each module is delivered.

Format: ROLE_CODE: (name, privileged, external, description, {resource: (scope, [actions])})
"""

VIEW = ["list", "view"]
DRAFT = ["list", "view", "create_draft", "edit_draft", "submit"]
MASTER_VIEW = {r: ("entity", VIEW) for r in ["item", "uom", "warehouse", "wbs", "project", "site"]}
# VN-01 vendor database: maker (vendor admin) / checker (procurement approver); bank numbers only for finance-side roles
VENDOR_VIEW = {"vendor": ("entity", VIEW)}

ROLES = {
    "SUPER_ADMIN": ("Super admin", True, False,
                    "Client-requested superuser role. Every resource/action in every assigned entity; grants are "
                    "rebuilt on each seed as the union of all other roles. Separation-of-duties rules still apply.",
                    {}),
    "ORG_ADMIN": ("Organisation admin", True, False,
                  "Users, invitations, role templates, QR profiles and assignments. No implicit payroll/posting authority.",
                  {"user": ("entity", ["list", "view", "administer"]),
                   "role_assignment": ("entity", ["list", "view", "administer"]),
                   "qr_alias": ("entity", ["list", "view", "administer"]),
                   "project": ("entity", ["list", "view", "administer"]),
                   "site": ("entity", ["list", "view", "administer"]),
                   "item": ("entity", ["list", "view", "administer"]),
                   "uom": ("entity", ["list", "view", "administer"]),
                   "warehouse": ("entity", ["list", "view", "administer"]),
                   "wbs": ("entity", ["list", "view", "administer"]),
                   "approval_template": ("entity", ["list", "view", "administer"])}),
    "PROJECT_MANAGER": ("Project manager", False, False,
                        "Approves material demand, DPR, WO and completion gates within authority.",
                        {**MASTER_VIEW, "material_request": ("project", ["list", "view", "review", "approve"]),
                         "indent": ("project", VIEW)}),
    "PMO_PLANNER": ("PMO / planner", False, False, "WBS, schedules, estimates and forecasts.",
                    {**MASTER_VIEW, "wbs": ("project", ["list", "view", "create_draft", "edit_draft", "submit"])}),
    "SITE_ENGINEER": ("Site engineer", False, False, "Requests, DPRs, measurements and snag drafts.",
                      {**MASTER_VIEW, "material_request": ("project", DRAFT)}),
    "MEASUREMENT_CHECKER": ("Measurement checker", False, False, "Verifies measurements.", dict(MASTER_VIEW)),
    "PROCUREMENT_BUYER": ("Procurement buyer", False, False, "Indents, RFQs, comparisons, award and PO drafts.",
                          {**MASTER_VIEW, **VENDOR_VIEW, "material_request": ("project", VIEW), "indent": ("project", DRAFT),
                           "rfq": ("project", DRAFT + ["open"]), "award": ("project", DRAFT), "purchase_order": ("project", DRAFT)}),
    "PROCUREMENT_APPROVER": ("Procurement approver", False, False, "Approves indents, awards and POs.",
                             {**MASTER_VIEW, "vendor": ("entity", VIEW + ["approve", "block", "approve_bank"]),
                              "material_request": ("entity", VIEW), "indent": ("entity", VIEW + ["approve"]),
                              "rfq": ("entity", VIEW + ["approve", "open"]), "award": ("entity", VIEW + ["approve"]), "purchase_order": ("entity", VIEW + ["approve"])}),
    "VENDOR_ADMIN": ("Vendor admin", False, False, "Vendor identity, documents and assessments.",
                     {**MASTER_VIEW, "vendor": ("entity", DRAFT + ["block", "view_bank"])}),
    "VENDOR_EXTERNAL": ("Vendor (external)", False, True, "Own RFQ invites, quotes, POs and GRN outcomes.", {}),
    "STORE_KEEPER": ("Storekeeper", False, False, "Receive, reserve, issue, transfer, count.",
                     {**MASTER_VIEW, "material_request": ("project", ["list", "view", "reserve"])}),
    "STORE_CHECKER": ("Store checker", False, False, "Reviews movements and count adjustments.", dict(MASTER_VIEW)),
    "GATE_OPERATOR": ("Gate operator", False, False, "DC/vehicle arrivals and pass verification.", {}),
    "QA_INSPECTOR": ("QA inspector", False, False, "Checklists, photos, dispositions, snags.", dict(MASTER_VIEW)),
    "QA_LEAD": ("QA lead", False, False, "Approves dispositions, waivers, closes inspections.", dict(MASTER_VIEW)),
    "CONTRACTS_MAKER": ("Contracts maker", False, False, "WOs, variations, contractor invoices.", dict(MASTER_VIEW)),
    "CONTRACTOR_EXTERNAL": ("Contractor (external)", False, True, "Own released WOs and uploads.", {}),
    "SALES_EXECUTIVE": ("Sales executive", False, False, "Leads, follow-ups, visits, order drafts.", {}),
    "BILLING_ENGINEER": ("Billing engineer", False, False, "RA bills, abstracts, certificates.", dict(MASTER_VIEW)),
    "CLIENT_EXTERNAL": ("Client (external)", False, True, "Released milestones, bills, certificates.", {}),
    "EMPLOYEE_SELF": ("Employee self-service", False, False, "Own attendance, leave, claims, slips.", {}),
    "LINE_MANAGER": ("Line manager", False, False, "Reviews team attendance, leave, OT, claims.", {}),
    "HR_ADMIN": ("HR admin", True, False, "Hiring, employee master, transfers, leave rules.", {}),
    "BENEFITS_ADMIN": ("Benefits admin", True, False, "Insurance enrolment and dependants.", {}),
    "PAYROLL_MAKER": ("Payroll maker", True, False, "Builds payroll runs.", {}),
    "PAYROLL_CHECKER": ("Payroll checker", True, False, "Approves payroll publication.", {}),
    "REDEVELOPMENT_OFFICER": ("Redevelopment officer", False, False, "Tenant cases and handover.", {}),
    "PARKING_OPERATOR": ("Parking operator", False, False, "Bay availability and assignments.", {}),
    "LABOUR_SUPERVISOR": ("Labour supervisor", False, False, "Roster attendance and exceptions.", {}),
    "LABOUR_RATE_CHECKER": ("Labour rate checker", False, False, "Approves rates and wages.", {}),
    "ASSET_CUSTODIAN": ("Asset custodian", False, False, "Registers and issues assets.", {}),
    "PLANT_DISPATCHER": ("Plant dispatcher", False, False, "Machine scheduling and dispatch.", {}),
    "MACHINE_OPERATOR": ("Machine operator", False, False, "Meter, fuel, downtime.", {}),
    "MAINTENANCE_CHECKER": ("Maintenance checker", False, False, "Verifies repair readiness.", {}),
    "AP_AR_MAKER": ("AP/AR maker", True, False, "Invoice/receipt/payment allocations.",
                    {"vendor": ("entity", VIEW + ["view_bank"])}),
    "ACCOUNTANT": ("Accountant", True, False, "Journals, reconciliations, mappings.", {}),
    "FINANCE_CHECKER": ("Finance checker", True, False, "Approves postings, reversals, exports.",
                        {"vendor": ("entity", VIEW + ["view_bank", "approve_bank"])}),
    "MANAGEMENT_VIEWER": ("Management viewer", False, False, "Approved KPIs and scoped reports.",
                          {**MASTER_VIEW, **VENDOR_VIEW, "material_request": ("entity", VIEW), "indent": ("entity", VIEW),
                           "rfq": ("entity", VIEW), "award": ("entity", VIEW), "purchase_order": ("entity", VIEW)}),
    "IT_SUPPORT": ("IT support", False, False, "Helpdesk tickets, access-request triage and system health; no business data.", {}),
    "AUDITOR": ("Auditor", False, False, "Time-bound read and trace access.",
                {**MASTER_VIEW, **VENDOR_VIEW, "material_request": ("entity", VIEW), "indent": ("entity", VIEW),
                 "rfq": ("entity", VIEW), "award": ("entity", VIEW), "purchase_order": ("entity", VIEW)}),
}

# ⭐ Material request approval (client 2026-12-28): purchase, admin and super admin may also approve, besides the project manager
for _code in ('PROCUREMENT_BUYER', 'PROCUREMENT_APPROVER', 'ORG_ADMIN'):
    ROLES[_code][4]['material_request'] = ('entity', sorted(set(ROLES[_code][4].get('material_request', ('entity', []))[1]) | {'list', 'view', 'review', 'approve'}))
# ⭐ Quotation comparison (award) — client 2026-12-28: management / super admin decide the vendor, besides the procurement approver
ROLES['MANAGEMENT_VIEWER'][4]['award'] = ('entity', sorted(set(ROLES['MANAGEMENT_VIEWER'][4].get('award', ('entity', []))[1]) | {'list', 'view', 'approve'}))
AWARD_APPROVER_ROLES = ['PROCUREMENT_APPROVER', 'MANAGEMENT_VIEWER', 'SUPER_ADMIN']
MR_APPROVER_ROLES = ['PROJECT_MANAGER', 'PROCUREMENT_BUYER', 'PROCUREMENT_APPROVER', 'ORG_ADMIN', 'SUPER_ADMIN']
assert len(ROLES) == 40, len(ROLES)  # 38 SRS roles + SUPER_ADMIN + ⭐ IT_SUPPORT (client-requested helpdesk)

# Receiving and quarantine permissions (PR-06/07).
for code in ['GATE_OPERATOR','STORE_KEEPER','STORE_CHECKER']:
    grants = ROLES[code][4]
    grants['purchase_order'] = ('project', VIEW)
    grants['gate_entry'] = ('project', DRAFT if code=='GATE_OPERATOR' else VIEW)
    grants['goods_receipt'] = ('project', DRAFT if code=='STORE_KEEPER' else VIEW + (['approve'] if code=='STORE_CHECKER' else []))
ROLES['STORE_CHECKER'][4]['purchase_order'] = ('project', VIEW + ['close'])
# ⭐ ITM-01 item master: makers add / correct items, checkers (and admin) deactivate; delete = ORG_ADMIN 'administer' only
ROLES['STORE_KEEPER'][4]['item'] = ('entity', VIEW + ['create', 'edit'])
ROLES['PROCUREMENT_BUYER'][4]['item'] = ('entity', VIEW + ['create', 'edit'])
ROLES['STORE_CHECKER'][4]['item'] = ('entity', VIEW + ['edit', 'deactivate'])
ROLES['PROCUREMENT_APPROVER'][4]['item'] = ('entity', VIEW + ['edit', 'deactivate'])
# ⭐ Vendor price list: buyers / vendor admin keep rates; approver deactivates or deletes; stores, project controls,
# finance, management and auditor read them; org admin administers.
ROLES['PROCUREMENT_BUYER'][4]['vendor_price'] = ('entity', VIEW + ['create', 'edit'])
ROLES['VENDOR_ADMIN'][4]['vendor_price'] = ('entity', VIEW + ['create', 'edit'])
ROLES['PROCUREMENT_APPROVER'][4]['vendor_price'] = ('entity', VIEW + ['edit', 'deactivate', 'delete'])
ROLES['ORG_ADMIN'][4]['vendor_price'] = ('entity', VIEW + ['administer'])
for _c in ['STORE_KEEPER', 'STORE_CHECKER', 'PROJECT_MANAGER', 'PMO_PLANNER', 'AP_AR_MAKER', 'FINANCE_CHECKER', 'MANAGEMENT_VIEWER', 'AUDITOR']:
    ROLES[_c][4].setdefault('vendor_price', ('entity', VIEW))
ROLES['PROCUREMENT_BUYER'][4]['purchase_order'] = ('project', DRAFT + ['close'])
for code in ['QA_INSPECTOR','QA_LEAD']:
    ROLES[code][4]['stock_lot'] = ('project', VIEW)
    ROLES[code][4]['raw_material_qc'] = ('project', DRAFT if code=='QA_INSPECTOR' else VIEW + ['approve'])
for code in ['STORE_KEEPER','STORE_CHECKER','SITE_ENGINEER','PROJECT_MANAGER','QA_INSPECTOR','QA_LEAD']:
    ROLES[code][4]['stock_lot']=('project',VIEW)
for code in ['STORE_KEEPER','STORE_CHECKER']:
    ROLES[code][4]['stock_adjustment']=('project',DRAFT if code=='STORE_KEEPER' else VIEW+['approve'])
    ROLES[code][4]['material_issue']=('project',DRAFT+['return'] if code=='STORE_KEEPER' else VIEW+['approve'])
for code in ['SITE_ENGINEER','PROJECT_MANAGER']:
    ROLES[code][4]['material_issue']=('project',VIEW+['receive','return'])

ROLES['PROCUREMENT_APPROVER'][4]['receipt_policy']=('entity',VIEW+['administer'])

# PR-08: store maker -> purchase approver -> gate; credit has its own finance workflow.
ROLES['STORE_KEEPER'][4]['purchase_return'] = ('project', DRAFT)
ROLES['STORE_KEEPER'][4]['purchase_return_pass'] = ('project', VIEW)
ROLES['STORE_CHECKER'][4]['purchase_return'] = ('project', VIEW)
ROLES['STORE_CHECKER'][4]['purchase_return_pass'] = ('project', VIEW)
for code in ['PROCUREMENT_BUYER','PROCUREMENT_APPROVER']:
    ROLES[code][4]['purchase_return'] = ('entity', VIEW + (['approve'] if code=='PROCUREMENT_APPROVER' else []))
    ROLES[code][4]['purchase_return_pass'] = ('entity', VIEW)
ROLES['GATE_OPERATOR'][4]['purchase_return'] = ('project', VIEW)
ROLES['GATE_OPERATOR'][4]['purchase_return_pass'] = ('project', VIEW + ['edit_draft','verify'])
ROLES['AP_AR_MAKER'][4]['purchase_return'] = ('entity', VIEW)
ROLES['AP_AR_MAKER'][4]['purchase_return_credit'] = ('entity', DRAFT)
ROLES['FINANCE_CHECKER'][4]['purchase_return'] = ('entity', VIEW)
ROLES['FINANCE_CHECKER'][4]['purchase_return_credit'] = ('entity', VIEW + ['approve'])
for code in ['MANAGEMENT_VIEWER','AUDITOR']:
    for resource in ['purchase_return','purchase_return_pass','purchase_return_credit']:
        ROLES[code][4][resource] = ('entity', VIEW)

for code in ['PROCUREMENT_BUYER','PROCUREMENT_APPROVER']:
    for resource in ['stock_lot','goods_receipt','gate_entry','raw_material_qc']:
        ROLES[code][4].setdefault(resource, ('entity', VIEW))
    # GRN second approval: purchase verifies the counted receipt after the store checker.
    ROLES[code][4]['goods_receipt'] = ('entity', sorted(set(ROLES[code][4]['goods_receipt'][1]) | {'approve'}))

# PR-09 two-party transfer authority: movement origin, counted receipt destination.
ROLES['STORE_KEEPER'][4]['material_transfer'] = ('project', DRAFT + ['dispatch','receive','close'])
ROLES['STORE_CHECKER'][4]['material_transfer'] = ('project', VIEW + ['approve'])
ROLES['STORE_KEEPER'][4]['transfer_receipt'] = ('project', DRAFT)
ROLES['STORE_CHECKER'][4]['transfer_receipt'] = ('project', VIEW + ['approve'])
ROLES['STORE_KEEPER'][4]['transfer_discrepancy'] = ('project', DRAFT)
ROLES['STORE_CHECKER'][4]['transfer_discrepancy'] = ('project', VIEW + ['approve_origin','approve_destination'])
for code in ['MANAGEMENT_VIEWER','AUDITOR','PROCUREMENT_BUYER','PROCUREMENT_APPROVER','QA_INSPECTOR','QA_LEAD']:
    for resource in ['material_transfer','transfer_receipt','transfer_discrepancy']:
        ROLES[code][4][resource] = ('entity' if code in ['MANAGEMENT_VIEWER','AUDITOR','PROCUREMENT_BUYER','PROCUREMENT_APPROVER'] else 'project', VIEW)

# PR-13: store/admin drafts; independent checker activates; guard verifies actual movement.
ROLES['STORE_KEEPER'][4]['gate_pass']=('project',DRAFT+['amend'])
ROLES['STORE_CHECKER'][4]['gate_pass']=('project',VIEW+['approve'])
ROLES['GATE_OPERATOR'][4]['gate_pass']=('project',VIEW+['edit_draft','verify'])
ROLES['ORG_ADMIN'][4]['gate_pass']=('entity',DRAFT+['amend'])
for code in ['GATE_OPERATOR','ORG_ADMIN']:
    for resource in ['purchase_order','material_transfer','purchase_return_pass']:
        ROLES[code][4].setdefault(resource,('project' if code=='GATE_OPERATOR' else 'entity',VIEW))
for code in ['PROCUREMENT_BUYER','PROCUREMENT_APPROVER','MANAGEMENT_VIEWER','AUDITOR']:
    ROLES[code][4]['gate_pass']=('entity',VIEW)

# PR-14 immutable project stock statements and matching scoped exports.
for code in ['STORE_KEEPER','STORE_CHECKER','PROCUREMENT_BUYER','PROCUREMENT_APPROVER','AUDITOR','MANAGEMENT_VIEWER']:
    scope='project' if code in ['STORE_KEEPER','STORE_CHECKER'] else 'entity'
    ROLES[code][4]['stock_statement']=(scope,VIEW+['generate','export'])
for code in ['AUDITOR','MANAGEMENT_VIEWER']:
    for resource in ['stock_lot','stock_adjustment','material_issue','goods_receipt','raw_material_qc','material_transfer','transfer_receipt','transfer_discrepancy']:
        ROLES[code][4].setdefault(resource,('entity',VIEW))

ROLES['QA_LEAD'][4]['raw_material_qc']=('project',VIEW+['approve','review_origin'])

# PR-10: AP makers allocate accepted receipts; independent finance approves policy and obligations.
ROLES['AP_AR_MAKER'][4]['material_bill']=('entity',DRAFT)
ROLES['FINANCE_CHECKER'][4]['material_bill']=('entity',VIEW+['approve','configure'])
for code in ['AP_AR_MAKER','FINANCE_CHECKER']:
    for resource in ['purchase_order','goods_receipt','raw_material_qc']:
        ROLES[code][4][resource]=('entity',VIEW)
for code in ['AUDITOR','MANAGEMENT_VIEWER','PROCUREMENT_APPROVER']:
    ROLES[code][4]['material_bill']=('entity',VIEW)
# PR-15: auditors and management trace procurement evidence (signed PO copies, MIN/GRN, QC certificates) read-only.
for code in ['AUDITOR','MANAGEMENT_VIEWER']:
    for resource in ['purchase_order','gate_entry','goods_receipt','raw_material_qc','material_request']:
        ROLES[code][4].setdefault(resource,('entity',VIEW))
# PR-16 project pending transactions (live report, identical-filter export, immutable dated snapshots).
for code,scope in [('PROJECT_MANAGER','project'),('PROCUREMENT_BUYER','entity'),('PROCUREMENT_APPROVER','entity'),('STORE_KEEPER','project'),
                   ('STORE_CHECKER','project'),('AP_AR_MAKER','entity'),('FINANCE_CHECKER','entity'),('MANAGEMENT_VIEWER','entity'),('AUDITOR','entity')]:
    ROLES[code][4]['pending_report']=(scope,VIEW+['export']+([] if code=='AUDITOR' else ['generate']))
# Project managers own demand follow-up: read the procurement pipeline of their projects.
for resource in ['rfq','award','purchase_order','gate_entry','goods_receipt','raw_material_qc','stock_lot','purchase_return','material_transfer']:
    ROLES['PROJECT_MANAGER'][4].setdefault(resource,('project',VIEW))
# PR-17 vendor-wise report: buyers / finance / management across the entity, project managers for their projects.
for code,scope in [('PROCUREMENT_BUYER','entity'),('PROCUREMENT_APPROVER','entity'),('AP_AR_MAKER','entity'),('FINANCE_CHECKER','entity'),
                   ('MANAGEMENT_VIEWER','entity'),('AUDITOR','entity'),('PROJECT_MANAGER','project')]:
    ROLES[code][4]['vendor_report']=(scope,VIEW+['export'])
# Finance reconciles vendor balances: read returns and their credit cases across the entity.
for code in ['AP_AR_MAKER','FINANCE_CHECKER','MANAGEMENT_VIEWER','AUDITOR','PROCUREMENT_BUYER','PROCUREMENT_APPROVER']:
    for resource in ['purchase_return','purchase_return_credit']:
        ROLES[code][4].setdefault(resource,('entity',VIEW))
# SRS PR-17 actors include the buyer: read posted supplier invoices to follow up vendor balances (no AP actions).
ROLES['PROCUREMENT_BUYER'][4].setdefault('material_bill',('entity',VIEW))
# PR-18 material-wise report: store and project controls for their projects; buyers, management and auditors entity-wide.
for code,scope in [('STORE_KEEPER','project'),('STORE_CHECKER','project'),('PROJECT_MANAGER','project'),('PMO_PLANNER','project'),
                   ('PROCUREMENT_BUYER','entity'),('MANAGEMENT_VIEWER','entity'),('AUDITOR','entity')]:
    ROLES[code][4]['material_report']=(scope,VIEW+['export'])
    ROLES[code][4].setdefault('stock_lot',(scope,VIEW))
# PR-19 material rate history: buyers / approvers / finance / management / auditor entity-wide; estimators (PMO) and PMs per project.
for code,scope in [('PROCUREMENT_BUYER','entity'),('PROCUREMENT_APPROVER','entity'),('AP_AR_MAKER','entity'),('FINANCE_CHECKER','entity'),
                   ('MANAGEMENT_VIEWER','entity'),('AUDITOR','entity'),('PMO_PLANNER','project'),('PROJECT_MANAGER','project')]:
    ROLES[code][4]['rate_history']=(scope,VIEW+['export'])
# Estimators compare quoted and ordered rates of their projects (read-only).
for resource in ['rfq','purchase_order']:
    ROLES['PMO_PLANNER'][4].setdefault(resource,('project',VIEW))
# PR-20 material estimate baseline (project controls prepare, project manager approves) and consumption & costing report.
ROLES['PMO_PLANNER'][4]['material_estimate']=('project',DRAFT)
ROLES['PROJECT_MANAGER'][4]['material_estimate']=('project',VIEW+['approve'])
for code in ['MANAGEMENT_VIEWER','AUDITOR','PROCUREMENT_BUYER','FINANCE_CHECKER']:
    ROLES[code][4].setdefault('material_estimate',('entity',VIEW))
for code,scope in [('PMO_PLANNER','project'),('PROJECT_MANAGER','project'),('STORE_CHECKER','project'),('MANAGEMENT_VIEWER','entity'),
                   ('AUDITOR','entity'),('FINANCE_CHECKER','entity')]:
    ROLES[code][4]['consumption_report']=(scope,VIEW+['export'])
    ROLES[code][4].setdefault('material_issue',(scope,VIEW))
# PR-21 procurement MIS: management publishes dated snapshots; PMs for their projects; approver, finance and auditor read/export.
for code,scope,extra in [('MANAGEMENT_VIEWER','entity',['generate']),('PROJECT_MANAGER','project',['generate']),('PROCUREMENT_APPROVER','entity',['generate']),
                         ('FINANCE_CHECKER','entity',[]),('AUDITOR','entity',[])]:
    ROLES[code][4]['procurement_mis']=(scope,VIEW+['export']+extra)
# The MIS summarises these reports with the reader's own scope (each KPI is hidden when its source report is not readable).
for code in ['MANAGEMENT_VIEWER','PROCUREMENT_APPROVER','FINANCE_CHECKER','AUDITOR']:
    ROLES[code][4].setdefault('pending_report',('entity',VIEW+['export']))
# Client free-issue material register: planner drafts schedules and reconciliation statements, PM approves, stores receive
# from the department (into QC) and return to it; billing engineers carry recoveries into RA bills; oversight reads/exports.
ROLES['PMO_PLANNER'][4]['free_issue']=('project',DRAFT+['export'])
ROLES['BILLING_ENGINEER'][4]['free_issue']=('project',DRAFT+['export'])
ROLES['PROJECT_MANAGER'][4]['free_issue']=('project',VIEW+['approve','export'])
ROLES['STORE_KEEPER'][4]['free_issue']=('project',VIEW+['receive','return_client'])
ROLES['STORE_CHECKER'][4]['free_issue']=('project',VIEW)
ROLES['QA_LEAD'][4].setdefault('free_issue',('project',VIEW))
for code in ['MANAGEMENT_VIEWER','AUDITOR','FINANCE_CHECKER']:
    ROLES[code][4]['free_issue']=('entity',VIEW+['export'])

# Govt tender register and independently approved client agreements.
for resource in ['tender','client_agreement']:
    for code in ['PMO_PLANNER','CONTRACTS_MAKER']:
        ROLES[code][4][resource]=('project',DRAFT)
    ROLES['PROJECT_MANAGER'][4][resource]=('project',VIEW+['approve'])
    for code in ['MANAGEMENT_VIEWER','AUDITOR','FINANCE_CHECKER']:
        ROLES[code][4][resource]=('entity',VIEW)

# EMD / BG / deposits: records and bank confirmations are independently finance checked.
for resource in ['contract_security','contract_security_action']:
    for code in ['PMO_PLANNER','CONTRACTS_MAKER']:
        ROLES[code][4][resource]=('project',DRAFT)
    ROLES['AP_AR_MAKER'][4][resource]=('entity',DRAFT)
    ROLES['FINANCE_CHECKER'][4][resource]=('entity',VIEW+['approve'])
    ROLES['PROJECT_MANAGER'][4][resource]=('project',VIEW)
    for code in ['MANAGEMENT_VIEWER','AUDITOR']:
        ROLES[code][4][resource]=('entity',VIEW)
for resource in ['tender','client_agreement']:
    ROLES['AP_AR_MAKER'][4][resource]=('entity',VIEW)

# PL-02 shared entity masters; project copies and client BOQs retain project-specific authority.
for resource in ['work_category','work_catalogue','schedule_of_rates']:
    for code in ['PMO_PLANNER','CONTRACTS_MAKER']:
        ROLES[code][4][resource]=('entity',DRAFT+['archive'])
    ROLES['PROJECT_MANAGER'][4][resource]=('entity',VIEW+['approve'])
    for code in ['FINANCE_CHECKER','MANAGEMENT_VIEWER','AUDITOR']:
        ROLES[code][4][resource]=('entity',VIEW)
ROLES['PMO_PLANNER'][4]['wbs']=('project',DRAFT)
for code in ['PMO_PLANNER','CONTRACTS_MAKER','PROJECT_MANAGER','SITE_ENGINEER']:
    ROLES[code][4]['project_work_binding']=('project',VIEW)
for code in ['FINANCE_CHECKER','MANAGEMENT_VIEWER','AUDITOR']:
    ROLES[code][4]['project_work_binding']=('entity',VIEW)
for code in ['PMO_PLANNER','CONTRACTS_MAKER']:
    ROLES[code][4]['client_boq']=('project',DRAFT)
ROLES['PROJECT_MANAGER'][4]['client_boq']=('project',VIEW+['approve'])
for code in ['FINANCE_CHECKER','MANAGEMENT_VIEWER','AUDITOR']:
    ROLES[code][4]['client_boq']=('entity',VIEW)

# PL-01 Project Master: PMO / org admin run the lifecycle; PM sees own projects and requests closed-project corrections.
PM_ADMIN = ["list", "view", "create_draft", "edit_draft", "manage_team", "activate", "close", "export"]
ROLES['ORG_ADMIN'][4]['project_master'] = ('entity', PM_ADMIN)
ROLES['ORG_ADMIN'][4]['project_correction'] = ('entity', VIEW + ['approve'])
ROLES['PMO_PLANNER'][4]['project_master'] = ('entity', PM_ADMIN)
ROLES['PMO_PLANNER'][4]['project_correction'] = ('project', VIEW)
ROLES['HR_ADMIN'][4]['project_master'] = ('entity', [a for a in PM_ADMIN if a != 'close'])  # client 2027-01-02: HR adds projects (no closing)
ROLES['PROJECT_MANAGER'][4]['project_master'] = ('project', VIEW + ['export', 'manage_team'])  # PM builds the team of own project
ROLES['PROJECT_MANAGER'][4]['project_correction'] = ('project', DRAFT)
for code in ['MANAGEMENT_VIEWER', 'AUDITOR']:
    ROLES[code][4]['project_master'] = ('entity', VIEW + ['export'])
    ROLES[code][4]['project_correction'] = ('entity', VIEW)
for code in ['SITE_ENGINEER', 'CONTRACTS_MAKER', 'BILLING_ENGINEER', 'STORE_KEEPER']:
    ROLES[code][4]['project_master'] = ('project', VIEW)

# PL-08 WBS revisions: planner raises, PM approves structural changes of published / referenced nodes.
ROLES['PMO_PLANNER'][4]['wbs_change'] = ('project', DRAFT)
ROLES['PROJECT_MANAGER'][4]['wbs_change'] = ('project', VIEW + ['approve'])
ROLES['PROJECT_MANAGER'][4]['wbs'] = ('entity', VIEW)
for code in ['MANAGEMENT_VIEWER', 'AUDITOR', 'ORG_ADMIN']:
    ROLES[code][4]['wbs_change'] = ('entity', VIEW)

# PL-09/10/11 planning & scheduling: planner prepares revisions, PM approves baseline / revised plans and records progress.
ROLES['PMO_PLANNER'][4]['schedule'] = ('project', DRAFT + ['progress'])
ROLES['PROJECT_MANAGER'][4]['schedule'] = ('project', VIEW + ['approve', 'progress'])
for code in ['SITE_ENGINEER', 'CONTRACTS_MAKER', 'BILLING_ENGINEER', 'QA_LEAD', 'STORE_KEEPER']:
    ROLES[code][4]['schedule'] = ('project', VIEW)
for code in ['MANAGEMENT_VIEWER', 'AUDITOR', 'ORG_ADMIN']:
    ROLES[code][4]['schedule'] = ('entity', VIEW)

# PL-06 DPR: site engineer reports, PM reviews; planners / QA / contracts / billing read.
ROLES['SITE_ENGINEER'][4]['dpr'] = ('project', DRAFT)
ROLES['PROJECT_MANAGER'][4]['dpr'] = ('project', VIEW + ['approve'])
for code in ['PMO_PLANNER', 'CONTRACTS_MAKER', 'BILLING_ENGINEER', 'QA_LEAD', 'QA_INSPECTOR']:
    ROLES[code][4]['dpr'] = ('project', VIEW)
for code in ['MANAGEMENT_VIEWER', 'AUDITOR', 'ORG_ADMIN']:
    ROLES[code][4]['dpr'] = ('entity', VIEW)

# PL-05 drawings: PMO / document controller registers, uploads and issues; PM technically reviews; site teams view + acknowledge.
ROLES['PMO_PLANNER'][4]['drawing'] = ('project', DRAFT + ['issue'])
ROLES['PROJECT_MANAGER'][4]['drawing'] = ('project', VIEW + ['approve'])
for code in ['SITE_ENGINEER', 'QA_INSPECTOR', 'QA_LEAD', 'CONTRACTS_MAKER', 'BILLING_ENGINEER', 'STORE_KEEPER', 'MEASUREMENT_CHECKER']:
    ROLES[code][4]['drawing'] = ('project', VIEW)
for code in ['MANAGEMENT_VIEWER', 'AUDITOR', 'ORG_ADMIN']:
    ROLES[code][4]['drawing'] = ('entity', VIEW)

# PL-03/04 estimates & rate analysis: planner estimates, PM reviews the budget baseline; rate master by planner / buyer.
ROLES['PMO_PLANNER'][4]['estimate'] = ('project', DRAFT + ['export'])
ROLES['PROJECT_MANAGER'][4]['estimate'] = ('project', VIEW + ['approve', 'export'])
ROLES['PMO_PLANNER'][4]['resource_rate'] = ('entity', ['list', 'view', 'create_draft'])
ROLES['PROCUREMENT_BUYER'][4]['resource_rate'] = ('entity', ['list', 'view', 'create_draft'])
for code in ['PROJECT_MANAGER', 'CONTRACTS_MAKER', 'BILLING_ENGINEER', 'FINANCE_CHECKER']:
    ROLES[code][4]['resource_rate'] = ('entity', VIEW)
for code in ['CONTRACTS_MAKER', 'BILLING_ENGINEER', 'SITE_ENGINEER']:
    ROLES[code][4]['estimate'] = ('project', VIEW)
for code in ['MANAGEMENT_VIEWER', 'AUDITOR', 'ORG_ADMIN', 'FINANCE_CHECKER']:
    ROLES[code][4]['estimate'] = ('entity', VIEW + ['export'])
for code in ['MANAGEMENT_VIEWER', 'AUDITOR']:
    ROLES[code][4]['resource_rate'] = ('entity', VIEW)

# PL-07 budgets & forecasts: project controls (PMO) prepares, finance checker approves; PM / PMO publish forecasts.
ROLES['PMO_PLANNER'][4]['budget'] = ('project', DRAFT + ['forecast'])
ROLES['PROJECT_MANAGER'][4]['budget'] = ('project', VIEW + ['forecast'])
ROLES['FINANCE_CHECKER'][4]['budget'] = ('entity', VIEW + ['approve'])
for code in ['MANAGEMENT_VIEWER', 'AUDITOR', 'ORG_ADMIN', 'ACCOUNTANT']:
    ROLES[code][4]['budget'] = ('entity', VIEW)
for code in ['CONTRACTS_MAKER', 'BILLING_ENGINEER']:
    ROLES[code][4]['budget'] = ('project', VIEW)

# Govt contract administration: contracts / PMO draft terms, EOT and claims; PM approves; billing + finance handle advances & PV.
for code in ['CONTRACTS_MAKER', 'PMO_PLANNER']:
    ROLES[code][4]['contract_terms'] = ('project', DRAFT)
    ROLES[code][4]['eot'] = ('project', DRAFT)
for code in ['CONTRACTS_MAKER', 'BILLING_ENGINEER']:
    ROLES[code][4]['contract_advance'] = ('project', DRAFT + ['recover'])
    ROLES[code][4]['price_variation'] = ('project', DRAFT)
ROLES['PROJECT_MANAGER'][4].update({'contract_terms': ('project', VIEW + ['approve']), 'eot': ('project', VIEW + ['approve']),
                                    'contract_advance': ('project', VIEW), 'price_variation': ('project', VIEW + ['approve']),
                                    'ie_inspection': ('project', VIEW + ['create_draft', 'respond', 'close'])})
ROLES['FINANCE_CHECKER'][4].update({'contract_advance': ('entity', VIEW + ['approve']), 'contract_terms': ('entity', VIEW), 'price_variation': ('entity', VIEW), 'eot': ('entity', VIEW)})
for code in ['QA_INSPECTOR', 'SITE_ENGINEER']:
    ROLES[code][4]['ie_inspection'] = ('project', VIEW + ['create_draft', 'respond'])
ROLES['QA_LEAD'][4]['ie_inspection'] = ('project', VIEW + ['create_draft', 'respond', 'close'])
for code in ['PMO_PLANNER', 'CONTRACTS_MAKER', 'BILLING_ENGINEER']:
    ROLES[code][4].setdefault('ie_inspection', ('project', VIEW))
ROLES['BILLING_ENGINEER'][4].update({'contract_terms': ('project', VIEW), 'eot': ('project', VIEW)})
for code in ['MANAGEMENT_VIEWER', 'AUDITOR', 'ORG_ADMIN']:
    for res in ['contract_terms', 'eot', 'ie_inspection', 'contract_advance', 'price_variation']:
        ROLES[code][4][res] = ('entity', VIEW)

# ⭐ Bridge registers: planner sets up elements; site engineers / QA record stages; QA lead / PM verify; BBS approved by PM.
ROLES['PMO_PLANNER'][4]['bridge_register'] = ('project', VIEW + ['create_draft', 'edit_draft'])
for code in ['SITE_ENGINEER', 'QA_INSPECTOR']:
    ROLES[code][4]['bridge_register'] = ('project', VIEW + ['create_draft'])
for code in ['QA_LEAD', 'PROJECT_MANAGER']:
    ROLES[code][4]['bridge_register'] = ('project', VIEW + ['create_draft', 'verify'])
for code in ['SITE_ENGINEER', 'PMO_PLANNER']:
    ROLES[code][4]['bbs'] = ('project', DRAFT)
ROLES['PROJECT_MANAGER'][4]['bbs'] = ('project', VIEW + ['approve'])
for code in ['STORE_KEEPER', 'BILLING_ENGINEER', 'CONTRACTS_MAKER', 'QA_LEAD', 'QA_INSPECTOR']:
    ROLES[code][4]['bbs'] = ('project', VIEW)
    ROLES[code][4].setdefault('bridge_register', ('project', VIEW))
for code in ['MANAGEMENT_VIEWER', 'AUDITOR', 'ORG_ADMIN']:
    ROLES[code][4]['bridge_register'] = ('entity', VIEW)
    ROLES[code][4]['bbs'] = ('entity', VIEW)

# WK-01: contracts maker → PM technical review → finance approval; maker records signed release.
for resource in ['work_order', 'wo_variation']:
    ROLES['CONTRACTS_MAKER'][4][resource] = ('project', DRAFT + ['export'] + (['release', 'close'] if resource == 'work_order' else []))
    ROLES['PROJECT_MANAGER'][4][resource] = ('project', VIEW + ['approve'])
    ROLES['FINANCE_CHECKER'][4][resource] = ('entity', VIEW + ['approve'])
    for code in ['SITE_ENGINEER', 'MEASUREMENT_CHECKER', 'BILLING_ENGINEER', 'PMO_PLANNER']:
        ROLES[code][4][resource] = ('project', VIEW)
    for code in ['MANAGEMENT_VIEWER', 'AUDITOR']:
        ROLES[code][4][resource] = ('entity', VIEW)

for code in ['PROJECT_MANAGER', 'FINANCE_CHECKER', 'MANAGEMENT_VIEWER', 'AUDITOR', 'BILLING_ENGINEER', 'PMO_PLANNER']:
    scope, actions = ROLES[code][4]['work_order']
    ROLES[code][4]['work_order'] = (scope, actions + ['export'])

# WK-02 deployment and WK-03 independent measurement verification.
for code in ['SITE_ENGINEER', 'LABOUR_SUPERVISOR']:
    ROLES[code][4]['labour_report'] = ('project', DRAFT + ['export'])
    ROLES[code][4].setdefault('work_order', ('project', VIEW))
ROLES['PROJECT_MANAGER'][4]['labour_report'] = ('project', VIEW + ['approve', 'approve_attendance', 'export'])
ROLES['MEASUREMENT_CHECKER'][4]['labour_report'] = ('project', VIEW + ['approve_attendance', 'export'])
ROLES['SITE_ENGINEER'][4]['measurement'] = ('project', DRAFT + ['export'])
ROLES['MEASUREMENT_CHECKER'][4]['measurement'] = ('project', VIEW + ['approve', 'export'])
for res in ['labour_report', 'measurement']:
    for code in ['CONTRACTS_MAKER', 'PMO_PLANNER', 'BILLING_ENGINEER']:
        ROLES[code][4].setdefault(res, ('project', VIEW + ['export']))
    ROLES['PROJECT_MANAGER'][4].setdefault(res, ('project', VIEW + ['export']))
    for code in ['FINANCE_CHECKER', 'MANAGEMENT_VIEWER', 'AUDITOR']:
        ROLES[code][4][res] = ('entity', VIEW + ['export'])

for code in ['SITE_ENGINEER','LABOUR_SUPERVISOR']:
    ROLES[code][4]['contract_attendance']=('project',DRAFT)
for code in ['PROJECT_MANAGER','MEASUREMENT_CHECKER']:
    ROLES[code][4]['contract_attendance']=('project',VIEW+['approve_attendance'])

# WK-04 completion authority and separately approved snag waivers.
ROLES['SITE_ENGINEER'][4]['completion_certificate']=('project',DRAFT+['export'])
ROLES['PROJECT_MANAGER'][4]['completion_certificate']=('project',VIEW+['approve','export'])
for code in ['CONTRACTS_MAKER','BILLING_ENGINEER','MEASUREMENT_CHECKER','PMO_PLANNER']:
    ROLES[code][4]['completion_certificate']=('project',VIEW+['export'])
for code in ['FINANCE_CHECKER','MANAGEMENT_VIEWER','AUDITOR']:
    ROLES[code][4]['completion_certificate']=('entity',VIEW+['export'])
for code in ['SITE_ENGINEER','CONTRACTS_MAKER']:
    ROLES[code][4]['wo_snag']=('project',VIEW+['create_draft'])
    ROLES[code][4]['wo_snag_waiver']=('project',DRAFT)
ROLES['PROJECT_MANAGER'][4]['wo_snag']=('project',VIEW+['close'])
ROLES['PROJECT_MANAGER'][4]['wo_snag_waiver']=('project',VIEW+['approve'])
for code in ['MEASUREMENT_CHECKER','BILLING_ENGINEER','PMO_PLANNER']:
    ROLES[code][4]['wo_snag']=('project',VIEW)
    ROLES[code][4]['wo_snag_waiver']=('project',VIEW)
for code in ['FINANCE_CHECKER','MANAGEMENT_VIEWER','AUDITOR']:
    ROLES[code][4]['wo_snag']=('entity',VIEW)
    ROLES[code][4]['wo_snag_waiver']=('entity',VIEW)

# WK-05 explicit publication/release, with own-party external reads only.
ROLES['CONTRACTS_MAKER'][4]['contract_document']=('project',VIEW+['create_draft','edit_draft','publish','export'])
for code in ['PROJECT_MANAGER','SITE_ENGINEER','MEASUREMENT_CHECKER','BILLING_ENGINEER','PMO_PLANNER']:
    ROLES[code][4]['contract_document']=('project',VIEW+['export'])
for code in ['FINANCE_CHECKER','MANAGEMENT_VIEWER','AUDITOR']:
    ROLES[code][4]['contract_document']=('entity',VIEW+['export'])
ROLES['CONTRACTOR_EXTERNAL'][4]['work_order']=('party',VIEW)
ROLES['CONTRACTOR_EXTERNAL'][4]['contract_document']=('party',VIEW)

# WK06 certified bills and independently confirmed settlement instructions.
for code,scope in [('AP_AR_MAKER','entity'),('CONTRACTS_MAKER','project')]:
    ROLES[code][4]['contractor_bill']=(scope,DRAFT+['export'])
    ROLES[code][4]['contractor_settlement']=(scope,DRAFT+['export'])
for code,scope in [('BILLING_ENGINEER','project'),('FINANCE_CHECKER','entity')]:
    ROLES[code][4]['contractor_bill']=(scope,VIEW+['approve','export'])
ROLES['FINANCE_CHECKER'][4]['contractor_settlement']=('entity',VIEW+['approve','export'])
for code in ['PROJECT_MANAGER','SITE_ENGINEER','MEASUREMENT_CHECKER','PMO_PLANNER']:
    ROLES[code][4]['contractor_bill']=('project',VIEW+['export'])
for code in ['MANAGEMENT_VIEWER','AUDITOR']:
    ROLES[code][4]['contractor_bill']=('entity',VIEW+['export'])
    ROLES[code][4]['contractor_settlement']=('entity',VIEW+['export'])
for code in ['AP_AR_MAKER','CONTRACTS_MAKER','BILLING_ENGINEER','FINANCE_CHECKER','MANAGEMENT_VIEWER','AUDITOR']:
    ROLES[code][4]['contract_finance']=('project' if code in ['CONTRACTS_MAKER','BILLING_ENGINEER'] else 'entity',VIEW)

# WK07–10 financial reports require explicit financial scope; operational MIS stays broadly scoped.
for code,scope in [('AP_AR_MAKER','entity'),('CONTRACTS_MAKER','project'),('BILLING_ENGINEER','project'),('FINANCE_CHECKER','entity'),('MANAGEMENT_VIEWER','entity'),('AUDITOR','entity')]:
    for res in ['cash_flow','cost_to_complete']:
        ROLES[code][4][res]=(scope,VIEW+['export']+([] if code=='AUDITOR' else ['edit_draft','publish']))
for code,scope in [('PROJECT_MANAGER','project'),('PMO_PLANNER','project'),('CONTRACTS_MAKER','project'),('BILLING_ENGINEER','project'),('SITE_ENGINEER','project'),('MEASUREMENT_CHECKER','project'),('AP_AR_MAKER','entity'),('FINANCE_CHECKER','entity'),('MANAGEMENT_VIEWER','entity'),('AUDITOR','entity')]:
    ROLES[code][4]['contract_schedule']=(scope,VIEW+['export'])
    ROLES[code][4]['contracts_mis']=(scope,VIEW+['export']+([] if code in ['SITE_ENGINEER','MEASUREMENT_CHECKER','AUDITOR'] else ['publish']))
# Financial makers need the signed WO and verified MB supporting contractor AP entry.
for res in ['work_order','measurement']:
    ROLES['AP_AR_MAKER'][4][res]=('entity',VIEW)

from vendors.integration import extend_roles as _vendor_roles
_vendor_roles(ROLES)

# QC/Snags and approved bridge QA criteria share the existing scoped resolver.
from quality.integration import extend_roles as _quality_roles
from snags.integration import extend_roles as _snag_roles
from bridge_quality.integration import extend_roles as _bridge_quality_roles
_quality_roles(ROLES)
_snag_roles(ROLES)
_bridge_quality_roles(ROLES)

# SL-01–07 client billing: billing engineer → PM review, finance confirms certificates and posts receipts.
from sales.integration import extend_roles as _sales_roles
_sales_roles(ROLES)

# LB-01–07 labour: supervisor rosters → site engineer / PM confirm; payroll → rate checker / finance; AP disburses.
from labour.integration import extend_roles as _labour_roles
_labour_roles(ROLES)

# AS-01–06 assets: custodian registers / issues; PM approves custody; finance verifies cost, disposals, depreciation; maintenance checker verifies jobs.
from assets.integration import extend_roles as _asset_roles
_asset_roles(ROLES)

# MC-01–10 plant: dispatcher runs fleet / schedule / work orders; operator logs; site engineer verifies logs; maintenance checker verifies
# specs, meter resets, return to service, services and repairs; PM approves activation, hire exceptions, repair estimates, work orders.
from plant.integration import extend_roles as _plant_roles
_plant_roles(ROLES)

# HR-01 / 02 / 04 / 14: HR admin runs master, changes, exits, documents, transfers, recruitment; payroll sees pay section only;
# managers approve transfers (releasing / receiving) and exits; employees see and request on their own record (self scope).
from hr.integration import extend_roles as _hr_roles
_hr_roles(ROLES)

# AC-01 / 02 / 08 / 13: accountant prepares accounts, groups, posting policy and journals; finance checker approves, reverses,
# signs the posting policy and locks periods; AP/AR maker, management and auditor read the books.
from accounting.integration import extend_roles as _accounting_roles
_accounting_roles(ROLES)

# ⭐ IT-01..06 helpdesk: IT support works tickets and health; company administrators approve access requests (IAM rules).
from helpdesk.integration import extend_roles as _helpdesk_roles
_helpdesk_roles(ROLES)

# ⭐ SEC-01..08 Security & Guards (client request 2026-12-25): security officer runs posts, roster, gate registers, patrols and
# incidents for their projects; guards log the gate; PM closes incidents; store keeper reads vehicles; management reads all.
from security.integration import extend_roles as _security_roles
_security_roles(ROLES)
# ⭐ FAC-01..06 Facility O&M (FOB / skywalk lifts, ticket counter, mess) — client request 2026-12-26
from facility.integration import extend_roles as _facility_roles
_facility_roles(ROLES)

# AUTO-05 data-entry metrics (completion time, prefill, corrections): company admin and management read.
from autofill.integration import extend_roles as _autofill_roles
_autofill_roles(ROLES)

# Reports → Audit trail (NFR-03 viewer): auditor and company admin, entity-scoped, read + export.
from core.audit_api import extend_roles as _audit_roles
_audit_roles(ROLES)

# Structure design engineer (client request 2026-12-22): HO bridge design team prepares and revises drawings, design quantities
# (estimates) and material estimates for submission to the project manager; reads the project master, WBS, schedules, DPRs and
# the bridge register so designs follow site progress. No approval, issue, purchase or pay authority.
# ⭐ Client request (Sumit Chouhan, Omkareshwar): designers also run the site paperwork of their projects —
# weekly / monthly progress report and material planning (Projects), site handling (Work & Contractors),
# QAP (Quality), and purchase bills for the PWD RA bill (Sales & Billing). Drawings / estimates keep their own rules above.
_X = ['export']
_DESIGN_SITE = {
    'dpr': ('project', DRAFT + _X), 'schedule': ('project', VIEW + ['progress']), 'budget': ('project', VIEW),
    'material_request': ('project', DRAFT), 'material_report': ('project', VIEW + _X), 'consumption_report': ('project', VIEW + _X),
    'stock_lot': ('project', VIEW), 'material_bill': ('project', VIEW + _X), 'goods_receipt': ('project', VIEW), 'purchase_order': ('project', VIEW),
    'work_order': ('project', VIEW + _X), 'wo_variation': ('project', VIEW), 'labour_report': ('project', DRAFT + _X),
    'measurement': ('project', DRAFT + _X), 'contract_attendance': ('project', DRAFT), 'contract_document': ('project', VIEW + _X),
    'contract_schedule': ('project', VIEW + _X), 'contracts_mis': ('project', VIEW + _X), 'contractor_bill': ('project', VIEW + _X),
    'completion_certificate': ('project', VIEW + _X), 'wo_snag': ('project', VIEW + ['create_draft']),
    'bridge_quality_plan': ('project', DRAFT + _X), 'bridge_quality_record': ('project', DRAFT + _X + ['execute']),
    'qc_inspection': ('project', DRAFT + _X), 'qc_template': ('project', VIEW + _X), 'quality_snag': ('project', DRAFT + _X),
    'sales_order': ('project', VIEW), 'client_measurement': ('project', DRAFT + _X), 'ra_bill': ('project', ['list', 'view', 'create_draft', 'edit_draft', 'export']),
    'client_certificate': ('project', VIEW), 'sales_mis': ('project', VIEW + _X),
}
ROLES['STRUCTURAL_DESIGN_ENGINEER'] = ('Structure design engineer', False, False,
    'Bridge structural design: drafts and revises drawings, design quantities and material estimates for PM approval; reads '
    'project master, WBS, schedules, DPRs and the bridge register.',
    {**MASTER_VIEW, 'drawing': ('project', DRAFT), 'estimate': ('project', DRAFT + ['export']), 'material_estimate': ('project', DRAFT),
     'bridge_register': ('project', VIEW), 'schedule': ('project', VIEW), 'dpr': ('project', VIEW), 'project_master': ('project', VIEW),
     'resource_rate': ('entity', VIEW), **_DESIGN_SITE})
# Assistant structure designer: prepares drawing / quantity drafts for the design engineer; cannot submit them for approval.
_PREP = ['list', 'view', 'create_draft', 'edit_draft']
ROLES['ASSISTANT_STRUCTURAL_DESIGNER'] = ('Assistant structure designer', False, False,
    'Prepares drawing, design-quantity and material-estimate drafts for the structure design engineer (no submit); reads project '
    'master, WBS, schedules, DPRs and the bridge register.',
    {**MASTER_VIEW, 'drawing': ('project', _PREP), 'estimate': ('project', _PREP), 'material_estimate': ('project', _PREP),
     'bridge_register': ('project', VIEW), 'schedule': ('project', VIEW), 'dpr': ('project', VIEW), 'project_master': ('project', VIEW),
     **_DESIGN_SITE})
