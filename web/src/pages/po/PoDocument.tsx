import dayjs from "dayjs";

export const inr = (v: string | number, d = 2) => `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d })}`;
export const qn = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });

const ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"];
const TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"];
const two = (n: number) => (n < 20 ? ONES[n] : `${TENS[Math.floor(n / 10)]}${n % 10 ? " " + ONES[n % 10] : ""}`);
const three = (n: number) => (n >= 100 ? `${ONES[Math.floor(n / 100)]} Hundred${n % 100 ? " " + two(n % 100) : ""}` : two(n));
/** Indian numbering (lakh / crore) — as printed on govt-contract purchase orders. */
export function inWords(v: number) {
  const r = Math.floor(v), p = Math.round((v - r) * 100);
  if (r === 0 && p === 0) return "Rupees Zero Only";
  const parts: string[] = [];
  const cr = Math.floor(r / 1e7), lk = Math.floor((r % 1e7) / 1e5), th = Math.floor((r % 1e5) / 1e3), rest = r % 1e3;
  if (cr) parts.push(`${cr >= 100 ? three(Math.floor(cr / 100)) + " Hundred " : ""}${two(cr % 100)} Crore`.replace(/\s+/g, " ").trim());
  if (lk) parts.push(`${two(lk)} Lakh`);
  if (th) parts.push(`${two(th)} Thousand`);
  if (rest) parts.push(three(rest));
  return `Rupees ${parts.join(" ")}${p ? ` and ${two(p)} Paise` : ""} Only`;
}

