from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter
from iam.session import BoundedRefreshView

from core.api import views as core_views, workspace, quality_alerts
from core import dashboard_api, search_api, websearch
from notify import api as notify_api
from files import api as files_api, company_api, documents as files_documents
from assistant import api as assistant_api
from core import app_config, health, mobile_api
from worktasks import api as worktask_api
from chat import api as chat_api
from mail import api as mail_api
from meetings import api as meet_api
from iam import auth_api, settings_api, profile_api, foundation_api, access_api
from masters import api as masters_api
from procurement import api as proc_api
from procurement import vendor_price_api, free_issue_api, mis_api, consumption_api, rate_history_api, material_report_api, vendor_report_api, pending_api, billing_api, stock_statement_api, gate_pass_api, transfer_api, purchase_return_api, stock_api, issue_api, quality_api, receipt_api, award_api, indent_api, po_api, rfq_api
from qr import api as qr_api
from vendors import api as vendor_api
from procurement import chain_api as procurement_chain_api

from projects import tender_api,security_api,catalogue_api,rate_schedule_api,project_master_api,wbs_api,schedule_api,dpr_api,drawing_api,estimate_api,budget_api,mis_api as projects_mis_api,contract_admin_api,bridge_api

from contracts import wo_api, execution_api, certificate_api, document_api, bill_api, report_api

from vendors.integration import register as register_vendor_governance

