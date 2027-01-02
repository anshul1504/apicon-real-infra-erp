import { lazy, Suspense } from "react";
import { Spin } from "antd";
import { Navigate, Route, Routes } from "react-router-dom";
import { auth, loginUrl } from "./lib/api";
import { ContextProvider } from "./lib/context";
import Shell from "./Shell";
// Speed: every page loads on first visit only (code splitting)
const QualityRegister = lazy(() => import('./pages/quality/Inspections').then((m) => ({ default: m.QualityRegister })));
const QualityForm = lazy(() => import('./pages/quality/Inspections').then((m) => ({ default: m.QualityForm })));
const QualityDetail = lazy(() => import('./pages/quality/Inspections').then((m) => ({ default: m.QualityDetail })));
const QualityVersions = lazy(() => import('./pages/quality/Inspections').then((m) => ({ default: m.QualityVersions })));
const QualityEscalationDetail = lazy(() => import('./pages/quality/Inspections').then((m) => ({ default: m.QualityEscalationDetail })));
const QualityPrint = lazy(() => import('./pages/quality/Inspections').then((m) => ({ default: m.QualityPrint })));
const Snags = lazy(() => import('./pages/quality/Snags').then((m) => ({ default: m.Snags })));
const SnagForm = lazy(() => import('./pages/quality/Snags').then((m) => ({ default: m.SnagForm })));
const SnagDetail = lazy(() => import('./pages/quality/Snags').then((m) => ({ default: m.SnagDetail })));
const SnagWaiverDetail = lazy(() => import('./pages/quality/Snags').then((m) => ({ default: m.SnagWaiverDetail })));
const SnagPrint = lazy(() => import('./pages/quality/Snags').then((m) => ({ default: m.SnagPrint })));
const BridgeQuality = lazy(() => import('./pages/quality/BridgeQuality').then((m) => ({ default: m.BridgeQuality })));
const BridgeQualityForm = lazy(() => import('./pages/quality/BridgeQuality').then((m) => ({ default: m.BridgeQualityForm })));
const BridgeQualityDetail = lazy(() => import('./pages/quality/BridgeQuality').then((m) => ({ default: m.BridgeQualityDetail })));
const BridgeQualityPrint = lazy(() => import('./pages/quality/BridgeQuality').then((m) => ({ default: m.BridgeQualityPrint })));
const LabourTypes = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.LabourTypes })));
const LabourTypeForm = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.LabourTypeForm })));
const LabourTypeDetail = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.LabourTypeDetail })));
const LabourMaster = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.LabourMaster })));
const WorkerForm = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.WorkerForm })));
const WorkerDetail = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.WorkerDetail })));
const LabourRates = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.LabourRates })));
const LabourRateForm = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.LabourRateForm })));
const LabourRateDetail = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.LabourRateDetail })));
const LabourAttendance = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.LabourAttendance })));
const AttendanceForm = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.AttendanceForm })));
const AttendanceDetail = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.AttendanceDetail })));
const WageRuns = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.WageRuns })));
const WageRunForm = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.WageRunForm })));
const WageRunDetail = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.WageRunDetail })));
const LabourPayments = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.LabourPayments })));
const PaymentForm = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.PaymentForm })));
const PaymentDetail = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.PaymentDetail })));
const ContractorCount = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.ContractorCount })));
const WageRegisterPrint = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.WageRegisterPrint })));
const MusterRollPrint = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.MusterRollPrint })));
const WagePaymentPrint = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.WagePaymentPrint })));
const LabourCardPrint = lazy(() => import('./pages/labour/Labour').then((m) => ({ default: m.LabourCardPrint })));
const Employees = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.Employees })));
const EmployeeForm = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.EmployeeForm })));
const EmployeeDetail = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.EmployeeDetail })));
const HrMyProfile = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.MyProfile })));
const Changes = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.Changes })));
const ChangeForm = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.ChangeForm })));
const ChangeDetail = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.ChangeDetail })));
const Exits = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.Exits })));
const ExitForm = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.ExitForm })));
const ExitDetail = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.ExitDetail })));
const HrDocuments = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.Documents })));
const HrDocumentForm = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.DocumentForm })));
const HrDocumentDetail = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.DocumentDetail })));
const EmployeeTransfers = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.Transfers })));
const EmployeeTransferForm = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.TransferForm })));
const EmployeeTransferDetail = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.TransferDetail })));
const Recruitment = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.Recruitment })));
const VacancyForm = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.VacancyForm })));
const VacancyDetail = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.VacancyDetail })));
const CandidateForm = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.CandidateForm })));
const CandidateImport = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.CandidateImport })));
const CandidateDetail = lazy(() => import('./pages/hr/Hr').then((m) => ({ default: m.CandidateDetail })));
const MyAttendance = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.MyAttendance })));
const TeamAttendance = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.TeamAttendance })));
const HrAttendanceDay = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.AttendanceDay })));
const AttendanceRegister = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.AttendanceRegister })));
const AttendancePeriods = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.AttendancePeriods })));
const AttendancePeriodDetail = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.AttendancePeriodDetail })));
const Regularizations = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.Regularizations })));
const RegularizationForm = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.RegularizationForm })));
const RegularizationDetail = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.RegularizationDetail })));
const Leaves = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.Leaves })));
const LeaveForm = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.LeaveForm })));
const LeaveDetail = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.LeaveDetail })));
const LeaveBalances = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.LeaveBalances })));
const Overtime = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.Overtime })));
const OvertimeForm = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.OvertimeForm })));
const OvertimeDetail = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.OvertimeDetail })));
const TimeSetup = lazy(() => import('./pages/hr/Time').then((m) => ({ default: m.TimeSetup })));
const PayrollRuns = lazy(() => import('./pages/hr/Payroll').then((m) => ({ default: m.PayrollRuns })));
const PayrollRunDetail = lazy(() => import('./pages/hr/Payroll').then((m) => ({ default: m.PayrollRunDetail })));
const Payslips = lazy(() => import('./pages/hr/Payroll').then((m) => ({ default: m.Payslips })));
const PayslipDetail = lazy(() => import('./pages/hr/Payroll').then((m) => ({ default: m.PayslipDetail })));
const PayslipPrint = lazy(() => import('./pages/hr/Payroll').then((m) => ({ default: m.PayslipPrint })));
const Loans = lazy(() => import('./pages/hr/Payroll').then((m) => ({ default: m.Loans })));
const LoanForm = lazy(() => import('./pages/hr/Payroll').then((m) => ({ default: m.LoanForm })));
const LoanDetail = lazy(() => import('./pages/hr/Payroll').then((m) => ({ default: m.LoanDetail })));
const LoanRevisionDetail = lazy(() => import('./pages/hr/Payroll').then((m) => ({ default: m.LoanRevisionDetail })));
const PayrollConfigs = lazy(() => import('./pages/hr/Payroll').then((m) => ({ default: m.PayrollConfigs })));
const PayrollConfigForm = lazy(() => import('./pages/hr/Payroll').then((m) => ({ default: m.PayrollConfigForm })));
const PayrollConfigDetail = lazy(() => import('./pages/hr/Payroll').then((m) => ({ default: m.PayrollConfigDetail })));
const Tenants = lazy(() => import('./pages/hr/Property').then((m) => ({ default: m.Tenants })));
const TenantForm = lazy(() => import('./pages/hr/Property').then((m) => ({ default: m.TenantForm })));
const TenantDetail = lazy(() => import('./pages/hr/Property').then((m) => ({ default: m.TenantDetail })));
const AllotmentDetail = lazy(() => import('./pages/hr/Property').then((m) => ({ default: m.AllotmentDetail })));
const Parking = lazy(() => import('./pages/hr/Property').then((m) => ({ default: m.Parking })));
const ParkingForm = lazy(() => import('./pages/hr/Property').then((m) => ({ default: m.ParkingForm })));
const ParkingDetail = lazy(() => import('./pages/hr/Property').then((m) => ({ default: m.ParkingDetail })));
const HrDashboard = lazy(() => import('./pages/hr/Insights').then((m) => ({ default: m.HrDashboard })));
const HrMis = lazy(() => import('./pages/hr/Insights').then((m) => ({ default: m.HrMis })));
const Claims = lazy(() => import('./pages/hr/Benefits').then((m) => ({ default: m.Claims })));
const TravelClaims = lazy(() => import('./pages/hr/Benefits').then((m) => ({ default: m.TravelClaims })));
const ClaimForm = lazy(() => import('./pages/hr/Benefits').then((m) => ({ default: m.ClaimForm })));
const ClaimDetail = lazy(() => import('./pages/hr/Benefits').then((m) => ({ default: m.ClaimDetail })));
const ExpensePolicy = lazy(() => import('./pages/hr/Benefits').then((m) => ({ default: m.ExpensePolicy })));
const Insurance = lazy(() => import('./pages/hr/Benefits').then((m) => ({ default: m.Insurance })));
const PolicyForm = lazy(() => import('./pages/hr/Benefits').then((m) => ({ default: m.PolicyForm })));
const PolicyDetail = lazy(() => import('./pages/hr/Benefits').then((m) => ({ default: m.PolicyDetail })));
const MyCover = lazy(() => import('./pages/hr/Benefits').then((m) => ({ default: m.MyCover })));
const Evaluation = lazy(() => import('./pages/hr/Benefits').then((m) => ({ default: m.Evaluation })));
const CycleForm = lazy(() => import('./pages/hr/Benefits').then((m) => ({ default: m.CycleForm })));
const CycleDetail = lazy(() => import('./pages/hr/Benefits').then((m) => ({ default: m.CycleDetail })));
const EvaluationDetail = lazy(() => import('./pages/hr/Benefits').then((m) => ({ default: m.EvaluationDetail })));
const Machines = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.Machines })));
const MachineForm = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.MachineForm })));
const MachineDetail = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.MachineDetail })));
const Specs = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.Specs })));
const SpecForm = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.SpecForm })));
const SpecDetail = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.SpecDetail })));
const Schedule = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.Schedule })));
const BookingForm = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.BookingForm })));
const BookingDetail = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.BookingDetail })));
const MachineWorkOrders = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.WorkOrders })));
const MachineWorkOrderForm = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.WorkOrderForm })));
const MachineWorkOrderDetail = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.WorkOrderDetail })));
const Logs = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.Logs })));
const LogForm = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.LogForm })));
const LogDetail = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.LogDetail })));
const ResetForm = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.ResetForm })));
const ResetDetail = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.ResetDetail })));
const Downtimes = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.Downtimes })));
const DowntimeForm = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.DowntimeForm })));
const DowntimeDetail = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.DowntimeDetail })));
const FuelIssues = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.FuelIssues })));
const FuelForm = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.FuelForm })));
const FuelDetail = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.FuelDetail })));
const Repairs = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.Repairs })));
const RepairForm = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.RepairForm })));
const RepairDetail = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.RepairDetail })));
const Services = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.Services })));
const ServiceForm = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.ServiceForm })));
const ServiceDetail = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.ServiceDetail })));
const MachineCardPrint = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.MachineCardPrint })));
const LogbookPrint = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.LogbookPrint })));
const FuelSlipPrint = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.FuelSlipPrint })));
const RepairCardPrint = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.RepairCardPrint })));
const ServiceReportPrint = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.ServiceReportPrint })));
const MachineWorkOrderPrint = lazy(() => import('./pages/plant/Plant').then((m) => ({ default: m.WorkOrderPrint })));
const AssetRegister = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.AssetRegister })));
const AssetForm = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.AssetForm })));
const AssetDetail = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.AssetDetail })));
const AssetIssues = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.AssetIssues })));
const AssetIssueForm = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.IssueForm })));
const AssetIssueDetail = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.IssueDetail })));
const Disposals = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.Disposals })));
const DisposalForm = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.DisposalForm })));
const DisposalDetail = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.DisposalDetail })));
const DepreciationRuns = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.DepreciationRuns })));
const DepreciationForm = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.DepreciationForm })));
const DepreciationDetail = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.DepreciationDetail })));
const MaintenanceJobs = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.MaintenanceJobs })));
const JobForm = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.JobForm })));
const JobDetail = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.JobDetail })));
const AssetCardPrint = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.AssetCardPrint })));
const AssetIssueSlipPrint = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.IssueSlipPrint })));
const DisposalPrint = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.DisposalPrint })));
const DepreciationPrint = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.DepreciationPrint })));
const JobCardPrint = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.JobCardPrint })));
const AssetImport = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.AssetImport })));
const AssetLabelsPrint = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.AssetLabelsPrint })));
const Verifications = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.Verifications })));
const VerificationForm = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.VerificationForm })));
const VerificationDetail = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.VerificationDetail })));
const VerificationPrint = lazy(() => import('./pages/assets/Assets').then((m) => ({ default: m.VerificationPrint })));
const SalesOrders = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.SalesOrders })));
const SalesOrderForm = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.SalesOrderForm })));
const SalesOrderDetail = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.SalesOrderDetail })));
const JointMeasurements = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.JointMeasurements })));
const MeasurementForm = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.MeasurementForm })));
const MeasurementDetail = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.MeasurementDetail })));
const RunningBills = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.RunningBills })));
const AbstractSheets = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.AbstractSheets })));
const SubmittedBills = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.SubmittedBills })));
const RaBillForm = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.RaBillForm })));
const RaBillDetail = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.RaBillDetail })));
const RaBillPrint = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.RaBillPrint })));
const SalesOrderPrint = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.SalesOrderPrint })));
const MeasurementPrint = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.MeasurementPrint })));
const ClientCertificatePrint = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.CertificatePrint })));
const MoneyReceiptPrint = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.ReceiptPrint })));
const CertifiedBills = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.CertifiedBills })));
const ClientCertificateForm = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.CertificateForm })));
const ClientCertificateDetail = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.CertificateDetail })));
const Collections = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.Collections })));
const ClientReceiptForm = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.ReceiptForm })));
const ClientReceiptDetail = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.ReceiptDetail })));
const SalesMis = lazy(() => import('./pages/sales/Sales').then((m) => ({ default: m.SalesMis })));
const ContractReports = lazy(() => import('./pages/contracts/Reports'));
const ContractReportPrint = lazy(() => import('./pages/contracts/Reports').then((m) => ({ default: m.ContractReportPrint })));
const ContractReportSnapshot = lazy(() => import('./pages/contracts/Reports').then((m) => ({ default: m.ContractReportSnapshot })));
const ContractReportSnapshotPrint = lazy(() => import('./pages/contracts/Reports').then((m) => ({ default: m.ContractReportSnapshotPrint })));
const VendorGovernanceList = lazy(() => import('./pages/vendors/VendorGovernance').then((m) => ({ default: m.VendorGovernanceList })));
const VendorGovernanceForm = lazy(() => import('./pages/vendors/VendorGovernance').then((m) => ({ default: m.VendorGovernanceForm })));
const VendorGovernanceDetail = lazy(() => import('./pages/vendors/VendorGovernance').then((m) => ({ default: m.VendorGovernanceDetail })));
const VendorGovernancePrint = lazy(() => import('./pages/vendors/VendorGovernance').then((m) => ({ default: m.VendorGovernancePrint })));
const VendorIntelligence = lazy(() => import('./pages/vendors/VendorIntelligence'));
const VendorIntelligencePrint = lazy(() => import('./pages/vendors/VendorIntelligence').then((m) => ({ default: m.VendorIntelligencePrint })));
const BillsList = lazy(() => import('./pages/contracts/Bills').then((m) => ({ default: m.BillsList })));
const ContractorBillForm = lazy(() => import('./pages/contracts/Bills').then((m) => ({ default: m.BillForm })));
const ContractorBillDetail = lazy(() => import('./pages/contracts/Bills').then((m) => ({ default: m.BillDetail })));
const SettlementForm = lazy(() => import('./pages/contracts/Bills').then((m) => ({ default: m.SettlementForm })));
const SettlementDetail = lazy(() => import('./pages/contracts/Bills').then((m) => ({ default: m.SettlementDetail })));
const ContractBillPrint = lazy(() => import('./pages/contracts/Bills').then((m) => ({ default: m.ContractBillPrint })));
const ContractorSettlementPrint = lazy(() => import('./pages/contracts/Bills').then((m) => ({ default: m.ContractorSettlementPrint })));
const ContractDocuments = lazy(() => import('./pages/contracts/Documents').then((m) => ({ default: m.ContractDocuments })));
const ContractDocumentForm = lazy(() => import('./pages/contracts/Documents').then((m) => ({ default: m.ContractDocumentForm })));
const ContractDocumentDetail = lazy(() => import('./pages/contracts/Documents').then((m) => ({ default: m.ContractDocumentDetail })));
const CertificateList = lazy(() => import('./pages/contracts/Certificates').then((m) => ({ default: m.CertificateList })));
const CertificateForm = lazy(() => import('./pages/contracts/Certificates').then((m) => ({ default: m.CertificateForm })));
const CertificateDetail = lazy(() => import('./pages/contracts/Certificates').then((m) => ({ default: m.CertificateDetail })));
const CertificatePrint = lazy(() => import('./pages/contracts/Certificates').then((m) => ({ default: m.CertificatePrint })));
const WaiverDetail = lazy(() => import('./pages/contracts/Certificates').then((m) => ({ default: m.WaiverDetail })));
const ExecutionList = lazy(() => import('./pages/contracts/Execution').then((m) => ({ default: m.ExecutionList })));
const ExecutionForm = lazy(() => import('./pages/contracts/Execution').then((m) => ({ default: m.ExecutionForm })));
const ExecutionDetail = lazy(() => import('./pages/contracts/Execution').then((m) => ({ default: m.ExecutionDetail })));
const ExecutionPrint = lazy(() => import('./pages/contracts/Execution').then((m) => ({ default: m.ExecutionPrint })));
const Attendance = lazy(() => import('./pages/contracts/Attendance'));
const WorkOrders = lazy(() => import('./pages/contracts/WorkOrders').then((m) => ({ default: m.WorkOrders })));
const WorkOrderForm = lazy(() => import('./pages/contracts/WorkOrders').then((m) => ({ default: m.WorkOrderForm })));
const WorkOrderDetail = lazy(() => import('./pages/contracts/WorkOrders').then((m) => ({ default: m.WorkOrderDetail })));
const WorkOrderPrint = lazy(() => import('./pages/contracts/WorkOrders').then((m) => ({ default: m.WorkOrderPrint })));
const Variation = lazy(() => import('./pages/contracts/Variations'));
const BridgeRegister = lazy(() => import('./pages/bridge/Bridge').then((m) => ({ default: m.BridgeRegister })));
const ElementDetail = lazy(() => import('./pages/bridge/Bridge').then((m) => ({ default: m.ElementDetail })));
const BbsDetail = lazy(() => import('./pages/bridge/Bridge').then((m) => ({ default: m.BbsDetail })));
const ContractAdmin = lazy(() => import('./pages/contractAdmin/ContractAdmin'));
const ProjectsMis = lazy(() => import('./pages/projectsMis/ProjectsMis'));
const BudgetPage = lazy(() => import('./pages/budget/Budget').then((m) => ({ default: m.BudgetPage })));
const BudgetDetail = lazy(() => import('./pages/budget/Budget').then((m) => ({ default: m.BudgetDetail })));
const ForecastDetail = lazy(() => import('./pages/budget/Budget').then((m) => ({ default: m.ForecastDetail })));
const EstimateList = lazy(() => import('./pages/estimates/Estimates').then((m) => ({ default: m.EstimateList })));
const ProjectEstimateDetail = lazy(() => import('./pages/estimates/Estimates').then((m) => ({ default: m.EstimateDetail })));
const RateMaster = lazy(() => import('./pages/estimates/Estimates').then((m) => ({ default: m.RateMaster })));
const DrawingRegister = lazy(() => import('./pages/drawings/Drawings').then((m) => ({ default: m.DrawingRegister })));
const DrawingRevisionDetail = lazy(() => import('./pages/drawings/Drawings').then((m) => ({ default: m.DrawingRevisionDetail })));
const DprList = lazy(() => import('./pages/dpr/Dpr').then((m) => ({ default: m.DprList })));
const DprForm = lazy(() => import('./pages/dpr/Dpr').then((m) => ({ default: m.DprForm })));
const DprDetail = lazy(() => import('./pages/dpr/Dpr').then((m) => ({ default: m.DprDetail })));
const SchedulePage = lazy(() => import('./pages/schedule/Schedule').then((m) => ({ default: m.SchedulePage })));
const ScheduleDetail = lazy(() => import('./pages/schedule/Schedule').then((m) => ({ default: m.ScheduleDetail })));
const GanttPage = lazy(() => import('./pages/schedule/Schedule').then((m) => ({ default: m.GanttPage })));
const WbsPage = lazy(() => import('./pages/wbs/Wbs').then((m) => ({ default: m.WbsPage })));
const WbsChangeDetail = lazy(() => import('./pages/wbs/Wbs').then((m) => ({ default: m.WbsChangeDetail })));
const ProjectMasterList = lazy(() => import('./pages/projectMaster/ProjectMaster').then((m) => ({ default: m.ProjectMasterList })));
const ProjectMasterForm = lazy(() => import('./pages/projectMaster/ProjectMaster').then((m) => ({ default: m.ProjectMasterForm })));
const ProjectMasterDetail = lazy(() => import('./pages/projectMaster/ProjectMaster').then((m) => ({ default: m.ProjectMasterDetail })));
const CorrectionDetail = lazy(() => import('./pages/projectMaster/ProjectMaster').then((m) => ({ default: m.CorrectionDetail })));
const WorkList = lazy(() => import('./pages/workCatalogue/WorkCatalogue').then((m) => ({ default: m.WorkList })));
const WorkForm = lazy(() => import('./pages/workCatalogue/WorkCatalogue').then((m) => ({ default: m.WorkForm })));
const WorkDetail = lazy(() => import('./pages/workCatalogue/WorkCatalogue').then((m) => ({ default: m.WorkDetail })));
const RateList = lazy(() => import('./pages/rateSchedules/RateSchedules').then((m) => ({ default: m.RateList })));
const RateForm = lazy(() => import('./pages/rateSchedules/RateSchedules').then((m) => ({ default: m.RateForm })));
const RateDetail = lazy(() => import('./pages/rateSchedules/RateSchedules').then((m) => ({ default: m.RateDetail })));
const SecurityList = lazy(() => import('./pages/securities/Securities').then((m) => ({ default: m.SecurityList })));
const SecurityForm = lazy(() => import('./pages/securities/Securities').then((m) => ({ default: m.SecurityForm })));
const SecurityDetail = lazy(() => import('./pages/securities/Securities').then((m) => ({ default: m.SecurityDetail })));
const TenderList = lazy(() => import('./pages/tenders/Tenders').then((m) => ({ default: m.TenderList })));
const TenderForm = lazy(() => import('./pages/tenders/Tenders').then((m) => ({ default: m.TenderForm })));
const TenderDetail = lazy(() => import('./pages/tenders/Tenders').then((m) => ({ default: m.TenderDetail })));
const StockStatementList = lazy(() => import('./pages/stockStatements/StockStatements').then((m) => ({ default: m.StockStatementList })));
const StockStatementForm = lazy(() => import('./pages/stockStatements/StockStatements').then((m) => ({ default: m.StockStatementForm })));
const StockStatementDetail = lazy(() => import('./pages/stockStatements/StockStatements').then((m) => ({ default: m.StockStatementDetail })));
const GatePassList = lazy(() => import('./pages/gatePasses/GatePasses').then((m) => ({ default: m.GatePassList })));
const GatePassForm = lazy(() => import('./pages/gatePasses/GatePasses').then((m) => ({ default: m.GatePassForm })));
const GatePassDetail = lazy(() => import('./pages/gatePasses/GatePasses').then((m) => ({ default: m.GatePassDetail })));
const GatePassPrint = lazy(() => import('./pages/gatePasses/GatePasses').then((m) => ({ default: m.GatePassPrint })));
const TransferList = lazy(() => import('./pages/transfers/Transfers').then((m) => ({ default: m.TransferList })));
const TransferForm = lazy(() => import('./pages/transfers/Transfers').then((m) => ({ default: m.TransferForm })));
const TransferDetail = lazy(() => import('./pages/transfers/Transfers').then((m) => ({ default: m.TransferDetail })));
const TransferChild = lazy(() => import('./pages/transfers/Transfers').then((m) => ({ default: m.TransferChild })));
const TransferPrint = lazy(() => import('./pages/transfers/Transfers').then((m) => ({ default: m.TransferPrint })));
const PurchaseReturnList = lazy(() => import('./pages/purchaseReturns/PurchaseReturnList'));
const BillList = lazy(() => import('./pages/billing/BillList'));
const DocumentRegister = lazy(() => import('./pages/documents/DocumentRegister'));
const Pending = lazy(() => import('./pages/pending/Pending'));
const PendingSnapshot = lazy(() => import('./pages/pending/Pending').then((m) => ({ default: m.PendingSnapshot })));
const VendorReport = lazy(() => import('./pages/vendorReport/VendorReport'));
const MaterialReport = lazy(() => import('./pages/materialReport/MaterialReport'));
const RateHistory = lazy(() => import('./pages/rateHistory/RateHistory'));
const Consumption = lazy(() => import('./pages/consumption/Consumption'));
const EstimateDetail = lazy(() => import('./pages/consumption/Consumption').then((m) => ({ default: m.EstimateDetail })));
const ProcurementMis = lazy(() => import('./pages/mis/ProcurementMis'));
const MisSnapshot = lazy(() => import('./pages/mis/ProcurementMis').then((m) => ({ default: m.MisSnapshot })));
const FreeIssue = lazy(() => import('./pages/freeIssue/FreeIssue'));
const FreeIssueAgreement = lazy(() => import('./pages/freeIssue/FreeIssue').then((m) => ({ default: m.FreeIssueAgreement })));
const FreeIssueSchedule = lazy(() => import('./pages/freeIssue/FreeIssue').then((m) => ({ default: m.FreeIssueSchedule })));
const FreeIssueStatement = lazy(() => import('./pages/freeIssue/FreeIssue').then((m) => ({ default: m.FreeIssueStatement })));
const BillForm = lazy(() => import('./pages/billing/BillForm'));
const BillDetail = lazy(() => import('./pages/billing/BillDetail'));
const BillPolicy = lazy(() => import('./pages/billing/BillPolicy'));
const PurchaseReturnForm = lazy(() => import('./pages/purchaseReturns/PurchaseReturnForm'));
const PurchaseReturnDetail = lazy(() => import('./pages/purchaseReturns/PurchaseReturnDetail'));
const ReturnCredit = lazy(() => import('./pages/purchaseReturns/ReturnCredit'));
const ReturnPassDetail = lazy(() => import('./pages/purchaseReturns/ReturnPass').then((m) => ({ default: m.ReturnPassDetail })));
const ReturnPassPrint = lazy(() => import('./pages/purchaseReturns/ReturnPass').then((m) => ({ default: m.ReturnPassPrint })));
const WarehouseWorkspace = lazy(() => import('./pages/stock/Warehousing').then((m) => ({ default: m.WarehouseWorkspace })));
const LotDetail = lazy(() => import('./pages/stock/Warehousing').then((m) => ({ default: m.LotDetail })));
const AdjustmentForm = lazy(() => import('./pages/stock/Warehousing').then((m) => ({ default: m.AdjustmentForm })));
const AdjustmentDetail = lazy(() => import('./pages/stock/Warehousing').then((m) => ({ default: m.AdjustmentDetail })));
const IssueList = lazy(() => import('./pages/stock/Issues').then((m) => ({ default: m.IssueList })));
const IssueForm = lazy(() => import('./pages/stock/Issues').then((m) => ({ default: m.IssueForm })));
const IssueDetail = lazy(() => import('./pages/stock/Issues').then((m) => ({ default: m.IssueDetail })));
const ReturnDetail = lazy(() => import('./pages/stock/Issues').then((m) => ({ default: m.ReturnDetail })));
const QualityList = lazy(() => import('./pages/quality/RawQuality').then((m) => ({ default: m.QualityList })));
const RawQualityDetail = lazy(() => import('./pages/quality/RawQuality').then((m) => ({ default: m.QualityDetail })));
const ReceivingList = lazy(() => import('./pages/receipts/Receiving').then((m) => ({ default: m.ReceivingList })));
const GateForm = lazy(() => import('./pages/receipts/Receiving').then((m) => ({ default: m.GateForm })));
const GateDetail = lazy(() => import('./pages/receipts/Receiving').then((m) => ({ default: m.GateDetail })));
const ReceiptForm = lazy(() => import('./pages/receipts/Receiving').then((m) => ({ default: m.ReceiptForm })));
const ReceiptDetail = lazy(() => import('./pages/receipts/Receiving').then((m) => ({ default: m.ReceiptDetail })));
const Login = lazy(() => import('./pages/auth/Login'));
const VerifyOtp = lazy(() => import('./pages/auth/VerifyOtp'));
const ForgotPassword = lazy(() => import('./pages/auth/ForgotPassword'));
const ResetPassword = lazy(() => import('./pages/auth/ResetPassword'));
const QrLanding = lazy(() => import('./pages/QrLanding'));
const VendorPo = lazy(() => import('./pages/po/VendorPo'));
const VendorQuote = lazy(() => import('./pages/quote/VendorQuote'));
const CandidatePortal = lazy(() => import('./pages/careers/CandidatePortal'));
const Tasks = lazy(() => import('./pages/tasks/Tasks'));
const WebSearch = lazy(() => import('./pages/search/WebSearch'));
const Chat = lazy(() => import('./pages/chat/Chat'));
const Mail = lazy(() => import('./pages/mail/Mail'));
const CalendarPage = lazy(() => import('./pages/calendar/Calendar'));
const Dashboard = lazy(() => import('./pages/Dashboard'));
const MyProfile = lazy(() => import('./pages/MyProfile'));
const Launcher = lazy(() => import('./pages/Launcher'));
const Inbox = lazy(() => import('./pages/Inbox'));
const NotificationsPage = lazy(() => import('./pages/notify/Notifications').then((m) => ({ default: m.NotificationsPage })));
const NotificationSettings = lazy(() => import('./pages/notify/Notifications').then((m) => ({ default: m.NotificationSettings })));
const MrList = lazy(() => import('./pages/MrList'));
const MrForm = lazy(() => import('./pages/MrForm'));
const MrDetail = lazy(() => import('./pages/MrDetail'));
const Policies = lazy(() => import('./pages/assets/Policies'));
const WorkReports = lazy(() => import('./pages/hr/WorkReports'));
const VendorList = lazy(() => import('./pages/vendors/VendorList'));
const IndentList = lazy(() => import('./pages/indents/IndentList'));
const RfqList = lazy(() => import('./pages/rfqs/RfqList'));
const RfqForm = lazy(() => import('./pages/rfqs/RfqForm'));
const RfqDetail = lazy(() => import('./pages/rfqs/RfqDetail'));
const MrPrint = lazy(() => import('./pages/print/ModulePrints').then((m) => ({ default: m.MrPrint })));
const IndentPrint = lazy(() => import('./pages/print/ModulePrints').then((m) => ({ default: m.IndentPrint })));
const RfqPrint = lazy(() => import('./pages/print/ModulePrints').then((m) => ({ default: m.RfqPrint })));
const ComparativePrint = lazy(() => import('./pages/print/ModulePrints').then((m) => ({ default: m.ComparativePrint })));
const GrnPrint = lazy(() => import('./pages/print/ModulePrints').then((m) => ({ default: m.GrnPrint })));
const RawQcPrint = lazy(() => import('./pages/print/ModulePrints').then((m) => ({ default: m.RawQcPrint })));
const TpiPrint = lazy(() => import('./pages/print/ModulePrints').then((m) => ({ default: m.TpiPrint })));
const TpiList = lazy(() => import('./pages/quality/ThirdParty').then((m) => ({ default: m.TpiList })));
const TpiForm = lazy(() => import('./pages/quality/ThirdParty').then((m) => ({ default: m.TpiForm })));
const TpiDetail = lazy(() => import('./pages/quality/ThirdParty').then((m) => ({ default: m.TpiDetail })));
const IssueSlipPrint = lazy(() => import('./pages/print/ModulePrints').then((m) => ({ default: m.IssueSlipPrint })));
const VendorBillPrint = lazy(() => import('./pages/print/ModulePrints').then((m) => ({ default: m.VendorBillPrint })));
const DprPrint = lazy(() => import('./pages/print/ModulePrints').then((m) => ({ default: m.DprPrint })));
const BbsPrint = lazy(() => import('./pages/print/ModulePrints').then((m) => ({ default: m.BbsPrint })));
const EotPrint = lazy(() => import('./pages/print/ModulePrints').then((m) => ({ default: m.EotPrint })));
const PvcPrint = lazy(() => import('./pages/print/ModulePrints').then((m) => ({ default: m.PvcPrint })));
const JournalVoucherPrint = lazy(() => import('./pages/print/AccountsPrints').then((m) => ({ default: m.JournalVoucherPrint })));
const PaymentVoucherPrint = lazy(() => import('./pages/print/AccountsPrints').then((m) => ({ default: m.PaymentVoucherPrint })));
const BrsPrint = lazy(() => import('./pages/print/AccountsPrints').then((m) => ({ default: m.BrsPrint })));
const OfferLetterPrint = lazy(() => import('./pages/print/HrLetters').then((m) => ({ default: m.OfferLetterPrint })));
const RelievingLetterPrint = lazy(() => import('./pages/print/HrLetters').then((m) => ({ default: m.RelievingLetterPrint })));
const AwardWorkspace = lazy(() => import('./pages/awards/AwardWorkspace'));
const AwardList = lazy(() => import('./pages/awards/AwardList'));
const AwardRedirect = lazy(() => import('./pages/awards/AwardList').then((m) => ({ default: m.AwardRedirect })));
const PortalHome = lazy(() => import('./pages/portal/Portal').then((m) => ({ default: m.PortalHome })));
const PortalPo = lazy(() => import('./pages/portal/Portal').then((m) => ({ default: m.PortalPo })));
const PortalPoList = lazy(() => import('./pages/portal/Portal').then((m) => ({ default: m.PortalPoList })));
const PortalRfq = lazy(() => import('./pages/portal/Portal').then((m) => ({ default: m.PortalRfq })));
const PoList = lazy(() => import('./pages/po/PoList'));
const PoForm = lazy(() => import('./pages/po/PoForm'));
const DirectPo = lazy(() => import('./pages/po/DirectPo'));
const PoDetail = lazy(() => import('./pages/po/PoDetail'));
const PoPrint = lazy(() => import('./pages/po/PoPrint'));
const IndentForm = lazy(() => import('./pages/indents/IndentForm'));
const IndentDetail = lazy(() => import('./pages/indents/IndentDetail'));
const VendorForm = lazy(() => import('./pages/vendors/VendorForm'));
const VendorDetail = lazy(() => import('./pages/vendors/VendorDetail'));
const PermissionMatrix = lazy(() => import('./pages/settings/PermissionMatrix'));
const SettingsPage = lazy(() => import('./pages/settings/SettingsPage'));
const DataEntryMetrics = lazy(() => import('./pages/settings/DataEntryMetrics'));
const GoLiveData = lazy(() => import('./pages/settings/GoLiveData'));
const AccessGuide = lazy(() => import('./pages/settings/AccessGuide'));
const MobileAppControl = lazy(() => import('./pages/settings/MobileAppControl'));
const ModuleHome = lazy(() => import('./pages/ModuleHome'));
const SecurityDashboard = lazy(() => import('./pages/security/Security').then((m) => ({ default: m.SecurityDashboard })));
const SecVisitors = lazy(() => import('./pages/security/Security').then((m) => ({ default: m.Visitors })));
const SecVehicles = lazy(() => import('./pages/security/Security').then((m) => ({ default: m.Vehicles })));
const SecRoster = lazy(() => import('./pages/security/Security').then((m) => ({ default: m.Roster })));
const SecPatrol = lazy(() => import('./pages/security/Security').then((m) => ({ default: m.Patrol })));
const PatrolScanPage = lazy(() => import('./pages/security/Security').then((m) => ({ default: m.PatrolScanPage })));
const SecIncidents = lazy(() => import('./pages/security/Security').then((m) => ({ default: m.Incidents })));
const SecIncidentDetail = lazy(() => import('./pages/security/Security').then((m) => ({ default: m.IncidentDetail })));
const SecPosts = lazy(() => import('./pages/security/Security').then((m) => ({ default: m.Posts })));
const SecGuards = lazy(() => import('./pages/security/Security').then((m) => ({ default: m.Guards })));
const ItemMaster = lazy(() => import('./pages/procurement/ItemMaster'));
const VendorPrices = lazy(() => import('./pages/procurement/VendorPrices'));
const SecReception = lazy(() => import('./pages/security/Reception').then((m) => ({ default: m.Reception })));
const SecCourier = lazy(() => import('./pages/security/Reception').then((m) => ({ default: m.Courier })));
const MyVisitors = lazy(() => import('./pages/security/Reception').then((m) => ({ default: m.MyVisitors })));
const Facility = lazy(() => import('./pages/facility/Facility'));
const ItTickets = lazy(() => import('./pages/helpdesk/Helpdesk').then((m) => ({ default: m.Tickets })));
const ItTicketDetail = lazy(() => import('./pages/helpdesk/Helpdesk').then((m) => ({ default: m.TicketDetail })));
const AccessRequests = lazy(() => import('./pages/helpdesk/Helpdesk').then((m) => ({ default: m.AccessRequests })));
const AccessRequestDetail = lazy(() => import('./pages/helpdesk/Helpdesk').then((m) => ({ default: m.AccessRequestDetail })));
const SystemHealth = lazy(() => import('./pages/helpdesk/Helpdesk').then((m) => ({ default: m.SystemHealth })));
const SlaSettings = lazy(() => import('./pages/helpdesk/Helpdesk').then((m) => ({ default: m.SlaSettings })));
const ComingSoon = lazy(() => import('./pages/ComingSoon'));
const ReportCenter = lazy(() => import('./pages/reports/Reports').then((m) => ({ default: m.ReportCenter })));
const ExportsLog = lazy(() => import('./pages/reports/Reports').then((m) => ({ default: m.ExportsLog })));
const AuditTrail = lazy(() => import('./pages/reports/Reports').then((m) => ({ default: m.AuditTrail })));
const AccountsHome = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.AccountsHome })));
const ChartOfAccounts = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.ChartOfAccounts })));
const AccountForm = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.AccountForm })));
const AccountDetail = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.AccountDetail })));
const AccountGroups = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.Groups })));
const PostingPolicies = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.Policies })));
const PostingPolicyDetail = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.PolicyDetail })));
const Journals = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.Journals })));
const JournalForm = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.JournalForm })));
const JournalDetail = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.JournalDetail })));
const TrialBalance = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.TrialBalance })));
const AccountLedger = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.AccountLedger })));
const FiscalPeriods = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.Periods })));
const ModulePostings = lazy(() => import('./pages/accounts/Books').then((m) => ({ default: m.ModulePostings })));
const CustomerPayments = lazy(() => import('./pages/accounts/Payments').then((m) => ({ default: m.CustomerPayments })));
const CustomerPaymentForm = lazy(() => import('./pages/accounts/Payments').then((m) => ({ default: m.CustomerPaymentForm })));
const VendorPayments = lazy(() => import('./pages/accounts/Payments').then((m) => ({ default: m.VendorPayments })));
const PaymentsDue = lazy(() => import('./pages/accounts/PaymentsDue'));
const VendorPaymentForm = lazy(() => import('./pages/accounts/Payments').then((m) => ({ default: m.VendorPaymentForm })));
const VendorPaymentDetail = lazy(() => import('./pages/accounts/Payments').then((m) => ({ default: m.VendorPaymentDetail })));
const BankReco = lazy(() => import('./pages/accounts/Payments').then((m) => ({ default: m.BankReco })));
const BrsDetail = lazy(() => import('./pages/accounts/Payments').then((m) => ({ default: m.BrsDetail })));
const ProfitLoss = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.ProfitLoss })));
const ProjectPnl = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.ProjectPnl })));
const BalanceSheet = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.BalanceSheet })));
const CashFlow = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.CashFlow })));
const Expenses = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.Expenses })));
const FinStatements = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.Statements })));
const FinStatementDetail = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.StatementDetail })));
const TaxWorking = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.TaxWorking })));
const TaxPaperDetail = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.TaxPaperDetail })));
const CashForecasts = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.Forecasts })));
const CashForecastDetail = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.ForecastDetail })));
const TallyBatches = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.TallyBatches })));
const TallyMappings = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.TallyMappings })));
const TallyBatchDetail = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.TallyBatchDetail })));
const TallyImport = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.TallyImport })));
const ComplianceCalendar = lazy(() => import('./pages/accounts/Reports').then((m) => ({ default: m.ComplianceCalendar })));

