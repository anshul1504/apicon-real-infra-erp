import dayjs from 'dayjs';
import { useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '../../lib/api';
import PrintDoc, { PrintState, approverOf } from '../../components/PrintDoc';

/** PO-style A4 print / PDF views for procurement, stores and project documents. Each reuses the record's detail API. */
const inr = (v: any, d = 2) => v === null || v === undefined || v === '' ? '—' : `₹${Number(v).toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d })}`;
const qty = (v: any) => v === null || v === undefined || v === '' ? '—' : Number(v).toLocaleString('en-IN', { maximumFractionDigits: 3 });
const day = (v: any) => v ? dayjs(v).format('DD MMM YYYY') : '—';
const when = (v: any) => v ? dayjs(v).format('DD MMM YYYY, HH:mm') : '—';
const label = (v?: string) => (v ?? '').replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
const mark = (s?: string) => ['draft', 'in_review', 'returned', 'submitted'].includes(s ?? '') ? 'DRAFT' : ['cancelled', 'rejected', 'reversed'].includes(s ?? '') ? (s ?? '').toUpperCase() : undefined;
const signer = (d: any) => approverOf(d) ?? 'Pending approval';
function useDoc(key: string, path: string, historyPath?: string) {
  const { id } = useParams();
  const q = useQuery({ queryKey: [key, id], queryFn: async () => {
    const d = await api<any>(path.replace(':id', id!));
    if (historyPath && !d.approvals) { try { d.approvals = (await api<any>(historyPath.replace(':id', id!))).approvals; } catch { /* trail is optional on the print */ } }
    return d;
  } });
  return { id: id!, q };
}

// ---- PR-01 Material Request -------------------------------------------------------------------------------------------
export function MrPrint() {
  const { id, q } = useDoc('mr-print', '/material-requests/:id', '/material-requests/:id/history'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  return <PrintDoc back={{ to: `/procurement/material-requests/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} material request`} title="MATERIAL REQUEST" entityId={d.entityId} watermark={mark(d.status)}
    meta={[['MR no.', d.documentNo], ['Raised on', day(d.createdAt)], ['Need by', day(d.needBy)], ['Status', label(d.status)]]}
    parties={[{ label: 'Project', name: `${d.project?.code} · ${d.project?.name}` }, { label: 'Site / store', name: d.site?.name ?? '—', lines: [d.site?.code] }, { label: 'Purpose', name: d.purpose || '—' }]}
    tables={[{ cols: [{ title: '#', render: l => l.lineNo }, { title: 'Item', render: l => <>{l.item?.name}<small>{l.item?.code}</small></> }, { title: 'WBS', render: l => l.wbs && l.wbs.code !== 'GEN' ? `${l.wbs.code} ${l.wbs.name}` : '—' }, { title: 'Unit', render: l => l.uom },
      { title: 'Requested', right: true, render: l => qty(l.qty) }, { title: 'Approved', right: true, render: l => qty(l.approvedQty) }, { title: 'Issued', right: true, render: l => qty(l.issuedQty) }, { title: 'To procure', right: true, render: l => qty(l.toProcure) }], rows: d.lines ?? [] }]}
    notes={[d.notes, ...(d.lines ?? []).filter((l: any) => l.remarks).map((l: any) => `Line ${l.lineNo}: ${l.remarks}`)].filter(Boolean).join(' · ') || undefined}
    signs={[{ role: 'Requested by (site)', name: d.createdBy }, { role: 'Approved by', name: signer(d) }, { role: 'Store / issued by', note: 'Signature' }]} />;
}

// ---- PR-02 Indent ------------------------------------------------------------------------------------------------------
export function IndentPrint() {
  const { id, q } = useDoc('indent-print', '/indents/:id', '/indents/:id/history'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  return <PrintDoc back={{ to: `/procurement/indents/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} purchase indent`} title="PURCHASE INDENT" entityId={d.entityId} watermark={mark(d.status)}
    meta={[['Indent no.', d.documentNo], ['Date', day(d.createdAt)], ['Required by', day(d.requiredBy)], ['Budget code', d.budgetCode || '—'], ['Status', label(d.status)]]}
    parties={[{ label: 'Project', name: `${d.project?.code} · ${d.project?.name}` }, { label: 'Deliver to', name: d.site?.name ?? 'Project stores' }, { label: 'Coverage', name: `${d.totals?.lines ?? d.lines?.length} line(s)`, lines: [`${d.totals?.requests ?? 0} material request(s) consolidated`] }]}
    tables={[{ cols: [{ title: '#', render: l => l.lineNo }, { title: 'Item', render: l => <>{l.item?.name}<small>{l.item?.code}</small></> }, { title: 'Unit', render: l => l.uom }, { title: 'Qty', right: true, render: l => qty(l.qty) },
      { title: 'Against material requests', render: l => (l.allocations ?? []).map((a: any) => <small key={a.mrLineId}>{a.documentNo} L{a.mrLineNo} · {qty(a.qty)} · {a.site} · need by {day(a.needBy)}</small>) }, { title: 'Sourced', right: true, render: l => qty(l.sourced) }], rows: d.lines ?? [] }]}
    notes={d.notes || undefined}
    signs={[{ role: 'Indented by', name: d.createdBy }, { role: 'Approved by', name: signer(d) }, { role: 'Procurement (received)', note: 'Signature' }]} />;
}

// ---- PR-03 RFQ (enquiry to vendors) ------------------------------------------------------------------------------------
export function RfqPrint() {
  const { id, q } = useDoc('rfq-print', '/rfqs/:id'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  return <PrintDoc back={{ to: `/procurement/rfqs/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} request for quotation`} title="REQUEST FOR QUOTATION" projectId={d.project?.id} watermark={d.status === 'draft' ? 'DRAFT' : mark(d.status)}
    meta={[['RFQ no.', d.documentNo], ['Revision', d.revision ? `Rev ${d.revision}` : 'Original'], ['Bid deadline', when(d.bidDeadline)], ['Status', label(d.status)]]}
    parties={[{ label: 'Project', name: `${d.project?.code} · ${d.project?.name}` }, { label: 'Delivery terms', name: d.deliveryTerms || '—' }, { label: 'Payment terms', name: d.paymentTerms || '—' }]}
    intro={<p><b>Subject:</b> {d.title}. You are invited to quote your best rates for the items below, inclusive of all specifications stated, with GST shown separately, freight, delivery lead time and offer validity, on or before <b>{when(d.bidDeadline)}</b>.</p>}
    tables={[{ cols: [{ title: '#', render: l => l.lineNo }, { title: 'Item', render: l => <>{l.item?.name}<small>{l.item?.code}</small></> }, { title: 'Specification', render: l => l.spec || '—' }, { title: 'Unit', render: l => l.uom }, { title: 'Qty', right: true, render: l => qty(l.qty) }, { title: 'Rate quoted', right: true, render: () => '' }], rows: d.lines ?? [] },
      { title: 'Vendors invited', cols: [{ title: 'Vendor', render: v => v.vendor?.name }, { title: 'City', render: v => v.vendor?.city || '—' }, { title: 'Response', render: v => label(v.status) }], rows: d.invites ?? [] }]}
    terms={['Quote in INR unless agreed otherwise; state HSN and GST rate per item.', 'Material must conform to the stated IS / project specification with mill test certificates where applicable.', 'Offers received after the deadline are recorded as late and considered only with documented approval.', d.notes]}
    signs={[{ role: 'Issued by (procurement)', name: d.createdBy }, { role: 'Authorised signatory', note: 'For the company' }]} />;
}

// ---- PR-04 Comparative statement + award -------------------------------------------------------------------------------
export function ComparativePrint() {
  const { id, q } = useDoc('rfq-print', '/rfqs/:id'), c = useQuery({ queryKey: ['rfq-comparison-print', id], queryFn: async () => { const r = await api<any>(`/rfqs/${id}/comparison`); if (r.award?.id) { try { r.award.approvals = (await api<any>(`/awards/${r.award.id}/history`)).approvals; } catch { /* optional */ } } return r; } }), d = q.data, cmp = c.data;
  if (!d || !cmp) return <PrintState query={q.error ? q : c} ready={false} />;
  const a = cmp.award;
  const vendors: string[] = Array.from(new Set((cmp.lines ?? []).flatMap((l: any) => (l.offers ?? []).map((o: any) => o.vendor?.name))));
  return <PrintDoc landscape back={{ to: `/procurement/rfqs/${id}/award`, label: d.documentNo }} docTitle={`${d.documentNo} comparative statement`} title="COMPARATIVE STATEMENT" projectId={d.project?.id} watermark={a ? mark(a.status) : 'DRAFT'}
    meta={[['RFQ', d.documentNo], ['Award', a?.documentNo ?? 'Not yet awarded'], ['Opened', when(d.openedAt)], ['Status', a ? label(a.status) : label(d.status)]]}
    parties={[{ label: 'Project', name: `${d.project?.code} · ${d.project?.name}` }, { label: 'Subject', name: d.title }, { label: 'Offers compared', name: `${vendors.length} vendor(s)`, lines: ['Landed cost = basic + GST + freight, normalised to INR and base unit'] }]}
    tables={[{ title: 'Landed cost per line (rank 1 = lowest eligible)', cols: [{ title: 'Item', render: l => <>{l.item?.name}<small>{qty(l.qty)} {l.uom}{l.spec ? ` · ${l.spec}` : ''}</small></> },
      ...vendors.map(v => ({ title: v, right: true, render: (l: any) => { const o = (l.offers ?? []).find((x: any) => x.vendor?.name === v); return o ? <>{inr(o.landed)}<small>@ {inr(o.unitRateInr)} · GST {o.taxPct}% · {o.leadTimeDays ?? '—'} d · L{o.rank}{o.eligible ? '' : ' · ineligible'}</small></> : '—'; } }))], rows: cmp.lines ?? [] },
      ...(a ? [{ title: 'Award recommendation', cols: [{ title: 'Item', render: (l: any) => l.item }, { title: 'Vendor', render: (l: any) => l.vendor?.name }, { title: 'Qty', right: true, render: (l: any) => `${qty(l.qty)} ${l.uom}` }, { title: 'Rate', right: true, render: (l: any) => inr(l.rate) },
        { title: 'Rank', render: (l: any) => `L${l.rank}` }, { title: 'Reason (if not L1)', render: (l: any) => l.reason || '—' }, { title: 'Landed', right: true, render: (l: any) => inr(l.landed) }], rows: a.lines ?? [] }] : [])]}
    totals={a ? [...(a.vendors ?? []).map((v: any) => [`${v.name} (${v.lines} line)`, inr(v.total)] as [string, string]), ['Total award value', inr(a.total), true]] : undefined}
    notes={a?.justification || undefined}
    signs={[{ role: 'Prepared by (buyer)', name: a?.createdBy ?? d.createdBy }, { role: 'Approved by', name: a ? signer(a) : 'Pending' }, { role: 'Accounts / finance', note: 'Signature' }]} />;
}

// ---- PR-06 Goods Receipt Note ------------------------------------------------------------------------------------------
export function GrnPrint() {
  const { id, q } = useDoc('grn-print', '/goods-receipts/:id'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  const g = d.gate ?? {};
  return <PrintDoc back={{ to: `/procurement/grn/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} goods receipt note`} title="GOODS RECEIPT NOTE" entityId={g.entityId} projectId={g.projectId} watermark={mark(d.status)}
    meta={[['GRN no.', d.documentNo], ['GRN date', day(d.createdAt)], ['Gate entry', g.documentNo], ['PO', g.poNo], ['Status', label(d.status)]]}
    parties={[{ label: 'Supplier', name: g.vendor, lines: [`Challan ${g.challanNo || '—'} dated ${day(g.challanDate)}`] }, { label: 'Vehicle', name: g.vehicle || '—', lines: [g.driverName || g.driverPhone ? `Driver ${[g.driverName, g.driverPhone].filter(Boolean).join(' · ')}` : ''] }, { label: 'Receipt', name: d.partialReason ? 'Partial receipt' : 'Full receipt', lines: [d.partialReason, d.exceptionReason && `Exception: ${d.exceptionReason}`, (d.flags ?? []).length ? `Flags: ${(d.flags ?? []).map((f: any) => label(typeof f === 'string' ? f : f.code)).join(', ')}` : ''] }]}
    tables={[{ cols: [{ title: '#', render: (_, i) => i + 1 }, { title: 'Item', render: l => <>{l.item}{l.spec && <small>{l.spec}</small>}</> }, { title: 'Batch / heat', render: l => [l.batch, l.heat].filter(Boolean).join(' / ') || '—' }, { title: 'Bin', render: l => l.bin || '—' }, { title: 'Schedule', render: l => day(l.scheduleDate) }, { title: 'Qty received', right: true, render: l => `${qty(l.qty)} ${l.uom}` }], rows: d.lines ?? [] }]}
    terms={['Material is usable after the quality check.', 'Quantities are as physically counted / weighed at the receiving store.']}
    signs={[{ role: 'Received by', name: d.createdBy || d.approvals?.[0]?.submittedBy }, { role: 'Checked by (store checker)', name: signer(d) }, { role: "Supplier's representative", note: 'Signature' }]} />;
}

// ---- PR-08 Raw material quality check report --------------------------------------------------------------------------
export function RawQcPrint() {
  const { id, q } = useDoc('rawqc-print', '/raw-material-qc/:id'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  const o = d.ordered ?? {};
  const res = d.decision === 'accept' ? 'Accepted' : d.decision === 'reject' ? 'Rejected' : d.decision === 'hold' ? 'On hold' : d.decision === 'split' ? 'Part accepted' : '—';
  const mtc = d.mtcStatus === 'received' ? 'Received' : d.mtcStatus === 'not_received' ? 'Not received' : d.mtcStatus ? label(d.mtcStatus) : '—';
  return <PrintDoc back={{ to: `/procurement/quality-check/${id}`, label: d.documentNo || d.lotNo }} docTitle={`${d.documentNo || d.lotNo} quality check report`} title="MATERIAL QUALITY CHECK REPORT" entityId={d.entityId} projectId={d.projectId} watermark={mark(d.status)}
    meta={[['QC no.', d.documentNo || d.lotNo], ['PO', o.poNo || '—'], ['GRN', o.grnNo || '—'], ['Result', res], ['Status', d.status === 'posted' ? 'Done' : label(d.status)]]}
    parties={[{ label: 'Supplier', name: o.vendor || '—' }, { label: 'Material', name: d.item, lines: [[d.batch && `Batch ${d.batch}`, d.heat && `Heat ${d.heat}`, d.castNo && `Cast ${d.castNo}`, d.plateNo && `Plate ${d.plateNo}`].filter(Boolean).join(' · ')] }]}
    tables={[{ title: 'Ordered vs received', cols: [{ title: 'Check', render: (r: any) => r[0] }, { title: 'Ordered (PO)', render: (r: any) => r[1] || '—' }, { title: 'Received', render: (r: any) => r[2] || '—' }],
      rows: [['Size / specification', o.spec, d.receivedSpec || (d.specMatches ? o.spec : '')], ['Grade', o.grade, d.receivedGrade], ['Quantity', o.orderedQty ? `${qty(o.orderedQty)} ${o.uom}` : '', o.receivedQty ? `${qty(o.receivedQty)} ${o.receivedUom}` : `${qty(d.sampledQty)} ${d.uom}`],
        ['Matches the order', '', d.specMatches === true ? 'Same' : d.specMatches === false ? 'Different' : '—'], ['Mill test certificate', o.testCertificate ? 'Required' : '', mtc + (d.certificateNo ? ` · ${d.certificateNo}` : '')]] },
      { title: 'Result', cols: [{ title: 'Accepted', right: true, render: () => `${qty(d.acceptedQty)} ${d.uom}` }, { title: 'Rejected', right: true, render: () => `${qty(d.rejectedQty)} ${d.uom}` }, { title: 'On hold', right: true, render: () => `${qty(d.heldQty)} ${d.uom}` }], rows: [{}] }]}
    notes={d.results || undefined}
    signs={[{ role: 'Inspected by', name: d.approvals?.[0]?.submittedBy || d.createdBy || '—' }, { role: 'Approved by (QA)', name: signer(d) }]} />;
}

// ---- PR-12 Material issue slip -----------------------------------------------------------------------------------------
export function IssueSlipPrint() {
  const { id, q } = useDoc('issue-print', '/material-issues/:id'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  const value = Number(d.qty) * Number(d.unitCost || 0);
  return <PrintDoc back={{ to: `/procurement/issues/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} material issue slip`} title="MATERIAL ISSUE SLIP" entityId={d.entityId} projectId={d.projectId ?? undefined} watermark={mark(d.status)}
    meta={[['Issue no.', d.documentNo], ['Date', day(d.issuedAt)], ['Against MR', d.requestNo || '—'], ['WBS', d.wbs || '—'], ['Status', label(d.status)]]}
    parties={[{ label: 'Issued to', name: d.recipient, lines: ['Named recipient confirmed the handover'] }, { label: 'Lot', name: d.lotNo }]}
    tables={[{ cols: [{ title: 'Item', render: () => d.item }, { title: 'Lot', render: () => d.lotNo }, { title: 'Qty issued', right: true, render: () => `${qty(d.qty)} ${d.uom}` }, { title: 'Unit cost (WAC)', right: true, render: () => inr(d.unitCost) }, { title: 'Value', right: true, render: () => inr(value) }], rows: [{ id: d.id }] },
      ...((d.returns ?? []).length ? [{ title: 'Returns against this issue', cols: [{ title: 'Return no.', render: (r: any) => r.documentNo }, { title: 'Qty', right: true, render: (r: any) => `${qty(r.qty)} ${d.uom}` }, { title: 'Condition', render: (r: any) => label(r.condition) }, { title: 'Reason', render: (r: any) => r.reason }, { title: 'Status', render: (r: any) => label(r.status) }], rows: d.returns }] : [])]}
    totals={[['Issued value', inr(value)], ['Net consumed', `${qty(d.consumptionQty)} ${d.uom}`], ['Net consumption value', inr(d.consumptionValue), true]]}
    signs={[{ role: 'Issued by (store)', note: 'Signature' }, { role: 'Received by', name: d.recipient }, { role: 'Site engineer', note: 'Signature' }]} />;
}

// ---- PR-10 Supplier (material) bill ------------------------------------------------------------------------------------
export function VendorBillPrint() {
  const { id, q } = useDoc('mbill-print', '/material-bills/:id'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  return <PrintDoc back={{ to: `/procurement/billing/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} supplier bill passing`} title="SUPPLIER BILL PASSING" entityId={d.entityId} watermark={mark(d.status)}
    meta={[['Bill no.', d.documentNo], ['Invoice', d.invoiceNo], ['Invoice date', day(d.invoiceDate)], ['Due date', day(d.dueDate)], ['Status', label(d.status)]]}
    parties={[{ label: 'Supplier', name: d.vendor }, { label: 'Project', name: d.project }, { label: '3-way match', name: (d.flags ?? []).length ? 'Exceptions recorded' : 'PO · GRN · invoice matched', lines: [d.exceptionReason && `Exception: ${d.exceptionReason}`, d.postedAt && `Posted ${when(d.postedAt)}`] }]}
    tables={[{ cols: [{ title: 'Item', render: l => l.item }, { title: 'PO / GRN', render: l => <>{l.match?.poNo}<small>{l.match?.grnNo}</small></> }, { title: 'Qty', right: true, render: l => `${qty(l.qty)} ${l.uom}` }, { title: 'Rate', right: true, render: l => <>{inr(l.rate)}<small>PO {inr(l.match?.poRate)}</small></> },
      { title: 'Amount', right: true, render: l => inr(l.amount) }, { title: 'Freight', right: true, render: l => inr(l.freight) }, { title: 'GST', right: true, render: l => inr(Number(l.cgst) + Number(l.sgst) + Number(l.igst)) }], rows: d.lines ?? [] }]}
    totals={[['Taxable value', inr(d.subtotal)], ['Freight', inr(d.freight)], ...(Number(d.igst) ? [['IGST', inr(d.igst)] as [string, string]] : [['CGST', inr(d.cgst)] as [string, string], ['SGST', inr(d.sgst)] as [string, string]]),
      ...(Number(d.additionalCharges) ? [['Additional charges', inr(d.additionalCharges)] as [string, string]] : []), ['Invoice gross', inr(d.gross)], ['Less: retention', inr(d.retentionAmount)], ['Less: TDS', inr(d.tdsAmount)], ['Net payable', inr(d.netPayable), true]]}
    words={Number(d.netPayable)} notes={d.notes || undefined}
    signs={[{ role: 'Prepared by (AP)', name: d.approvals?.[0]?.submittedBy }, { role: 'Passed by (finance)', name: signer(d) }, { role: 'Authorised for payment', note: 'Signature' }]} />;
}

// ---- PL-06 Daily Progress Report ---------------------------------------------------------------------------------------
export function DprPrint() {
  const { id, q } = useDoc('dpr-print', '/dprs/:id'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  return <PrintDoc landscape back={{ to: `/projects/dpr/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} daily progress report`} title="DAILY PROGRESS REPORT" entityId={d.entityId} watermark={mark(d.status)}
    meta={[['DPR no.', d.documentNo], ['Date', day(d.reportDate)], ['Shift', label(d.shift)], ['Schedule', d.schedule], ['Status', label(d.status)]]}
    parties={[{ label: 'Project / site', name: `${d.project} · ${d.site}` }, { label: 'Weather', name: d.weather || '—' }, { label: 'Summary', name: `${d.activities} activities · ${d.manpower} manpower`, lines: [`${d.hoursLost} hours lost to hindrances`] }]}
    tables={[{ title: 'Work done', cols: [{ title: 'Activity', render: l => <>{l.name}<small>{[l.activityKey, l.wbs].filter(Boolean).join(' · ')}</small></> }, { title: 'Unit', render: l => l.uom }, { title: 'Planned', right: true, render: l => qty(l.plannedQty) }, { title: 'Previous', right: true, render: l => qty(l.previousQty) },
      { title: 'Today', right: true, render: l => qty(l.qty) }, { title: 'Cumulative', right: true, render: l => qty(l.cumulative) }, { title: '% after', right: true, render: l => `${qty(l.percentAfter)}%${l.completed ? ' ✓' : ''}` }, { title: 'Drawing / constraint', render: l => [l.drawingRef, l.constraintNote].filter(Boolean).join(' · ') || '—' }], rows: d.lines ?? [] },
      { title: 'Resources deployed', cols: [{ title: 'Type', render: r => label(r.kind) }, { title: 'Category', render: r => r.category }, { title: 'Contractor', render: r => r.contractor || 'Departmental' }, { title: 'Count', right: true, render: r => r.count }, { title: 'Hours', right: true, render: r => qty(r.hours) }, { title: 'Idle', right: true, render: r => r.idleHours && Number(r.idleHours) ? `${qty(r.idleHours)} h · ${r.idleReason}` : '—' }], rows: d.resources ?? [], empty: 'No resources recorded' },
      { title: 'Hindrances / delays', cols: [{ title: 'Activity', render: x => x.activityKey || 'General' }, { title: 'Category', render: x => label(x.category) }, { title: 'Hours lost', right: true, render: x => qty(x.hoursLost) }, { title: 'Description', render: x => x.description }], rows: d.delays ?? [], empty: 'No hindrance reported' }]}
    notes={d.remarks || undefined}
    signs={[{ role: 'Site engineer', name: d.createdBy }, { role: 'Approved by (PM)', name: signer(d) }, { role: "Client's engineer (IE / AE)", note: 'Seen' }]} />;
}

// ---- Bridge: Bar Bending Schedule --------------------------------------------------------------------------------------
export function BbsPrint() {
  const { id, q } = useDoc('bbs-print', '/bbs/:id'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  return <PrintDoc landscape back={{ to: `/projects/bbs/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} bar bending schedule`} title="BAR BENDING SCHEDULE" entityId={d.entityId} watermark={mark(d.status)}
    meta={[['BBS no.', d.documentNo], ['Revision', `R${d.revision}`], ['Element', d.element], ['Drawing', d.drawing || '—'], ['Status', label(d.status)]]}
    tables={[{ cols: [{ title: 'Bar mark', render: l => l.barMark }, { title: 'Dia (mm)', right: true, render: l => l.diaMm }, { title: 'Shape', render: l => l.shapeCode }, { title: 'Members', right: true, render: l => l.members }, { title: 'Bars / member', right: true, render: l => l.barsPerMember },
      { title: 'Cut length (mm)', right: true, render: l => qty(l.cutLengthMm) }, { title: 'Total length (m)', right: true, render: l => qty(l.totalLengthM) }, { title: 'kg / m', right: true, render: l => qty(l.unitWeight) }, { title: 'Weight (kg)', right: true, render: l => qty(l.weightKg) }, { title: 'Remarks', render: l => l.remarks || '' }], rows: d.lines ?? [] }]}
    totals={[...(d.byDia ?? []).map((x: any) => [`Ø ${x.diaMm} mm`, `${qty(x.kg)} kg`] as [string, string]), ['Total steel', `${qty(d.totalKg)} kg (${qty(Number(d.totalKg) / 1000)} MT)`, true]]}
    signs={[{ role: 'Prepared by', name: d.approvals?.[0]?.submittedBy }, { role: 'Checked / approved by', name: signer(d) }, { role: "Client's engineer", note: 'Signature with seal' }]} />;
}

// ---- Contract admin: EOT claim and price variation ---------------------------------------------------------------------
export function EotPrint() {
  const { id, q } = useDoc('eot-print', '/contract-docs/eot/:id'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  const h = d.hindrance ?? {};
  return <PrintDoc back={{ to: '/projects/contract-admin', label: 'Contract administration' }} docTitle={`${d.documentNo} extension of time`} title="EXTENSION OF TIME CLAIM" entityId={d.entityId} watermark={mark(d.status)}
    meta={[['Claim no.', d.documentNo], ['Date', day(d.createdAt)], ['Claimed', `${d.claimedDays} days`], ['Granted', d.grantedDays === null || d.grantedDays === undefined ? 'Pending' : `${d.grantedDays} days`], ['Status', label(d.status)]]}
    parties={[{ label: 'Cause of delay', name: label(d.cause) }, { label: 'Hindrance period', name: `${day(d.hindranceFrom)} – ${day(d.hindranceTo)}`, lines: [`${h.reportedDays ?? 0} day(s) with hindrance recorded in approved DPRs`] },
      { label: 'Client', name: d.clientRef || 'Not yet submitted', lines: [d.submittedToClientOn && `Submitted ${day(d.submittedToClientOn)}`, d.decisionRef && `Decision ${d.decisionRef} · ${day(d.decidedOn)}`, d.decidedOn ? `${d.withLd ? 'With' : 'Without'} LD · ${d.withPv ? 'with' : 'without'} price variation` : ''] }]}
    intro={d.justification ? <p><b>Justification:</b> {d.justification}</p> : undefined}
    tables={[{ title: 'Hindrance register (from approved DPRs)', cols: [{ title: 'Category', render: r => label(r.category) }, { title: 'Hours lost', right: true, render: r => qty(r.hours) }], rows: h.byCategory ?? [], empty: 'No hindrance hours recorded for the period' }]}
    signs={[{ role: 'Prepared by', name: d.createdBy }, { role: 'Approved by (PM)', name: signer(d) }, { role: "Engineer-in-charge (client)", note: 'Signature with seal' }]} />;
}

export function PvcPrint() {
  const { id, q } = useDoc('pv-print', '/contract-docs/pv/:id'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  const c = d.computation ?? {};
  return <PrintDoc landscape back={{ to: '/projects/contract-admin', label: 'Contract administration' }} docTitle={`${d.documentNo} price variation`} title="PRICE VARIATION CLAIM" entityId={d.entityId} watermark={mark(d.status)}
    meta={[['Claim no.', d.documentNo], ['Period', d.period], ['Against bill', d.billRef || '—'], ['Status', label(d.status)]]}
    parties={[{ label: 'Value of work in period', name: inr(d.workValue) }, { label: 'Fixed (non-adjustable)', name: `${c.fixedPct ?? '—'} %`, lines: [`Adjustable value ${inr(c.adjustableValue)}`] }, { label: 'Formula', name: c.formula ?? '—' }]}
    tables={[{ cols: [{ title: 'Component', render: r => <>{r.name}<small>{r.code}</small></> }, { title: 'Index series', render: r => <>{r.series}<small>{r.indexSource}</small></> }, { title: 'Weight %', right: true, render: r => r.weightPct }, { title: `Base index${c.components?.[0]?.baseMonth ? ` (${c.components[0].baseMonth})` : ''}`, right: true, render: r => r.baseIndex },
      { title: `Current index (${c.period ?? d.period})`, right: true, render: r => r.currentIndex }, { title: 'Amount', right: true, render: r => inr(r.amount) }], rows: c.components ?? [] }]}
    totals={[['Price variation payable', inr(d.amount), true]]} words={Number(d.amount)}
    notes={[d.excludedNote, (c.missing ?? []).length ? `Index not yet published: ${(c.missing ?? []).join(', ')}` : ''].filter(Boolean).join(' · ') || undefined}
    signs={[{ role: 'Prepared by (billing)', name: d.createdBy }, { role: 'Approved by', name: signer(d) }, { role: "Engineer-in-charge (client)", note: 'Signature with seal' }]} />;
}

// ---- Third-party inspection request letter ---------------------------------------------------------------------------
export function TpiPrint() {
  const { id, q } = useDoc('tpi-print', '/third-party-inspections/:id'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  return <PrintDoc back={{ to: `/procurement/third-party-inspection/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} third-party inspection request`} title="REQUEST FOR THIRD-PARTY INSPECTION" entityId={d.entityId} projectId={d.projectId}
    meta={[['Our ref.', d.documentNo], ['Date', day(d.sentAt || d.createdAt)], ['PO', d.poNo || '—'], ['Project', d.project || '—']]}
    parties={[{ label: 'To', name: d.agencyName || '—', lines: [d.agencyAddress, d.agencyContact] }, ...(d.vendor ? [{ label: 'Supplier', name: d.vendor, lines: [d.poNo && `PO ${d.poNo}`] }] : []), ...(d.place ? [{ label: 'Place of inspection', name: d.place }] : [])]}
    intro={<>{d.subject && <p><b>Subject: {d.subject}</b></p>}{(d.letterBody || '').split(/\n{2,}/).map((p: string, i: number) => <p key={i} style={{ whiteSpace: 'pre-line' }}>{p}</p>)}</>}
    tables={[{ cols: [{ title: '#', render: (_, i) => i + 1 }, { title: 'Material', render: m => <>{m.item}{m.spec && <small>{m.spec}</small>}</> }, { title: 'Heat / batch', render: m => [m.heat, m.batch].filter(Boolean).join(' / ') || '—' }, { title: 'GRN', render: m => m.grnNo || '—' }, { title: 'Quantity', right: true, render: m => `${qty(m.qty)} ${m.uom}` }], rows: d.materials ?? [] },
      { cols: [{ title: '#', render: (_, i) => i + 1 }, { title: 'Tests / parameters required', render: (t: string) => t }], rows: d.tests ?? [] }]}
    terms={['Testing as per the relevant IS / IRC / MoRTH specification and contract technical specifications.', 'Report to show the result, the specified limit and a pass / fail remark for each parameter.', 'Please quote our reference number on the report and invoice.']}
    signs={[{ role: 'Prepared by', name: d.createdBy }, { role: 'Authorised signatory', note: `For ${d.company}` }, { role: 'Received by (agency)', note: 'Signature & stamp' }]} />;
}
