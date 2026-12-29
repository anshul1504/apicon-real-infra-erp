import { useState } from "react";
import { Alert, App, Button, DatePicker, Input, InputNumber, Upload } from "antd";
import { CameraOutlined, PaperClipOutlined } from "@ant-design/icons";
import dayjs, { Dayjs } from "dayjs";
import { api, errorText } from "../../lib/api";

/** Vendor (no login) tells Apicon the material is dispatched: vehicle, driver, challan, qty and photos. */
const DOCS: [string, string, boolean][] = [["challan", "Delivery challan", false], ["invoice", "Tax invoice", false], ["vehiclePhoto", "Vehicle photo", true], ["materialPhoto", "Material photo", true], ["testCertificate", "Test certificate (MTC)", false], ["lr", "LR / bilty", false]];
const fmtVehicle = (v: string) => { const s = v.toUpperCase().replace(/[^A-Z0-9]/g, ""); const m = s.match(/^([A-Z]{2})(\d{0,2})([A-Z]{0,3})(\d{0,4})$/); return m ? [m[1], m[2], m[3], m[4]].filter(Boolean).join(" ") : s; };

export default function VendorDispatchForm({ code, lines, onDone }: { code: string; lines: any[]; onDone: (d: any) => void }) {
  const { message } = App.useApp();
  const open = lines.filter((l) => Number(l.pending) > 0);
  const [f, setF] = useState<any>({ dispatchDate: dayjs() });
  const [qty, setQty] = useState<Record<number, number | null>>(Object.fromEntries(open.map((l) => [l.lineNo, Number(l.pending)])));
  const [files, setFiles] = useState<Record<string, File[]>>({});
  const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e?.target ? e.target.value : e });
  const d = (v?: Dayjs) => v ? v.format("YYYY-MM-DD") : "";
  const submit = async () => {
    setErr("");
    if (!f.senderName?.trim()) return setErr("Enter your name");
    if (!f.vehicleNo?.trim()) return setErr("Enter the vehicle number");
    const body = new FormData();
    for (const k of ["senderName", "senderPhone", "vehicleNo", "driverName", "driverPhone", "transporter", "lrNo", "challanNo", "invoiceNo", "ewayBill", "remarks"]) body.append(k, f[k] || "");
    body.append("challanDate", d(f.challanDate)); body.append("dispatchDate", d(f.dispatchDate)); body.append("eta", d(f.eta));
    body.append("lines", JSON.stringify(Object.entries(qty).filter(([, q]) => Number(q) > 0).map(([n, q]) => ({ lineNo: Number(n), qty: q }))));
    for (const [k, list] of Object.entries(files)) for (const x of list) body.append(k, x);
    setBusy(true);
    try { const r = await api<any>(`/public/po/${encodeURIComponent(code)}/dispatch`, { method: "POST", anon: true, body }); message.success("Dispatch details sent — thank you"); onDone(r); }
    catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  if (!open.length) return null;
  return <div id="po-dispatch" className="po-accept vd-form">
    <b>Material dispatched? Tell us the vehicle details</b>
    <div className="vd-grid">
      <Input placeholder="Vehicle no. * (MP 09 AB 1234)" value={f.vehicleNo} onChange={(e) => setF({ ...f, vehicleNo: fmtVehicle(e.target.value) })} maxLength={14} />
      <Input placeholder="Driver name" value={f.driverName} onChange={set("driverName")} maxLength={120} />
      <Input placeholder="Driver mobile" inputMode="numeric" value={f.driverPhone} onChange={(e) => setF({ ...f, driverPhone: e.target.value.replace(/\D/g, "").slice(0, 10) })} />
      <Input placeholder="Challan no." value={f.challanNo} onChange={set("challanNo")} maxLength={60} />
      <DatePicker placeholder="Challan date" value={f.challanDate} onChange={set("challanDate")} format="DD MMM YYYY" />
      <Input placeholder="Invoice no." value={f.invoiceNo} onChange={set("invoiceNo")} maxLength={60} />
      <Input placeholder="E-way bill no." inputMode="numeric" value={f.ewayBill} onChange={set("ewayBill")} maxLength={20} />
      <Input placeholder="Transporter" value={f.transporter} onChange={set("transporter")} maxLength={160} />
      <Input placeholder="LR / bilty no." value={f.lrNo} onChange={set("lrNo")} maxLength={60} />
      <DatePicker placeholder="Dispatched on" value={f.dispatchDate} onChange={set("dispatchDate")} format="DD MMM YYYY" />
      <DatePicker placeholder="Expected arrival at site" value={f.eta} onChange={set("eta")} format="DD MMM YYYY" disabledDate={(x) => x < dayjs().startOf("day")} />
    </div>
    <table className="vd-lines"><thead><tr><th>Material</th><th>Pending</th><th>Qty dispatched</th></tr></thead><tbody>
      {open.map((l) => <tr key={l.lineNo}><td>{l.item}{l.spec && <small>{l.spec}</small>}</td><td>{l.pending} {l.uom}</td>
        <td><InputNumber min={0} value={qty[l.lineNo]} onChange={(v) => setQty({ ...qty, [l.lineNo]: v })} addonAfter={l.uom} style={{ width: 160 }} /></td></tr>)}
    </tbody></table>
    <div className="vd-docs">{DOCS.map(([k, label, photo]) => <Upload key={k} multiple accept={photo ? "image/*" : "image/*,application/pdf"} fileList={(files[k] || []).map((x, i) => ({ uid: `${k}${i}`, name: x.name, status: "done" as const }))}
      beforeUpload={(x) => { setFiles((p) => ({ ...p, [k]: [...(p[k] || []), x] })); return false; }} onRemove={(x) => setFiles((p) => ({ ...p, [k]: (p[k] || []).filter((_, i) => `${k}${i}` !== x.uid) }))}>
      <Button size="small" icon={photo ? <CameraOutlined /> : <PaperClipOutlined />}>{label}</Button></Upload>)}</div>
    <div className="vd-grid">
      <Input placeholder="Your name *" value={f.senderName} onChange={set("senderName")} maxLength={120} />
      <Input placeholder="Your mobile" inputMode="numeric" value={f.senderPhone} onChange={(e) => setF({ ...f, senderPhone: e.target.value.replace(/\D/g, "").slice(0, 10) })} />
    </div>
    <Input.TextArea placeholder="Remarks (optional)" value={f.remarks} onChange={set("remarks")} rows={2} maxLength={2000} />
    {err && <Alert type="error" showIcon message={err} />}
    <Button type="primary" loading={busy} onClick={submit}>Send dispatch details</Button>
  </div>;
}
