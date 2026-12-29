// Hiring flow screens used inside Recruitment: resume match, interview rounds, offer / joining letters, background verification,
// letter templates. Backend: hr/hiring.py, hr/hiring_api.py.
import { useEffect, useMemo, useState } from 'react';
import { Alert, App, Button, Card, Checkbox, Empty, Form, Input, InputNumber, Modal, Progress, Segmented, Select, Space, Switch, Tag, Tooltip } from 'antd';
import { Table } from '../../components/DataTable';
import { CheckOutlined, CloseOutlined, CopyOutlined, DownloadOutlined, EditOutlined, MailOutlined, PlusOutlined, ReloadOutlined, VideoCameraOutlined } from '@ant-design/icons';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import dayjs from 'dayjs';
import { api, errorText } from '../../lib/api';

const lbl = (v?: string) => (v ?? '').replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
const when = (v?: string) => v ? dayjs(v).format('DD MMM YYYY, h:mm A') : '—';
const DOC: Record<string, [string, string]> = { pending: ['default', 'Waiting'], submitted: ['blue', 'Uploaded'], verified: ['green', 'Verified'], rejected: ['red', 'Sent back'] };
const MODES = [{ value: 'in_person', label: 'In person' }, { value: 'video', label: 'Video (Jitsi)' }, { value: 'phone', label: 'Phone' }, { value: 'site_test', label: 'Site / trade test' }];

function useAct(id: string) {
  const qc = useQueryClient(), { message } = App.useApp();
  return async (path: string, body: any, ok?: string) => {
    try { const r = await api<any>(`/candidates/${id}/${path}`, { method: 'POST', body }); qc.setQueryData(['candidate', id], r); qc.invalidateQueries({ queryKey: ['candidates'] }); if (ok) message.success(ok); return r; }
    catch (e) { message.error(errorText(e)); throw e; }
  };
}

export const matchColor = (n: number, min = 0) => min ? (n >= min ? '#367A3F' : '#DC3545') : n >= 70 ? '#367A3F' : n >= 45 ? '#C98A00' : '#DC3545';
export function MatchPill({ n, min }: { n?: number | null; min?: number }) {
  if (n === null || n === undefined) return <span className="muted">—</span>;
  return <Tooltip title={min ? `Minimum for this job: ${min}%` : 'Resume match'}><span className="hr-match" style={{ color: matchColor(n, min), borderColor: matchColor(n, min) }}>{n}%</span></Tooltip>;
}

/** Resume ↔ job match with what was found and what is missing. */
export function MatchCard({ d }: { d: any }) {
  const act = useAct(d.id), [busy, setBusy] = useState(false), m = d.matchDetail || {};
  if (!d.vacancy) return null;
  const recheck = async () => { setBusy(true); try { await act('rematch', {}, 'Match checked again'); } catch { /* shown */ } finally { setBusy(false); } };
  const n = d.matchScore;
  return <Card className="card hr-matchcard" size="small" title="Resume match with the job" extra={d.canManage && <Button size="small" icon={<ReloadOutlined />} loading={busy} onClick={recheck}>Check again</Button>}>
    {n === null || n === undefined ? <Alert type="info" showIcon message={d.resumeRead === false && m.resumeRead === false ? 'The resume has no readable text (scanned picture). Check it yourself.' : 'Add required skills, experience or qualification to the vacancy to see a match.'} /> :
      <div className="hr-match-body">
        <Progress type="circle" size={92} percent={n} strokeColor={matchColor(n, d.matchMin)} format={p => <b>{p}%</b>} />
        <div className="hr-match-parts">
          {d.matchMin > 0 && <div className="hr-match-min">{n >= d.matchMin ? <Tag color="green">Meets the {d.matchMin}% minimum</Tag> : <Tag color="red">Below the {d.matchMin}% minimum</Tag>}</div>}
          {m.skills && <div><small>Skills</small><span>{m.skills.matched.map((s: string) => <Tag key={s} color="green" icon={<CheckOutlined />}>{s}</Tag>)}{m.skills.missing.map((s: string) => <Tag key={s} color="red" icon={<CloseOutlined />}>{s}</Tag>)}</span></div>}
          {m.experience && <div><small>Experience</small><span>{m.experience.have} yrs of {m.experience.need}+ needed{m.experienceFromResume ? ' (read from resume)' : ''}</span></div>}
          {m.qualification && <div><small>Qualification</small><span>{m.qualification.found.length ? `Found: ${m.qualification.found.join(', ')}` : 'Not found'} · needs {m.qualification.need}</span></div>}
          {m.role && <div><small>Role words</small><span>{m.role.matched.length ? m.role.matched.join(', ') : 'none found'}</span></div>}
          {!m.resumeRead && <div><small>Note</small><span>Resume text could not be read — only the form details were compared.</span></div>}
        </div>
      </div>}
  </Card>;
}