from masters import item_api as masters_item_api
router = DefaultRouter(trailing_slash=False)
register_vendor_governance(router)
from quality.integration import register as register_activity_quality
from snags.integration import register as register_quality_snags
from bridge_quality.integration import register as register_bridge_quality
register_activity_quality(router)
register_quality_snags(router)
register_bridge_quality(router)
from sales.integration import register as register_sales
register_sales(router)
from labour.integration import register as register_labour
register_labour(router)
from assets.integration import register as register_assets
register_assets(router)
from plant.integration import register as register_plant
register_plant(router)
from hr.integration import register as register_hr
from hr import careers_api, hiring_api
register_hr(router)
from accounting.integration import register as register_accounting
register_accounting(router)
from helpdesk.integration import register as register_helpdesk
register_helpdesk(router)
from security.integration import register as register_security
register_security(router)
from facility.integration import register as register_facility
register_facility(router)
from autofill.integration import register as register_autofill
register_autofill(router)
from core.audit_api import AuditViewSet, ExportLogViewSet
router.register("audit-events", AuditViewSet, basename="audit-event")
router.register("export-log", ExportLogViewSet, basename="export-log")
router.register("contractor-bills", bill_api.BillViewSet, basename="contractor-bill")
router.register("contractor-settlements", bill_api.SettlementViewSet, basename="contractor-settlement")
router.register("contract-documents", document_api.DocumentViewSet, basename="contract-document")
router.register("completion-certificates", certificate_api.CertificateViewSet, basename="completion-certificate")
router.register("work-snags", certificate_api.SnagViewSet, basename="work-snag")
router.register("snag-waivers", certificate_api.WaiverViewSet, basename="snag-waiver")
router.register("contract-workers", execution_api.WorkerViewSet, basename="contract-worker")
router.register("worker-attendance", execution_api.AttendanceViewSet, basename="worker-attendance")
router.register("labour-reports", execution_api.DeploymentViewSet, basename="labour-report")
router.register("measurements", execution_api.MeasurementViewSet, basename="measurement")
router.register("work-orders", wo_api.WoViewSet, basename="work-order")
router.register("wo-variations", wo_api.VariationViewSet, basename="wo-variation")
router.register("work-categories", catalogue_api.CategoryViewSet, basename="work-category")
router.register("work-catalogue", catalogue_api.WorkViewSet, basename="work-catalogue")
router.register("rate-schedules", rate_schedule_api.SorViewSet, basename="rate-schedule")
router.register("client-boqs", rate_schedule_api.BoqViewSet, basename="client-boq")
router.register("contract-securities", security_api.SecurityViewSet, basename="contract-security")
router.register("security-actions", security_api.SecurityActionViewSet, basename="security-action")
router.register("project-bridge", bridge_api.ProjectBridgeViewSet, basename="project-bridge")
router.register("structure-elements", bridge_api.ElementViewSet, basename="structure-element")
router.register("bbs", bridge_api.BbsViewSet, basename="bbs")
router.register("project-contracts", contract_admin_api.ProjectContractViewSet, basename="project-contract")
router.register("inspection-observations", contract_admin_api.ObservationViewSet, basename="inspection-observation")
router.register("price-indices", contract_admin_api.PriceIndexViewSet, basename="price-index")
router.register("project-budgets", budget_api.ProjectBudgetViewSet, basename="project-budget")
router.register("budgets", budget_api.BudgetViewSet, basename="budget")
router.register("forecasts", budget_api.ForecastViewSet, basename="forecast")
router.register("resource-rates", estimate_api.RateViewSet, basename="resource-rate")
router.register("project-estimates", estimate_api.ProjectEstimateViewSet, basename="project-estimate")
router.register("estimates", estimate_api.EstimateViewSet, basename="estimate")
router.register("project-drawings", drawing_api.ProjectDrawingViewSet, basename="project-drawing")
router.register("drawings", drawing_api.DrawingViewSet, basename="drawing")
router.register("drawing-revisions", drawing_api.DrawingRevisionViewSet, basename="drawing-revision")
router.register("project-dprs", dpr_api.ProjectDprViewSet, basename="project-dpr")
router.register("dprs", dpr_api.DprViewSet, basename="dpr")
router.register("project-schedules", schedule_api.ProjectScheduleViewSet, basename="project-schedule")
router.register("schedules", schedule_api.ScheduleViewSet, basename="schedule")
router.register("project-wbs", wbs_api.ProjectWbsViewSet, basename="project-wbs")
router.register("wbs-nodes", wbs_api.WbsNodeViewSet, basename="wbs-node")
router.register("wbs-changes", wbs_api.WbsChangeViewSet, basename="wbs-change")
router.register("project-master", project_master_api.ProjectMasterViewSet, basename="project-master")
router.register("project-corrections", project_master_api.CorrectionViewSet, basename="project-correction")
router.register("tenders", tender_api.TenderViewSet, basename="tender")
router.register("client-agreements", tender_api.AgreementViewSet, basename="client-agreement")
router.register("material-bills", billing_api.BillViewSet, basename="material-bill")
router.register("stock-statements", stock_statement_api.StockStatementViewSet, basename="stock-statement")
router.register("gate-passes", gate_pass_api.GatePassViewSet, basename="gate-pass")
router.register("material-transfers", transfer_api.TransferViewSet, basename="material-transfer")
router.register("transfer-receipts", transfer_api.TransferReceiptViewSet, basename="transfer-receipt")
router.register("transfer-discrepancies", transfer_api.TransferDiscrepancyViewSet, basename="transfer-discrepancy")
router.register("purchase-returns", purchase_return_api.PurchaseReturnViewSet, basename="purchase-return")
router.register("purchase-return-passes", purchase_return_api.ReturnPassViewSet, basename="purchase-return-pass")
router.register("purchase-return-credits", purchase_return_api.ReturnCreditViewSet, basename="purchase-return-credit")
router.register("stock-rules", stock_api.StockRuleViewSet, basename="stock-rule")
router.register("stock-lots", stock_api.LotViewSet, basename="stock-lot")
router.register("stock-adjustments", stock_api.AdjustmentViewSet, basename="stock-adjustment")
router.register("material-issues", issue_api.IssueViewSet, basename="material-issue")
router.register("material-returns", issue_api.ReturnViewSet, basename="material-return")
router.register("raw-material-qc", quality_api.QualityViewSet, basename="raw-material-qc")
from procurement import tpi_api
router.register("third-party-inspections", tpi_api.TpiViewSet, basename="third-party-inspection")
router.register("gate-entries", receipt_api.GateViewSet, basename="gate-entry")
router.register("goods-receipts", receipt_api.ReceiptViewSet, basename="goods-receipt")
router.register("items", masters_api.ItemViewSet, basename="item")
router.register("item-master", masters_item_api.ItemMasterViewSet, basename="item-master")
router.register("vendor-prices", vendor_price_api.VendorPriceViewSet, basename="vendor-prices")
router.register("uoms", masters_api.UomViewSet, basename="uom")
router.register("warehouses", masters_api.WarehouseViewSet, basename="warehouse")
router.register("projects", masters_api.ProjectViewSet, basename="project")
router.register("sites", masters_api.SiteViewSet, basename="site")
router.register("wbs", masters_api.WbsViewSet, basename="wbs")
router.register("material-requests", proc_api.MaterialRequestViewSet, basename="material-request")
router.register("vendors", vendor_api.VendorViewSet, basename="vendor")
router.register("indents", indent_api.IndentViewSet, basename="indent")
router.register("rfqs", rfq_api.RfqViewSet, basename="rfq")
router.register("awards", award_api.AwardViewSet, basename="award")
router.register("purchase-orders", po_api.PurchaseOrderViewSet, basename="purchase-order")
router.register("portal/purchase-orders", po_api.PortalPoViewSet, basename="portal-po")
router.register("portal/rfqs", rfq_api.PortalRfqViewSet, basename="portal-rfq")

