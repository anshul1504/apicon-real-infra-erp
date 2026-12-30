import { useEffect, useMemo, useState } from "react";
import { Alert, App, Button, Form, Input, InputNumber, Modal, Result, Spin, Tag } from "antd";
import { CheckCircleFilled, FileProtectOutlined, LockOutlined, SendOutlined } from "@ant-design/icons";
import { useParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import Countdown from "../../components/Countdown";

const inr = (v: number) => `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
type Line = { id: string; lineNo: number; item: string; code: string; uom: string; qty: string; spec: string; grade?: string; size?: string; isMachine?: boolean };
const DETAILS: [string, string, string, boolean][] = [["mk", "make", "Make / brand", false], ["md", "model", "Model", false], ["ph", "phase", "Phase / power", true], ["cp", "capacity", "Capacity / size", true], ["wr", "warranty", "Warranty", true]];

/** Public vendor quotation page — opened from the emailed RFQ link; no BridgeLink login. */
export default function VendorQuote() {
  const { token = "" } = useParams();
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [d, setD] = useState<any>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<number | null>(null);
  const [declining, setDeclining] = useState(false);
  const [more, setMore] = useState<Record<string, boolean>>({});
  const [alt, setAlt] = useState<Record<string, boolean>>({});
  const values = Form.useWatch([], form) || {};

  const load = () => api<any>(`/public/quote/${encodeURIComponent(token)}`, { anon: true }).then((x) => { setD(x); prefill(x); }).catch((e) => setErr(errorText(e)));
  const prefill = (x: any) => {
    const last = x.myQuotes?.find((q: any) => q.isCurrent) || x.myQuotes?.[0];
    const v: any = { deliveryDays: last?.lines?.[0]?.leadTimeDays ?? 7, validityDays: last?.validityDays ?? 30, deliveryTerms: last?.deliveryTerms ?? x.rfq.deliveryTerms, paymentTerms: last?.paymentTerms ?? x.rfq.paymentTerms, notes: last?.notes ?? "", name: last?.submittedName || x.contactName || "" };
    x.rfq.lines.forEach((l: Line) => {
      const p = last?.lines?.find((y: any) => y.rfqLineId === l.id);
      v[`rate_${l.id}`] = p && !p.instead ? Number(p.rate) : undefined; v[`tax_${l.id}`] = p ? Number(p.taxPct) : 18; v[`fr_${l.id}`] = p ? Number(p.freight) : 0;
      v[`lt_${l.id}`] = p ? p.leadTimeDays : 7; v[`rm_${l.id}`] = p?.remarks ?? "";
      v[`os_${l.id}`] = p?.offeredSpec || l.size || ""; v[`og_${l.id}`] = p?.offeredGrade || l.grade || "";
      if (p?.offeredSpec || p?.offeredGrade) setAlt((a) => ({ ...a, [l.id]: true }));
      DETAILS.forEach(([f, k]) => { v[`${f}_${l.id}`] = p?.offeredDetails?.[k] ?? ""; });
      v[`alt_${l.id}`] = (p?.alternatives ?? []).map((a: any) => ({ ...a, rate: a.rate != null ? Number(a.rate) : undefined, taxPct: a.taxPct != null ? Number(a.taxPct) : 18 }));
    });
    form.setFieldsValue(v);
  };
  useEffect(() => { document.title = "Submit quotation · BridgeLink"; load(); }, [token]);

  const altOf = (vals: any, id: string) => (vals?.[`alt_${id}`] ?? []).find((a: any) => a?.description && Number(a?.rate) > 0);
  const totals = useMemo(() => {
    if (!d) return { base: 0, tax: 0, freight: 0, landed: 0 };
    let base = 0, tax = 0, freight = 0;
    d.rfq.lines.forEach((l: Line) => {
      const main = Number(values[`rate_${l.id}`]) || 0, a = main ? null : altOf(values, l.id);  // only an alternative quoted → it counts
      const b = (main || Number(a?.rate) || 0) * Number(l.qty);
      base += b; tax += b * (Number(a ? a.taxPct ?? 18 : values[`tax_${l.id}`]) || 0) / 100; freight += a ? 0 : Number(values[`fr_${l.id}`]) || 0;
    });
    return { base, tax, freight, landed: base + tax + freight };
  }, [d, values]);

  const submit = async (v: any) => {
    setBusy(true);
    try {
      const out = await api<any>(`/public/quote/${encodeURIComponent(token)}`, { method: "POST", anon: true, body: {
        name: v.name, validityDays: v.validityDays, deliveryTerms: v.deliveryTerms || "", paymentTerms: v.paymentTerms || "", notes: v.notes || "",
        lines: d.rfq.lines.map((l: Line) => ({ rfqLineId: l.id, rate: v[`rate_${l.id}`] || null, taxPct: v[`tax_${l.id}`] ?? 18, freight: v[`fr_${l.id}`] ?? 0, leadTimeDays: v[`lt_${l.id}`] ?? v.deliveryDays ?? 7, remarks: v[`rm_${l.id}`] || "",
          offeredDetails: Object.fromEntries(DETAILS.map(([f, k]) => [k, String(v[`${f}_${l.id}`] ?? "").trim()]).filter(([, x]) => x)),
          alternatives: (v[`alt_${l.id}`] ?? []).filter((a: any) => a?.description && a?.rate).map((a: any) => ({ description: a.description, make: a.make || "", model: a.model || "", spec: a.spec || "", rate: a.rate, taxPct: a.taxPct ?? 18, leadTimeDays: a.leadTimeDays ?? v.deliveryDays ?? 7, remarks: a.remarks || "" })),
          ...(alt[l.id] ? diff(l, v) : {}) })) } });
      setD(out); setDone(out.myQuotes?.[0]?.revision ?? 1); window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  // only what the vendor actually changed is sent — same spec / grade means "as requested"
  const diff = (l: Line, v: any) => {
    const os = String(v[`os_${l.id}`] ?? "").trim(), og = String(v[`og_${l.id}`] ?? "").trim();
    return { offeredSpec: os && os !== (l.size || "") ? os : "", offeredGrade: og && og !== (l.grade || "") ? og : "" };
  };
  const setAllDays = (n: number | null) => {
    if (n == null || !d) return;
    form.setFieldsValue(Object.fromEntries(d.rfq.lines.map((l: Line) => [`lt_${l.id}`, n])));
  };
  const decline = (reason: string) => api(`/public/quote/${encodeURIComponent(token)}/decline`, { method: "POST", anon: true, body: { reason } })
    .then(() => { setDeclining(false); load(); message.success("Your response was recorded"); }).catch((e) => message.error(errorText(e)));

  const shell = (body: React.ReactNode) => (
    <div className="vq">
      <header className="vq-top"><img src="/logo.png" alt="Apicon" /><div><b>BridgeLink</b><span>Vendor quotation</span></div><Tag icon={<LockOutlined />} className="vq-seal">Sealed bid</Tag></header>
      <main className="vq-main">{body}</main>
      <footer className="vq-foot">Apicon Real Infra · Quotations stay sealed until the bid opening. This link is personal to your company — please do not forward it.</footer>
    </div>
  );
  if (err) return shell(<Result status="warning" title="Link not available" subTitle={err} />);
  if (!d) return shell(<div className="vq-load"><Spin size="large" /></div>);
  const r = d.rfq, current = d.myQuotes?.find((q: any) => q.isCurrent);
  const closed = !d.accepting;

  return shell(<>
    <section className="vq-hero">
      <div className="vq-hero-l">
        <small>{d.buyer} requests your quotation</small>
        <h1>{r.title}</h1>
        <div className="vq-meta"><span>{r.documentNo}{r.revision ? ` · Amendment ${r.revision}` : ""}</span><span>{r.project}</span><span>For <b>{d.vendor.name}</b></span></div>
      </div>
      <div className="vq-hero-r">
        <span>Bid deadline</span>
        <b>{r.status === "published" ? <Countdown to={r.bidDeadline} /> : dayjs(r.bidDeadline).format("DD MMM YYYY, h:mm A")}</b>
        {current && <Tag color="green" icon={<CheckCircleFilled />}>Submitted · rev {current.revision}</Tag>}
        {d.inviteStatus === "declined" && <Tag>Declined</Tag>}
      </div>
    </section>

    {done && <Alert type="success" showIcon className="vq-alert" message={`Quotation submitted (revision ${done})`} description="It is sealed and reaches the buyer for comparison after the deadline. You can revise it until then — the latest revision counts." />}
    {closed && <Alert type="info" showIcon className="vq-alert" message={r.status === "published" ? "This vendor is not eligible to quote right now — please contact the buyer." : "Bidding is closed for this RFQ."} description={r.status === "published" ? undefined : "Bids are opened or the RFQ is closed. Your submitted revisions are shown below."} />}
    {d.late && r.status === "published" && <Alert type="warning" showIcon className="vq-alert" message="The deadline has passed" description="A quotation submitted now is marked late and is considered only if the buyer accepts it." />}

    <Form form={form} layout="vertical" onFinish={(v) => Modal.confirm({ title: "Submit sealed quotation?", content: `Landed total ${inr(totals.landed)}. You can revise until the deadline.`, okText: "Submit", onOk: () => submit(v) })} disabled={closed} requiredMark={false}>
      <div className="vq-grid">
        <div className="vq-lines">
          <h3>Items ({r.lines.length})</h3>
          {r.lines.map((l: Line) => {
            const amt = (Number(values[`rate_${l.id}`]) || 0) * Number(l.qty);
            return (
              <div className="vq-line" key={l.id}>
                <div className="vq-line-h"><span className="vq-no">{l.lineNo}</span><div><b>{l.item}</b><small>{l.code}{l.size ? ` · ${l.size}` : ""}</small>{l.grade && <Tag color="blue" className="vq-grade">Grade {l.grade}</Tag>}</div><span className="vq-qty">{Number(l.qty).toLocaleString("en-IN")} {l.uom}</span></div>
                <div className="vq-quick">
                  <Form.Item name={`rate_${l.id}`} label={`Rate per ${l.uom} (₹, before GST)`} dependencies={[`alt_${l.id}`]} rules={[({ getFieldsValue }) => ({ validator: (_, val) => val || altOf(getFieldsValue(true), l.id) ? Promise.resolve() : Promise.reject(new Error("Enter rate — or offer an alternative below")) })]}
                    extra={!values[`rate_${l.id}`] && altOf(values, l.id) ? "No rate for the requested item — your alternative below is quoted instead" : undefined}><InputNumber min={0.01} precision={2} size="large" style={{ width: "100%" }} placeholder="0.00" inputMode="decimal" /></Form.Item>
                  <span className="vq-amt">{amt ? inr(amt) : "—"}</span>
                </div>
                <div className="vq-fields vq-offer">
                  {DETAILS.filter(([, , , m]) => !m || l.isMachine).map(([f, , label]) => <Form.Item key={f} name={`${f}_${l.id}`} label={label}><Input maxLength={80} placeholder={f === "ph" ? "e.g. 3 phase, 415 V" : f === "wr" ? "e.g. 12 months" : undefined} /></Form.Item>)}
                </div>
                {/* GST / freight / lead time / remarks have defaults — shown only when the vendor wants to change them */}
                <button type="button" className="vq-more" onClick={() => setMore((m) => ({ ...m, [l.id]: !m[l.id] }))}>
                  {more[l.id] ? "Hide details" : `GST ${values[`tax_${l.id}`] ?? 18}% · freight ${values[`fr_${l.id}`] ? inr(Number(values[`fr_${l.id}`])) : "nil"} · ${values[`lt_${l.id}`] ?? 7} days · remarks — change`}
                </button>
                <button type="button" className="vq-more" onClick={() => setAlt((a) => ({ ...a, [l.id]: !a[l.id] }))}>
                  {alt[l.id] ? "Supply as requested" : "Different spec / grade? Edit"}
                </button>
                {alt[l.id] && <div className="vq-fields vq-alt">
                  <Form.Item name={`os_${l.id}`} label="Your size / specification"><Input maxLength={500} placeholder={l.size || "e.g. 12 mm, IS 1786"} /></Form.Item>
                  <Form.Item name={`og_${l.id}`} label="Your grade"><Input maxLength={60} placeholder={l.grade || "e.g. Fe500D"} /></Form.Item>
                </div>}
                <div className="vq-fields" style={{ display: more[l.id] ? undefined : "none" }}>
                  <Form.Item name={`tax_${l.id}`} label="GST %"><InputNumber min={0} max={40} style={{ width: "100%" }} /></Form.Item>
                  <Form.Item name={`fr_${l.id}`} label="Freight (₹, line total)"><InputNumber min={0} precision={2} style={{ width: "100%" }} /></Form.Item>
                  <Form.Item name={`lt_${l.id}`} label="Lead time (days)"><InputNumber min={0} max={365} style={{ width: "100%" }} /></Form.Item>
                  <Form.Item name={`rm_${l.id}`} label="Remarks"><Input maxLength={300} /></Form.Item>
                </div>
                <Form.List name={`alt_${l.id}`}>{(fields, { add, remove }) => <>
                  {fields.map((f, i) => <div key={f.key} className="vq-altoffer">
                    <div className="vq-altoffer-h"><b>Alternative {i + 1}</b><button type="button" className="vq-more" onClick={() => remove(f.name)}>Remove</button></div>
                    <div className="vq-fields">
                      <Form.Item name={[f.name, "description"]} label="What you offer instead" rules={[{ required: true, message: "Describe it" }]} className="vq-wide"><Input maxLength={200} placeholder="e.g. TMT cutting machine 42 mm, heavy duty" /></Form.Item>
                      <Form.Item name={[f.name, "make"]} label="Make / brand"><Input maxLength={80} /></Form.Item>
                      <Form.Item name={[f.name, "model"]} label="Model"><Input maxLength={80} /></Form.Item>
                      <Form.Item name={[f.name, "spec"]} label="Spec (phase, capacity…)"><Input maxLength={300} /></Form.Item>
                      <Form.Item name={[f.name, "rate"]} label={`Rate per ${l.uom} (₹)`} rules={[{ required: true, message: "Enter rate" }]}><InputNumber min={0.01} precision={2} style={{ width: "100%" }} /></Form.Item>
                      <Form.Item name={[f.name, "taxPct"]} label="GST %" initialValue={18}><InputNumber min={0} max={40} style={{ width: "100%" }} /></Form.Item>
                      <Form.Item name={[f.name, "leadTimeDays"]} label="Delivery (days)"><InputNumber min={0} max={365} style={{ width: "100%" }} /></Form.Item>
                      <Form.Item name={[f.name, "remarks"]} label="Remarks"><Input maxLength={300} /></Form.Item>
                    </div>
                  </div>)}
                  {fields.length < 3 && <button type="button" className="vq-more" onClick={() => add({ taxPct: 18 })}>+ Offer an alternative (if not this, take this)</button>}
                </>}</Form.List>
              </div>
            );
          })}
          <h3>Delivery &amp; payment</h3>
          <div className="vq-terms">
            <Form.Item name="deliveryDays" label="Delivery time (days, all items)" rules={[{ required: true, message: "Enter days" }]}><InputNumber min={0} max={365} style={{ width: "100%" }} onChange={(n) => setAllDays(n as number | null)} /></Form.Item>
            <Form.Item name="paymentTerms" label="Payment terms" rules={[{ required: true, message: "Enter payment terms" }]}><Input maxLength={300} placeholder="e.g. 30 days credit after delivery" /></Form.Item>
            <Form.Item name="validityDays" label="Quote valid (days)" rules={[{ required: true }]}><InputNumber min={1} max={365} style={{ width: "100%" }} /></Form.Item>
            <Form.Item name="deliveryTerms" label="Delivery terms"><Input maxLength={300} placeholder="e.g. Free delivery at site" /></Form.Item>
          </div>
          <Form.Item name="notes" label="Notes to buyer (optional)"><Input.TextArea rows={2} maxLength={2000} /></Form.Item>
          {r.notes && <div className="vq-note"><FileProtectOutlined /> <span><b>Buyer notes:</b> {r.notes}</span></div>}
        </div>

        <aside className="vq-side">
          <div className="vq-sum">
            <h3>Your quotation</h3>
            <div className="vq-row"><span>Basic</span><b>{inr(totals.base)}</b></div>
            <div className="vq-row"><span>GST</span><b>{inr(totals.tax)}</b></div>
            <div className="vq-row"><span>Freight</span><b>{inr(totals.freight)}</b></div>
            <div className="vq-row vq-total"><span>Landed total</span><b>{inr(totals.landed)}</b></div>
            <Form.Item name="name" label="Your name" rules={[{ required: true, message: "Enter your name" }]}><Input maxLength={120} placeholder="Person submitting for the company" /></Form.Item>
            <Button type="primary" htmlType="submit" block size="large" icon={<SendOutlined />} loading={busy} disabled={closed}>{current ? "Submit revision" : "Submit quotation"}</Button>
            {!closed && d.inviteStatus !== "declined" && !current && <Button type="link" block onClick={() => setDeclining(true)}>Not quoting? Decline</Button>}
          </div>
          {d.myQuotes?.length > 0 && <div className="vq-hist"><h3>Your submissions</h3>
            {d.myQuotes.map((q: any) => <div key={q.id}><span>Rev {q.revision}{q.isCurrent ? " · current" : ""}{q.isLate ? " · late" : ""}</span><b>{inr(Number(q.total))}</b><small>{dayjs(q.submittedAt).format("DD MMM, h:mm A")}{q.submittedName ? ` · ${q.submittedName}` : ""}</small></div>)}
          </div>}
        </aside>
      </div>
    </Form>
    <DeclineModal open={declining} onClose={() => setDeclining(false)} onOk={decline} />
  </>);
}

function DeclineModal({ open, onClose, onOk }: { open: boolean; onClose: () => void; onOk: (r: string) => void }) {
  const [reason, setReason] = useState("");
  return <Modal open={open} title="Decline this RFQ?" okText="Decline" okButtonProps={{ danger: true }} onCancel={onClose} onOk={() => onOk(reason)}>
    <Input.TextArea rows={3} maxLength={300} placeholder="Reason (optional) — e.g. item not in stock" value={reason} onChange={(e) => setReason(e.target.value)} />
  </Modal>;
}
