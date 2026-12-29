/** PR-15 document classification (mirrors backend files.api.DOC_TYPES; codes are stable). */
export const DOC_TYPES: { value: string; label: string }[] = [
  { value: "signed_copy", label: "Signed copy" }, { value: "invoice", label: "Supplier invoice" },
  { value: "challan", label: "Delivery challan / e-way bill" }, { value: "test_certificate", label: "Test certificate / MTC" },
  { value: "inspection_report", label: "Inspection / third-party report" }, { value: "photo", label: "Photo evidence" }, { value: "material_photo", label: "Material photo" }, { value: "bank_proof", label: "Cancelled cheque / passbook" }, { value: "vehicle_photo", label: "Vehicle photo" }, { value: "weight_slip", label: "Weighbridge / kata parchi slip" },
  { value: "correspondence", label: "Correspondence" }, { value: "approval_note", label: "Approval note" },
  { value: "credit_note", label: "Credit / debit note" }, { value: "contract", label: "Contract / agreement" },
  { value: "quotation", label: "Quotation / estimate" }, { value: "work_order", label: "Work order / LOA" }, { value: "measurement", label: "Measurement sheet / MB" },
  { value: "drawing", label: "Drawing / design" }, { value: "payment_proof", label: "Payment proof / UTR / bank advice" }, { value: "bill", label: "RA bill / client bill" },
  { value: "tax_document", label: "GST / TDS / tax document" }, { value: "govt_letter", label: "Govt / client letter" }, { value: "permit", label: "Permit / NOC / licence" },
  { value: "insurance", label: "Insurance policy" }, { value: "warranty", label: "Warranty / guarantee / BG" }, { value: "lab_report", label: "Lab / material test report" },
  { value: "mom", label: "Minutes of meeting" }, { value: "hindrance", label: "Hindrance / delay record" }, { value: "site_video", label: "Site video" },
  { value: "calculation", label: "Calculation / BOQ working" }, { value: "kyc", label: "KYC (PAN / GST / Aadhaar)" }, { value: "manual", label: "Manual / catalogue" },
  { value: "other", label: "Other" },
];
/** Every supporting-document format the server accepts (mirrors files.api.validate_file). */
export const ACCEPT_DOCS = ".pdf,.jpg,.jpeg,.png,.webp,.xlsx,.docx,.pptx,.dwg,.mp4,.mov,.csv,.txt";
export const ACCEPT_HINT = "PDF, photo, Excel, Word, PowerPoint, AutoCAD .dwg, video or CSV · up to 25 MB each";
export const docTypeLabel = (v?: string) => DOC_TYPES.find((d) => d.value === v)?.label ?? "Other";
/** Sensible default classification for the record an upload belongs to. */
export const DEFAULT_DOC_TYPE: Record<string, string> = {
  "assets.companypolicy":"insurance",
  "projects.projectcorrection":"approval_note", "projects.dpr":"photo", "projects.drawingrevision":"other", "projects.workitem":"approval_note", "projects.scheduleofrates":"contract", "projects.billofquantities":"contract",
  "projects.contractsecurity":"contract", "projects.securityaction":"contract",
  "projects.tender":"contract", "projects.clientagreement":"contract",
  "procurement.purchaseorder": "signed_copy", "procurement.materialbill": "invoice", "procurement.qualityinspection": "test_certificate",
  "procurement.gateentry": "challan", "procurement.goodsreceipt": "challan", "procurement.purchasereturncredit": "credit_note",
  "procurement.materialrequest": "approval_note", "vendors.vendor": "other",
  "sales.salesorder":"contract", "sales.clientmeasurement":"inspection_report", "sales.rabill":"correspondence", "sales.clientcertificate":"signed_copy", "sales.clientreceipt":"correspondence",
};
export async function downloadFile(api: <T>(p: string, o?: any) => Promise<T>, row: { id: string; filename: string }) {
  const blob = await api<Blob>(`/files/${row.id}/download`, { responseType: "blob" });
  const url = URL.createObjectURL(blob); const a = document.createElement("a"); a.href = url; a.download = row.filename; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
/** Open a stored file (PDF / photo) in a new browser tab for viewing; other formats download. */
export async function openFile(api: <T>(p: string, o?: any) => Promise<T>, row: { id: string; filename: string; contentType?: string }) {
  const w = window.open("", "_blank");
  try {
    const blob = await api<Blob>(`/files/${row.id}/download`, { responseType: "blob" });
    const type = row.contentType || blob.type || (row.filename.toLowerCase().endsWith(".pdf") ? "application/pdf" : "");
    const url = URL.createObjectURL(type ? new Blob([blob], { type }) : blob);
    if (w && /^(application\/pdf|image\/)/.test(type)) w.location.href = url;
    else { w?.close(); const a = document.createElement("a"); a.href = url; a.download = row.filename; a.click(); }
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (e) { w?.close(); throw e; }
}