function PlanRounds({ d, open, onClose }: { d: any; open: boolean; onClose: () => void }) {
  const act = useAct(d.id), [names, setNames] = useState<string[]>([]), [extra, setExtra] = useState('');
  useEffect(() => { if (open) setNames((d.roundPlan || []).filter((n: string) => !d.rounds.some((r: any) => r.name.toLowerCase() === n.toLowerCase()))); }, [open, d]);
  const presets = Array.from(new Set([...(d.roundPresets || []), ...(d.roundPlan || [])]));
  const go = async () => { try { await act('plan-rounds', { names: [...names, ...(extra.trim() ? [extra.trim()] : [])] }, 'Rounds added'); setExtra(''); onClose(); } catch { /* shown */ } };
  return <Modal open={open} title="Plan interview rounds" okText="Add rounds" onOk={go} onCancel={onClose} okButtonProps={{ disabled: !names.length && !extra.trim() }}>
    <p className="muted">Usually Screening, Technical and HR. Add Management only when needed. You schedule each round next.</p>
    <Checkbox.Group className="hr-round-pick" value={names} onChange={v => setNames(v as string[])}
      options={presets.map(p => ({ value: p, label: p, disabled: d.rounds.some((r: any) => r.name.toLowerCase() === p.toLowerCase()) }))} />
    <Input className="mt-8" value={extra} onChange={e => setExtra(e.target.value)} maxLength={80} placeholder="Another round (optional), e.g. Site visit" />
  </Modal>;
}

function ScheduleRound({ d, round, onClose }: { d: any; round: any; onClose: () => void }) {
  const act = useAct(d.id), [form] = Form.useForm(), ch = useQuery({ queryKey: ['candidate-choices'], queryFn: () => api('/candidates/choices') }), { message } = App.useApp();
  const mode = Form.useWatch('mode', form);
  const go = async () => {
    const v = await form.validateFields();
    try { const r = await act('schedule-round', { roundId: round.id, ...v, scheduledAt: dayjs(v.scheduledAt).format() });
      message.success(r.mail?.sent ? `Scheduled · ${d.email} mailed · on the interviewer's calendar` : 'Scheduled · on the interviewer\'s calendar (candidate not mailed — inform them yourself)'); onClose(); } catch { /* shown */ }
  };
  const start = round.scheduledAt ? dayjs(round.scheduledAt) : dayjs().add(1, 'day').hour(11).minute(0);
  return <Modal open title={`Schedule ${round.name} round`} okText={round.scheduledAt ? 'Reschedule' : 'Schedule'} onOk={go} onCancel={onClose}>
    <Form form={form} layout="vertical" initialValues={{ scheduledAt: start.format('YYYY-MM-DDTHH:mm'), minutes: 45, mode: round.scheduledAt ? round.mode : round.name.match(/screen/i) ? 'phone' : 'in_person', interviewerId: round.interviewer?.id, location: round.location }}>
      <div className="wo-form-grid">
        <Form.Item name="scheduledAt" label="Date & time" rules={[{ required: true }]}><Input type="datetime-local" /></Form.Item>
        <Form.Item name="minutes" label="Length"><Segmented options={[{ value: 30, label: '30 m' }, { value: 45, label: '45 m' }, { value: 60, label: '1 h' }, { value: 90, label: '1½ h' }]} /></Form.Item>
      </div>
      <Form.Item name="interviewerId" label="Interviewer" rules={[{ required: true, message: 'Choose the interviewer' }]}>
        <Select showSearch optionFilterProp="label" placeholder="Who takes this round" options={((ch.data as any)?.users ?? []).map((u: any) => ({ value: u.id, label: u.name }))} /></Form.Item>
      <Form.Item name="mode" label="How"><Segmented block options={MODES} /></Form.Item>
      {mode !== 'video' && mode !== 'phone' && <Form.Item name="location" label="Place"><Input maxLength={200} placeholder={d.project || 'Head office, Indore'} /></Form.Item>}
      {mode === 'video' && <Alert type="info" showIcon icon={<VideoCameraOutlined />} message="A Jitsi video link is created and mailed to the candidate. The interviewer joins from the calendar." />}
    </Form>
  </Modal>;
}

