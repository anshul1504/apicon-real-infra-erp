import { useEffect, useState } from "react";
import { Alert, App, Button, Checkbox, Input, InputNumber, Modal, Spin, Tag } from "antd";
import { useNavigate } from "react-router-dom";
import { api, errorText } from "../../lib/api";

const inr = (v: string | number) => `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
type Row = { lineId: string; quoteLineId: string; item: string; code: string; uom: string; lineQty: number; rate: string; taxPct: string; unitLanded: string; rank: number | null; on: boolean; qty: number };

/** "Create PO" from one vendor's bid: pick only the items to order; closes bidding first if still open. */
export default function VendorPoModal({ rfq, vendor, onClose, onDone }: { rfq: any; vendor: { id: string; name: string } | null; onClose: () => void; onDone: () => void }) {
  const nav = useNavigate();
  const { message } = App.useApp();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const open = !!vendor;
  const sealed = rfq?.status === "published";

  const load = async () => {
    setErr(""); setRows(null);
    try {
      const c = await api<any>(`/rfqs/${rfq.id}/comparison`);
      setRows((c.lines ?? []).map((ln: any) => {
        const o = ln.offers.find((x: any) => x.vendor.id === vendor!.id && x.altIndex == null);
        return o ? { lineId: ln.id, quoteLineId: o.quoteLineId, item: ln.item.name, code: ln.item.code, uom: ln.uom, lineQty: Number(ln.qty), rate: o.unitRateInr, taxPct: o.taxPct,
          unitLanded: o.unitLanded, rank: o.rank, on: true, qty: Number(ln.qty) } : null;
      }).filter(Boolean));
    } catch (e) { setErr(errorText(e)); }
  };
  useEffect(() => { if (open && !sealed) load(); if (!open) { setRows(null); setReason(""); setErr(""); } }, [open, sealed]); // eslint-disable-line react-hooks/exhaustive-deps

  const closeBidding = async () => {
    setBusy(true);
    try {
      await api(`/rfqs/${rfq.id}/actions`, { method: "POST", body: { action: "close", expectedVersion: rfq.version, note: `Urgent requirement — ordering from ${vendor!.name}'s bid` } });
      message.success("Bidding closed — bids opened"); onDone();
    } catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };

  const picked = (rows ?? []).filter((r) => r.on && r.qty > 0);
  const total = picked.reduce((s, r) => s + r.qty * Number(r.unitLanded), 0);
  const nonL1 = picked.some((r) => r.rank !== 1);
  const submit = async () => {
    setBusy(true);
    try {
      const a = await api<any>(`/rfqs/${rfq.id}/vendor-po`, { method: "POST", body: { vendorId: vendor!.id, reason, lines: picked.map((r) => ({ quoteLineId: r.quoteLineId, qty: r.qty.toFixed(3) })) } });
      onClose(); onDone();
      if (a.status === "approved") { message.success("Award approved — fill the PO"); nav(`/procurement/purchase-orders/new?award=${a.awardId}&vendor=${a.vendorId}`); }
      else message.success(`${a.documentNo || "Award"} sent for approval — "Raise PO" appears once approved`);
    } catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  const set = (i: number, p: Partial<Row>) => setRows((rs) => rs!.map((r, k) => (k === i ? { ...r, ...p } : r)));

  return (
    <Modal open={open} width={760} title={`Create PO · ${vendor?.name ?? ""}`} onCancel={onClose} destroyOnHidden
      footer={sealed ? [<Button key="c" onClick={onClose}>Cancel</Button>, <Button key="o" type="primary" danger loading={busy} onClick={closeBidding}>Close bidding & see rates</Button>]
        : [<Button key="c" onClick={onClose}>Cancel</Button>, <Button key="s" type="primary" loading={busy} disabled={!picked.length} onClick={submit}>Create PO · {picked.length} item(s) · {inr(Math.round(total))}</Button>]}>
      {sealed ? <Alert type="warning" showIcon message="Bids are still sealed" description="To order from this vendor now, bidding closes for everyone: pending vendors' links stop working and all bids open. Recorded in the audit trail." />
        : err ? <Alert type="error" showIcon message={err} />
        : !rows ? <Spin /> : rows.length === 0 ? <Alert type="info" showIcon message="No bid from this vendor in the opening set" /> : (
          <>
            <div className="vpo-rows">
              {rows.map((r, i) => (
                <div key={r.lineId} className={`vpo-row ${r.on ? "on" : ""}`}>
                  <Checkbox checked={r.on} onChange={(e) => set(i, { on: e.target.checked })} />
                  <div className="vd-name"><b>{r.item}</b><small>{r.code} · {inr(r.rate)} / {r.uom} + {Number(r.taxPct)}% GST</small></div>
                  {r.rank === 1 ? <Tag color="green">L1</Tag> : r.rank ? <Tag color="orange">L{r.rank}</Tag> : <Tag>—</Tag>}
                  <InputNumber size="small" min={0} max={r.lineQty} value={r.qty} disabled={!r.on} onChange={(v) => set(i, { qty: Number(v ?? 0) })} addonAfter={r.uom} style={{ width: 160 }} />
                  <b className="amt">{inr(Math.round(r.qty * Number(r.unitLanded)))}</b>
                </div>
              ))}
            </div>
            <Input style={{ marginTop: 12 }} value={reason} onChange={(e) => setReason(e.target.value)}
              placeholder={nonL1 ? "Why this vendor though not L1? (default: rates acceptable, urgent)" : "Note (optional)"} />
            <small className="muted" style={{ display: "block", marginTop: 8 }}>Only ticked items are ordered from this vendor. Other items stay open for other vendors. Award approval applies; if you hold it, the PO form opens directly.</small>
          </>
        )}
    </Modal>
  );
}
