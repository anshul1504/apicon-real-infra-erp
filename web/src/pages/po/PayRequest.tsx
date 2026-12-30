import { useEffect, useState } from "react";
import { Alert, App, Button, Input, InputNumber, Modal, Segmented, Upload } from "antd";
import { EyeOutlined, UploadOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorText, newKey } from "../../lib/api";
import { openFile } from "../../lib/documents";
import { inr } from "./PoDocument";

/** Closed PO → accounts for vendor payment: bill (from GRN or upload), advance paid?, bank details (optional). */
async function uploadTo(po: any, file: File, docType: string) {
  const body = new FormData();
  body.append("file", file); body.append("operationId", newKey()); body.append("entityId", po.entityId);
  body.append("ownerType", "procurement.purchaseorder"); body.append("ownerId", po.id); body.append("docType", docType);
  const up = await api<any>("/files/uploads", { method: "POST", body });
  await api(`/files/${up.id}/complete`, { method: "POST", body: { checksum: up.checksum, expectedVersion: up.version } });
}

export default function PayRequest({ po, open, onClose }: { po: any; open: boolean; onClose: () => void }) {
  const { message } = App.useApp(); const qc = useQueryClient();
  const q = useQuery({ queryKey: ["po-pay-pack", po.id], queryFn: () => api<any>(`/purchase-orders/${po.id}/payment-pack`), enabled: open });
  const d = q.data;
  useEffect(() => { if (d && Number(d.advancePaid) > 0) { setAdv("yes"); setAmt(Number(d.advancePaid)); } }, [d]); // advances paid through BridgeLink
  const [adv, setAdv] = useState<string>("no"); const [amt, setAmt] = useState<number | null>(null); const [ref, setRef] = useState("");
  const [bank, setBank] = useState<any>(null); const [note, setNote] = useState(""); const [busy, setBusy] = useState(false); const [err, setErr] = useState("");
  const [edit, setEdit] = useState(false);
  const m = d?.vendorBank ?? {}, hasMaster = Object.keys(m).length > 0;
  const b = bank ?? m;
  const setB = (k: string, v: string) => setBank({ ...b, [k]: v });
  const up = async (f: File, type: string) => { try { await uploadTo(po, f, type); message.success(`${f.name} attached`); q.refetch(); } catch (e) { message.error(errorText(e)); } return false; };
  const view = (f: any) => openFile(api, f).catch((e) => message.error(errorText(e)));
  const send = async () => {
    setErr(""); setBusy(true);
    try {
      await api(`/purchase-orders/${po.id}/send-for-payment`, { method: "POST", body: { expectedVersion: po.version, note, advancePaid: adv === "yes", advanceAmount: adv === "yes" ? amt : null, advanceRef: ref, bank: b } });
      message.success("Sent to accounts for vendor payment"); qc.invalidateQueries(); onClose();
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  const files = (list: any[]) => list.map((f) => <div key={f.id} className="pay-file"><Button size="small" type="link" icon={<EyeOutlined />} onClick={() => view(f)}>{f.filename}</Button><span className="muted">{f.on}</span></div>);
  return <Modal open={open} title={`Send for vendor payment · ${po.documentNo}`} okText="Send to accounts" confirmLoading={busy} onOk={send} onCancel={onClose} width={640} destroyOnHidden>
    <div className="pay-req">
      <section><h4>Bill / invoice</h4>
        {q.isLoading ? <span className="muted">Loading…</span> : d?.bills.length ? files(d.bills)
          : <><Alert type="warning" showIcon message="No bill attached at GRN" style={{ marginBottom: 8 }} />
            <Upload accept="image/*,application/pdf" showUploadList={false} beforeUpload={(f) => up(f, "invoice")}><Button icon={<UploadOutlined />}>Upload bill</Button></Upload></>}
      </section>
      <section><h4>Advance paid against this PO?</h4>
        <Segmented value={adv} onChange={(v) => setAdv(String(v))} options={[{ label: "No", value: "no" }, { label: "Yes", value: "yes" }]} />
        {adv === "yes" && <div className="pay-grid"><InputNumber prefix="₹" min={0} placeholder="Advance amount" value={amt} onChange={setAmt} style={{ width: "100%" }} /><Input placeholder="UTR / voucher ref" value={ref} onChange={(e) => setRef(e.target.value)} maxLength={200} /></div>}
      </section>
      <section><h4>Vendor bank details {!hasMaster && <span className="muted">(not in vendor master — add here)</span>}</h4>
        {d?.bankProof.length ? files(d.bankProof) : null}
        <Upload accept="image/*,application/pdf" showUploadList={false} beforeUpload={(f) => up(f, "bank_proof")}><Button size="small" icon={<UploadOutlined />}>Cancelled cheque / passbook</Button></Upload>
        {hasMaster && !edit ? <div className="pay-bank">
          <div><b>{m.accountName || "—"}</b><span>A/c {m.accountNo || "—"} · {m.ifsc || "—"}{m.bankName ? ` · ${m.bankName}` : ""}</span><small>From vendor master</small></div>
          <Button size="small" onClick={() => { setEdit(true); setBank({ ...m }); }}>Change</Button>
        </div> : <><div className="pay-grid">
          <Input placeholder="Account holder name" value={b.accountName} onChange={(e) => setB("accountName", e.target.value)} maxLength={120} />
          <Input placeholder="Account number" inputMode="numeric" value={b.accountNo} onChange={(e) => setB("accountNo", e.target.value.replace(/\D/g, "").slice(0, 20))} />
          <Input placeholder="IFSC" value={b.ifsc} onChange={(e) => setB("ifsc", e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 11))} />
          <Input placeholder="Bank name" value={b.bankName} onChange={(e) => setB("bankName", e.target.value)} maxLength={120} />
        </div>
        {hasMaster && <div className="muted" style={{ fontSize: 12 }}>Changed for this payment only — vendor master stays as is. <a onClick={() => { setEdit(false); setBank(null); }}>Use master details</a></div>}</>}
      </section>
      {d?.calc && (() => { const recv = Number(d.calc.receivedValue); const a = adv === "yes" ? Number(amt || 0) : 0; const bal = recv - a; return <section className="pay-calc">
        <div><span>PO value</span><b>{inr(d.calc.poTotal, 2)}</b></div>
        <div><span>Received value (GRN)</span><b>{inr(recv, 2)}</b></div>
        <div><span>Less advance paid</span><b>{a ? `− ${inr(a, 2)}` : "—"}</b></div>
        <div className={`total${bal < 0 ? " bad" : ""}`}><span>Balance payable</span><b>{inr(Math.max(bal, 0), 2)}</b></div>
        {bal < 0 && <Alert type="error" showIcon message="Advance is more than the received value" />}
      </section>; })()}
      <Input.TextArea placeholder="Note for accounts (optional)" value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={1000} />
      {err && <Alert type="error" showIcon message={err} />}
    </div>
  </Modal>;
}