function ResultModal({ d, round, onClose }: { d: any; round: any; onClose: () => void }) {
  const act = useAct(d.id), [form] = Form.useForm();
  const go = async () => { const v = await form.validateFields(); try { await act('round-result', { ...v, roundId: round.id }, 'Result recorded'); onClose(); } catch { /* shown */ } };
  return <Modal open title={`${round.name} round — result`} okText="Record" onOk={go} onCancel={onClose}>
    <Form form={form} layout="vertical" initialValues={{ result: round.result !== 'pending' ? round.result : 'selected', score: round.score, feedback: round.feedback }}>
      <Form.Item name="result" label="Result"><Segmented block options={[{ value: 'selected', label: 'Selected' }, { value: 'hold', label: 'On hold' }, { value: 'rejected', label: 'Not selected' }, { value: 'no_show', label: 'No show' }]} /></Form.Item>
      <Form.Item name="score" label="Score (0–10)"><InputNumber min={0} max={10} /></Form.Item>
      <Form.Item name="feedback" label="Feedback" rules={[{ required: true, message: 'Write the feedback' }]}><Input.TextArea rows={3} maxLength={2000} /></Form.Item>
    </Form>
  </Modal>;
}

/** Interview rounds: plan (Screening / Technical / HR / Management), schedule, record results. */
export function RoundsPanel({ d }: { d: any }) {
  const [plan, setPlan] = useState(false), [sched, setSched] = useState<any>(), [res, setRes] = useState<any>(), { message } = App.useApp();
  const canPlan = d.canManage && ['screening', 'interview'].includes(d.stage);
  return <Card className="card" size="small" title="Interview rounds" extra={canPlan && <Button size="small" icon={<PlusOutlined />} onClick={() => setPlan(true)}>Plan rounds</Button>}>
    {d.roundsDone && d.stage === 'interview' && <Alert className="mb-12" type="success" showIcon message="All rounds cleared — fill the offer terms (Edit / offer terms) and send the offer for approval." />}
    <Table rowKey="id" size="small" pagination={false} dataSource={d.rounds} scroll={{ x: 760 }}
      locale={{ emptyText: <Empty description={canPlan ? 'Plan the rounds — usually Screening, Technical and HR' : d.stage === 'applied' ? 'Shortlist the candidate to plan interviews' : 'No interviews'} /> }}
      columns={[{ title: '#', dataIndex: 'sequence', width: 40 }, { title: 'Round', dataIndex: 'name', render: (v: string, r: any) => <b>{v}{r.joinUrl && <Tooltip title="Open the video room"><a className="ml-6" href={r.joinUrl} target="_blank" rel="noreferrer"><VideoCameraOutlined /></a></Tooltip>}</b> },
        { title: 'When', render: (_: any, r: any) => r.scheduledAt ? <div className="vd-name"><span>{when(r.scheduledAt)}</span><small>{lbl(r.mode)}{r.location ? ` · ${r.location}` : ''}</small></div> : <Tag>Not scheduled</Tag> },
        { title: 'Interviewer', render: (_: any, r: any) => r.interviewer?.name ?? '—' },
        { title: 'Result', dataIndex: 'result', render: (v: string, r: any) => <Space size={4}><Tag color={v === 'selected' ? 'green' : v === 'rejected' || v === 'no_show' ? 'red' : v === 'hold' ? 'gold' : 'default'}>{v === 'rejected' ? 'Not selected' : lbl(v)}</Tag>{r.score != null && <small>{r.score}/10</small>}</Space> },
        { title: 'Feedback', dataIndex: 'feedback', ellipsis: true },
        { title: '', render: (_: any, r: any) => <Space size={4}>
          {r.canSchedule && <Button size="small" onClick={() => setSched(r)}>{r.scheduledAt ? 'Reschedule' : 'Schedule'}</Button>}
          {r.canRecord && <Button size="small" type={r.result === 'pending' ? 'primary' : 'default'} onClick={() => setRes(r)}>{r.result === 'pending' ? 'Result' : 'Revise'}</Button>}
          {r.joinUrl && <Tooltip title="Copy video link"><Button size="small" icon={<CopyOutlined />} onClick={() => { navigator.clipboard.writeText((r.shareUrl || r.joinUrl).split('#')[0]); message.success('Link copied'); }} /></Tooltip>}</Space> }]} />
    <PlanRounds d={d} open={plan} onClose={() => setPlan(false)} />
    {sched && <ScheduleRound d={d} round={sched} onClose={() => setSched(undefined)} />}
    {res && <ResultModal d={d} round={res} onClose={() => setRes(undefined)} />}
  </Card>;
}

