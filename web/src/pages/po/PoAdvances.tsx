import { useState } from "react";
import { App, Button, Card, Input, InputNumber, Modal, Space, Tag } from "antd";
import { useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";

const inr = (v: string | number) => `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const TAG: Record<string, [string, string]> = { requested: ["gold", "Awaiting approval"], rejected: ["red", "Rejected"], pending: ["blue", "Approved · to pay"], in_progress: ["purple", "Payment in progress"], paid: ["green", "Paid"] };

/** PO advance: buyer asks (amount), PO approver / management approves (maker-checker), accounts pays; deducted at final payment. */
export default function PoAdvances({ po, onDone }: { po: any; onDone: () => void }) {
  const nav = useNavigate();
  const { message } = App.useApp();
  const [ask, setAsk] = useState(false);
  const [amt, setAmt] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [rej, setRej] = useState<any>(null);
  const [why, setWhy] = useState("");
  const list: any[] = po.advances ?? [];
  const canAsk = !!po.permissions?.requestAdvance, canDecide = !!po.permissions?.decideAdvance, canPay = !!po.permissions?.pay;
  if (!list.length && !canAsk) return null;
  const total = Number(po.total), taken = list.filter((a) => a.status !== "rejected").reduce((s, a) => s + Number(a.amount), 0);
  const released = !["draft", "in_review", "returned"].includes(po.status);

  const submit = async () => {
    setBusy(true);
    try { await api(`/purchase-orders/${po.id}/request-advance`, { method: "POST", body: { amount: amt, note } }); message.success("Advance sent for approval"); setAsk(false); setAmt(null); setNote(""); onDone(); }
    catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  const decide = async (a: any, decision: string, n = "") => {
    try { await api(`/purchase-orders/${po.id}/advance-decision`, { method: "POST", body: { advanceId: a.id, decision, note: n } }); message.success(decision === "approve" ? "Advance approved — sent to accounts" : "Advance rejected"); setRej(null); setWhy(""); onDone(); }
    catch (e) { message.error(errorText(e)); }
  };

  return (
    <Card className="card" size="small" title="Advance payment" extra={canAsk && <Button size="small" type="primary" onClick={() => setAsk(true)}>Request advance</Button>}>
      {!list.length ? <span className="muted">No advance asked. Use “Request advance” if the vendor needs one — it goes for approval, then to accounts.</span> :
        <div className="adv-list">{list.map((a) => {
          const [c, label] = TAG[a.state] ?? ["default", a.state];
          return <div key={a.id} className="adv-row">
            <b className="amt">{inr(a.amount)}</b>
            <div className="vd-name"><span>{a.note || "Advance"}</span><small>Asked by {a.requestedBy} · {dayjs(a.requestedAt).format("DD MMM, h:mm A")}{a.decidedBy ? ` · ${a.status} by ${a.decidedBy}` : ""}{a.decisionNote ? ` — ${a.decisionNote}` : ""}{a.payment ? ` · ${a.payment.documentNo || "payment"}` : ""}</small></div>
            <Tag color={c}>{label}</Tag>
            {a.status === "requested" && canDecide && <Space><Button size="small" type="primary" onClick={() => decide(a, "approve")}>Approve</Button><Button size="small" danger onClick={() => setRej(a)}>Reject</Button></Space>}
            {a.state === "pending" && canPay && released && <Button size="small" type="primary" onClick={() => nav(`/accounts/vendor-payments/new?vendor=${po.vendor.id}&amount=${a.amount}&po=${encodeURIComponent(po.documentNo)}&poId=${po.id}&advanceId=${a.id}&advance=1`)}>Pay advance</Button>}
            {a.state === "pending" && !released && <small className="muted">Payable after PO release</small>}
          </div>;
        })}</div>}
      <Modal open={ask} title="Request advance" okText="Send for approval" confirmLoading={busy} okButtonProps={{ disabled: !amt }} onCancel={() => setAsk(false)} onOk={submit} destroyOnHidden>
        <p className="muted" style={{ marginTop: 0 }}>PO {inr(total)}{taken > 0 ? ` · already asked ${inr(taken)}` : ""}. Approval by PO approver / management, then accounts pays. Deducted from the final payment.</p>
        <Space wrap style={{ marginBottom: 8 }}>{[10, 20, 30, 50].map((p) => <Button key={p} size="small" onClick={() => setAmt(Math.round(total * p) / 100)}>{p}%</Button>)}</Space>
        <InputNumber prefix="₹" min={1} max={Math.max(total - taken, 0)} value={amt} onChange={setAmt} style={{ width: "100%" }} placeholder="Advance amount" />
        <Input style={{ marginTop: 8 }} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} placeholder="Reason (e.g. mill booking, vendor terms 30% advance)" />
      </Modal>
      <Modal open={!!rej} title="Reject advance" okText="Reject" okButtonProps={{ danger: true, disabled: !why.trim() }} onCancel={() => setRej(null)} onOk={() => decide(rej, "reject", why)} destroyOnHidden>
        <Input.TextArea rows={2} value={why} onChange={(e) => setWhy(e.target.value)} placeholder="Reason" />
      </Modal>
    </Card>
  );
}
