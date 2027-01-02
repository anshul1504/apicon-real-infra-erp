import type { ReactNode } from "react";
import {
  AppstoreOutlined, AuditOutlined, CustomerServiceOutlined, BankOutlined, BuildOutlined, CarOutlined, CheckSquareOutlined, DashboardOutlined,
  DollarOutlined, FileDoneOutlined, InboxOutlined, ProjectOutlined, ShopOutlined, ShoppingCartOutlined, TeamOutlined, ToolOutlined,
  UserOutlined, LayoutOutlined, GlobalOutlined, MessageOutlined, MailOutlined, CalendarOutlined, SafetyOutlined,
  IdcardOutlined, FormOutlined,
} from "@ant-design/icons";

export type NavLeaf = { key: string; label: string; ready?: boolean; group?: string; srs?: string };
export type NavItem = {
  key: string; label: string; icon: ReactNode; children?: NavLeaf[]; ready?: boolean; badge?: "approvals" | "chat" | "mail";
  /** backend module code (iam/modules.py) — item shown only when the user's roles include it */
  module?: string; desc?: string; phase?: string; color?: string;
};
export type NavSection = { title: string; items: NavItem[] };

/** Build a module's screen list: g("Group", base, [["slug", "Label", "SRS-ID"], …]) */
const g = (group: string, base: string, rows: [string, string, string?][]): NavLeaf[] =>
  rows.map(([slug, label, srs]) => ({ key: `${base}/${slug}`, label, group, srs }));