api = [
    path("health", health.health),
    path("mobile/config", app_config.mobile_config),
    path("settings/mobile-app", app_config.admin_config),
    path("me/quality-alerts",quality_alerts.listing),
    path("projects/<uuid:pk>/contracts-reports/<str:kind>", report_api.ProjectReportViewSet.as_view({"get":"retrieve"})),
    path("projects/<uuid:pk>/contracts-reports/<str:kind>/export", report_api.ProjectReportViewSet.as_view({"get":"export"})),
    path("projects/<uuid:pk>/contracts-reports/<str:kind>/choices", report_api.ProjectReportViewSet.as_view({"get":"choices"})),
    path("projects/<uuid:pk>/contracts-reports/<str:kind>/snapshots", report_api.ProjectReportViewSet.as_view({"get":"snapshots","post":"snapshots"})),
    path("projects/<uuid:pk>/cash-expectations", report_api.ProjectReportViewSet.as_view({"post":"expectations"})),
    path("projects/<uuid:pk>/cash-expectations/<uuid:eid>", report_api.ProjectReportViewSet.as_view({"patch":"revise_expectation"})),
    path("projects/<uuid:pk>/ctc-inputs", report_api.ProjectReportViewSet.as_view({"post":"inputs"})),
    path("contracts-report-snapshots/<uuid:pk>", report_api.PublishedReportViewSet.as_view({"get":"retrieve"})),
    path("contracts-report-snapshots/<uuid:pk>/export", report_api.PublishedReportViewSet.as_view({"get":"export"})),
    path("receipt-policy", receipt_api.ReceiptPolicyViewSet.as_view({"get":"policy","post":"policy"})),
    path("settings/foundation/<str:kind>", foundation_api.FoundationViewSet.as_view({"get":"list","post":"create"})),
    path("settings/foundation/<str:kind>/<str:pk>/history", foundation_api.FoundationViewSet.as_view({"get":"history"})),
    path("settings/foundation/<str:kind>/<str:pk>", foundation_api.FoundationViewSet.as_view({"get":"retrieve","patch":"partial_update","delete":"destroy"})),
    path("settings/organisation/documents", company_api.documents),
    path("settings/organisation/documents/<uuid:pk>", company_api.document),
    path("settings/organisation/documents/<uuid:pk>/revisions", company_api.revisions),
    path("settings/organisation/documents/<uuid:pk>/download", company_api.download),
    path("access/job-profiles", access_api.job_profiles),
    path("access/roadmap", access_api.roadmap),
    path("access/designation-roles", access_api.designation_roles),
    path("access/designation-roles/apply", access_api.designation_roles_apply),
    path("access/users/<uuid:pk>/job-profile", access_api.apply_profile),
    path("access/users/<uuid:pk>/scope", access_api.user_scope),
    path("settings/organisation/setup", settings_api.SettingsViewSet.as_view({"get": "setup"}), {"kind": "organisation"}),
    path("settings/<str:kind>", settings_api.SettingsViewSet.as_view({"get": "list", "post": "create"})),
    path("settings/<str:kind>/schema", settings_api.SettingsViewSet.as_view({"get": "form_schema"})),
    path("settings/<str:kind>/<str:pk>", settings_api.SettingsViewSet.as_view({"get": "retrieve", "patch": "partial_update", "delete": "destroy"})),
    path("settings/<str:kind>/<str:pk>/revoke", settings_api.SettingsViewSet.as_view({"post": "revoke"})),
    path("settings/<str:kind>/<str:pk>/temporary-password", settings_api.SettingsViewSet.as_view({"post": "temporary_password"})),
    path("auth/login", auth_api.login),
    path("auth/otp/request", auth_api.otp_request),
    path("auth/otp/verify", auth_api.verify_login),
    path("auth/otp/resend", auth_api.resend),
    path("auth/password/forgot", auth_api.forgot),
    path("auth/password/reset", auth_api.reset),
    path("auth/logout", auth_api.logout),
    path("auth/refresh", BoundedRefreshView.as_view()),
    path("chat/conversations", chat_api.conversations),
    path("chat/conversations/<uuid:pk>", chat_api.conversation),
    path("chat/conversations/<uuid:pk>/members", chat_api.members),
    path("chat/conversations/<uuid:pk>/members/<uuid:uid>", chat_api.members),
    path("chat/conversations/<uuid:pk>/leave", chat_api.leave),
    path("chat/conversations/<uuid:pk>/messages", chat_api.messages),
    path("chat/conversations/<uuid:pk>/read", chat_api.read),
    path("chat/conversations/<uuid:pk>/typing", chat_api.typing),
    path("chat/messages/<int:mid>", chat_api.message),
    path("chat/messages/<int:mid>/react", chat_api.react),
    path("chat/files/<int:mid>", chat_api.file),
    path("chat/updates", chat_api.updates),
    path("chat/people", chat_api.people),
    path("chat/search", chat_api.search),
    path("chat/unread", chat_api.unread),
    path("chat/messages/<int:mid>/forward", chat_api.forward),
    path("chat/messages/<int:mid>/star", chat_api.star),
    path("chat/messages/<int:mid>/info", chat_api.info),
    path("chat/starred", chat_api.starred),
    path("chat/conversations/<uuid:pk>/pin", chat_api.pin),
    path("chat/conversations/<uuid:pk>/files", chat_api.files),
    path("chat/project-group", chat_api.project_group),
    path("chat/conversations/<uuid:pk>/call", chat_api.call),
    path("chat/messages/<int:mid>/join", chat_api.join),
    path("chat/messages/<int:mid>/end-call", chat_api.end_call),
    path("mail/accounts", mail_api.accounts),
    path("mail/accounts/<uuid:pk>", mail_api.account),
    path("mail/accounts/<uuid:pk>/folders", mail_api.folders),
    path("mail/accounts/<uuid:pk>/messages", mail_api.messages),
    path("mail/accounts/<uuid:pk>/message", mail_api.message),
    path("mail/accounts/<uuid:pk>/actions", mail_api.actions),
    path("mail/accounts/<uuid:pk>/attachment", mail_api.attachment),
    path("mail/accounts/<uuid:pk>/send", mail_api.send),
    path("mail/unread", mail_api.unread),
    path("calendar/events", meet_api.events),
    path("calendar/events/<uuid:pk>", meet_api.event),
    path("calendar/events/<uuid:pk>/cancel", meet_api.cancel),
    path("calendar/events/<uuid:pk>/respond", meet_api.respond),
    path("calendar/events/<uuid:pk>/ics", meet_api.ics),
    path("calendar/busy", meet_api.busy),
    path("calendar/meet-now", meet_api.meet_now),
    path("calendar/people", meet_api.people),
    path("calendar/events/<uuid:pk>/minutes", meet_api.minutes),
    path("calendar/feed", meet_api.feed),
    path("calendar/feed/<str:token>.ics", meet_api.feed_ics),
    path("work-tasks", worktask_api.tasks),
    path("work-tasks/people", worktask_api.people),
    path("work-tasks/dashboard", worktask_api.dashboard),
    path("work-tasks/templates", worktask_api.templates),
    path("work-tasks/templates/<uuid:pk>", worktask_api.template),
    path("work-tasks/recurring", worktask_api.recurring),
    path("work-tasks/recurring/<uuid:pk>", worktask_api.recurrence),
    path("work-tasks/person/<uuid:pk>", worktask_api.person),
    path("work-tasks/<uuid:pk>", worktask_api.task),
    path("work-tasks/<uuid:pk>/act", worktask_api.act),
    path("work-tasks/<uuid:pk>/items", worktask_api.items),
    path("work-tasks/<uuid:pk>/items/<int:item_id>", worktask_api.item),
    path("todos", worktask_api.todos),
    path("todos/clear-done", worktask_api.todos_clear_done),
    path("todos/<uuid:pk>", worktask_api.todo),
    path("todos/<uuid:pk>/assign", worktask_api.todo_assign),
    path("mobile/modules", mobile_api.modules),
    path("mobile/registers/<str:resource>", mobile_api.register),
    path("mobile/records/<str:resource>/<uuid:pk>", mobile_api.record),
    path("assistant/chat", assistant_api.chat),
    path("assistant/status", assistant_api.status),
    path("assistant/drafts/<uuid:pk>", assistant_api.draft),
    path("assistant/drafts/<uuid:pk>/used", assistant_api.draft_used),
    path("me/profile", profile_api.profile),
    path("me/password", profile_api.change_password),
    path("me/avatar", profile_api.my_avatar),
    path("me/signature", profile_api.my_signature),
    path("users/<uuid:pk>/avatar", profile_api.avatar),
    path("workspace/overview", workspace.overview),
    path("dashboard/role", dashboard_api.role_dashboard),
    path("search", search_api.search),
    path("web-search", websearch.web_search),
    path("web-search/suggest", websearch.web_suggest),
    path("notifications", notify_api.listing),
    path("notifications/read", notify_api.mark_read),
    path("notifications/clear", notify_api.clear),
    path("notifications/preferences", notify_api.preferences),
    path("notifications/test-email", notify_api.test_email),
    path("me", core_views.me),
    path("me/approvals", core_views.my_approvals),
    path("me/approvals/history", core_views.my_approval_history),
    path("contexts", core_views.contexts),
    path("letterhead", core_views.letterhead),
    path("qr/resume", qr_api.resume),
    path("qr/<str:code>", qr_api.landing),
    path("qr/<str:code>/actions", qr_api.actions),
    path("files", files_api.listing),
    path("documents", files_documents.register),
    path("projects/<uuid:pk>/material-estimates", consumption_api.estimates),
    path("material-estimates/<uuid:pk>", consumption_api.estimate),
    path("material-estimates/<uuid:pk>/transitions", consumption_api.estimate_transition),
    path("projects/<uuid:pk>/procurement-mis", mis_api.dashboard),
    path("projects/<uuid:pk>/procurement-mis/export", mis_api.export),
    path("projects/<uuid:pk>/procurement-mis/snapshots", mis_api.snapshots),
    path("procurement-mis/snapshots/<uuid:sid>", mis_api.snapshot),
    path("procurement-mis/snapshots/<uuid:sid>/export", mis_api.snapshot_export),
    path("projects/<uuid:pk>/consumption", consumption_api.report),
    path("projects/<uuid:pk>/consumption/export", consumption_api.export),
    path("contract-docs/<str:kind>/<uuid:pk>", contract_admin_api.ContractDocViewSet.as_view({"get": "retrieve", "patch": "partial_update"})),
    path("contract-docs/<str:kind>/<uuid:pk>/transitions", contract_admin_api.ContractDocViewSet.as_view({"post": "transitions"})),
    path("contract-docs/<str:kind>/<uuid:pk>/recover", contract_admin_api.ContractDocViewSet.as_view({"post": "recover"})),
    path("projects-mis", projects_mis_api.portfolio),
    path("projects-mis/export", projects_mis_api.export),
    path("projects/<uuid:pk>/free-issue", free_issue_api.register),
    path("free-issue/schedules/<uuid:pk>", free_issue_api.schedule),
    path("free-issue/schedules/<uuid:pk>/transitions", free_issue_api.schedule_transition),
    path("free-issue/schedules/<uuid:pk>/revise", free_issue_api.schedule_revise),
    path("free-issue/agreements/<uuid:family>", free_issue_api.agreement),
    path("free-issue/agreements/<uuid:family>/export", free_issue_api.agreement_export),
    path("free-issue/agreements/<uuid:family>/receipts", free_issue_api.receipts),
    path("free-issue/agreements/<uuid:family>/returns", free_issue_api.returns),
    path("free-issue/agreements/<uuid:family>/statements", free_issue_api.statements),
    path("free-issue/statements/<uuid:pk>", free_issue_api.statement),
    path("free-issue/statements/<uuid:pk>/transitions", free_issue_api.statement_transition),
    path("free-issue/statements/<uuid:pk>/export", free_issue_api.statement_export),
    path("material-rates", rate_history_api.report),
    path("material-rates/export", rate_history_api.export),
    path("material-report", material_report_api.report),
    path("material-report/export", material_report_api.export),
    path("vendor-report", vendor_report_api.report),
    path("vendor-report/export", vendor_report_api.export),
    path("projects/<uuid:pk>/pending-transactions", pending_api.report),
    path("projects/<uuid:pk>/pending-transactions/export", pending_api.export),
    path("projects/<uuid:pk>/pending-snapshots", pending_api.snapshots),
    path("pending-snapshots/<uuid:sid>", pending_api.snapshot),
    path("pending-snapshots/<uuid:sid>/export", pending_api.snapshot_export),
    path("files/<uuid:pk>", files_api.remove),
    path("files/uploads", files_api.upload),
    path("files/<uuid:pk>/complete", files_api.complete),
    path("files/<uuid:pk>/download", files_api.download),
    path("projects/<uuid:project_pk>/indent-demand", indent_api.ProjectIndents.as_view({"get": "demand"})),
    path("projects/<uuid:project_pk>/rfq-sources", rfq_api.ProjectRfqs.as_view({"get": "sources"})),
    path("projects/<uuid:project_pk>/rfqs", rfq_api.ProjectRfqs.as_view({"post": "create"})),
    path("procurement/chain", procurement_chain_api.document_chain),
    path("projects/<uuid:project_pk>/rfq-vendors", rfq_api.ProjectRfqs.as_view({"post": "add_vendor"})),
    path("projects/<uuid:project_pk>/po-sources", po_api.ProjectPos.as_view({"get": "sources"})),
    path("projects/<uuid:project_pk>/purchase-orders", po_api.ProjectPos.as_view({"post": "create"})),
    path("projects/<uuid:project_pk>/direct-po", po_api.ProjectPos.as_view({"get": "direct_check", "post": "direct"})),
    path("rfqs/<uuid:pk>/send-links", rfq_api.RfqLinkViewSet.as_view({"post": "send"})),
    path("rfqs/<uuid:pk>/quote-link", rfq_api.RfqLinkViewSet.as_view({"post": "link"})),
    path("public/quote/<str:token>", rfq_api.public_quote),
    path("public/po/<str:code>", po_api.public_po),
    path("public/po/<str:code>/dispatch", po_api.public_po_dispatch),
    path("public/careers/vacancies", careers_api.vacancies),
    path("public/careers/applications", careers_api.applications),
    path("public/join/<str:token>", hiring_api.portal),
    path("public/join/<str:token>/offer", hiring_api.portal_offer),
    path("public/join/<str:token>/documents", hiring_api.portal_documents),
    path("public/join/<str:token>/documents/<str:code>", hiring_api.portal_document),
    path("letter-templates", hiring_api.templates),
    path("letter-templates/<uuid:pk>", hiring_api.template),
    path("public/quote/<str:token>/decline", rfq_api.public_quote_decline),
    path("rfqs/<uuid:pk>/comparison", award_api.RfqComparison.as_view({"get": "comparison"})),
    path("rfqs/<uuid:pk>/award", award_api.RfqComparison.as_view({"post": "award"})),
    path("rfqs/<uuid:pk>/vendor-po", award_api.RfqVendorPo.as_view({"post": "create"})),
    path("projects/<uuid:project_pk>/indents", indent_api.ProjectIndents.as_view({"post": "create"})),
    path("projects/<uuid:project_pk>/material-requests",
         proc_api.ProjectMaterialRequests.as_view({"post": "create"})),
    path("", include(router.urls)),
]

urlpatterns = [
    path("admin/", admin.site.urls),
    path("q/<str:code>", qr_api.qr_redirect),
    path("api/v1/", include(api)),
    path("api/schema", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs", SpectacularSwaggerView.as_view(url_name="schema")),
]

admin.site.site_header = "BridgeLink ERP — Apicon"
admin.site.site_title = "BridgeLink Admin"
