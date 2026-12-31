import dayjs from 'dayjs';
import { useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '../../lib/api';
import PrintDoc, { PrintState } from '../../components/PrintDoc';

/** A4 print / PDF views for Accounts vouchers (JV, payment voucher, BRS). Each reuses the record's detail API. */
const inr = (v: any) => v === null || v === undefined || v === '' || !Number(v) ? '—' : `₹${Number(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const day = (v: any) => v ? dayjs(v).format('DD MMM YYYY') : '—';
const label = (v?: string) => (v ?? '').replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
const mark = (s?: string) => ['draft', 'in_review', 'returned'].includes(s ?? '') ? 'DRAFT' : ['cancelled', 'rejected', 'voided', 'failed'].includes(s ?? '') ? (s ?? '').toUpperCase() : undefined;
/** Last person who approved / posted, from the record's history timeline. */
const byAction = (d: any, acts: string[]) => [...(d?.history ?? [])].reverse().find((h: any) => acts.includes(h.action))?.by;
const VKIND: Record<string, string> = { manual: 'JOURNAL VOUCHER', opening: 'OPENING BALANCE VOUCHER', system: 'JOURNAL VOUCHER (MODULE POSTING)', reversal: 'REVERSAL VOUCHER' };

function useDoc(key: string, path: string) {
  const { id } = useParams();
  const q = useQuery({ queryKey: [key, id], queryFn: () => api<any>(path.replace(':id', id!)) });
  return { id: id!, q };
}

// ---- AC-02 Journal voucher ----------------------------------------------------------------------------------------------
export function JournalVoucherPrint() {
  const { id, q } = useDoc('jv-print', '/journals/:id'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  return <PrintDoc back={{ to: `/accounts/journals/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} voucher`} title={VKIND[d.kind] ?? 'JOURNAL VOUCHER'} entityId={d.entityId} watermark={mark(d.status)}
    meta={[['Voucher no.', d.documentNo], ['Date', day(d.voucherDate)], ['Period', d.period], ['Status', label(d.status)]]}
    intro={<><b>Narration:</b> {d.narrative || '—'}{d.sourceRef && <> · <b>Source:</b> {d.sourceRef}</>}{d.reversalOf && <> · <b>Reversal of</b> {d.reversalOf.documentNo}</>}</>}
    tables={[{ cols: [{ title: '#', render: (_l, i) => i + 1 }, { title: 'Account', render: l => <>{l.account?.name}<small>{l.account?.code}</small></> }, { title: 'Project', render: l => l.project ?? '—' },
      { title: 'Narration', render: l => l.narration || '—' }, { title: 'Debit', right: true, render: l => inr(l.debit) }, { title: 'Credit', right: true, render: l => inr(l.credit) }], rows: d.lines ?? [] }]}
    totals={[['Total debit', inr(d.debitTotal)], ['Total credit', inr(d.creditTotal), true]]} words={Number(d.debitTotal)}
    signs={[{ role: 'Prepared by', name: d.createdBy }, { role: 'Checked & posted by', name: d.postedBy ?? byAction(d, ['approve', 'post']) ?? 'Pending' }, { role: 'Authorised signatory', note: 'Signature & seal' }]} />;
}

// ---- AC-04 Vendor / contractor payment voucher -------------------------------------------------------------------------
export function PaymentVoucherPrint() {
  const { id, q } = useDoc('pv-print', '/vendor-payments/:id'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  const utr = d.recordedPaid?.reference === 'screenshot' || d.clearingRef === d.documentNo ? '' : d.clearingRef;
  const rows = [...(d.lines ?? []).map((l: any) => ({ what: <>Bill {l.documentNo}<small>Invoice {l.invoiceNo}{l.project ? ` · ${l.project}` : ''}</small></>, amount: l.amount })),
    ...(Number(d.onAccount) ? [{ what: <>{d.sourcePo ? `Advance / payment against PO ${d.sourcePo.documentNo}` : 'Advance (on account)'}{d.onAccountReason && <small>{d.onAccountReason}</small>}</>, amount: d.onAccount }] : []),
    ...(d.adjustments ?? []).map((a: any) => ({ what: <>Less: {a.note || a.accountName}<small>{a.accountName}</small></>, amount: `-${a.amount}` }))];
  return <PrintDoc back={{ to: `/accounts/vendor-payments/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} payment voucher`} title="PAYMENT VOUCHER" entityId={d.entityId} watermark={mark(d.status)}
    meta={[['Voucher no.', d.documentNo], ['Payment date', day(d.clearedOn || d.payDate)], ['Mode', d.mode], ['UTR / cheque', utr || ((d.proofs ?? []).length ? 'See payment screenshot' : '—')], ...(d.sourcePo ? [['PO no.', d.sourcePo.documentNo] as [string, string]] : []), ['Status', label(d.status)]]}
    parties={[{ label: `Paid to (${d.party === 'contractor' ? 'Contractor' : 'Supplier'})`, name: d.vendor }, { label: 'Paid from', name: d.bankLabel || d.bankAccount?.name || '—' }]}
    tables={[{ title: 'Payment', cols: [{ title: '#', render: (_l, i) => i + 1 }, { title: 'Particulars', render: (r: any) => r.what }, { title: 'Amount', right: true, render: (r: any) => String(r.amount).startsWith('-') ? `− ${inr(String(r.amount).slice(1))}` : inr(r.amount) }], rows }]}
    totals={[['Amount paid', inr(d.amount), true]]} words={Number(d.amount)}
    notes={[(d.proofs ?? []).length ? `Payment screenshot on record (${d.proofs.map((f: any) => f.filename).join(', ')})` : '', d.remarks].filter(Boolean).join(' · ') || undefined}
    signs={d.recordedPaid ? [{ role: 'Paid & recorded by', name: d.recordedPaid.by }, { role: 'Authorised signatory', note: 'Signature & seal' }, { role: 'Receiver', note: 'Signature' }]
      : [{ role: 'Prepared by', name: d.createdBy }, { role: 'Approved by', name: byAction(d, ['approve']) ?? 'Pending' }, { role: 'Released by (treasury)', name: byAction(d, ['release']) ?? '—' }, { role: 'Receiver', note: 'Signature' }]} />;
}

// ---- AC-05 Bank reconciliation statement -------------------------------------------------------------------------------
export function BrsPrint() {
  const { id, q } = useDoc('brs-print', '/bank-reconciliations/:id'), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  const s = d.snapshot ?? {}, it = s.items ?? {};
  const book = (rows: any[] = [], side: 'debit' | 'credit', title: string) => ({ title, empty: 'None', cols: [{ title: 'Date', render: (x: any) => day(x.date) }, { title: 'Voucher', render: (x: any) => x.voucherNo }, { title: 'Narration', render: (x: any) => x.narrative || '—' }, { title: 'Amount', right: true, render: (x: any) => inr(x[side]) }], rows });
  const stmt = [['Balance as per books', s.bookBalance], ['Add: cheques / transfers issued, not yet debited by bank', s.unpresentedPayments], ['Less: deposits not yet credited by bank', s.uncreditedReceipts],
    ['Less: bank debits not in books (charges, etc.)', s.bankDebitsNotInBooks], ['Add: bank credits not in books', s.bankCreditsNotInBooks], ['Adjusted balance', s.adjustedBalance], ['Balance as per bank statement', s.statementBalance], ['Difference', s.difference]];
  return <PrintDoc back={{ to: `/accounts/brs/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} BRS`} title="BANK RECONCILIATION STATEMENT" entityId={d.entityId} watermark={d.status === 'approved' ? undefined : 'DRAFT'}
    meta={[['BRS no.', d.documentNo], ['Bank account', `${d.account?.code} ${d.account?.name}`], ['Period', `${day(d.periodStart)} – ${day(d.periodEnd)}`], ['Status', label(d.status)]]}
    tables={[{ title: 'Reconciliation', cols: [{ title: 'Particulars', render: (r: any) => r[0] }, { title: 'Amount', right: true, render: (r: any) => inr(r[1]) }], rows: stmt },
      book(it.unpresented, 'credit', 'Issued, not presented'), book(it.uncredited, 'debit', 'Deposited, not credited'),
      { title: 'On statement, not in books', empty: 'None', cols: [{ title: 'Date', render: (x: any) => day(x.date) }, { title: 'Narration', render: (x: any) => x.description }, { title: 'Withdrawal', right: true, render: (x: any) => inr(x.withdrawal) }, { title: 'Deposit', right: true, render: (x: any) => inr(x.deposit) }], rows: it.statementOnly ?? [] }]}
    signs={[{ role: 'Prepared by', name: d.createdBy ?? byAction(d, ['submit']) }, { role: 'Checked & locked by', name: byAction(d, ['approve']) ?? 'Pending' }, { role: 'Finance head', note: 'Signature' }]} />;
}