function LetterModal({ d, kind, open, onClose }: { d: any; kind: 'offer' | 'joining'; open: boolean; onClose: () => void }) {
  const act = useAct(d.id), [tpl, setTpl] = useState<string>(), [text, setText] = useState(''), [date, setDate] = useState(''), [items, setItems] = useState<string[]>([]), [busy, setBusy] = useState(false);
  const tq = useQuery({ queryKey: ['letter-templates'], queryFn: () => api<any>('/letter-templates'), enabled: open });
  const list = (tq.data?.results ?? []).filter((t: any) => t.kind === kind && t.isActive);
  const { message } = App.useApp();
  useEffect(() => { if (!open) return; setTpl(undefined); setText(''); setDate(d.joiningDate || dayjs().add(15, 'day').format('YYYY-MM-DD'));
    setItems((d.bgvItems?.length ? d.bgvItems.map((i: any) => i.code) : (d.bgvChoices ?? []).filter((c: any) => c.required).map((c: any) => c.code))); }, [open, d]);
  useEffect(() => { if (!open) return; api<any>(`/candidates/${d.id}/letter-preview`, { method: 'POST', body: { kind, templateId: tpl, joiningDate: date } })
    .then(r => { setText(r.text); if (!tpl) setTpl(r.templateId); }).catch(e => message.error(errorText(e))); }, [open, tpl, kind, d.id, kind === 'joining' ? date : '']);
  const send = async () => {
    setBusy(true);
    try {
      const r = kind === 'offer' ? await act('send-offer', { expectedVersion: d.version, templateId: tpl, text })
        : await act('send-joining', { expectedVersion: d.version, templateId: tpl, text, joiningDate: date, items });
      if (r.mail?.sent) message.success(`Mailed to ${d.email}`);
      else Modal.info({ title: 'Saved — the mail was not sent', content: <><p>{d.email ? 'This address cannot be mailed from here (test address or mail server problem).' : 'The candidate has no email.'} Share this personal link yourself (WhatsApp / SMS):</p><Input.TextArea readOnly autoSize value={r.mail?.link} /></> });
      onClose();
    } catch { /* shown */ } finally { setBusy(false); }
  };
  const docs = (d.bgvChoices ?? []).filter((c: any) => c.kind === 'document'), checks = (d.bgvChoices ?? []).filter((c: any) => c.kind === 'check');
  return <Modal open={open} width={760} title={kind === 'offer' ? 'Send offer letter' : 'Send joining letter and ask for documents'} okText={<><MailOutlined /> Send to candidate</>} onOk={send} confirmLoading={busy} onCancel={onClose}
    okButtonProps={{ disabled: !text.trim() || (kind === 'joining' && (!date || !items.some(i => docs.some((x: any) => x.code === i)))) }}>
    <Space direction="vertical" className="full-width">
      {kind === 'offer' ? <Alert type="info" showIcon message="The candidate gets a personal link to read and accept the offer. It stays open for 7 days, then lapses on its own." />
        : <Alert type="info" showIcon message="The same link asks for the documents below. It works till the joining date. Joining is confirmed after you verify them." />}
      <div className="wo-form-grid">
        <div><small className="muted">Template</small><Select className="full-width" value={tpl} onChange={setTpl} loading={tq.isLoading} options={list.map((t: any) => ({ value: t.id, label: t.name + (t.department || t.designation ? ` (${[lbl(t.department), t.designation].filter(Boolean).join(', ')})` : '') }))} /></div>
        {kind === 'joining' && <div><small className="muted">Joining date</small><Input type="date" value={date} min={dayjs().format('YYYY-MM-DD')} onChange={e => setDate(e.target.value)} /></div>}
      </div>
      {kind === 'joining' && <div className="hr-bgv-pick">
        <small className="muted">Documents the candidate uploads</small>
        <Checkbox.Group value={items} onChange={v => setItems(x => [...x.filter(i => !docs.some((c: any) => c.code === i)), ...(v as string[])])} options={docs.map((c: any) => ({ value: c.code, label: c.label + (c.required ? '' : ' (optional)') }))} />
        <small className="muted">Checks HR records</small>
        <Checkbox.Group value={items} onChange={v => setItems(x => [...x.filter(i => !checks.some((c: any) => c.code === i)), ...(v as string[])])} options={checks.map((c: any) => ({ value: c.code, label: c.label }))} />
      </div>}
      <small className="muted">Letter (you can edit it before sending)</small>
      <Input.TextArea value={text} onChange={e => setText(e.target.value)} autoSize={{ minRows: 10, maxRows: 18 }} maxLength={20000} />
    </Space>
  </Modal>;
}

