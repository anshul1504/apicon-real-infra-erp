import {QualityRegister,QualityForm,QualityDetail,QualityVersions,QualityEscalationDetail,QualityPrint} from './pages/quality/Inspections';
import {Snags,SnagForm,SnagDetail,SnagWaiverDetail,SnagPrint} from './pages/quality/Snags';
import {BridgeQuality,BridgeQualityForm,BridgeQualityDetail,BridgeQualityPrint} from './pages/quality/BridgeQuality';
import {LabourTypes,LabourTypeForm,LabourTypeDetail,LabourMaster,WorkerForm,WorkerDetail,LabourRates,LabourRateForm,LabourRateDetail,LabourAttendance,AttendanceForm,AttendanceDetail,WageRuns,WageRunForm,WageRunDetail,LabourPayments,PaymentForm,PaymentDetail,ContractorCount,WageRegisterPrint,MusterRollPrint,WagePaymentPrint,LabourCardPrint} from './pages/labour/Labour';
import {Employees,EmployeeForm,EmployeeDetail,MyProfile as HrMyProfile,Changes,ChangeForm,ChangeDetail,Exits,ExitForm,ExitDetail,Documents as HrDocuments,DocumentForm as HrDocumentForm,DocumentDetail as HrDocumentDetail,Transfers as EmployeeTransfers,TransferForm as EmployeeTransferForm,TransferDetail as EmployeeTransferDetail,Recruitment,VacancyForm,VacancyDetail,CandidateForm,CandidateImport,CandidateDetail} from './pages/hr/Hr';
import {MyAttendance,TeamAttendance,AttendanceDay as HrAttendanceDay,AttendanceRegister,AttendancePeriods,AttendancePeriodDetail,Regularizations,RegularizationForm,RegularizationDetail,Leaves,LeaveForm,LeaveDetail,LeaveBalances,Overtime,OvertimeForm,OvertimeDetail,TimeSetup} from './pages/hr/Time';
import {PayrollRuns,PayrollRunDetail,Payslips,PayslipDetail,PayslipPrint,Loans,LoanForm,LoanDetail,LoanRevisionDetail,PayrollConfigs,PayrollConfigForm,PayrollConfigDetail} from './pages/hr/Payroll';
import {Tenants,TenantForm,TenantDetail,AllotmentDetail,Parking,ParkingForm,ParkingDetail} from './pages/hr/Property';
import {HrDashboard,HrMis} from './pages/hr/Insights';
import {Claims,TravelClaims,ClaimForm,ClaimDetail,ExpensePolicy,Insurance,PolicyForm,PolicyDetail,MyCover,Evaluation,CycleForm,CycleDetail,EvaluationDetail} from './pages/hr/Benefits';
import {Machines,MachineForm,MachineDetail,Specs,SpecForm,SpecDetail,Schedule,BookingForm,BookingDetail,WorkOrders as MachineWorkOrders,WorkOrderForm as MachineWorkOrderForm,WorkOrderDetail as MachineWorkOrderDetail,Logs,LogForm,LogDetail,ResetForm,ResetDetail,Downtimes,DowntimeForm,DowntimeDetail,FuelIssues,FuelForm,FuelDetail,Repairs,RepairForm,RepairDetail,Services,ServiceForm,ServiceDetail,MachineCardPrint,LogbookPrint,FuelSlipPrint,RepairCardPrint,ServiceReportPrint,WorkOrderPrint as MachineWorkOrderPrint} from './pages/plant/Plant';
import {AssetRegister,AssetForm,AssetDetail,AssetIssues,IssueForm as AssetIssueForm,IssueDetail as AssetIssueDetail,Disposals,DisposalForm,DisposalDetail,DepreciationRuns,DepreciationForm,DepreciationDetail,MaintenanceJobs,JobForm,JobDetail,AssetCardPrint,IssueSlipPrint as AssetIssueSlipPrint,DisposalPrint,DepreciationPrint,JobCardPrint,AssetImport,AssetLabelsPrint,Verifications,VerificationForm,VerificationDetail,VerificationPrint} from './pages/assets/Assets';
import {SalesOrders,SalesOrderForm,SalesOrderDetail,JointMeasurements,MeasurementForm,MeasurementDetail,RunningBills,AbstractSheets,SubmittedBills,RaBillForm,RaBillDetail,RaBillPrint,SalesOrderPrint,MeasurementPrint,CertificatePrint as ClientCertificatePrint,ReceiptPrint as MoneyReceiptPrint,CertifiedBills,CertificateForm as ClientCertificateForm,CertificateDetail as ClientCertificateDetail,Collections,ReceiptForm as ClientReceiptForm,ReceiptDetail as ClientReceiptDetail,SalesMis} from './pages/sales/Sales';
import ContractReports,{ContractReportPrint,ContractReportSnapshot,ContractReportSnapshotPrint} from './pages/contracts/Reports';
import {VendorGovernanceList,VendorGovernanceForm,VendorGovernanceDetail,VendorGovernancePrint} from './pages/vendors/VendorGovernance';
import VendorIntelligence,{VendorIntelligencePrint} from './pages/vendors/VendorIntelligence';
import {BillsList,BillForm as ContractorBillForm,BillDetail as ContractorBillDetail,SettlementForm,SettlementDetail,ContractBillPrint,ContractorSettlementPrint} from './pages/contracts/Bills';
import {ContractDocuments,ContractDocumentForm,ContractDocumentDetail} from './pages/contracts/Documents';
import {CertificateList,CertificateForm,CertificateDetail,CertificatePrint,WaiverDetail} from './pages/contracts/Certificates';
import {ExecutionList,ExecutionForm,ExecutionDetail,ExecutionPrint} from './pages/contracts/Execution';
import Attendance from './pages/contracts/Attendance';
import {WorkOrders,WorkOrderForm,WorkOrderDetail,WorkOrderPrint} from './pages/contracts/WorkOrders';
import Variation from './pages/contracts/Variations';
import {BridgeRegister,ElementDetail,BbsDetail} from './pages/bridge/Bridge';
import ContractAdmin from './pages/contractAdmin/ContractAdmin';
import ProjectsMis from './pages/projectsMis/ProjectsMis';
import {BudgetPage,BudgetDetail,ForecastDetail} from './pages/budget/Budget';
import {EstimateList,EstimateDetail as ProjectEstimateDetail,RateMaster} from './pages/estimates/Estimates';
import {DrawingRegister,DrawingRevisionDetail} from './pages/drawings/Drawings';
import {DprList,DprForm,DprDetail} from './pages/dpr/Dpr';
import {SchedulePage,ScheduleDetail,GanttPage} from './pages/schedule/Schedule';
import {WbsPage,WbsChangeDetail} from './pages/wbs/Wbs';
import {ProjectMasterList,ProjectMasterForm,ProjectMasterDetail,CorrectionDetail} from './pages/projectMaster/ProjectMaster';
import {WorkList,WorkForm,WorkDetail} from './pages/workCatalogue/WorkCatalogue';
import {RateList,RateForm,RateDetail} from './pages/rateSchedules/RateSchedules';
import {SecurityList,SecurityForm,SecurityDetail} from './pages/securities/Securities';
import {TenderList,TenderForm,TenderDetail} from './pages/tenders/Tenders';
import {StockStatementList,StockStatementForm,StockStatementDetail} from './pages/stockStatements/StockStatements';
import {GatePassList,GatePassForm,GatePassDetail,GatePassPrint} from './pages/gatePasses/GatePasses';
import {TransferList,TransferForm,TransferDetail,TransferChild,TransferPrint} from './pages/transfers/Transfers';
import PurchaseReturnList from './pages/purchaseReturns/PurchaseReturnList';
import BillList from './pages/billing/BillList';
import DocumentRegister from './pages/documents/DocumentRegister';
import Pending,{PendingSnapshot} from './pages/pending/Pending';
import VendorReport from './pages/vendorReport/VendorReport';
import MaterialReport from './pages/materialReport/MaterialReport';
import RateHistory from './pages/rateHistory/RateHistory';
import Consumption,{EstimateDetail} from './pages/consumption/Consumption';
import ProcurementMis,{MisSnapshot} from './pages/mis/ProcurementMis';
import FreeIssue,{FreeIssueAgreement,FreeIssueSchedule,FreeIssueStatement} from './pages/freeIssue/FreeIssue';
import BillForm from './pages/billing/BillForm';
import BillDetail from './pages/billing/BillDetail';
import BillPolicy from './pages/billing/BillPolicy';
import PurchaseReturnForm from './pages/purchaseReturns/PurchaseReturnForm';
import PurchaseReturnDetail from './pages/purchaseReturns/PurchaseReturnDetail';
import ReturnCredit from './pages/purchaseReturns/ReturnCredit';
import {ReturnPassDetail,ReturnPassPrint} from './pages/purchaseReturns/ReturnPass';
import { WarehouseWorkspace, LotDetail, AdjustmentForm, AdjustmentDetail } from './pages/stock/Warehousing';
import { IssueList, IssueForm, IssueDetail, ReturnDetail } from './pages/stock/Issues';
import { QualityList, QualityDetail as RawQualityDetail } from './pages/quality/RawQuality';
import { ReceivingList, GateForm, GateDetail, ReceiptForm, ReceiptDetail } from './pages/receipts/Receiving';
import { Navigate, Route, Routes } from "react-router-dom";
import { auth, loginUrl } from "./lib/api";
import { ContextProvider } from "./lib/context";
import Shell from "./Shell";
import Login from "./pages/auth/Login";
import VerifyOtp from "./pages/auth/VerifyOtp";
import ForgotPassword from "./pages/auth/ForgotPassword";
import ResetPassword from "./pages/auth/ResetPassword";
import QrLanding from "./pages/QrLanding";
import VendorQuote from "./pages/quote/VendorQuote";
import CandidatePortal from "./pages/careers/CandidatePortal";
import Tasks from "./pages/tasks/Tasks";
import WebSearch from "./pages/search/WebSearch";
import Chat from "./pages/chat/Chat";
import Mail from "./pages/mail/Mail";
import CalendarPage from "./pages/calendar/Calendar";
import Dashboard from "./pages/Dashboard";
import MyProfile from "./pages/MyProfile";
import Launcher from "./pages/Launcher";
import Inbox from "./pages/Inbox";
import {NotificationsPage,NotificationSettings} from "./pages/notify/Notifications";
import MrList from "./pages/MrList";
import MrForm from "./pages/MrForm";
import MrDetail from "./pages/MrDetail";
import Policies from "./pages/assets/Policies";
import WorkReports from "./pages/hr/WorkReports";
import VendorList from "./pages/vendors/VendorList";
import IndentList from "./pages/indents/IndentList";
import RfqList from "./pages/rfqs/RfqList";
import RfqForm from "./pages/rfqs/RfqForm";
import RfqDetail from "./pages/rfqs/RfqDetail";
import {MrPrint,IndentPrint,RfqPrint,ComparativePrint,GrnPrint,IssueSlipPrint,VendorBillPrint,DprPrint,BbsPrint,EotPrint,PvcPrint} from "./pages/print/ModulePrints";
import {JournalVoucherPrint,PaymentVoucherPrint,BrsPrint} from "./pages/print/AccountsPrints";
import {OfferLetterPrint,RelievingLetterPrint} from "./pages/print/HrLetters";
import AwardWorkspace from "./pages/awards/AwardWorkspace";
import AwardList, { AwardRedirect } from "./pages/awards/AwardList";
import { PortalHome, PortalPo, PortalPoList, PortalRfq } from "./pages/portal/Portal";
import PoList from "./pages/po/PoList";
import PoForm from "./pages/po/PoForm";
import PoDetail from "./pages/po/PoDetail";
import PoPrint from "./pages/po/PoPrint";
import IndentForm from "./pages/indents/IndentForm";
import IndentDetail from "./pages/indents/IndentDetail";
import VendorForm from "./pages/vendors/VendorForm";
import VendorDetail from "./pages/vendors/VendorDetail";
import PermissionMatrix from "./pages/settings/PermissionMatrix";
import SettingsPage from "./pages/settings/SettingsPage";
import DataEntryMetrics from "./pages/settings/DataEntryMetrics";
import GoLiveData from "./pages/settings/GoLiveData";
import AccessGuide from "./pages/settings/AccessGuide";
import MobileAppControl from "./pages/settings/MobileAppControl";
import ModuleHome from "./pages/ModuleHome";
import {SecurityDashboard,Visitors as SecVisitors,Vehicles as SecVehicles,Roster as SecRoster,Patrol as SecPatrol,PatrolScanPage,Incidents as SecIncidents,IncidentDetail as SecIncidentDetail,Posts as SecPosts,Guards as SecGuards} from "./pages/security/Security";
import ItemMaster from "./pages/procurement/ItemMaster";
import VendorPrices from "./pages/procurement/VendorPrices";
import {Reception as SecReception,Courier as SecCourier,MyVisitors} from "./pages/security/Reception";
import Facility from "./pages/facility/Facility";
import {Tickets as ItTickets,TicketDetail as ItTicketDetail,AccessRequests,AccessRequestDetail,SystemHealth,SlaSettings} from "./pages/helpdesk/Helpdesk";
import ComingSoon from "./pages/ComingSoon";
import {ReportCenter,ExportsLog,AuditTrail} from "./pages/reports/Reports";
import {AccountsHome,ChartOfAccounts,AccountForm,AccountDetail,Groups as AccountGroups,Policies as PostingPolicies,PolicyDetail as PostingPolicyDetail,Journals,JournalForm,JournalDetail,TrialBalance,AccountLedger,Periods as FiscalPeriods,ModulePostings} from "./pages/accounts/Books";
import {CustomerPayments,CustomerPaymentForm,VendorPayments,VendorPaymentForm,VendorPaymentDetail,BankReco,BrsDetail} from "./pages/accounts/Payments";
import {ProfitLoss,ProjectPnl,BalanceSheet,CashFlow,Expenses,Statements as FinStatements,StatementDetail as FinStatementDetail,TaxWorking,TaxPaperDetail,Forecasts as CashForecasts,ForecastDetail as CashForecastDetail,TallyBatches,TallyMappings,TallyBatchDetail,TallyImport,ComplianceCalendar} from "./pages/accounts/Reports";

