"""Module visibility per role (drives the web/app module launcher and sidebar).

This is navigation only: every API call is still authorised by RBAC grants (iam.authz). Mapping follows
the SRS role descriptions (pp. 11–13). SUPER_ADMIN sees every module.
"""
MGMT = {"MANAGEMENT_VIEWER", "AUDITOR"}
EXTERNAL = {"VENDOR_EXTERNAL", "CONTRACTOR_EXTERNAL", "CLIENT_EXTERNAL"}
DESIGN = {"STRUCTURAL_DESIGN_ENGINEER", "ASSISTANT_STRUCTURAL_DESIGNER"}  # drawings / estimates in Projects; material estimates in Procurement

MODULES: dict[str, set[str]] = {
    "procurement": {"PROJECT_MANAGER", "PMO_PLANNER", "SITE_ENGINEER", "PROCUREMENT_BUYER", "PROCUREMENT_APPROVER",
                    "STORE_KEEPER", "STORE_CHECKER", "GATE_OPERATOR", "QA_INSPECTOR", "QA_LEAD", "AP_AR_MAKER", "FINANCE_CHECKER", *MGMT, *DESIGN, "ORG_ADMIN"},
    "vendors": {"QA_LEAD", "QA_INSPECTOR", "PROJECT_MANAGER", "CONTRACTS_MAKER", "PROCUREMENT_BUYER", "PROCUREMENT_APPROVER", "VENDOR_ADMIN", "AP_AR_MAKER",
                "FINANCE_CHECKER", *MGMT},
    "projects": {"AP_AR_MAKER", "FINANCE_CHECKER", "CONTRACTS_MAKER", "PROJECT_MANAGER", "PMO_PLANNER", "SITE_ENGINEER", "MEASUREMENT_CHECKER", "BILLING_ENGINEER", *MGMT,
                 *DESIGN, "STORE_KEEPER", "QA_INSPECTOR", "QA_LEAD", "ACCOUNTANT", "ORG_ADMIN"},
    "contracts": {"LABOUR_SUPERVISOR", "FINANCE_CHECKER", "PMO_PLANNER", "PROJECT_MANAGER", "SITE_ENGINEER", "MEASUREMENT_CHECKER", "CONTRACTS_MAKER", "CONTRACTOR_EXTERNAL",
                  "BILLING_ENGINEER", "AP_AR_MAKER", "QA_INSPECTOR", "QA_LEAD", *DESIGN, *MGMT},
    "quality": {"PROJECT_MANAGER", "SITE_ENGINEER", "QA_INSPECTOR", "QA_LEAD", "LABOUR_SUPERVISOR", "PMO_PLANNER", "CONTRACTS_MAKER", "MEASUREMENT_CHECKER", *DESIGN, *MGMT},
    "sales": {"SALES_EXECUTIVE", "BILLING_ENGINEER", "CLIENT_EXTERNAL", "PROJECT_MANAGER", "AP_AR_MAKER", "FINANCE_CHECKER", "ACCOUNTANT",
              "MEASUREMENT_CHECKER", "SITE_ENGINEER", "PMO_PLANNER", *DESIGN, *MGMT},
    "accounts": {"AP_AR_MAKER", "ACCOUNTANT", "FINANCE_CHECKER", "ORG_ADMIN", *MGMT},
    "hr": {"EMPLOYEE_SELF", "LINE_MANAGER", "PROJECT_MANAGER", "SITE_ENGINEER", "HR_ADMIN", "BENEFITS_ADMIN", "PAYROLL_MAKER", "PAYROLL_CHECKER",
           "FINANCE_CHECKER", "REDEVELOPMENT_OFFICER", "PARKING_OPERATOR", *MGMT},
    "labour": {"LABOUR_SUPERVISOR", "LABOUR_RATE_CHECKER", "SITE_ENGINEER", "PROJECT_MANAGER", "HR_ADMIN", "PAYROLL_MAKER", "PAYROLL_CHECKER",
               "AP_AR_MAKER", "FINANCE_CHECKER", "PMO_PLANNER", *MGMT},
    "assets": {"ASSET_CUSTODIAN", "STORE_KEEPER", "SITE_ENGINEER", "PROJECT_MANAGER", "MAINTENANCE_CHECKER", "FINANCE_CHECKER", "ACCOUNTANT",
               "AP_AR_MAKER", "ORG_ADMIN", *MGMT},  # ORG_ADMIN: ⭐ insurance & policies register
    "plant": {"PLANT_DISPATCHER", "MACHINE_OPERATOR", "MAINTENANCE_CHECKER", "PROJECT_MANAGER", "SITE_ENGINEER", "STORE_KEEPER", "STORE_CHECKER",
              "FINANCE_CHECKER", "ACCOUNTANT", "AP_AR_MAKER", *MGMT},
    "security": {"SECURITY_OFFICER", "SECURITY_GUARD", "RECEPTIONIST", "PROJECT_MANAGER", "STORE_KEEPER", "ORG_ADMIN", *MGMT},  # ⭐ SEC-01..08 guards & gate
    "facility": {"LIFT_OPERATOR", "TICKET_COLLECTOR", "TICKET_CHECKER", "MAINTENANCE_TECH", "MESS_INCHARGE", "FACILITY_MANAGER", "ORG_ADMIN", *MGMT},  # ⭐ FAC-01..06
    "reports": set(),  # every internal user: Report Center lists only their modules; exports are personal; audit trail needs a grant
    "tasks": set(),  # work tasks: every internal user receives work; managers / admins also assign (worktasks.services)
    "chat": set(),  # team chat (client request): every internal user
    "calendar": set(),  # calendar and online meetings (client request): every internal user, own events only
    "mail": set(),  # email inbox inside the ERP (client request): every internal user, own mailboxes only
    "search": set(),  # web search inside the ERP (client request): every internal user
    "policies": {"ASSET_CUSTODIAN", "ACCOUNTANT", "FINANCE_CHECKER", "ORG_ADMIN", "HR_ADMIN", "BENEFITS_ADMIN", "PROJECT_MANAGER", "PLANT_DISPATCHER",
                 "AP_AR_MAKER", *MGMT},  # ⭐ POL-01/02 insurance & policies page for every role that sees the register (HR renews employee covers)
    "workreport": set(),  # ⭐ HR-20 daily work report: every internal user with an employee record writes; managers rate
    "visitors": set(),  # SEC-09 my visitors & courier: every internal user invites guests and sees own courier
    "helpdesk": set(),  # ⭐ IT helpdesk: every internal user (report issues, own tickets, access requests); see for_roles
    "settings": {"ORG_ADMIN", "HR_ADMIN"},  # HR: users + temporary passwords only (settings_api hr_only)
    "portal": {"VENDOR_EXTERNAL"},  # external vendor principals see only their portal
}


def for_roles(roles, limit=None) -> list[str]:
    """limit: nav modules the login's designation allows (iam.job_profiles.allowed_modules); None = no limit."""
    roles = set(roles)
    if "SUPER_ADMIN" in roles:
        return [m for m in MODULES if m != "portal"]  # includes helpdesk
    out = [m for m, allowed in MODULES.items() if roles & allowed and (limit is None or m in limit or not allowed)]
    if roles - EXTERNAL: out += ["tasks", "reports", "chat", "calendar", "mail", "search", "helpdesk", "visitors", "workreport"]  # internal staff only; external parties use their own portal / contacts
    return out