/** Sidebar, launcher and ⌘K source. `ready` = screen is built; others open the roadmap page. */
export const NAV: NavSection[] = [
  { title: "Vendor portal", items: [
    { key: "/portal", module: "portal", label: "My RFQ invitations", icon: <InboxOutlined />, ready: true, phase: "Live", color: "#465AA3",
      desc: "Quote against Apicon RFQs — sealed until the deadline" },
    { key: "/portal-orders", module: "portal", label: "My purchase orders", icon: <FileDoneOutlined />, ready: true, phase: "Live", color: "#1E8E4E",
      desc: "Signed POs, delivery schedule and acknowledgement" },
  ] },
  { title: "Workspace", items: [
    { key: "/", label: "All modules", icon: <LayoutOutlined />, ready: true },
    { key: "/dashboard", label: "Dashboard", icon: <DashboardOutlined />, ready: true },
    { key: "/inbox", label: "Approvals", icon: <InboxOutlined />, ready: true, badge: "approvals" },
    { key: "/tasks", module: "tasks", label: "Work Tasks", icon: <CheckSquareOutlined />, ready: true, phase: "Live", color: "#8E5BD0",
      desc: "Assign work to your team, track progress and close it after checking" },
    { key: "/work-report", module: "workreport", label: "Daily Work Report", icon: <FormOutlined />, ready: true, phase: "Live", color: "#C2255C",
      desc: "Write what you did today; your reporting manager rates it — used in appraisals" },
    { key: "/chat", module: "chat", label: "Team Chat", icon: <MessageOutlined />, ready: true, phase: "Live", color: "#1E8E4E", badge: "chat",
      desc: "Message colleagues and project teams, share photos and files" },
    { key: "/calendar", module: "calendar", label: "Calendar", icon: <CalendarOutlined />, ready: true, phase: "Live", color: "#0B7BC1",
      desc: "Meetings, online video calls, reminders and your task due dates" },
    { key: "/mail", module: "mail", label: "Mail", icon: <MailOutlined />, ready: true, phase: "Live", color: "#C5532F", badge: "mail",
      desc: "Read and send your Apicon or Gmail email inside BridgeLink" },
    { key: "/my-visitors", module: "visitors", label: "My Visitors & Courier", icon: <IdcardOutlined />, ready: true, phase: "Live", color: "#7048E8",
      desc: "Tell reception who is coming, answer when they arrive, collect your courier" },
    { key: "/search", module: "search", label: "Web Search", icon: <GlobalOutlined />, ready: true, phase: "Live", color: "#0E8C7F",
      desc: "Search the internet and BridgeLink records in one place" },
  ] },
  { title: "Operations", items: [
    { key: "/procurement", module: "procurement", label: "Procurement & Stores", icon: <ShoppingCartOutlined />, phase: "Live", color: "#465AA3",
      desc: "Material requests, indents, RFQs, POs, GRN and stock", children: [
      { key: "/procurement/items", label: "Item master", ready: true, group: "Masters", srs: "⭐" },
      { key: "/procurement/vendor-prices", label: "Vendor price list", ready: true, group: "Masters", srs: "⭐" },
      { key: "/procurement/material-requests", label: "Material Requests", ready: true, group: "Requisition", srs: "PR-01" },
      { key: "/procurement/indents", label: "Indents", ready: true, group: "Requisition", srs: "PR-02" },
      { key: "/procurement/rfqs", label: "Requests for Quotation", ready: true, group: "Purchasing", srs: "PR-03" },
      { key: "/procurement/comparison", label: "Quotation Comparison", ready: true, group: "Purchasing", srs: "PR-04" },
      { key: "/procurement/purchase-orders", label: "Purchase Orders", ready: true, group: "Purchasing", srs: "PR-05" },
      ...g("Purchasing", "/procurement", [["returns", "Purchase Returns", "PR-08"], ["billing", "Material Billing", "PR-10"]]),
      ...g("Stores", "/procurement", [["grn", "GRN / MIN / DC", "PR-06"], ["quality-check", "Raw Material QC", "PR-07"],
        ["issues", "Material Issue / Return", "PR-12"], ["transfers", "Material Transfers", "PR-09"], ["gate-pass", "Gate Pass", "PR-13"],
        ["warehousing", "Warehousing", "PR-11"], ["stock-statement", "Stock Statement", "PR-14"], ["free-issue", "Free-issue Material", "⭐"], ["data-import", "Item master import (Excel)"]]),
      ...g("Reports", "/procurement", [["pending", "Pending Transactions", "PR-16"], ["vendor-report", "Vendor-wise Report", "PR-17"],
        ["material-report", "Material-wise Report", "PR-18"], ["rate-history", "Material Rate History", "PR-19"],
        ["consumption", "Consumption & Costing", "PR-20"], ["mis", "Procurement MIS", "PR-21"], ["documents", "Documents", "PR-15"]]),
    ] },
    { key: "/vendors", module: "vendors", label: "Vendors", icon: <ShopOutlined />, phase: "Live", color: "#0E8C7F",
      desc: "Vendor records, performance, compliance and debarment", children: [
      {key:"/vendors/list",label:"Vendor Database",ready:true,group:"Vendor workspace",srs:"VN-01"},
      {key:"/vendors/data-import",label:"Data import (Excel)",ready:true,group:"Vendor workspace"},
      {key:"/vendors/history",label:"Vendor History",ready:true,group:"Vendor workspace",srs:"VN-02"},
      {key:"/vendors/analysis",label:"Vendor Analysis",ready:true,group:"Vendor workspace",srs:"VN-06"},
      {key:"/vendors/assessment",ready:true,label:"Vendor Assessments",group:"Assessment & compliance",srs:"VN-03"},
      {key:"/vendors/documents",ready:true,label:"Documents & Expiry",group:"Assessment & compliance",srs:"VN-05"},
      {key:"/vendors/debarment",ready:true,label:"Blacklisting & Debarment",group:"Restrictions"},
    ] },
    { key: "/projects", module: "projects", label: "Projects & Planning", icon: <ProjectOutlined />, phase: "Live", color: "#7A4FD1",
      desc: "Govt contracts, bridge registers, WBS, estimates, schedules, DPR and MIS", children: [
      {key:"/projects/rate-schedules",label:"Schedule of Rates (SOR)",ready:true,group:"Government contracts"},
      {key:"/projects/data-import",label:"Data import (Excel)",ready:true,group:"Government contracts"},
      {key:"/projects/boq",label:"Client BOQ & Agreement Rates",ready:true,group:"Government contracts"},
      {key:"/projects/securities",label:"EMD, BG & Security Deposits",ready:true,group:"Government contracts"},
      {key:"/projects/tenders",label:"Tender Register",ready:true,group:"Government contracts"},
      {key:"/projects/agreements",label:"LOA / Client Agreements",ready:true,group:"Government contracts"},
      {key:"/projects/contract-admin",label:"EOT, LD, Advances, PV & IE Log",ready:true,group:"Government contracts"},
      ...g("Setup", "/projects", [["master", "Projects", "PL-01"], ["works", "Work / Subwork", "PL-02"], ["wbs", "Work Breakdown (WBS)", "PL-08"],
        ["drawings", "Drawings", "PL-05"]]),
      // bridge-specific (client: Apicon is primarily a bridge builder)
      ...g("Bridge structure", "/projects", [["structures", "Spans, Piers & Abutments"], ["piling", "Piling Register"],
        ["bbs", "Bar Bending Schedule"], ["prestressing", "Prestressing & Grouting"], ["launching", "Girder Casting & Launching"]]),
      ...g("Estimation", "/projects", [["estimates", "Material, Labour & Manpower Estimate", "PL-03"],
        ["rate-analysis", "Resources & Rate Analysis", "PL-04"], ["budget", "Budget & Forecast", "PL-07"]]),
      ...g("Planning", "/projects", [["schedule", "Planning & Scheduling", "PL-09"], ["reschedule", "Rescheduling", "PL-10"],
        ["gantt", "Gantt Chart", "PL-11"], ["dpr", "Activities & DPR", "PL-06"], ["mis", "Projects MIS", "PL-12"]]),
    ] },
    { key: "/contracts", module: "contracts", label: "Work & Contractors", icon: <BuildOutlined />, phase: "Live", color: "#C27C0E",
      desc: "Contractor scope, deployment, measurements, certification and commercial reports", children: [
      {key:"/contracts/work-orders",label:"Work Orders",ready:true,group:"Work execution",srs:"WK-01"},
      {key:"/contracts/labour-report",label:"Daily Labour Reports",ready:true,group:"Work execution",srs:"WK-02"},
      {key:"/contracts/measurements",label:"Measurement Book",ready:true,group:"Work execution",srs:"WK-03"},
      {key:"/contracts/completion",label:"Completion Certificates & Snags",ready:true,group:"Certification & documents",srs:"WK-04"},
      {key:"/contracts/documents",ready:true,label:"Contract Documents",group:"Certification & documents",srs:"WK-05"},
      {key:"/contracts/invoices",ready:true,label:"Contractor Bills & Settlements",group:"Commercial",srs:"WK-06"},
      {key:"/contracts/cash-flow",ready:true,label:"Project Cash Flow",group:"Commercial",srs:"WK-07"},
      {key:"/contracts/cost-to-complete",ready:true,label:"Cost to Complete",group:"Reports & analysis",srs:"WK-08"},
      {key:"/contracts/schedule-vs-actual",ready:true,label:"Schedule vs Actual",group:"Reports & analysis",srs:"WK-09"},
      {key:"/contracts/mis",ready:true,label:"Contracts MIS",group:"Reports & analysis",srs:"WK-10"},
    ] },
    { key: "/quality", module: "quality", label: "QC & Snags", icon: <CheckSquareOutlined />, phase: "Live", color: "#367A3F",
      desc: "Activity inspections, bridge QA registers, NCRs and snag closure", children: [
      {key:"/quality/checklists",label:"Inspection Checklists",ready:true,group:"Activity quality",srs:"QC-01"},
      {key:"/quality/escalations",label:"Quality Escalations",ready:true,group:"Activity quality",srs:"QC-03"},
      {key:"/quality/versions",label:"Inspection Version Reports",ready:true,group:"Activity quality",srs:"QC-04"},
      {key:"/quality/test-plans",label:"Engineering Test Plans",ready:true,group:"Bridge QA"},
      {key:"/quality/pour-cards",label:"Concrete Pour Cards",ready:true,group:"Bridge QA"},
      {key:"/quality/cube-tests",label:"Cube & Material Tests",ready:true,group:"Bridge QA"},
      {key:"/quality/pile-tests",label:"Pile Integrity & Load Tests",ready:true,group:"Bridge QA"},
      {key:"/quality/bearing-inspection",label:"Bearing & Joint Inspection",ready:true,group:"Bridge QA"},
      {key:"/quality/ncr",label:"NCR Register",ready:true,group:"Bridge QA"},
      {key:"/quality/snags",label:"Issues, Snags & Assignment",ready:true,group:"Snags",srs:"SN-01"},
    ] },
  ] },
  { title: "Commercial", items: [
    { key: "/sales", module: "sales", label: "Sales & Billing", icon: <DollarOutlined />, phase: "Live", color: "#D9480F",
      desc: "Client orders, joint measurements, RA bills, certificates and collections", children: [
      {key:"/sales/orders",label:"Sales Orders",ready:true,group:"Orders & collection",srs:"SL-01"},
      {key:"/sales/collections",label:"Payment Collection",ready:true,group:"Orders & collection",srs:"SL-07"},
      {key:"/sales/mis",label:"Sales MIS",ready:true,group:"Orders & collection",srs:"SL-06"},
      {key:"/sales/measurements",label:"Joint Measurements",ready:true,group:"Client billing"},
      {key:"/sales/running-bills",label:"Running Bills",ready:true,group:"Client billing",srs:"SL-02"},
      {key:"/sales/abstract",label:"Abstract Sheets",ready:true,group:"Client billing",srs:"SL-03"},
      {key:"/sales/submitted",label:"Submitted Bills",ready:true,group:"Client billing",srs:"SL-04"},
      {key:"/sales/certified",label:"Client Certified Bills",ready:true,group:"Client billing",srs:"SL-05"},
    ] },
    { key: "/accounts", module: "accounts", label: "Accounts & Tally", icon: <BankOutlined />, phase: "Live", color: "#1F6FB2",
      desc: "Payables, receivables, journals and Tally export", children: [
      {key:"/accounts/books",label:"Books overview",ready:true,group:"Masters"},
      {key:"/accounts/coa",label:"Chart of Accounts",ready:true,group:"Masters",srs:"AC-01"},
      {key:"/accounts/data-import",label:"Data import (Excel)",ready:true,group:"Masters"},
      {key:"/accounts/ledgers",label:"Ledgers & Groups",ready:true,group:"Masters",srs:"AC-02"},
      {key:"/accounts/policy",label:"Posting Policy",ready:true,group:"Masters"},
      {key:"/accounts/periods",label:"Periods & Lock",ready:true,group:"Masters"},
      {key:"/accounts/journals",label:"JV Entry",ready:true,group:"Transactions",srs:"AC-13"},
      {key:"/accounts/postings",label:"Module Postings",ready:true,group:"Transactions"},
      {key:"/accounts/customer-payments",label:"Customer Payments",ready:true,group:"Transactions",srs:"AC-03"},
      {key:"/accounts/payments-due",label:"Payments Due (PO)",ready:true,group:"Transactions"},
      {key:"/accounts/vendor-payments",label:"Vendor Payments",ready:true,group:"Transactions",srs:"AC-04"},
      {key:"/accounts/bank-reco",label:"Bank Reconciliation",ready:true,group:"Transactions",srs:"AC-05"},
      {key:"/accounts/expenses",label:"Expense Tracking",ready:true,group:"Transactions",srs:"AC-12"},
      {key:"/accounts/trial-balance",label:"Trial Balance",ready:true,group:"Statements",srs:"AC-08"},
      {key:"/accounts/pnl",label:"Profit & Loss",ready:true,group:"Statements",srs:"AC-07"},
      {key:"/accounts/project-pnl",label:"Project-wise P&L",ready:true,group:"Statements"},
      {key:"/accounts/balance-sheet",label:"Balance Sheet",ready:true,group:"Statements",srs:"AC-09"},
      {key:"/accounts/cash-flow",label:"Cash Flow Statement",ready:true,group:"Statements",srs:"AC-10"},
      {key:"/accounts/statements",label:"Signed Statements",ready:true,group:"Statements"},
      {key:"/accounts/forecasts",label:"Forecasting",ready:true,group:"Statements",srs:"AC-11"},
      {key:"/accounts/compliance",label:"Compliance & Payment Calendar",ready:true,group:"Compliance"},
      {key:"/accounts/gst",label:"GSTR-1 / 2 / 3B",ready:true,group:"Compliance",srs:"AC-06"},
      {key:"/accounts/tds",label:"TDS & GST-TDS",ready:true,group:"Compliance"},
      {key:"/accounts/tally/import",label:"Import from Tally",ready:true,group:"Compliance",srs:"TL-02"},
      {key:"/accounts/tally",label:"Tally Export",ready:true,group:"Compliance",srs:"TL-01"},
    ] },
  ] },
  { title: "Resources", items: [
    { key: "/hr", module: "hr", label: "HR, Tenant & Parking", icon: <TeamOutlined />, phase: "Live", color: "#C2255C",
      desc: "Employees, attendance, leave, payroll, tenants and parking", children: [
      {key:"/hr/employees",label:"Employees",ready:true,group:"People",srs:"HR-01"},
      {key:"/hr/projects",label:"Projects (add / edit)",ready:true,group:"People"},
      {key:"/hr/me",label:"My profile",ready:true,group:"People"},
      {key:"/hr/changes",label:"Changes & increments",ready:true,group:"People",srs:"HR-01"},
      {key:"/hr/exits",label:"Exits & offboarding",ready:true,group:"People",srs:"HR-01"},
      {key:"/hr/recruitment",label:"Recruitment",ready:true,group:"People",srs:"HR-02"},
      {key:"/hr/transfers",label:"Transfers",ready:true,group:"People",srs:"HR-04"},
      {key:"/hr/documents",label:"Documents & licences",ready:true,group:"People",srs:"HR-14"},
      {key:"/hr/go-live-data",label:"Data import (Excel)",ready:true,group:"People"},
      {key:"/hr/work-reports",label:"Work reports (EOD)",ready:true,group:"People",srs:"⭐"},
      {key:"/assets/policies",label:"Insurance & policies",ready:true,group:"People",srs:"⭐"},
      {key:"/hr/evaluation",label:"Evaluation",ready:true,group:"People",srs:"HR-09"},
      {key:"/hr/attendance/punch",label:"My attendance",ready:true,group:"Time",srs:"HR-10"},
      {key:"/hr/attendance",label:"Team attendance",ready:true,group:"Time",srs:"HR-10"},
      {key:"/hr/attendance/register",label:"Monthly register & freeze",ready:true,group:"Time",srs:"HR-10"},
      {key:"/hr/regularizations",label:"Regularisations",ready:true,group:"Time",srs:"HR-10"},
      {key:"/hr/leaves",label:"Leaves & Permissions",ready:true,group:"Time",srs:"HR-11"},
      {key:"/hr/overtime",label:"Comp Off & OT",ready:true,group:"Time",srs:"HR-13"},
      {key:"/hr/time-setup",label:"Shifts, holidays & leave policy",ready:true,group:"Time",srs:"HR-10"},
      {key:"/hr/payroll",label:"Payroll",ready:true,group:"Payroll & benefits",srs:"HR-12"},
      {key:"/hr/payslips",label:"Payslips",ready:true,group:"Payroll & benefits",srs:"HR-12"},
      {key:"/hr/loans",label:"Loans & Advances",ready:true,group:"Payroll & benefits",srs:"HR-05"},
      {key:"/hr/pf",label:"PF & statutory rules",ready:true,group:"Payroll & benefits",srs:"HR-08"},
      {key:"/hr/claims",label:"Claims",ready:true,group:"Payroll & benefits",srs:"HR-06"},
      {key:"/hr/travel",label:"Travel Reimbursement",ready:true,group:"Payroll & benefits",srs:"HR-03"},
      {key:"/hr/insurance",label:"Insurance",ready:true,group:"Payroll & benefits",srs:"HR-07"},
      {key:"/hr/my-cover",label:"My insurance cover",ready:true,group:"Payroll & benefits"},
      {key:"/hr/tenants",label:"Tenant Management (R&R)",ready:true,group:"Property",srs:"HR-17"},
      {key:"/hr/parking",label:"Parking",ready:true,group:"Property",srs:"HR-18"},
      {key:"/hr/dashboard",label:"Reports & Dashboard",ready:true,group:"Reports",srs:"HR-16"},
      {key:"/hr/mis",label:"HR MIS",ready:true,group:"Reports",srs:"HR-15"},
    ] },
    { key: "/labour", module: "labour", label: "Labour", icon: <UserOutlined />, phase: "Live", color: "#5C7CFA",
      desc: "Worker master, BOCW compliance, rate cards, QR attendance, wages and payments", children: [
      {key:"/labour/master",label:"Labour Master",ready:true,group:"Masters",srs:"LB-01"},
      {key:"/labour/data-import",label:"Data import (Excel)",ready:true,group:"Masters"},
      {key:"/labour/types",label:"Labour Types",ready:true,group:"Masters",srs:"LB-02"},
      {key:"/labour/rates",label:"Labour Rates",ready:true,group:"Masters",srs:"LB-03"},
      {key:"/labour/attendance",label:"Attendance",ready:true,group:"Operations",srs:"LB-04"},
      {key:"/labour/wages",label:"Wage Processing",ready:true,group:"Operations",srs:"LB-05"},
      {key:"/labour/payments",label:"Payments",ready:true,group:"Operations",srs:"LB-06"},
      {key:"/labour/contractor-count",label:"Site-wise Contractor Count",ready:true,group:"Operations",srs:"LB-07"},
    ] },
    { key: "/assets", module: "assets", label: "Assets", icon: <AppstoreOutlined />, phase: "Live", color: "#2B8A3E",
      desc: "Fixed-asset register, custody issue / return, calibration, maintenance, depreciation and disposal", children: [
      {key:"/assets/register",label:"Asset Master",ready:true,group:"Register",srs:"AS-01"},
      {key:"/assets/data-import",label:"Data import (Excel)",ready:true,group:"Register"},
      {key:"/assets/issue",label:"Asset Issue",ready:true,group:"Custody",srs:"AS-02"},
      {key:"/assets/return",label:"Asset Return",ready:true,group:"Custody",srs:"AS-03"},
      {key:"/assets/maintenance",label:"Maintenance",ready:true,group:"Upkeep",srs:"AS-06"},
      {key:"/assets/verification",label:"Physical Verification",ready:true,group:"Upkeep",srs:"⭐"},
      {key:"/assets/policies",label:"Insurance & policies",ready:true,group:"Insurance",srs:"⭐"},
      {key:"/assets/depreciation",label:"Depreciation",ready:true,group:"Finance",srs:"AS-05"},
      {key:"/assets/disposal",label:"Sale / Scrap",ready:true,group:"Finance",srs:"AS-04"},
    ] },
    { key: "/plant", module: "plant", label: "Plant & Machinery", icon: <CarOutlined />, phase: "Live", color: "#E67700",
      desc: "Fleet (owned / hired), scheduling, work orders, daily log & fuel, breakdowns, repairs and servicing", children: [
      {key:"/plant/machines",label:"Machine Master",ready:true,group:"Fleet",srs:"MC-01"},
      {key:"/plant/data-import",label:"Data import (Excel)",ready:true,group:"Fleet"},
      {key:"/plant/specs",label:"Specifications",ready:true,group:"Fleet",srs:"MC-02"},
      {key:"/plant/types",label:"Rent / Owned",ready:true,group:"Fleet",srs:"MC-03"},
      {key:"/plant/heavy-lift",label:"Cranes, Launchers & Piling Rigs",ready:true,group:"Fleet",srs:"⭐"},
      {key:"/plant/schedule",label:"Scheduling",ready:true,group:"Operations",srs:"MC-04"},
      {key:"/plant/work-orders",label:"Machine Work Orders",ready:true,group:"Operations",srs:"MC-10"},
      {key:"/plant/fuel-issue",label:"Fuel Issue",ready:true,group:"Operations",srs:"MC-07"},
      {key:"/plant/fuel",label:"Fuel Consumption & Log",ready:true,group:"Operations",srs:"MC-05"},
      {key:"/plant/downtime",label:"Downtime",ready:true,group:"Operations",srs:"MC-06"},
      {key:"/plant/repairs",label:"Repair & Maintenance",ready:true,group:"Maintenance",srs:"MC-08"},
      {key:"/plant/servicing",label:"Servicing",ready:true,group:"Maintenance",srs:"MC-09"},
    ] },
    { key: "/security", module: "security", label: "Security & Guards", icon: <SafetyOutlined />, phase: "Live", color: "#1864AB",
      desc: "Gate registers, guard roster and handover, patrol rounds and the incident book for sites, yards and camps", children: [
      {key:"/security/dashboard",label:"Security dashboard",ready:true,group:"Gate"},
      {key:"/security/reception",label:"Reception desk",ready:true,group:"Reception"},
      {key:"/security/courier",label:"Courier & dak",ready:true,group:"Reception"},
      {key:"/security/visitors",label:"Visitor register",ready:true,group:"Gate"},
      {key:"/security/vehicles",label:"Vehicle register",ready:true,group:"Gate"},
      {key:"/security/roster",label:"Duty roster",ready:true,group:"Guards"},
      {key:"/security/patrol",label:"Patrol rounds",ready:true,group:"Guards"},
      {key:"/security/incidents",label:"Incident book",ready:true,group:"Guards"},
      {key:"/security/posts",label:"Posts & checkpoints",ready:true,group:"Setup"},
      {key:"/security/guards",label:"Guards",ready:true,group:"Setup"},
    ] },
    { key: "/facility", module: "facility", label: "Facility O&M", icon: <ShopOutlined />, phase: "Live", color: "#0B7285",
      desc: "FOB / skywalk lifts, ticket counter and checking, breakdowns and the mess", children: [
      {key:"/facility/today",label:"Today",ready:true,group:"Daily"},
      {key:"/facility/lift",label:"Lift logbook",ready:true,group:"Daily"},
      {key:"/facility/counter",label:"Ticket counter",ready:true,group:"Daily"},
      {key:"/facility/checks",label:"Ticket checking",ready:true,group:"Daily"},
      {key:"/facility/breakdowns",label:"Breakdowns",ready:true,group:"Maintenance"},
      {key:"/facility/mess",label:"Mess & kitchen",ready:true,group:"Mess"},
      {key:"/facility/setup",label:"Facilities & lifts",ready:true,group:"Setup"},
    ] },
  ] },
  { title: "System", items: [
    { key: "/reports", module: "reports", label: "Reports", icon: <AuditOutlined />, phase: "Live", color: "#495057",
      desc: "Every MIS and register in one place, export log and audit trail", children: [
      ...g("Reports", "/reports", [["center", "Report Center"], ["exports", "Exports"], ["audit", "Audit Trail"]]),
    ] },
    { key: "/helpdesk", module: "helpdesk", label: "IT Helpdesk", icon: <CustomerServiceOutlined />, phase: "Live", color: "#0B7285",
      desc: "Report issues, track IT tickets, request access and watch system health", children: [
      {key:"/helpdesk/tickets",label:"Tickets",ready:true,group:"Support"},
      {key:"/helpdesk/access",label:"Access requests",ready:true,group:"Support"},
      {key:"/helpdesk/health",label:"System health",ready:true,group:"IT desk"},
      {key:"/helpdesk/sla",label:"Ticket SLA",ready:true,group:"IT desk"},
    ] },
    { key: "/settings", module: "settings", label: "Settings", icon: <ToolOutlined />, phase: "Live", color: "#343A40",
      desc: "Users, roles, approvals, masters and QR", children: [
      ...g("Access", "/settings", [["users", "Users"], ["roles", "Roles"], ["assignments", "Role Assignments"], ["permissions", "Permission Matrix"], ["delegations", "Delegations"]]),
      ...g("Organisation", "/settings", [["company", "Companies & Entities"], ["projects", "Projects & Sites"], ["approvals", "Approval Workflows"],
        ["numbering", "Document Numbering"], ["data-entry", "Data-entry Metrics"], ["go-live-data", "Go-live Data"], ["mobile-app", "Mobile App"]]),
      ...g("Masters", "/settings", [["items", "Items & UOM"], ["warehouses", "Warehouses & Bins"], ["wbs", "Work Breakdown"], ["accounts", "Chart of Accounts"], ["qr", "QR Codes"]]),
    ] },
  ] },
];