/** Offer letter + joining letter: what was sent, when, and the candidate's answer. */
export function LettersPanel({ d }: { d: any }) {
  const [open, setOpen] = useState<'offer' | 'joining'>(), { message } = App.useApp();
  if (!d.canManage) return null;
  const daysLeft = d.offerExpiresAt ? Math.ceil(dayjs(d.offerExpiresAt).diff(dayjs(), 'hour') / 24) : 0;
  const copy = () => { navigator.clipboard.writeText(d.portalLink); message.success('Candidate link copied'); };
  return <Card className="card" size="small" title="Offer and joining" extra={d.portalLink && <Button size="small" icon={<CopyOutlined />} onClick={copy}>Candidate link</Button>}>
    <div className="hr-letters">
      <div className="hr-letter-row">
        <div><b>Offer letter</b>{d.offerSentAt ? <small>Sent {when(d.offerSentAt)}</small> : <small>{d.status === 'approved' && d.stage === 'offer' ? 'Approved — ready to send' : 'Sent after the offer is approved'}</small>}</div>
        <div>{d.offerAnsweredAt ? (d.offerSignedName ? <Tag color="green">Accepted {when(d.offerAnsweredAt)} · signed “{d.offerSignedName}”</Tag> : <Tag color="red">Declined {when(d.offerAnsweredAt)}</Tag>)
          : d.offerSentAt && d.stage === 'offer' ? <Tag color={daysLeft <= 2 ? 'red' : 'gold'}>Waiting · {daysLeft > 0 ? `${daysLeft} day${daysLeft > 1 ? 's' : ''} left` : 'lapses now'}</Tag>
          : d.stage === 'withdrawn' && d.offerSentAt ? <Tag color="red">{d.rejectedReason}</Tag> : null}</div>
        {d.canSendOffer && <Button type={d.offerSentAt ? 'default' : 'primary'} icon={<MailOutlined />} onClick={() => setOpen('offer')}>{d.offerSentAt ? 'Send again (new 7 days)' : 'Send offer letter'}</Button>}
      </div>
      <div className="hr-letter-row">
        <div><b>Joining letter + documents</b>{d.joiningSentAt ? <small>Sent {when(d.joiningSentAt)} · joining {dayjs(d.joiningDate).format('DD MMM YYYY')} · link open till {dayjs(d.bgvUntil).format('DD MMM')}</small> : <small>After the candidate accepts</small>}</div>
        <div>{d.bgvStatus && <Tag color={d.bgvStatus === 'cleared' ? 'green' : d.bgvStatus === 'failed' ? 'red' : d.bgvStatus === 'submitted' ? 'blue' : 'gold'}>
          {{ pending: 'Waiting for documents', submitted: 'Documents uploaded — review', cleared: `Joining confirmed ${d.confirmedAt ? dayjs(d.confirmedAt).format('DD MMM') : ''}`, failed: 'Verification failed' }[d.bgvStatus as string]}</Tag>}</div>
        {d.canSendJoining && <Button type={d.joiningSentAt ? 'default' : 'primary'} icon={<MailOutlined />} onClick={() => setOpen('joining')}>{d.joiningSentAt ? 'Change / send again' : 'Send joining letter'}</Button>}
      </div>
    </div>
    {open && <LetterModal d={d} kind={open} open onClose={() => setOpen(undefined)} />}
  </Card>;
}