function Private({ children }: { children: JSX.Element }) {
  return auth.token ? children : <Navigate to={loginUrl(location.pathname + location.search)} replace />;
}

function PublicOnly({ children }: { children: JSX.Element }) {
  return auth.token ? <Navigate to="/" replace /> : children;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<PublicOnly><Login /></PublicOnly>} />
      <Route path="/login/verify" element={<PublicOnly><VerifyOtp /></PublicOnly>} />
      <Route path="/forgot-password" element={<PublicOnly><ForgotPassword /></PublicOnly>} />
      <Route path="/reset-password" element={<PublicOnly><ResetPassword /></PublicOnly>} />
      <Route path="/q/resume" element={<QrLanding />} />
      <Route path="/q/:code" element={<QrLanding />} />
      <Route path="/quote/:token" element={<VendorQuote />} />
      <Route path="/join/:token" element={<CandidatePortal />} />
      <Route path="/print/bridge-quality/:type/:id" element={<Private><BridgeQualityPrint/></Private>}/>
      <Route path="/print/quality/:kind/:id" element={<Private><QualityPrint/></Private>}/>
      <Route path="/print/quality-snag/:id" element={<Private><SnagPrint/></Private>}/>
      <Route path="/print/ra-bill/:id" element={<Private><RaBillPrint/></Private>}/>
      <Route path="/print/sales-order/:id" element={<Private><SalesOrderPrint/></Private>}/>
      <Route path="/print/measurement/:id" element={<Private><MeasurementPrint/></Private>}/>
      <Route path="/print/client-certificate/:id" element={<Private><ClientCertificatePrint/></Private>}/>
      <Route path="/print/money-receipt/:id" element={<Private><MoneyReceiptPrint/></Private>}/>
      <Route path="/print/quality-snag-waiver/:id" element={<Private><SnagPrint waiver/></Private>}/>
      <Route path="/print/gate-pass/:id" element={<Private><GatePassPrint /></Private>} />
      <Route path="/print/transfer/:id" element={<Private><TransferPrint /></Private>} />
      <Route path="/print/return-pass/:id" element={<Private><ReturnPassPrint /></Private>} />
      <Route path="/print/contractor-bill/:id" element={<Private><ContractBillPrint/></Private>}/>
      <Route path="/print/contractor-settlement/:id" element={<Private><ContractorSettlementPrint/></Private>}/>
      <Route path="/print/vendor-report/:mode" element={<Private><VendorIntelligencePrint/></Private>}/>
      <Route path="/print/vendor-governance/:kind/:id" element={<Private><VendorGovernancePrint/></Private>}/>
      <Route path="/print/contracts-report/:kind/:projectId" element={<Private><ContractReportPrint/></Private>}/>
      <Route path="/print/contracts-report-snapshot/:id" element={<Private><ContractReportSnapshotPrint/></Private>}/>
      <Route path="/print/completion/:id" element={<Private><CertificatePrint/></Private>}/>
      <Route path="/print/contract-execution/:kind/:id" element={<Private><ExecutionPrint/></Private>}/>
      <Route path="/print/work-order/:id" element={<Private><WorkOrderPrint/></Private>}/>
      <Route path="/print/po/:id" element={<Private><PoPrint /></Private>} />
      <Route path="/print/offer-letter/:id" element={<Private><OfferLetterPrint/></Private>}/>
      <Route path="/print/relieving-letter/:id" element={<Private><RelievingLetterPrint/></Private>}/>
      <Route path="/print/journal/:id" element={<Private><JournalVoucherPrint/></Private>}/>
      <Route path="/print/payment-voucher/:id" element={<Private><PaymentVoucherPrint/></Private>}/>
      <Route path="/print/brs/:id" element={<Private><BrsPrint/></Private>}/>
      <Route path="/print/material-request/:id" element={<Private><MrPrint/></Private>}/>
      <Route path="/print/indent/:id" element={<Private><IndentPrint/></Private>}/>
      <Route path="/print/rfq/:id" element={<Private><RfqPrint/></Private>}/>
      <Route path="/print/comparative/:id" element={<Private><ComparativePrint/></Private>}/>
      <Route path="/print/grn/:id" element={<Private><GrnPrint/></Private>}/>
      <Route path="/print/issue-slip/:id" element={<Private><IssueSlipPrint/></Private>}/>
      <Route path="/print/supplier-bill/:id" element={<Private><VendorBillPrint/></Private>}/>
      <Route path="/print/dpr/:id" element={<Private><DprPrint/></Private>}/>
      <Route path="/print/bbs/:id" element={<Private><BbsPrint/></Private>}/>
      <Route path="/print/eot/:id" element={<Private><EotPrint/></Private>}/>
      <Route path="/print/price-variation/:id" element={<Private><PvcPrint/></Private>}/>
      <Route path="/print/wage-register/:id" element={<Private><WageRegisterPrint/></Private>}/>
      <Route path="/print/payslip/:id" element={<Private><PayslipPrint/></Private>}/>
      <Route path="/print/muster-roll/:id" element={<Private><MusterRollPrint/></Private>}/>
      <Route path="/print/wage-payment/:id" element={<Private><WagePaymentPrint/></Private>}/>
      <Route path="/print/labour-card/:id" element={<Private><LabourCardPrint/></Private>}/>
      <Route path="/print/asset-card/:id" element={<Private><AssetCardPrint/></Private>}/>
      <Route path="/print/asset-issue/:id" element={<Private><AssetIssueSlipPrint/></Private>}/>
      <Route path="/print/asset-disposal/:id" element={<Private><DisposalPrint/></Private>}/>
      <Route path="/print/asset-depreciation/:id" element={<Private><DepreciationPrint/></Private>}/>
      <Route path="/print/asset-job/:id" element={<Private><JobCardPrint/></Private>}/>
      <Route path="/print/asset-labels" element={<Private><AssetLabelsPrint/></Private>}/>
      <Route path="/print/machine-card/:id" element={<Private><MachineCardPrint/></Private>}/>
      <Route path="/print/machine-logbook/:id" element={<Private><LogbookPrint/></Private>}/>
      <Route path="/print/machine-fuel/:id" element={<Private><FuelSlipPrint/></Private>}/>
      <Route path="/print/machine-repair/:id" element={<Private><RepairCardPrint/></Private>}/>
      <Route path="/print/machine-service/:id" element={<Private><ServiceReportPrint/></Private>}/>
      <Route path="/print/machine-wo/:id" element={<Private><MachineWorkOrderPrint/></Private>}/>
      <Route path="/print/asset-verification/:id" element={<Private><VerificationPrint/></Private>}/>
      <Route path="/*" element={
        <Private>
          <ContextProvider>
            <Shell>
              <Routes>
                <Route path="/" element={<Launcher />} />
                <Route path="/quality/checklists" element={<QualityRegister/>}/>
                <Route path="/quality/checklists/new" element={<QualityForm/>}/>
                <Route path="/quality/checklists/templates" element={<QualityRegister kind="templates"/>}/>
                <Route path="/quality/checklists/templates/new" element={<QualityForm kind="templates"/>}/>
                <Route path="/quality/checklists/templates/:id/edit" element={<QualityForm kind="templates"/>}/>
                <Route path="/quality/checklists/templates/:id/*" element={<QualityDetail kind="templates"/>}/>
                <Route path="/quality/checklists/waivers/:id/*" element={<QualityDetail kind="waivers"/>}/>
                <Route path="/quality/checklists/:id/edit" element={<QualityForm/>}/>
                <Route path="/quality/checklists/:id/*" element={<QualityDetail/>}/>
                <Route path="/quality/escalations" element={<QualityRegister kind="escalations"/>}/>
                <Route path="/quality/escalations/:id" element={<QualityEscalationDetail/>}/>
                <Route path="/quality/versions" element={<QualityRegister kind="versions"/>}/>
                <Route path="/quality/versions/:id" element={<QualityVersions/>}/>
                <Route path="/sales/orders" element={<SalesOrders/>}/>
                <Route path="/sales/orders/new" element={<SalesOrderForm/>}/>
                <Route path="/sales/orders/:id/edit" element={<SalesOrderForm/>}/>
                <Route path="/sales/orders/:id/*" element={<SalesOrderDetail/>}/>
                <Route path="/sales/measurements" element={<JointMeasurements/>}/>
                <Route path="/sales/measurements/new" element={<MeasurementForm/>}/>
                <Route path="/sales/measurements/:id/edit" element={<MeasurementForm/>}/>
                <Route path="/sales/measurements/:id/*" element={<MeasurementDetail/>}/>
                <Route path="/sales/running-bills" element={<RunningBills/>}/>
                <Route path="/sales/running-bills/new" element={<RaBillForm/>}/>
                <Route path="/sales/running-bills/:id/edit" element={<RaBillForm/>}/>
                <Route path="/sales/running-bills/:id/*" element={<RaBillDetail/>}/>
                <Route path="/sales/abstract" element={<AbstractSheets/>}/>
                <Route path="/sales/submitted" element={<SubmittedBills/>}/>
                <Route path="/sales/certified" element={<CertifiedBills/>}/>
                <Route path="/sales/certified/new" element={<ClientCertificateForm/>}/>
                <Route path="/sales/certified/:id/edit" element={<ClientCertificateForm/>}/>
                <Route path="/sales/certified/:id/*" element={<ClientCertificateDetail/>}/>
                <Route path="/sales/collections" element={<Collections/>}/>
                <Route path="/sales/collections/new" element={<ClientReceiptForm/>}/>
                <Route path="/sales/collections/:id/edit" element={<ClientReceiptForm/>}/>
                <Route path="/sales/collections/:id/*" element={<ClientReceiptDetail/>}/>
                <Route path="/sales/mis" element={<SalesMis/>}/>
                <Route path="/quality/snags" element={<Snags/>}/>
                <Route path="/quality/snags/new" element={<SnagForm/>}/>
                <Route path="/quality/snags/waivers/:id/*" element={<SnagWaiverDetail/>}/>
                <Route path="/quality/snags/:id/edit" element={<SnagForm/>}/>
                <Route path="/quality/snags/:id/*" element={<SnagDetail/>}/>
                <Route path="/quality/assignments" element={<Navigate to="/quality/snags?view=assignments" replace/>}/>

                <Route path="/quality/test-plans" element={<BridgeQuality kind="plans"/>}/>
                <Route path="/quality/test-plans/new" element={<BridgeQualityForm plan/>}/>
                <Route path="/quality/test-plans/:id/edit" element={<BridgeQualityForm plan/>}/>
                <Route path="/quality/test-plans/:id" element={<BridgeQualityDetail plan/>}/>
                <Route path="/quality/bridge-records/new" element={<BridgeQualityForm/>}/>
                <Route path="/quality/bridge-records/:id/edit" element={<BridgeQualityForm/>}/>
                <Route path="/quality/bridge-records/:id" element={<BridgeQualityDetail/>}/>
                <Route path="/quality/pour-cards" element={<BridgeQuality kind="pour"/>}/>
                <Route path="/quality/cube-tests" element={<BridgeQuality kind="cube"/>}/>
                <Route path="/quality/pile-tests" element={<BridgeQuality kind="pile"/>}/>
                <Route path="/quality/bearing-inspection" element={<BridgeQuality kind="bearing"/>}/>
                <Route path="/quality/ncr" element={<BridgeQuality kind="ncr"/>}/>

                <Route path="/contracts/documents" element={<ContractDocuments/>}/>
                <Route path="/contracts/documents/new" element={<ContractDocumentForm/>}/>
                <Route path="/contracts/documents/:id/*" element={<ContractDocumentDetail/>}/>
                <Route path="/vendors/documents/policies" element={<VendorGovernanceList kind="policies"/>}/>
                <Route path="/vendors/documents/policies/new" element={<VendorGovernanceForm kind="policies"/>}/>
                <Route path="/vendors/documents/policies/:id/edit" element={<VendorGovernanceForm kind="policies"/>}/>
                <Route path="/vendors/documents/policies/:id/*" element={<VendorGovernanceDetail kind="policies"/>}/>
                <Route path="/vendors/assessment/templates" element={<VendorGovernanceList kind="templates"/>}/>
                <Route path="/vendors/assessment/templates/new" element={<VendorGovernanceForm kind="templates"/>}/>
                <Route path="/vendors/assessment/templates/:id/edit" element={<VendorGovernanceForm kind="templates"/>}/>
                <Route path="/vendors/assessment/templates/:id/*" element={<VendorGovernanceDetail kind="templates"/>}/>
                <Route path="/vendors/debarment/revocations" element={<VendorGovernanceList kind="revocations"/>}/>
                <Route path="/vendors/debarment/revocations/new" element={<VendorGovernanceForm kind="revocations"/>}/>
                <Route path="/vendors/debarment/revocations/:id/edit" element={<VendorGovernanceForm kind="revocations"/>}/>
                <Route path="/vendors/debarment/revocations/:id/*" element={<VendorGovernanceDetail kind="revocations"/>}/>
                <Route path="/vendors/documents" element={<VendorGovernanceList kind="documents"/>}/>
                <Route path="/vendors/documents/new" element={<VendorGovernanceForm kind="documents"/>}/>
                <Route path="/vendors/documents/:id/edit" element={<VendorGovernanceForm kind="documents"/>}/>
                <Route path="/vendors/documents/:id/*" element={<VendorGovernanceDetail kind="documents"/>}/>
                <Route path="/vendors/assessment" element={<VendorGovernanceList kind="assessments"/>}/>
                <Route path="/vendors/assessment/new" element={<VendorGovernanceForm kind="assessments"/>}/>
                <Route path="/vendors/assessment/:id/edit" element={<VendorGovernanceForm kind="assessments"/>}/>
                <Route path="/vendors/assessment/:id/*" element={<VendorGovernanceDetail kind="assessments"/>}/>
                <Route path="/vendors/debarment" element={<VendorGovernanceList kind="debarments"/>}/>
                <Route path="/vendors/debarment/new" element={<VendorGovernanceForm kind="debarments"/>}/>
                <Route path="/vendors/debarment/:id/edit" element={<VendorGovernanceForm kind="debarments"/>}/>
                <Route path="/vendors/debarment/:id/*" element={<VendorGovernanceDetail kind="debarments"/>}/>
                <Route path="/vendors/history" element={<VendorIntelligence mode="history"/>}/>
                <Route path="/vendors/analysis" element={<VendorIntelligence mode="analysis"/>}/>
                <Route path="/contracts/cash-flow" element={<ContractReports kind="cash-flow"/>}/>
                <Route path="/contracts/cost-to-complete" element={<ContractReports kind="cost-to-complete"/>}/>
                <Route path="/contracts/schedule-vs-actual" element={<ContractReports kind="schedule-vs-actual"/>}/>
                <Route path="/contracts/mis" element={<ContractReports kind="mis"/>}/>
                <Route path="/contracts/reports/snapshots/:id" element={<ContractReportSnapshot/>}/>
                <Route path="/contracts/invoices" element={<BillsList/>}/>
                <Route path="/contracts/invoices/new" element={<ContractorBillForm/>}/>
                <Route path="/contracts/invoices/settlements/new" element={<SettlementForm/>}/>
                <Route path="/contracts/invoices/settlements/:id/edit" element={<SettlementForm/>}/>
                <Route path="/contracts/invoices/settlements/:id/*" element={<SettlementDetail/>}/>
                <Route path="/contracts/invoices/:id/edit" element={<ContractorBillForm/>}/>
                <Route path="/contracts/invoices/:id/*" element={<ContractorBillDetail/>}/>
                <Route path="/contracts/completion" element={<CertificateList/>}/>
                <Route path="/contracts/completion/new" element={<CertificateForm/>}/>
                <Route path="/contracts/completion/waivers/:id/*" element={<WaiverDetail/>}/>
                <Route path="/contracts/completion/:id/edit" element={<CertificateForm/>}/>
                <Route path="/contracts/completion/:id/*" element={<CertificateDetail/>}/>
                <Route path="/labour/types" element={<LabourTypes/>}/>
                <Route path="/labour/types/new" element={<LabourTypeForm/>}/>
                <Route path="/labour/types/:id/edit" element={<LabourTypeForm/>}/>
                <Route path="/labour/types/:id/*" element={<LabourTypeDetail/>}/>
                <Route path="/labour/master" element={<LabourMaster/>}/>
                <Route path="/labour/master/new" element={<WorkerForm/>}/>
                <Route path="/labour/master/:id/edit" element={<WorkerForm/>}/>
                <Route path="/labour/master/:id/*" element={<WorkerDetail/>}/>
                <Route path="/labour/rates" element={<LabourRates/>}/>
                <Route path="/labour/rates/new" element={<LabourRateForm/>}/>
                <Route path="/labour/rates/:id/edit" element={<LabourRateForm/>}/>
                <Route path="/labour/rates/:id/*" element={<LabourRateDetail/>}/>
                <Route path="/labour/attendance" element={<LabourAttendance/>}/>
                <Route path="/labour/attendance/new" element={<AttendanceForm/>}/>
                <Route path="/labour/attendance/:id/*" element={<AttendanceDetail/>}/>
                <Route path="/labour/wages" element={<WageRuns/>}/>
                <Route path="/labour/wages/new" element={<WageRunForm/>}/>
                <Route path="/labour/wages/:id/edit" element={<WageRunForm/>}/>
                <Route path="/labour/wages/:id/*" element={<WageRunDetail/>}/>
                <Route path="/labour/payments" element={<LabourPayments/>}/>
                <Route path="/labour/payments/new" element={<PaymentForm/>}/>
                <Route path="/labour/payments/:id/*" element={<PaymentDetail/>}/>
                <Route path="/labour/contractor-count" element={<ContractorCount/>}/>
                <Route path="/hr" element={<ModuleHome/>}/>
                <Route path="/hr/me" element={<HrMyProfile/>}/>
                <Route path="/hr/employees" element={<Employees/>}/>
                <Route path="/hr/employees/new" element={<EmployeeForm/>}/>
                <Route path="/hr/employees/:id/edit" element={<EmployeeForm/>}/>
                <Route path="/hr/employees/:id/*" element={<EmployeeDetail/>}/>
                <Route path="/hr/changes" element={<Changes/>}/>
                <Route path="/hr/changes/new" element={<ChangeForm/>}/>
                <Route path="/hr/changes/:id/edit" element={<ChangeForm/>}/>
                <Route path="/hr/changes/:id/*" element={<ChangeDetail/>}/>
                <Route path="/hr/exits" element={<Exits/>}/>
                <Route path="/hr/exits/new" element={<ExitForm/>}/>
                <Route path="/hr/exits/:id/edit" element={<ExitForm/>}/>
                <Route path="/hr/exits/:id/*" element={<ExitDetail/>}/>
                <Route path="/hr/documents" element={<HrDocuments/>}/>
                <Route path="/hr/documents/new" element={<HrDocumentForm/>}/>
                <Route path="/hr/documents/:id/edit" element={<HrDocumentForm/>}/>
                <Route path="/hr/documents/:id/*" element={<HrDocumentDetail/>}/>
                <Route path="/hr/transfers" element={<EmployeeTransfers/>}/>
                <Route path="/hr/transfers/new" element={<EmployeeTransferForm/>}/>
                <Route path="/hr/transfers/:id/edit" element={<EmployeeTransferForm/>}/>
                <Route path="/hr/transfers/:id/*" element={<EmployeeTransferDetail/>}/>
                <Route path="/hr/attendance" element={<TeamAttendance/>}/>
                <Route path="/hr/attendance/punch" element={<MyAttendance/>}/>
                <Route path="/hr/attendance/register" element={<AttendanceRegister/>}/>
                <Route path="/hr/attendance/:id" element={<HrAttendanceDay/>}/>
                <Route path="/hr/attendance-periods" element={<AttendancePeriods/>}/>
                <Route path="/hr/attendance-periods/:id" element={<AttendancePeriodDetail/>}/>
                <Route path="/hr/regularizations" element={<Regularizations/>}/>
                <Route path="/hr/regularizations/new" element={<RegularizationForm/>}/>
                <Route path="/hr/regularizations/:id/edit" element={<RegularizationForm/>}/>
                <Route path="/hr/regularizations/:id/*" element={<RegularizationDetail/>}/>
                <Route path="/hr/leaves" element={<Leaves/>}/>
                <Route path="/hr/leaves/new" element={<LeaveForm/>}/>
                <Route path="/hr/leaves/:id/edit" element={<LeaveForm/>}/>
                <Route path="/hr/leaves/:id/*" element={<LeaveDetail/>}/>
                <Route path="/hr/leave-balances" element={<LeaveBalances/>}/>
                <Route path="/hr/overtime" element={<Overtime/>}/>
                <Route path="/hr/overtime/new" element={<OvertimeForm/>}/>
                <Route path="/hr/overtime/:id/edit" element={<OvertimeForm/>}/>
                <Route path="/hr/overtime/:id/*" element={<OvertimeDetail/>}/>
                <Route path="/hr/time-setup" element={<TimeSetup/>}/>
                <Route path="/hr/payroll" element={<PayrollRuns/>}/>
                <Route path="/hr/payroll/:id" element={<PayrollRunDetail/>}/>
                <Route path="/hr/payslips" element={<Payslips/>}/>
                <Route path="/hr/payslips/:id" element={<PayslipDetail/>}/>
                <Route path="/hr/loans" element={<Loans/>}/>
                <Route path="/hr/loans/new" element={<LoanForm/>}/>
                <Route path="/hr/loans/:id" element={<LoanDetail/>}/>
                <Route path="/hr/loans/:id/edit" element={<LoanForm/>}/>
                <Route path="/hr/loan-revisions/:id" element={<LoanRevisionDetail/>}/>
                <Route path="/hr/pf" element={<PayrollConfigs/>}/>
                <Route path="/hr/pf/new" element={<PayrollConfigForm/>}/>
                <Route path="/hr/pf/:id" element={<PayrollConfigDetail/>}/>
                <Route path="/hr/pf/:id/edit" element={<PayrollConfigForm/>}/>
                <Route path="/hr/claims" element={<Claims/>}/>
                <Route path="/hr/claims/new" element={<ClaimForm/>}/>
                <Route path="/hr/claims/policy" element={<ExpensePolicy/>}/>
                <Route path="/hr/claims/:id" element={<ClaimDetail/>}/>
                <Route path="/hr/claims/:id/edit" element={<ClaimForm/>}/>
                <Route path="/hr/travel" element={<TravelClaims/>}/>
                <Route path="/hr/insurance" element={<Insurance/>}/>
                <Route path="/hr/insurance/new" element={<PolicyForm/>}/>
                <Route path="/hr/insurance/:id" element={<PolicyDetail/>}/>
                <Route path="/hr/insurance/:id/edit" element={<PolicyForm/>}/>
                <Route path="/hr/my-cover" element={<MyCover/>}/>
                <Route path="/hr/evaluation" element={<Evaluation/>}/>
                <Route path="/hr/reviews/new" element={<CycleForm/>}/>
                <Route path="/hr/reviews/:id" element={<CycleDetail/>}/>
                <Route path="/hr/reviews/:id/edit" element={<CycleForm/>}/>
                <Route path="/hr/evaluations/:id" element={<EvaluationDetail/>}/>
                <Route path="/hr/tenants" element={<Tenants/>}/>
                <Route path="/hr/tenants/new" element={<TenantForm/>}/>
                <Route path="/hr/tenants/:id" element={<TenantDetail/>}/>
                <Route path="/hr/tenants/:id/edit" element={<TenantForm/>}/>
                <Route path="/hr/allotments/:id" element={<AllotmentDetail/>}/>
                <Route path="/hr/parking" element={<Parking/>}/>
                <Route path="/hr/parking/new" element={<ParkingForm/>}/>
                <Route path="/hr/parking/:id" element={<ParkingDetail/>}/>
                <Route path="/hr/parking/:id/edit" element={<ParkingForm/>}/>
                <Route path="/hr/dashboard" element={<HrDashboard/>}/>
                <Route path="/hr/mis" element={<HrMis/>}/>
                <Route path="/accounts" element={<ModuleHome/>}/>
                <Route path="/accounts/books" element={<AccountsHome/>}/>
                <Route path="/accounts/coa" element={<ChartOfAccounts/>}/>
                <Route path="/accounts/coa/new" element={<AccountForm/>}/>
                <Route path="/accounts/coa/:id" element={<AccountDetail/>}/>
                <Route path="/accounts/coa/:id/edit" element={<AccountForm/>}/>
                <Route path="/accounts/ledgers" element={<AccountGroups/>}/>
                <Route path="/accounts/policy" element={<PostingPolicies/>}/>
                <Route path="/accounts/policy/:id" element={<PostingPolicyDetail/>}/>
                <Route path="/accounts/journals" element={<Journals/>}/>
                <Route path="/accounts/journals/new" element={<JournalForm/>}/>
                <Route path="/accounts/journals/:id" element={<JournalDetail/>}/>
                <Route path="/accounts/journals/:id/edit" element={<JournalForm/>}/>
                <Route path="/accounts/trial-balance" element={<TrialBalance/>}/>
                <Route path="/accounts/ledger/:id" element={<AccountLedger/>}/>
                <Route path="/accounts/periods" element={<FiscalPeriods/>}/>
                <Route path="/accounts/postings" element={<ModulePostings/>}/>
                <Route path="/accounts/customer-payments" element={<CustomerPayments/>}/>
                <Route path="/accounts/customer-payments/new" element={<CustomerPaymentForm/>}/>
                <Route path="/accounts/vendor-payments" element={<VendorPayments/>}/>
                <Route path="/accounts/vendor-payments/new" element={<VendorPaymentForm/>}/>
                <Route path="/accounts/vendor-payments/:id/edit" element={<VendorPaymentForm/>}/>
                <Route path="/accounts/vendor-payments/:id" element={<VendorPaymentDetail/>}/>
                <Route path="/accounts/bank-reco" element={<BankReco/>}/>
                <Route path="/accounts/brs/:id" element={<BrsDetail/>}/>
                <Route path="/accounts/pnl" element={<ProfitLoss/>}/>
                <Route path="/accounts/project-pnl" element={<ProjectPnl/>}/>
                <Route path="/accounts/balance-sheet" element={<BalanceSheet/>}/>
                <Route path="/accounts/cash-flow" element={<CashFlow/>}/>
                <Route path="/accounts/expenses" element={<Expenses/>}/>
                <Route path="/accounts/statements" element={<FinStatements/>}/>
                <Route path="/accounts/statements/:id" element={<FinStatementDetail/>}/>
                <Route path="/accounts/compliance" element={<ComplianceCalendar/>}/>
                <Route path="/accounts/gst" element={<TaxWorking kind="gst"/>}/>
                <Route path="/accounts/tds" element={<TaxWorking kind="tds"/>}/>
                <Route path="/accounts/tax/:id" element={<TaxPaperDetail/>}/>
                <Route path="/accounts/forecasts" element={<CashForecasts/>}/>
                <Route path="/accounts/forecasts/:id" element={<CashForecastDetail/>}/>
                <Route path="/accounts/forecast" element={<Navigate to="/accounts/forecasts" replace/>}/>
                <Route path="/accounts/tally" element={<TallyBatches/>}/>
                <Route path="/accounts/tally/mappings" element={<TallyMappings/>}/>
                <Route path="/accounts/tally/import" element={<TallyImport/>}/>
                <Route path="/accounts/tally/:id" element={<TallyBatchDetail/>}/>
                <Route path="/hr/recruitment" element={<Recruitment/>}/>
                <Route path="/hr/vacancies/new" element={<VacancyForm/>}/>
                <Route path="/hr/vacancies/:id/edit" element={<VacancyForm/>}/>
                <Route path="/hr/vacancies/:id/*" element={<VacancyDetail/>}/>
                <Route path="/hr/candidates/new" element={<CandidateForm/>}/>
                <Route path="/hr/candidates/import" element={<CandidateImport/>}/>
                <Route path="/hr/candidates/:id/edit" element={<CandidateForm/>}/>
                <Route path="/hr/candidates/:id/*" element={<CandidateDetail/>}/>
                <Route path="/plant" element={<ModuleHome/>}/>
                <Route path="/plant/types" element={<Machines mode="types"/>}/>
                <Route path="/plant/heavy-lift" element={<Machines mode="heavy"/>}/>
                <Route path="/plant/meter-resets/new" element={<ResetForm/>}/>
                <Route path="/plant/meter-resets/:id/edit" element={<ResetForm/>}/>
                <Route path="/plant/meter-resets/:id/*" element={<ResetDetail/>}/>
                <Route path="/plant/machines" element={<Machines/>}/>
                <Route path="/plant/machines/new" element={<MachineForm/>}/>
                <Route path="/plant/machines/:id/edit" element={<MachineForm/>}/>
                <Route path="/plant/machines/:id/*" element={<MachineDetail/>}/>
                <Route path="/plant/specs" element={<Specs/>}/>
                <Route path="/plant/specs/new" element={<SpecForm/>}/>
                <Route path="/plant/specs/:id/edit" element={<SpecForm/>}/>
                <Route path="/plant/specs/:id/*" element={<SpecDetail/>}/>
                <Route path="/plant/schedule" element={<Schedule/>}/>
                <Route path="/plant/schedule/new" element={<BookingForm/>}/>
                <Route path="/plant/schedule/:id/edit" element={<BookingForm/>}/>
                <Route path="/plant/schedule/:id/*" element={<BookingDetail/>}/>
                <Route path="/plant/work-orders" element={<MachineWorkOrders/>}/>
                <Route path="/plant/work-orders/new" element={<MachineWorkOrderForm/>}/>
                <Route path="/plant/work-orders/:id/edit" element={<MachineWorkOrderForm/>}/>
                <Route path="/plant/work-orders/:id/*" element={<MachineWorkOrderDetail/>}/>
                <Route path="/plant/fuel" element={<Logs/>}/>
                <Route path="/plant/fuel/new" element={<LogForm/>}/>
                <Route path="/plant/fuel/:id/edit" element={<LogForm/>}/>
                <Route path="/plant/fuel/:id/*" element={<LogDetail/>}/>
                <Route path="/plant/downtime" element={<Downtimes/>}/>
                <Route path="/plant/downtime/new" element={<DowntimeForm/>}/>
                <Route path="/plant/downtime/:id/*" element={<DowntimeDetail/>}/>
                <Route path="/plant/fuel-issue" element={<FuelIssues/>}/>
                <Route path="/plant/fuel-issue/new" element={<FuelForm/>}/>
                <Route path="/plant/fuel-issue/:id/edit" element={<FuelForm/>}/>
                <Route path="/plant/fuel-issue/:id/*" element={<FuelDetail/>}/>
                <Route path="/plant/repairs" element={<Repairs/>}/>
                <Route path="/plant/repairs/new" element={<RepairForm/>}/>
                <Route path="/plant/repairs/:id/edit" element={<RepairForm/>}/>
                <Route path="/plant/repairs/:id/*" element={<RepairDetail/>}/>
                <Route path="/plant/servicing" element={<Services/>}/>
                <Route path="/plant/servicing/new" element={<ServiceForm/>}/>
                <Route path="/plant/servicing/:id/edit" element={<ServiceForm/>}/>
                <Route path="/plant/servicing/:id/*" element={<ServiceDetail/>}/>
                <Route path="/assets" element={<ModuleHome/>}/>
                <Route path="/assets/register" element={<AssetRegister/>}/>
                <Route path="/assets/register/new" element={<AssetForm/>}/>
                <Route path="/assets/import" element={<AssetImport/>}/>
                <Route path="/assets/verification" element={<Verifications/>}/>
                <Route path="/assets/policies" element={<Policies/>}/>
                <Route path="/work-report" element={<WorkReports/>}/>
                <Route path="/hr/work-reports" element={<WorkReports/>}/>
                <Route path="/assets/verification/new" element={<VerificationForm/>}/>
                <Route path="/assets/verification/:id/*" element={<VerificationDetail/>}/>
                <Route path="/assets/register/:id/edit" element={<AssetForm/>}/>
                <Route path="/assets/register/:id/*" element={<AssetDetail/>}/>
                <Route path="/assets/issue" element={<AssetIssues/>}/>
                <Route path="/assets/issue/new" element={<AssetIssueForm/>}/>
                <Route path="/assets/issue/:id/edit" element={<AssetIssueForm/>}/>
                <Route path="/assets/issue/:id/*" element={<AssetIssueDetail/>}/>
                <Route path="/assets/return" element={<AssetIssues mode="return"/>}/>
                <Route path="/assets/disposal" element={<Disposals/>}/>
                <Route path="/assets/disposal/new" element={<DisposalForm/>}/>
                <Route path="/assets/disposal/:id/edit" element={<DisposalForm/>}/>
                <Route path="/assets/disposal/:id/*" element={<DisposalDetail/>}/>
                <Route path="/assets/depreciation" element={<DepreciationRuns/>}/>
                <Route path="/assets/depreciation/new" element={<DepreciationForm/>}/>
                <Route path="/assets/depreciation/:id/edit" element={<DepreciationForm/>}/>
                <Route path="/assets/depreciation/:id/*" element={<DepreciationDetail/>}/>
                <Route path="/assets/maintenance" element={<MaintenanceJobs/>}/>
                <Route path="/assets/maintenance/new" element={<JobForm/>}/>
                <Route path="/assets/maintenance/:id/edit" element={<JobForm/>}/>
                <Route path="/assets/maintenance/:id/*" element={<JobDetail/>}/>
                <Route path="/contracts/labour-report" element={<ExecutionList kind="labour"/>}/>
                <Route path="/contracts/labour-report/new" element={<ExecutionForm kind="labour"/>}/>
                <Route path="/contracts/labour-report/attendance" element={<Attendance/>}/>
                <Route path="/contracts/labour-report/:id/edit" element={<ExecutionForm kind="labour"/>}/>
                <Route path="/contracts/labour-report/:id/*" element={<ExecutionDetail kind="labour"/>}/>
                <Route path="/contracts/measurements" element={<ExecutionList kind="measurement"/>}/>
                <Route path="/contracts/measurements/new" element={<ExecutionForm kind="measurement"/>}/>
                <Route path="/contracts/measurements/:id/edit" element={<ExecutionForm kind="measurement"/>}/>
                <Route path="/contracts/measurements/:id/*" element={<ExecutionDetail kind="measurement"/>}/>
                <Route path="/contracts/work-orders" element={<WorkOrders/>}/>
                <Route path="/contracts/work-orders/new" element={<WorkOrderForm/>}/>
                <Route path="/contracts/work-orders/:id/edit" element={<WorkOrderForm/>}/>
                <Route path="/contracts/work-orders/:id/*" element={<WorkOrderDetail/>}/>
                <Route path="/contracts/variations/new" element={<Variation/>}/>
                <Route path="/contracts/variations/:id/*" element={<Variation/>}/>
                <Route path="/projects/structures" element={<BridgeRegister mode="structures"/>}/>
                <Route path="/projects/structures/:id" element={<ElementDetail/>}/>
                <Route path="/projects/piling" element={<BridgeRegister mode="piling"/>}/>
                <Route path="/projects/bbs" element={<BridgeRegister mode="bbs"/>}/>
                <Route path="/projects/bbs/:id" element={<BbsDetail/>}/>
                <Route path="/projects/prestressing" element={<BridgeRegister mode="prestressing"/>}/>
                <Route path="/projects/launching" element={<BridgeRegister mode="launching"/>}/>
                <Route path="/projects/contract-admin" element={<ContractAdmin/>}/>
                <Route path="/projects/mis" element={<ProjectsMis/>}/>
                <Route path="/projects/budget" element={<BudgetPage/>}/>
                <Route path="/projects/budget/forecasts/:id" element={<ForecastDetail/>}/>
                <Route path="/projects/budget/:id" element={<BudgetDetail/>}/>
                <Route path="/projects/estimates" element={<EstimateList/>}/>
                <Route path="/projects/estimates/:id" element={<ProjectEstimateDetail/>}/>
                <Route path="/projects/rate-analysis" element={<RateMaster/>}/>
                <Route path="/projects/drawings" element={<DrawingRegister/>}/>
                <Route path="/projects/drawings/revisions/:id/*" element={<DrawingRevisionDetail/>}/>
                <Route path="/projects/dpr" element={<DprList/>}/>
                <Route path="/projects/dpr/new" element={<DprForm/>}/>
                <Route path="/projects/dpr/:id/edit" element={<DprForm/>}/>
                <Route path="/projects/dpr/:id/*" element={<DprDetail/>}/>
                <Route path="/projects/schedule" element={<SchedulePage/>}/>
                <Route path="/projects/schedule/:id" element={<ScheduleDetail/>}/>
                <Route path="/projects/reschedule" element={<SchedulePage mode="reschedule"/>}/>
                <Route path="/projects/gantt" element={<GanttPage/>}/>
                <Route path="/projects/wbs" element={<WbsPage/>}/>
                <Route path="/projects/wbs/changes/:id" element={<WbsChangeDetail/>}/>
                <Route path="/projects/master" element={<ProjectMasterList/>}/>
                <Route path="/projects/master/new" element={<ProjectMasterForm/>}/>
                <Route path="/projects/master/corrections/:id" element={<CorrectionDetail/>}/>
                <Route path="/projects/master/:id/edit" element={<ProjectMasterForm/>}/>
                <Route path="/projects/master/:id" element={<ProjectMasterDetail/>}/>
                <Route path="/projects/works" element={<WorkList/>}/>
                <Route path="/projects/works/new" element={<WorkForm/>}/>
                <Route path="/projects/works/:id/edit" element={<WorkForm/>}/>
                <Route path="/projects/works/:id/*" element={<WorkDetail/>}/>
                <Route path="/projects/rate-schedules" element={<RateList sor/>}/>
                <Route path="/projects/rate-schedules/new" element={<RateForm sor/>}/>
                <Route path="/projects/rate-schedules/:id/edit" element={<RateForm sor/>}/>
                <Route path="/projects/rate-schedules/:id/*" element={<RateDetail sor/>}/>
                <Route path="/projects/boq" element={<RateList/>}/>
                <Route path="/projects/boq/new" element={<RateForm/>}/>
                <Route path="/projects/boq/:id/edit" element={<RateForm/>}/>
                <Route path="/projects/boq/:id/*" element={<RateDetail/>}/>
                <Route path="/projects/securities" element={<SecurityList/>}/>
                <Route path="/projects/securities/new" element={<SecurityForm/>}/>
                <Route path="/projects/securities/:instrumentId/change/new" element={<SecurityForm change/>}/>
                <Route path="/projects/securities/actions/:id/edit" element={<SecurityForm change/>}/>
                <Route path="/projects/securities/actions/:id/*" element={<SecurityDetail change/>}/>
                <Route path="/projects/securities/:id/edit" element={<SecurityForm/>}/>
                <Route path="/projects/securities/:id/*" element={<SecurityDetail/>}/>
                <Route path="/projects/tenders" element={<TenderList/>}/>
                <Route path="/projects/tenders/new" element={<TenderForm/>}/>
                <Route path="/projects/tenders/:tenderId/agreement/new" element={<TenderForm agreement/>}/>
                <Route path="/projects/tenders/:id/edit" element={<TenderForm/>}/>
                <Route path="/projects/tenders/:id/*" element={<TenderDetail/>}/>
                <Route path="/projects/agreements" element={<TenderList agreements/>}/>
                <Route path="/projects/agreements/:id/edit" element={<TenderForm agreement/>}/>
                <Route path="/projects/agreements/:id/*" element={<TenderDetail agreement/>}/>
                <Route path="/dashboard" element={<Dashboard />} />
                <Route path="/profile/*" element={<MyProfile />} />
                <Route path="/inbox" element={<Inbox />} />
                <Route path="/notifications" element={<NotificationsPage />} />
                <Route path="/me/notifications" element={<NotificationSettings />} />
                <Route path="/procurement/material-requests" element={<MrList />} />
                <Route path="/procurement/material-requests/new" element={<MrForm />} />
                <Route path="/procurement/material-requests/:id/attachments/*" element={<MrDetail />} />
                <Route path="/procurement/material-requests/:id" element={<MrDetail />} />
                <Route path="/procurement/material-requests/:id/edit" element={<MrForm />} />
                <Route path="/procurement/stock" element={<Navigate to="/procurement/stock-statement" replace />} />
                <Route path="/procurement/stock-statement" element={<StockStatementList />} />
                <Route path="/procurement/stock-statement/new" element={<StockStatementForm />} />
                <Route path="/procurement/stock-statement/:id" element={<StockStatementDetail />} />
                <Route path="/procurement/gate-pass" element={<GatePassList />} />
                <Route path="/procurement/gate-pass/new" element={<GatePassForm />} />
                <Route path="/procurement/gate-pass/:id/edit" element={<GatePassForm />} />
                <Route path="/procurement/gate-pass/:id/*" element={<GatePassDetail />} />
                <Route path="/procurement/transfers" element={<TransferList />} />
                <Route path="/procurement/transfers/new" element={<TransferForm />} />
                <Route path="/procurement/transfers/:id/edit" element={<TransferForm />} />
                <Route path="/procurement/transfers/receipts/:id/*" element={<TransferChild kind="receipts" />} />
                <Route path="/procurement/transfers/discrepancies/:id/*" element={<TransferChild kind="discrepancies" />} />
                <Route path="/procurement/transfers/:id/*" element={<TransferDetail />} />
                <Route path="/procurement/documents" element={<DocumentRegister />} />
                <Route path="/procurement/vendor-report" element={<VendorReport />} />
                <Route path="/procurement/material-report" element={<MaterialReport />} />
                <Route path="/procurement/rate-history" element={<RateHistory />} />
                <Route path="/procurement/consumption" element={<Consumption />} />
                <Route path="/procurement/mis" element={<ProcurementMis />} />
                <Route path="/procurement/free-issue" element={<FreeIssue />} />
                <Route path="/procurement/free-issue/schedules/:id" element={<FreeIssueSchedule />} />
                <Route path="/procurement/free-issue/statements/:id" element={<FreeIssueStatement />} />
                <Route path="/procurement/free-issue/:family" element={<FreeIssueAgreement />} />
                <Route path="/procurement/mis/snapshots/:id" element={<MisSnapshot />} />
                <Route path="/procurement/consumption/estimates/:id" element={<EstimateDetail />} />
                <Route path="/procurement/pending" element={<Pending />} />
                <Route path="/procurement/pending/snapshots/:id" element={<PendingSnapshot />} />
                <Route path="/procurement/billing" element={<BillList />} />
                <Route path="/procurement/billing/new" element={<BillForm />} />
                <Route path="/procurement/billing/policy" element={<BillPolicy />} />
                <Route path="/procurement/billing/:id/edit" element={<BillForm />} />
                <Route path="/procurement/billing/:id/*" element={<BillDetail />} />
                <Route path="/procurement/returns" element={<PurchaseReturnList />} />
                <Route path="/procurement/returns/new" element={<PurchaseReturnForm />} />
                <Route path="/procurement/returns/:id/edit" element={<PurchaseReturnForm />} />
                <Route path="/procurement/returns/passes/:id/*" element={<ReturnPassDetail />} />
                <Route path="/procurement/returns/credits/:id/*" element={<ReturnCredit />} />
                <Route path="/procurement/returns/:id/*" element={<PurchaseReturnDetail />} />
                <Route path="/procurement/warehousing" element={<WarehouseWorkspace />} />
                <Route path="/procurement/warehousing/lots/:id" element={<LotDetail />} />
                <Route path="/procurement/warehousing/adjustments/new" element={<AdjustmentForm />} />
                <Route path="/procurement/warehousing/adjustments/:id" element={<AdjustmentDetail />} />
                <Route path="/procurement/issues" element={<IssueList />} />
                <Route path="/procurement/issues/new" element={<IssueForm />} />
                <Route path="/procurement/issues/returns/:id" element={<ReturnDetail />} />
                <Route path="/procurement/issues/:id" element={<IssueDetail />} />
                <Route path="/procurement/quality-check" element={<QualityList />} />
                <Route path="/procurement/quality-check/:id/*" element={<RawQualityDetail />} />
                <Route path="/procurement/grn" element={<ReceivingList />} />
                <Route path="/procurement/grn/gate/new" element={<GateForm />} />
                <Route path="/procurement/grn/gate/:id/*" element={<GateDetail />} />
                <Route path="/procurement/grn/new" element={<ReceiptForm />} />
                <Route path="/procurement/grn/:id" element={<ReceiptDetail />} />
                <Route path="/procurement/rfqs" element={<RfqList />} />
                <Route path="/procurement/rfqs/new" element={<RfqForm />} />
                <Route path="/procurement/rfqs/:id" element={<RfqDetail />} />
                <Route path="/procurement/rfqs/:id/award" element={<AwardWorkspace />} />
                <Route path="/procurement/comparison" element={<AwardList />} />
                <Route path="/procurement/purchase-orders" element={<PoList />} />
                <Route path="/procurement/purchase-orders/new" element={<PoForm />} />
                <Route path="/procurement/purchase-orders/:id/*" element={<PoDetail />} />
                <Route path="/procurement/purchase-orders/:id/edit" element={<PoForm />} />
                <Route path="/portal-orders" element={<PortalPoList />} />
                <Route path="/portal-orders/:id" element={<PortalPo />} />
                <Route path="/procurement/comparison/:awardId" element={<AwardRedirect />} />
                <Route path="/portal" element={<PortalHome />} />
                <Route path="/portal/rfqs/:id" element={<PortalRfq />} />
                <Route path="/procurement/indents" element={<IndentList />} />
                <Route path="/procurement/indents/new" element={<IndentForm />} />
                <Route path="/procurement/indents/:id/edit" element={<IndentForm />} />
                <Route path="/procurement/indents/:id" element={<IndentDetail />} />
                <Route path="/vendors" element={<ModuleHome/>}/>
                <Route path="/vendors/list" element={<VendorList />} />
                <Route path="/vendors/list/new" element={<VendorForm />} />
                <Route path="/vendors/list/:id/edit" element={<VendorForm />} />
                <Route path="/vendors/list/:id/attachments/*" element={<VendorDetail />} />
                <Route path="/vendors/list/:id" element={<VendorDetail />} />
                <Route path="/settings/permissions" element={<PermissionMatrix />} />
                <Route path="/settings/data-entry" element={<DataEntryMetrics />} />
                <Route path="/settings/go-live-data" element={<GoLiveData />} />
                <Route path="/settings/access" element={<AccessGuide />} />
                <Route path="/hr/go-live-data" element={<GoLiveData dept="hr" />} />
                <Route path="/projects/data-import" element={<GoLiveData dept="management" />} />
                <Route path="/vendors/data-import" element={<GoLiveData dept="purchase" />} />
                <Route path="/procurement/data-import" element={<GoLiveData dept="stores" />} />
                <Route path="/labour/data-import" element={<GoLiveData dept="labour" />} />
                <Route path="/assets/data-import" element={<GoLiveData dept="assets" />} />
                <Route path="/plant/data-import" element={<GoLiveData dept="assets" />} />
                <Route path="/accounts/data-import" element={<GoLiveData dept="accounts" />} />
                <Route path="/settings/mobile-app" element={<MobileAppControl />} />
                <Route path="/settings/accounts" element={<Navigate to="/accounts/coa" replace />} />
                <Route path="/settings/*" element={<SettingsPage />} />
                {["/procurement","/projects","/contracts","/quality","/sales","/labour","/reports","/helpdesk","/security"].map(p=><Route key={p} path={p} element={<ModuleHome/>}/>)}
                <Route path="/reports/center" element={<ReportCenter/>}/>
                <Route path="/reports/exports" element={<ExportsLog/>}/>
                <Route path="/reports/audit" element={<AuditTrail/>}/>
                <Route path="/tasks" element={<Tasks/>}/>
                <Route path="/search" element={<WebSearch/>}/>
                <Route path="/chat" element={<Chat/>}/>
                <Route path="/mail" element={<Mail/>}/>
                <Route path="/calendar" element={<CalendarPage/>}/>
                <Route path="/facility" element={<Facility/>}/>
                <Route path="/facility/:tab" element={<Facility/>}/>
                <Route path="/security/dashboard" element={<SecurityDashboard/>}/>
                <Route path="/security/visitors" element={<SecVisitors/>}/>
                <Route path="/procurement/items" element={<ItemMaster/>}/>
                <Route path="/procurement/vendor-prices" element={<VendorPrices/>}/>
                <Route path="/security/reception" element={<SecReception/>}/>
                <Route path="/security/courier" element={<SecCourier/>}/>
                <Route path="/my-visitors" element={<MyVisitors/>}/>
                <Route path="/security/vehicles" element={<SecVehicles/>}/>
                <Route path="/security/roster" element={<SecRoster/>}/>
                <Route path="/security/patrol" element={<SecPatrol/>}/>
                <Route path="/security/scan/:qr" element={<PatrolScanPage/>}/>
                <Route path="/security/incidents" element={<SecIncidents/>}/>
                <Route path="/security/incidents/:id" element={<SecIncidentDetail/>}/>
                <Route path="/security/posts" element={<SecPosts/>}/>
                <Route path="/security/guards" element={<SecGuards/>}/>
                <Route path="/helpdesk/tickets" element={<ItTickets/>}/>
                <Route path="/helpdesk/tickets/:id/*" element={<ItTicketDetail/>}/>
                <Route path="/helpdesk/access" element={<AccessRequests/>}/>
                <Route path="/helpdesk/access/:id" element={<AccessRequestDetail/>}/>
                <Route path="/helpdesk/health" element={<SystemHealth/>}/>
                <Route path="/helpdesk/sla" element={<SlaSettings/>}/>
                <Route path="*" element={<ComingSoon />} />
              </Routes>
            </Shell>
          </ContextProvider>
        </Private>
      } />
    </Routes>
  );
}