/** NAV filtered to the modules the signed-in user's roles allow. */
/** External vendor principals get only their portal; internal users never see it. */
export const isPortalOnly = (modules?: string[]) => !!modules && modules.length > 0 && modules.every((m) => m === "portal");
/** A login that is only "employee self-service" sees the HR screens for their own records — not HR's admin registers. */
const SELF_ROLES = new Set(["EMPLOYEE_SELF"]);
const SELF_HR = new Set(["/hr/me", "/hr/dashboard", "/hr/attendance/punch", "/hr/regularizations", "/hr/leaves", "/hr/overtime", "/hr/payslips",
  "/hr/loans", "/hr/claims", "/hr/travel", "/hr/my-cover", "/hr/documents", "/hr/changes", "/hr/exits", "/hr/parking", "/hr/time-setup", "/hr/work-reports"]);
export const selfServiceOnly = (roles?: string[]) => !!roles && roles.length > 0 && roles.every((r) => SELF_ROLES.has(r));
const PROJECT_ADDERS = ["HR_ADMIN", "ORG_ADMIN", "SUPER_ADMIN"]; // HR adds projects (client 2027-01-02)
export const leafAllowed = (key: string, roles?: string[]) => key === "/hr/projects" ? !!roles?.some((r) => PROJECT_ADDERS.includes(r))
  : !selfServiceOnly(roles) || !key.startsWith("/hr/") || SELF_HR.has(key);