/** Background verification: documents uploaded by the candidate and checks recorded by HR, then clear or fail. */
export function BgvPanel({ d }: { d: any }) {
  const act = useAct(d.id), { message, modal } = App.useApp(), [note, setNote] = useState('');
  const items = d.bgvItems ?? [];
  const pendingReq = items.filter((i: any) => i.required && i.status !== 'verified');
  const review = (i: any, status: string) => {
    if (status === 'verified') { act('bgv-review', { itemId: i.id, status }, 'Verified').catch(() => {}); return; }
    let reason = '';
    modal.confirm({ title: i.kind === 'document' ? `Send back: ${i.label}` : `Failed: ${i.label}`, okText: i.kind === 'document' ? 'Send back' : 'Mark failed', okButtonProps: { danger: true },
      content: <Input.TextArea autoFocus rows={3} placeholder={i.kind === 'document' ? 'What is wrong — the candidate sees this' : 'What was found'} onChange={e => { reason = e.target.value; }} />,
      onOk: () => act('bgv-review', { itemId: i.id, status: 'rejected', note: reason }, i.kind === 'document' ? 'Sent back — candidate mailed' : 'Recorded') });
  };
  const download = async (i: any) => {
    try { const b = await api<Blob>(`/files/${i.file.id}/download`, { responseType: 'blob' }); const u = URL.createObjectURL(b); window.open(u, '_blank'); setTimeout(() => URL.revokeObjectURL(u), 60000); }
    catch (e) { message.error(errorText(e)); }
  };
  const decide = (result: 'cleared' | 'failed') => modal.confirm({
    title: result === 'cleared' ? 'Clear verification and confirm joining?' : 'Verification failed — withdraw the offer?',
    content: result === 'cleared' ? 'The candidate gets the joining confirmation mail with the reporting place, leave entitlement and holiday list.' :
      <Input.TextArea autoFocus rows={3} placeholder="Reason (kept in the record; the candidate gets a polite mail)" onChange={e => setNote(e.target.value)} />,
    okText: result === 'cleared' ? 'Confirm joining' : 'Withdraw offer', okButtonProps: { danger: result === 'failed' },
    onOk: () => act('bgv-decision', { result, note: result === 'failed' ? note : '' }, result === 'cleared' ? 'Joining confirmed — candidate mailed' : 'Offer withdrawn'),
  });
  if (!items.length) return <Card className="card" size="small"><Empty description="Documents are asked for with the joining letter" /></Card>;
  return <Card className="card" size="small" title="Background verification" extra={d.canDecideBgv && <Space>
    <Button danger onClick={() => decide('failed')}>Failed</Button>
    <Tooltip title={pendingReq.length ? `Still to verify: ${pendingReq.map((i: any) => i.label).join(', ')}` : ''}><Button type="primary" disabled={pendingReq.length > 0} onClick={() => decide('cleared')}>Cleared — confirm joining</Button></Tooltip></Space>}>
    <Table rowKey="id" size="small" pagination={false} dataSource={items} scroll={{ x: 720 }}
      columns={[{ title: 'Item', render: (_: any, i: any) => <div className="vd-name"><b>{i.label}</b><small>{i.kind === 'check' ? 'HR check' : 'Candidate uploads'}{i.required ? ' · required' : ' · optional'}</small></div> },
        { title: 'Status', render: (_: any, i: any) => <div className="vd-name"><span><Tag color={DOC[i.status]?.[0]}>{i.kind === 'check' && i.status === 'pending' ? 'To check' : i.kind === 'check' && i.status === 'rejected' ? 'Failed' : DOC[i.status]?.[1]}</Tag></span>{i.note && <small>{i.note}</small>}</div> },
        { title: 'File', render: (_: any, i: any) => i.file ? <Button size="small" type="link" icon={<DownloadOutlined />} onClick={() => download(i)}>View</Button> : '—' },
        { title: 'Checked', render: (_: any, i: any) => i.reviewedAt ? <small>{i.reviewedBy?.name} · {dayjs(i.reviewedAt).format('DD MMM')}</small> : '—' },
        { title: '', render: (_: any, i: any) => d.canDecideBgv && i.status !== 'verified' && (i.kind === 'check' || i.file) && <Space size={4}>
          <Button size="small" type="primary" ghost onClick={() => review(i, 'verified')}>{i.kind === 'check' ? 'Passed' : 'Verify'}</Button>
          {i.status !== 'rejected' && <Button size="small" danger onClick={() => review(i, 'rejected')}>{i.kind === 'check' ? 'Failed' : 'Send back'}</Button>}</Space> }]} />
  </Card>;
}