function Private({ children }: { children: JSX.Element }) {
  return auth.token ? children : <Navigate to={loginUrl(location.pathname + location.search)} replace />;
}

function PublicOnly({ children }: { children: JSX.Element }) {
  return auth.token ? <Navigate to="/" replace /> : children;
}

const Loading = () => <div style={{ display: "grid", placeItems: "center", minHeight: 240 }}><Spin /></div>;

export default function App() {
  return (
    <Suspense fallback={<Loading />}>
    <Routes>
      <Route path="/login" element={<PublicOnly><Login /></PublicOnly>} />
      <Route path="/login/verify" element={<PublicOnly><VerifyOtp /></PublicOnly>} />
      <Route path="/forgot-password" element={<PublicOnly><ForgotPassword /></PublicOnly>} />
      <Route path="/reset-password" element={<PublicOnly><ResetPassword /></PublicOnly>} />
      <Route path="/q/resume" element={<QrLanding />} />
      <Route path="/q/:code" element={<QrLanding />} />
      <Route path="/quote/:token" element={<VendorQuote />} />
      <Route path="/po/:code" element={<VendorPo />} />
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
      <Route path="/print/raw-qc/:id" element={<Private><RawQcPrint/></Private>}/>
      <Route path="/print/tpi/:id" element={<Private><TpiPrint/></Private>}/>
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
              <Suspense fallback={<Loading />}>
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
                <Route path="/accounts/payments-due" element={<PaymentsDue/>}/>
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
                <Route path="/hr/projects" element={<Navigate to="/projects/master" replace/>}/>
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
                <Route path="/procurement/third-party-inspection" element={<TpiList />} />
                <Route path="/procurement/third-party-inspection/new" element={<TpiForm />} />
                <Route path="/procurement/third-party-inspection/:id/*" element={<TpiDetail />} />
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
                <Route path="/procurement/purchase-orders/direct" element={<DirectPo />} />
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
              </Suspense>
            </Shell>
          </ContextProvider>
        </Private>
      } />
    </Routes>
    </Suspense>
  );
}