export const navFor = (modules?: string[], roles?: string[]) => isPortalOnly(modules)
  ? NAV.filter((s) => s.title === "Vendor portal")
  : NAV.filter((s) => s.title !== "Vendor portal").map((s) => ({ ...s, items: s.items.filter((i) => !i.module || !modules || modules.includes(i.module))
    .map((i) => i.children ? { ...i, children: i.children.filter((c) => leafAllowed(c.key, roles)) } : i) }))
  .filter((s) => s.items.length);

export const MODULE_ITEMS = NAV.flatMap((s) => s.items).filter((i) => i.module);
/** Pages shared beyond their module: open to any role holding the named module (e.g. HR renews employee insurance). */
const SHARED_PAGES: NavItem[] = [{ key: "/assets/policies", module: "policies", label: "Insurance & policies", icon: null }];
export const moduleOfPath = (p: string, modules?: string[]) => {
  const base = MODULE_ITEMS.find((m) => p === m.key || p.startsWith(m.key + "/"));
  if (!modules || !base?.module || modules.includes(base.module)) return base;
  return SHARED_PAGES.find((x) => (p === x.key || p.startsWith(x.key + "/")) && !!x.module && modules.includes(x.module)) ?? base;
};

/** Flat list of navigable destinations (for search). */
export const destinations = (modules?: string[], roles?: string[]) => navFor(modules, roles).flatMap((s) => s.items.flatMap((i) => i.children
  ? i.children.map((c) => ({ ...c, parent: i.label, icon: i.icon, section: s.title }))
  : [{ key: i.key, label: i.label, ready: i.ready, parent: "", icon: i.icon, section: s.title }]));