/** Vacancy: what the website resume screening looks for. */
export function ScreeningCard({ v }: { v: any }) {
  const qc = useQueryClient(), { message } = App.useApp(), [edit, setEdit] = useState(false), [form] = Form.useForm(), [busy, setBusy] = useState(false);
  const save = async () => {
    const x = await form.validateFields(); setBusy(true);
    try { const r = await api<any>(`/vacancies/${v.id}/screening`, { method: 'POST', body: { expectedVersion: v.version, ...x, matchMin: x.auto ? x.matchMin : 0 } });
      qc.setQueryData(['vacancy', v.id], (o: any) => ({ ...o, ...r })); const n = await api<any>(`/vacancies/${v.id}/rescore`, { method: 'POST', body: {} });
      message.success(`Saved · ${n.rescored} waiting candidate${n.rescored === 1 ? '' : 's'} checked again`); qc.invalidateQueries({ queryKey: ['vacancy', v.id] }); setEdit(false); }
    catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  return <Card className="card" size="small" title="Resume screening" extra={v.canTuneScreening && <Button size="small" icon={<EditOutlined />} onClick={() => { form.setFieldsValue({ skills: v.skills, matchMin: v.matchMin || 60, auto: v.matchMin > 0, roundPlan: v.roundPlan?.length ? v.roundPlan : ['Screening', 'Technical', 'HR'] }); setEdit(true); }}>Change</Button>}>
    <div className="hr-screen">
      <div><small>Skills looked for</small><span>{v.skills ? v.skills.split(',').map((s: string) => <Tag key={s}>{s.trim()}</Tag>) : <i className="muted">Not set — only experience and qualification are compared</i>}</span></div>
      <div><small>Website resumes</small><span>{v.matchMin ? <>Below <b>{v.matchMin}%</b> rejected with a polite mail · at or above shortlisted with a mail</> : 'HR decides each one (no automatic shortlist)'}</span></div>
      <div><small>Interview rounds</small><span>{(v.roundPlan?.length ? v.roundPlan : ['Screening', 'Technical', 'HR']).join(' → ')}</span></div>
    </div>
    <Modal open={edit} title="Resume screening" okText="Save" onOk={save} confirmLoading={busy} onCancel={() => setEdit(false)}>
      <Form form={form} layout="vertical">
        <Form.Item name="skills" label="Required skills (comma separated)"><Input.TextArea rows={2} maxLength={500} placeholder="PSC girders, segment launching, MIDAS, AutoCAD" /></Form.Item>
        <Form.Item name="auto" label="Decide website resumes automatically" valuePropName="checked"><Switch /></Form.Item>
        <Form.Item noStyle shouldUpdate>{() => form.getFieldValue('auto') && <Form.Item name="matchMin" label="Minimum match %" extra="Below this: rejected and mailed. At or above: shortlisted and mailed. Scanned resumes without text are left for you.">
          <InputNumber min={10} max={100} addonAfter="%" /></Form.Item>}</Form.Item>
        <Form.Item name="roundPlan" label="Interview rounds"><Select mode="tags" options={['Screening', 'Technical', 'HR', 'Management'].map(x => ({ value: x, label: x }))} /></Form.Item>
      </Form>
    </Modal>
  </Card>;
}

/** HR: offer and joining letter templates (most specific one is picked: designation, then department, then any). */
export function LetterTemplates() {
  const qc = useQueryClient(), { message } = App.useApp(), q = useQuery({ queryKey: ['letter-templates'], queryFn: () => api<any>('/letter-templates') });
  const [cur, setCur] = useState<any>(), [form] = Form.useForm(), [busy, setBusy] = useState(false);
  const rows = q.data?.results ?? [], ph = q.data?.placeholders ?? [];
  const open = (t?: any) => { setCur(t ?? {}); form.setFieldsValue(t ?? { kind: 'offer', department: '', designation: '', name: '', body: '', isActive: true }); };
  const save = async () => {
    const v = await form.validateFields(); setBusy(true);
    try { await api(cur.id ? `/letter-templates/${cur.id}` : '/letter-templates', { method: cur.id ? 'PATCH' : 'POST', body: { ...v, expectedVersion: cur.version } });
      qc.invalidateQueries({ queryKey: ['letter-templates'] }); message.success('Template saved'); setCur(undefined); }
    catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  const insert = (p: string) => form.setFieldValue('body', `${form.getFieldValue('body') || ''}{${p}}`);
  const groups = useMemo(() => ['offer', 'joining'].map(k => [k, rows.filter((t: any) => t.kind === k)] as const), [rows]);
  return <Space direction="vertical" className="full-width">
    <div className="hr-tpl-head"><span className="muted">The right template is picked for each candidate: one for the designation first, then the department, then the general one. You can still edit the letter before sending.</span>
      <Button type="primary" icon={<PlusOutlined />} onClick={() => open()}>New template</Button></div>
    {groups.map(([k, list]) => <Card key={k} className="card" size="small" title={k === 'offer' ? 'Offer letters' : 'Joining letters'}>
      <div className="hr-tpls">{list.map((t: any) => <button key={t.id} className={`hr-tpl ${t.isActive ? '' : 'off'}`} onClick={() => open(t)}>
        <b>{t.name}</b><small>{[t.department ? lbl(t.department) : 'Any department', t.designation || 'any designation'].join(' · ')}{t.isActive ? '' : ' · off'}</small>
        <p>{t.body.slice(0, 160)}…</p></button>)}</div></Card>)}
    <Modal open={!!cur} width={780} title={cur?.id ? `Edit: ${cur.name}` : 'New letter template'} okText="Save" onOk={save} confirmLoading={busy} onCancel={() => setCur(undefined)}>
      <Form form={form} layout="vertical">
        <div className="wo-form-grid">
          <Form.Item name="name" label="Name" rules={[{ required: true }]}><Input maxLength={120} placeholder="Site engineering staff" /></Form.Item>
          <Form.Item name="kind" label="Letter"><Segmented block options={[{ value: 'offer', label: 'Offer' }, { value: 'joining', label: 'Joining' }]} /></Form.Item>
          <Form.Item name="department" label="Department"><Select options={[{ value: '', label: 'Any department' }, ...(q.data?.departments ?? []).map((x: string) => ({ value: x, label: lbl(x) }))]} /></Form.Item>
          <Form.Item name="designation" label="Designation contains (optional)"><Input maxLength={120} placeholder="Surveyor" /></Form.Item>
        </div>
        <div className="hr-ph"><small className="muted">Insert:</small>{ph.map((p: string) => <Tag key={p} className="clickable" onClick={() => insert(p)}>{`{${p}}`}</Tag>)}</div>
        <Form.Item name="body" rules={[{ required: true, min: 40, message: 'Write the letter' }]}><Input.TextArea autoSize={{ minRows: 12, maxRows: 22 }} maxLength={20000} /></Form.Item>
        <Form.Item name="isActive" label="In use" valuePropName="checked"><Switch /></Form.Item>
      </Form>
    </Modal>
  </Space>;
}