/** Formal purchase-order document (screen preview, print / Save as PDF, vendor portal). */
export default function PoDocument({ po, draft }: { po: any; draft?: boolean }) {
  const b = po.billTo, v = po.vendorInfo;
  const intra = Number(po.cgst) > 0 || (po.intraState && Number(po.igst) === 0);
  return (
    <div className="po-doc">
      {draft && <div className="po-wm">DRAFT</div>}
      <header className="po-hd">
        <div className="po-co"><img src="/logo.png" alt="" /><div><b>{b.name}</b><span>{[b.address, b.city, b.state, b.pincode].filter(Boolean).join(", ")}</span>
          <span>GSTIN {b.gstin || "—"} · PAN {b.pan || "—"}{b.phone ? ` · ${b.phone}` : ""}{b.email ? ` · ${b.email}` : ""}</span></div></div>
        <div className="po-ttl"><h1>PURCHASE ORDER</h1>
          <dl><dt>PO No.</dt><dd>{po.documentNo || "—"}</dd><dt>Revision</dt><dd>{po.revision}</dd>
            <dt>Date</dt><dd>{dayjs(po.releasedAt || po.createdAt).format("DD MMM YYYY")}</dd>
            <dt>Project</dt><dd>{po.project.code}</dd></dl></div>
      </header>
      <section className="po-parties">
        <div><h4>Vendor</h4><b>{v.name}</b><span>{[v.address, v.city, v.state].filter(Boolean).join(", ") || "—"}</span><span>GSTIN {v.gstin || "—"} · PAN {v.pan || "—"}</span><span>Vendor code {v.code}</span></div>
        <div><h4>Bill to</h4><b>{b.name}</b><span>{[b.address, b.city, b.state].filter(Boolean).join(", ")}</span><span>GSTIN {b.gstin || "—"}</span></div>
        <div><h4>Ship to</h4><b>{po.project.name}{po.site ? ` — ${po.site.name}` : ""}</b><span>{po.shipTo}</span><span>Place of supply: {po.placeOfSupply}</span></div>
      </section>
      <table className="po-tbl">
        <thead><tr><th>#</th><th>Description</th><th>HSN</th><th className="r">Qty</th><th>Unit</th><th className="r">Rate (₹)</th><th className="r">GST</th><th className="r">Amount (₹)</th></tr></thead>
        <tbody>{po.lines.map((l: any) => (
          <tr key={l.id ?? l.lineNo}><td>{l.lineNo}</td><td><b>{l.item?.name}</b>{l.spec && <small>{l.spec}</small>}</td><td>{l.item?.hsn || "—"}</td>
            <td className="r">{qn(l.qty)}</td><td>{l.uom}</td><td className="r">{inr(l.rate)}</td><td className="r">{Number(l.taxPct)}%</td><td className="r">{inr(l.amount)}</td></tr>))}
        </tbody>
      </table>
      <div className="po-sum">
        <div className="po-words"><span>Amount in words</span><b>{inWords(Number(po.total))}</b></div>
        <dl>
          <dt>Sub-total</dt><dd>{inr(po.subtotal)}</dd>
          {intra ? <><dt>CGST</dt><dd>{inr(po.cgst)}</dd><dt>SGST</dt><dd>{inr(po.sgst)}</dd></> : <><dt>IGST</dt><dd>{inr(po.igst)}</dd></>}
          <dt>Freight</dt><dd>{inr(po.freight)}</dd>
          <dt className="t">Order value</dt><dd className="t">{inr(po.total)}</dd>
        </dl>
      </div>
      <section className="po-sched"><h4>Delivery schedule</h4>
        <table className="po-tbl sm"><thead><tr><th>Item</th><th>Due date</th><th className="r">Qty</th></tr></thead>
          <tbody>{po.lines.flatMap((l: any) => l.schedule.map((s: any, i: number) => <tr key={`${l.lineNo}-${i}`}><td>{l.item?.name}</td><td>{dayjs(s.date).format("DD MMM YYYY")}</td><td className="r">{qn(s.qty)} {l.uom}</td></tr>))}</tbody></table>
      </section>
      <section className="po-terms"><h4>Terms & conditions</h4>
        <ol>
          <li><b>Payment:</b> {po.paymentTerms || "As agreed"}</li>
          {po.finalPayment && <li><b>Payment status:</b> {po.finalPayment.paid ? "Paid" : po.finalPayment.inProgress ? "In process" : "Part paid"} ₹{Number(po.finalPayment.paidAmount).toLocaleString("en-IN", { minimumFractionDigits: 2 })}{!po.finalPayment.paid && Number(po.finalPayment.remaining) > 0 ? ` · balance ₹${Number(po.finalPayment.remaining).toLocaleString("en-IN", { minimumFractionDigits: 2 })}` : ""}</li>}
          <li><b>Delivery:</b> {po.deliveryTerms || "Delivered to site"}</li>
          {Number(po.retentionPct) > 0 && <li><b>Retention:</b> {Number(po.retentionPct)}% of each bill retained until final acceptance.</li>}
          {po.ldClause && <li><b>Liquidated damages:</b> {po.ldClause}</li>}
          <li><b>Inspection:</b> {po.inspectionLabel}.</li>
          {po.labTestRequired && <li><b>Third-party lab test:</b> Samples will be tested at a third-party / NABL lab; material is accepted only on a satisfactory test report.</li>}{po.qcRequired !== false && <li><b>Quality check:</b> Material is accepted only after Apicon quality check at site.</li>}{po.testCertificate && <li><b>Test certificates:</b> Manufacturer's test certificate required with every lot; material without it will be held in quarantine.</li>}
          {po.warranty && <li><b>Warranty:</b> {po.warranty}</li>}
          <li>Quote this PO number on every delivery challan and invoice. GRN quantity accepted after QC governs payment.</li>
          {po.notes && <li>{po.notes}</li>}
        </ol>
      </section>
      <footer className="po-sign">
        <div><span>Vendor acceptance</span>{po.acknowledgedAt ? <b>Accepted{po.acknowledgedName || po.acknowledgedBy ? ` by ${po.acknowledgedName || po.acknowledgedBy}` : ""} on {dayjs(po.acknowledgedAt).format("DD MMM YYYY, h:mm A")}</b> : <i>Signature & seal</i>}</div>
        <div><span>For {b.name}</span>
          {po.signedBy?.image && !draft && <img className="po-sig" src={po.signedBy.image} alt="Signature" />}
          {po.releasedAt && !draft ? <b>{po.signedBy?.name ? `${po.signedBy.name} · ` : ""}Digitally released {dayjs(po.releasedAt).format("DD MMM YYYY, h:mm A")}</b> : <i>Not yet released</i>}<small>Authorised signatory</small></div>
      </footer>
    </div>
  );
}