export const isActive = (key: string, path: string) => (key === "/" ? path === "/" : path === key || path.startsWith(key + "/"));

export const initials = (name?: string) => (name || "?").split(/\s+/).filter(Boolean).map((p) => p[0]).slice(0, 2).join("").toUpperCase();
/** Most senior role first for the name chip (an admin who also has a self-service login shows as admin). */
const SENIOR = ["SUPER_ADMIN", "ORG_ADMIN", "MANAGEMENT_VIEWER", "AUDITOR", "HR_ADMIN", "PROJECT_MANAGER", "FINANCE_CHECKER"];
export const primaryRole = (roles?: string[]) => !roles?.length ? undefined : SENIOR.find((r) => roles.includes(r)) ?? roles.find((r) => r !== "EMPLOYEE_SELF") ?? roles[0];
export const roleLabel = (r?: string) => r?.toLowerCase().split("_").map((w) => w[0].toUpperCase() + w.slice(1)).join(" ") ?? "";

// Delivered screens share one readiness catalogue for sidebar, launcher and command search.
for (const section of NAV) for (const module of section.items) for (const leaf of module.children ?? []) {
  if (["/contracts/completion", "/contracts/labour-report", "/contracts/measurements", "/projects/structures", "/projects/piling", "/projects/bbs", "/projects/prestressing", "/projects/launching", "/projects/mis", "/projects/budget", "/projects/estimates", "/projects/rate-analysis", "/projects/drawings", "/projects/dpr", "/projects/schedule", "/projects/reschedule", "/projects/gantt", "/projects/wbs", "/projects/master", "/projects/works", "/procurement/free-issue", "/procurement/data-import", "/procurement/mis", "/procurement/consumption", "/procurement/rate-history", "/procurement/material-report", "/procurement/vendor-report", "/procurement/pending", "/procurement/documents", "/procurement/billing", "/procurement/stock-statement", "/procurement/gate-pass", "/procurement/transfers", "/procurement/returns", "/procurement/warehousing", "/procurement/issues", "/procurement/quality-check", "/procurement/grn", "/settings/users", "/settings/roles", "/settings/assignments", "/settings/permissions", "/settings/delegations", "/settings/company", "/settings/projects", "/settings/items", "/settings/warehouses", "/settings/wbs", "/settings/accounts", "/settings/approvals", "/settings/numbering", "/settings/data-entry", "/settings/go-live-data", "/settings/mobile-app", "/settings/qr", "/reports/center", "/reports/exports", "/reports/audit"].includes(leaf.key)) leaf.ready = true;
}

