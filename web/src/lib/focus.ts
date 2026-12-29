/** ORG-06: what each job profile (backend iam/job_profiles.py) opens first in every module, in order of daily use.
 *  Module home pages show these as "Your work"; the rest of the module stays one click away. */
const SELF = ["/hr/attendance/punch", "/hr/leaves", "/hr/payslips", "/hr/me", "/hr/claims", "/hr/my-cover", "/helpdesk/tickets"];

export const PROFILE_LABEL: Record<string, string> = {
  admin: "Admin", management: "Management", hr: "HR", finance: "Finance head", accounts: "Accountant", purchase: "Purchase",
  stores: "Store keeper", project_incharge: "Project in-charge", design: "Design engineer", design_assistant: "Assistant designer", billing: "Billing engineer",
  quality: "Quality engineer", site_engineer: "Site engineer", marketing: "Marketing / BD", security: "Security", reception: "Reception", supervisor: "Supervisor", staff: "Self-service",
};

const FOCUS: Record<string, string[]> = {
  management: ["/accounts/project-pnl", "/accounts/pnl", "/accounts/cash-flow", "/accounts/balance-sheet", "/accounts/compliance",
    "/hr/dashboard", "/hr/mis", "/procurement/mis", "/procurement/pending", "/projects/mis", "/projects/gantt", "/projects/tenders", "/projects/securities",
    "/projects/contract-admin", "/sales/mis", "/sales/collections", "/sales/certified", "/plant/downtime", "/plant/heavy-lift", "/quality/ncr", "/quality/escalations",
    "/labour/contractor-count", "/contracts/work-orders", "/assets/register", "/vendors/analysis", "/helpdesk/tickets", "/security/dashboard", "/security/incidents"],
  hr: ["/hr/employees", "/hr/documents", "/hr/attendance", "/hr/leaves", "/hr/regularizations", "/hr/attendance/register", "/hr/payroll", "/hr/payslips",
    "/hr/recruitment", "/hr/changes", "/hr/transfers", "/hr/exits", "/hr/claims", "/hr/loans", "/hr/insurance", "/hr/mis", "/hr/time-setup"],
  finance: ["/accounts/payments-due", "/accounts/vendor-payments", "/accounts/customer-payments", "/accounts/bank-reco", "/accounts/journals", "/accounts/trial-balance", "/accounts/pnl",
    "/accounts/project-pnl", "/accounts/cash-flow", "/accounts/gst", "/accounts/tds", "/accounts/compliance", "/accounts/periods",
    "/hr/payroll", "/hr/claims", "/procurement/billing", "/sales/certified", "/sales/collections", "/projects/securities"],
  accounts: ["/accounts/journals", "/accounts/payments-due", "/accounts/vendor-payments", "/accounts/customer-payments", "/accounts/expenses", "/accounts/bank-reco", "/accounts/gst",
    "/accounts/tds", "/accounts/ledgers", "/accounts/postings", "/accounts/tally", "/procurement/billing", "/sales/collections", "/hr/claims", "/hr/travel"],
  purchase: ["/procurement/indents", "/procurement/rfqs", "/procurement/comparison", "/procurement/purchase-orders", "/procurement/pending", "/procurement/returns",
    "/procurement/rate-history", "/procurement/vendor-report", "/vendors/list", "/vendors/analysis", "/vendors/history"],
  stores: ["/procurement/grn", "/procurement/issues", "/procurement/stock-statement", "/procurement/transfers", "/procurement/gate-pass", "/procurement/quality-check",
    "/procurement/free-issue", "/procurement/warehousing", "/security/vehicles", "/assets/issue", "/assets/return", "/assets/verification", "/plant/fuel-issue"],
  project_incharge: ["/projects/dpr", "/projects/schedule", "/projects/gantt", "/projects/drawings", "/projects/mis", "/projects/contract-admin",
    "/procurement/material-requests", "/procurement/indents", "/labour/attendance", "/labour/contractor-count", "/contracts/work-orders", "/contracts/measurements",
    "/contracts/labour-report", "/contracts/completion", "/quality/snags", "/quality/ncr", "/plant/schedule", "/plant/downtime", "/plant/fuel",
    "/security/dashboard", "/security/incidents", "/security/visitors", "/hr/attendance", "/hr/leaves", "/hr/regularizations"],
  design_assistant: ["/projects/drawings", "/projects/bbs", "/projects/structures"],
  design: ["/projects/drawings", "/projects/bbs", "/projects/structures", "/projects/prestressing", "/projects/launching", "/projects/piling", "/quality/test-plans"],
  billing: ["/sales/measurements", "/sales/running-bills", "/sales/abstract", "/sales/submitted", "/sales/certified", "/contracts/measurements",
    "/contracts/completion", "/contracts/work-orders", "/projects/boq", "/projects/rate-schedules", "/projects/agreements"],
  quality: ["/quality/checklists", "/quality/pour-cards", "/quality/cube-tests", "/quality/pile-tests", "/quality/bearing-inspection", "/quality/ncr",
    "/quality/snags", "/quality/test-plans", "/quality/escalations", "/procurement/quality-check", "/projects/drawings"],
  site_engineer: ["/projects/dpr", "/projects/drawings", "/projects/bbs", "/procurement/material-requests", "/labour/attendance", "/contracts/labour-report",
    "/contracts/measurements", "/quality/pour-cards", "/quality/snags", "/plant/fuel", "/plant/downtime"],
  marketing: ["/projects/tenders", "/projects/securities", "/projects/agreements", "/projects/boq", "/sales/orders", "/sales/mis"],
  security: ["/security/dashboard", "/security/visitors", "/security/vehicles", "/security/roster", "/security/patrol", "/security/incidents",
    "/security/guards", "/security/posts", "/security/reception", "/security/courier"],
  reception: ["/security/reception", "/security/courier", "/security/visitors", "/my-visitors"],
  supervisor: ["/labour/attendance", "/contracts/labour-report", "/labour/contractor-count", "/projects/dpr"],
  staff: SELF,
};

/** Paths a login should see first, best first (own self-service after work screens). Admin → [] (sees every screen equally). */
export function focusPaths(profiles?: string[]): string[] {
  const ps = (profiles ?? []).filter((p) => p !== "admin");
  if (!ps.length) return [];
  return [...new Set([...ps.flatMap((p) => FOCUS[p] ?? []), ...SELF])];
}
