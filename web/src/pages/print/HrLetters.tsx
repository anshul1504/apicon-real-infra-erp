import dayjs from 'dayjs';
import { useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '../../lib/api';
import PrintDoc, { PrintState, approverOf } from '../../components/PrintDoc';

/** HR letters on the company letterhead (HR-01 offer, HR-04 relieving / experience). Same detail APIs, so field-level access holds. */
const inr = (v: any) => v === null || v === undefined || v === '' ? '—' : `₹${Number(v).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;
const day = (v: any) => v ? dayjs(v).format('DD MMM YYYY') : '—';
const EXIT: Record<string, string> = { resignation: 'resigned', retirement: 'retired on superannuation', termination: 'been separated', contract_end: 'completed the contract term', death: 'passed away', absconding: 'been separated' };

export function OfferLetterPrint() {
  const { id } = useParams();
  const q = useQuery({ queryKey: ['offer-print', id], queryFn: () => api<any>(`/candidates/${id}`) }), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  if (!d.offerCtc) return <PrintState query={{ error: new Error('Offer terms are not set for this candidate, or you cannot see them.') }} ready={false} />;
  const approved = ['approved'].includes(d.status) || ['offer_accepted', 'joined'].includes(d.stage);
  return <PrintDoc back={{ to: `/hr/candidates/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} offer letter`} title="OFFER OF EMPLOYMENT" entityId={d.entityId} watermark={approved ? undefined : 'DRAFT'}
    meta={[['Ref no.', d.documentNo], ['Date', day(d.approvedAt ?? new Date())], ['Valid till', day(dayjs(d.approvedAt ?? undefined).add(15, 'day'))]]}
    parties={[{ label: 'To', name: d.name, lines: [d.email, d.mobile] }, { label: 'Position', name: d.offerDesignation || d.vacancy?.title, lines: [d.offerGrade && `Grade ${d.offerGrade}`, d.project && `Posting: ${d.project}`] }]}
    intro={<><p>Dear {d.name},</p><p>With reference to your application and the interviews held, we are pleased to offer you the position of <b>{d.offerDesignation || d.vacancy?.title}</b>{d.offerGrade ? <> in grade <b>{d.offerGrade}</b></> : null} on the terms below. Please report for joining on <b>{day(d.joiningDate)}</b> with the documents listed.</p></>}
    tables={[{ title: 'Compensation', cols: [{ title: 'Component', render: r => r[0] }, { title: 'Amount', right: true, render: r => r[1] }], rows: [['Annual cost to company (CTC)', inr(d.offerCtc)], ['Basic salary (monthly)', inr(d.offerBasic)], ['Statutory benefits', 'PF / ESI / gratuity as applicable']] }]}
    terms={['Your appointment is subject to satisfactory reference checks, medical fitness and verification of original certificates.',
      'You may be posted to any project site, office or joint venture of the company anywhere in India as per project needs.',
      'Probation, notice period, leave and conduct rules are governed by the company HR policy in force; a formal appointment letter will be issued on joining.',
      'Documents on joining: photo ID (Aadhaar / PAN), address proof, education & experience certificates, relieving letter from last employer, bank details, passport photos.',
      'Please sign and return a copy of this letter as acceptance within the validity date.']}
    signs={[{ role: 'For the company — HR', name: approverOf(d) ?? 'Authorised signatory' }, { role: 'Accepted by candidate', name: d.name, note: 'Signature & date' }]} />;
}

export function RelievingLetterPrint() {
  const { id } = useParams();
  const q = useQuery({ queryKey: ['relieve-print', id], queryFn: async () => {
    const x = await api<any>(`/employee-exits/${id}`);
    try { x.emp = await api<any>(`/employees/${x.employee.id}`); } catch { /* joining date is optional on the letter */ }
    return x;
  } }), d = q.data;
  if (!d) return <PrintState query={q} ready={false} />;
  const done = ['approved', 'completed'].includes(d.status), e = d.employee, doj = d.emp?.dateOfJoining;
  return <PrintDoc back={{ to: `/hr/exits/${id}`, label: d.documentNo }} docTitle={`${d.documentNo} relieving letter`} title="RELIEVING & EXPERIENCE LETTER" entityId={d.entityId} watermark={done ? undefined : 'DRAFT'}
    meta={[['Ref no.', d.documentNo], ['Date', day(d.effectiveDate)], ['Employee code', e.code]]}
    intro={<><p><b>TO WHOMSOEVER IT MAY CONCERN</b></p>
      <p>This is to certify that <b>{e.name}</b> (employee code {e.code}) was employed with us{doj ? <> from <b>{day(doj)}</b></> : null} to <b>{day(d.effectiveDate)}</b>, last designated as <b>{e.designation || '—'}</b>{e.department ? <> in the {e.department} department</> : null}.</p>
      <p>{e.name} has {EXIT[d.exitType] ?? 'been separated'}{d.resignationDate ? <> (notice dated {day(d.resignationDate)})</> : null} and is relieved from the services of the company at the close of working hours on {day(d.effectiveDate)}, subject to full &amp; final settlement of dues and return of company property.</p>
      <p>We wish {e.name} success in future endeavours.</p></>}
    signs={[{ role: 'For the company — HR', name: approverOf(d) ?? 'Authorised signatory', note: 'Signature & seal' }]} />;
}