/** Screens that have a "/new" create form — ⌘K offers "New …" for the ones the user can open. */
const CREATABLE = new Set(["/accounts/coa","/accounts/customer-payments","/accounts/journals","/accounts/vendor-payments","/assets/depreciation","/assets/disposal","/assets/issue","/assets/maintenance","/assets/register","/assets/verification","/contracts/completion","/contracts/documents","/contracts/invoices","/contracts/invoices/settlements","/contracts/labour-report","/contracts/measurements","/contracts/variations","/contracts/work-orders","/hr/candidates","/hr/changes","/hr/claims","/hr/documents","/hr/employees","/hr/exits","/hr/insurance","/hr/leaves","/hr/loans","/hr/overtime","/hr/parking","/hr/pf","/hr/regularizations","/hr/reviews","/hr/tenants","/hr/transfers","/hr/vacancies","/labour/attendance","/labour/master","/labour/payments","/labour/rates","/labour/types","/labour/wages","/plant/downtime","/plant/fuel","/plant/fuel-issue","/plant/machines","/plant/meter-resets","/plant/repairs","/plant/schedule","/plant/servicing","/plant/specs","/plant/work-orders","/procurement/billing","/procurement/gate-pass","/procurement/grn","/procurement/grn/gate","/procurement/indents","/procurement/issues","/procurement/material-requests","/procurement/purchase-orders","/procurement/returns","/procurement/rfqs","/procurement/stock-statement","/procurement/transfers","/procurement/warehousing/adjustments","/projects/boq","/projects/dpr","/projects/master","/projects/rate-schedules","/projects/securities","/projects/tenders","/projects/works","/quality/bridge-records","/quality/checklists","/quality/checklists/templates","/quality/snags","/quality/test-plans","/sales/certified","/sales/collections","/sales/measurements","/sales/orders","/sales/running-bills","/vendors/assessment","/vendors/assessment/templates","/vendors/debarment","/vendors/debarment/revocations","/vendors/documents","/vendors/documents/policies","/vendors/list"]);
const singular = (s: string) => s.replace(/ies$/i, "y").replace(/([^s])s$/i, "$1");
export const createActions = (modules?: string[]) => destinations(modules).filter((d) => CREATABLE.has(d.key))
  .map((d) => ({ ...d, key: d.key + "/new", label: "New " + singular(d.label).toLowerCase(), section: "Create" }));
/** The screen (leaf) a path belongs to — longest matching key. */
export const screenOf = (path: string, modules?: string[]) => destinations(modules)
  .filter((d) => d.key !== "/" && (path === d.key || path.startsWith(d.key + "/"))).sort((a, b) => b.key.length - a.key.length)[0];
