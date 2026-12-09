/** PR-15 document classification (mirrors backend files.api.DOC_TYPES; codes are stable). */
export const DOC_TYPES: { value: string; label: string }[] = [
  { value: "signed_copy", label: "Signed copy" }, { value: "invoice", label: "Supplier invoice" },
  { value: "challan", label: "Delivery challan / e-way bill" }, { value: "test_certificate", label: "Test certificate / MTC" },
  { value: "inspection_report", label: "Inspection / third-party report" }, { value: "photo", label: "Photo evidence" },
  { value: "correspondence", label: "Correspondence" }, { value: "approval_note", label: "Approval note" },
  { value: "credit_note", label: "Credit / debit note" }, { value: "contract", label: "Contract / agreement" }, { value: "other", label: "Other" },
];
export const docTypeLabel = (v?: string) => DOC_TYPES.find((d) => d.value === v)?.label ?? "Other";
/** Sensible default classification for the record an upload belongs to. */
export const DEFAULT_DOC_TYPE: Record<string, string> = {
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
