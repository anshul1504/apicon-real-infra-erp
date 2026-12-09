import type { ReactNode } from 'react';
import { Alert, Button } from 'antd';
import { PrinterOutlined } from '@ant-design/icons';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api, errorText } from '../lib/api';
import { useCtx } from '../lib/context';
import { useDocumentTitle } from '../lib/title';

/** Shared A4 formal document (same look as the PO PDF): letterhead, title block, parties, table, totals, signatures. */
export type Company = { name?: string; address?: string; city?: string; state?: string; pincode?: string; gstin?: string; pan?: string };
export type PrintCol = { title: string; render: (row: any, i: number) => ReactNode; right?: boolean };
export type PrintTable = { title?: string; cols: PrintCol[]; rows: any[]; foot?: ReactNode; empty?: string };

export const amountInWords = (n: number) => {
  const a = ['', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve', 'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen', 'Seventeen', 'Eighteen', 'Nineteen'];
  const b = ['', '', 'Twenty', 'Thirty', 'Forty', 'Fifty', 'Sixty', 'Seventy', 'Eighty', 'Ninety'];
  const two = (x: number) => (x < 20 ? a[x] : `${b[Math.floor(x / 10)]}${x % 10 ? ' ' + a[x % 10] : ''}`);
  const three = (x: number) => `${x >= 100 ? a[Math.floor(x / 100)] + ' Hundred' + (x % 100 ? ' ' : '') : ''}${x % 100 ? two(x % 100) : ''}`;
  const words = (x: number): string => {
    if (!x) return 'Zero';
    const parts: string[] = [];
    const cr = Math.floor(x / 1e7), l = Math.floor((x % 1e7) / 1e5), t = Math.floor((x % 1e5) / 1e3), h = x % 1e3;
    if (cr) parts.push(`${words(cr)} Crore`);
    if (l) parts.push(`${two(l)} Lakh`);
    if (t) parts.push(`${two(t)} Thousand`);
    if (h) parts.push(three(h));
    return parts.join(' ');
  };
  const v = Math.abs(Number(n) || 0), r = Math.floor(v), p = Math.round((v - r) * 100);
  return `Rupees ${words(r)}${p ? ` and ${two(p)} Paise` : ''} Only`;
};

export function PrintState({ query, ready, loading = 'Preparing document…' }: { query: { error: unknown }; ready: boolean; loading?: string }) {
  if (ready) return null;
  return <main className="po-print-wrap"><div className="po-print"><Alert type={query.error ? 'error' : 'info'} showIcon message={query.error ? errorText(query.error) : loading} /></div></main>;
}

export default function PrintDoc({ back, docTitle, title, company, entityId, projectId, landscape, meta, watermark, parties, intro, tables = [], totals, words, notes, terms, signs, children }: {
  back: { to: string; label: string }; docTitle: string; title: string; company?: Company; entityId?: string; projectId?: string; landscape?: boolean; meta: [string, ReactNode][]; watermark?: string;
  parties?: { label: string; name?: ReactNode; lines?: ReactNode[] }[]; intro?: ReactNode; tables?: PrintTable[];
  totals?: [string, ReactNode, boolean?][]; words?: number; notes?: ReactNode; terms?: ReactNode[]; signs: { role: string; name?: ReactNode; note?: string }[]; children?: ReactNode;
}) {
  useDocumentTitle(docTitle);
  const { entity } = useCtx();
  const qs = entityId ? `entity=${entityId}` : projectId ? `project=${projectId}` : entity?.id ? `entity=${entity.id}` : '';
  const lh = useQuery({ queryKey: ['letterhead', qs], queryFn: () => api<Company>(`/letterhead?${qs}`), enabled: !company && !!qs, staleTime: 3600_000 });
  const c = company ?? lh.data ?? {};
  const footNote = `${docTitle} · system-generated from BridgeLink ERP · ${new Date().toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}`;
  return <main className="po-print-wrap">
    <div className="po-print-bar"><Link to={back.to}>← {back.label}</Link><span className="t">{docTitle}</span><Button type="primary" icon={<PrinterOutlined />} onClick={() => window.print()}>Print / Save PDF</Button></div>
    <style>{`@media print{@page{${landscape ? 'size:A4 landscape;' : ''}@bottom-center{content:"${footNote.replace(/"/g, "'")} · page " counter(page) " of " counter(pages);font:8pt Poppins,sans-serif;color:#8A92A3}}.print-doc .print-foot{display:none}}`}</style>
    <div className={`po-print${landscape ? ' po-print-wide' : ''}`}><article className="po-doc print-doc">
      {watermark && <div className="po-wm">{watermark}</div>}
      <header className="po-hd">
        <div className="po-co"><img src="/logo.png" alt="Apicon" /><div><b>{c.name ?? 'Apicon Real Infra'}</b><span>{[c.address, c.city, c.state, c.pincode].filter(Boolean).join(', ')}</span><span>GSTIN {c.gstin || '—'} · PAN {c.pan || '—'}</span></div></div>
        <div className="po-ttl"><h1>{title}</h1><dl>{meta.map(([k, v]) => [<dt key={`${k}-t`}>{k}</dt>, <dd key={`${k}-d`}>{v ?? '—'}</dd>])}</dl></div>
      </header>
      {parties && parties.length > 0 && <section className="po-parties" style={{ gridTemplateColumns: `repeat(${Math.min(parties.length, 3)},1fr)` }}>{parties.map(p => <div key={p.label}><h4>{p.label}</h4>{p.name && <b>{p.name}</b>}{(p.lines ?? []).filter(Boolean).map((l, i) => <span key={i}>{l}</span>)}</div>)}</section>}
      {intro && <section className="po-terms print-intro">{intro}</section>}
      {tables.map((t, ti) => <section key={ti} className="print-block">{t.title && <h4 className="print-h">{t.title}</h4>}
        <table className="po-tbl sm"><thead><tr>{t.cols.map(col => <th key={col.title} className={col.right ? 'r' : undefined}>{col.title}</th>)}</tr></thead>
          <tbody>{t.rows.length ? t.rows.map((r, i) => <tr key={r.id ?? r.key ?? r.lineKey ?? i}>{t.cols.map(col => <td key={col.title} className={col.right ? 'r' : undefined}>{col.render(r, i)}</td>)}</tr>) : <tr><td colSpan={t.cols.length} className="muted">{t.empty ?? 'No lines'}</td></tr>}</tbody>
          {t.foot && <tfoot>{t.foot}</tfoot>}</table></section>)}
      {(totals || words !== undefined) && <section className="po-sum">
        <div className="po-words">{words !== undefined && <><span>Amount in words</span><b>{amountInWords(words)}</b></>}</div>
        {totals && <dl>{totals.map(([k, v, strong]) => [<dt key={`${k}-t`} className={strong ? 't' : undefined}>{k}</dt>, <dd key={`${k}-d`} className={strong ? 't' : undefined}>{v}</dd>])}</dl>}
      </section>}
      {children}
      {notes && <section className="po-terms"><h4>Remarks</h4><p>{notes}</p></section>}
      {terms && terms.filter(Boolean).length > 0 && <section className="po-terms"><h4>Terms &amp; conditions</h4><ol>{terms.filter(Boolean).map((t, i) => <li key={i}>{t}</li>)}</ol></section>}
      <footer className="po-sign print-sign" style={{ gridTemplateColumns: `repeat(${signs.length},1fr)` }}>{signs.map(s => <div key={s.role}><span>{s.role}</span><b>{s.name || ' '}</b>{s.note && <small>{s.note}</small>}</div>)}</footer>
      <p className="print-foot">System-generated from BridgeLink ERP · {new Date().toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}</p>
    </article></div>
  </main>;
}

/** Last approver in the workflow trail, for the "checked / approved by" signature. */
export const approverOf = (d: any): string | undefined => (d?.approvals ?? []).flatMap((x: any) => x.tasks ?? []).filter((t: any) => t.status === 'approved').map((t: any) => t.decidedBy).filter(Boolean).pop();

/** Header button that opens a record's A4 print / PDF view in a new tab. */
export function PrintButton({ to, label = 'PDF' }: { to: string; label?: string }) {
  return <Button icon={<PrinterOutlined />} onClick={() => window.open(to, '_blank', 'noopener')}>{label}</Button>;
}
