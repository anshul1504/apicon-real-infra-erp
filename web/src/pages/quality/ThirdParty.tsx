import { useEffect, useMemo, useState } from 'react';
import { Alert, App, Button, Card, Checkbox, DatePicker, Form, Input, Modal, Segmented, Space, Tag } from 'antd';
import { PrinterOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Table } from '../../components/DataTable';
import PageHeader from '../../components/PageHeader';
import DocSteps from '../../components/DocSteps';
import RecordAttachments from '../../components/RecordAttachments';
import { api, errorText, newKey } from '../../lib/api';
import { useCtx } from '../../lib/context';

/** Third-party inspection (TPI): pick materials, tests, print the request letter, upload the agency report → QC. */
const BASE = '/procurement/third-party-inspection';
const QC = '/procurement/quality-check';

export const TEST_SETS: Record<string, string[]> = {
  'Steel / TMT bar': ['Tensile strength', 'Yield strength (0.2% proof)', 'Elongation %', 'Bend & rebend test', 'Chemical composition (C, S, P, CE)', 'Unit weight per metre', 'Dimensions & rib geometry'],
  'Structural steel / plate': ['Tensile & yield strength', 'Elongation %', 'Impact (Charpy V-notch)', 'Chemical composition', 'Thickness & dimensions', 'Ultrasonic test (UT) for laminations'],
  'Pipe / RHS / SHS': ['Dimensions & wall thickness', 'Weight per metre', 'Tensile strength', 'Flattening test', 'Chemical composition', 'Galvanising coating thickness'],
  'Cement': ['Fineness', 'Standard consistency', 'Initial & final setting time', 'Soundness (Le Chatelier)', 'Compressive strength 3 / 7 / 28 days'],
  'Aggregate / sand': ['Sieve analysis / gradation', 'Specific gravity & water absorption', 'Aggregate impact value', 'Crushing value', 'Flakiness & elongation index', 'Silt / clay content'],
  'Bearings / expansion joints': ['Dimensions & tolerances', 'Load / compression test', 'Shear modulus (elastomeric)', 'Hardness', 'Material certificate verification'],
  'Cables / strands (PSC)': ['Breaking load', '0.2% proof load', 'Elongation at max load', 'Relaxation test', 'Dimensions & mass per metre'],
  'General': ['Visual inspection', 'Dimensional check', 'Quantity verification', 'Marking & identification', 'MTC verification'],
};

function guessSet(m: any[]): string {
  const t = m.map(x => `${x.item} ${x.category}`).join(' ').toLowerCase();
  if (/tmt|rebar|fe ?5|shaft/.test(t)) return 'Steel / TMT bar';
  if (/rhs|shs|pipe|tube/.test(t)) return 'Pipe / RHS / SHS';
  if (/plate|beam|channel|angle|structural|girder/.test(t)) return 'Structural steel / plate';
  if (/cement|opc|ppc/.test(t)) return 'Cement';
  if (/aggregate|sand|metal|gitti/.test(t)) return 'Aggregate / sand';
  if (/bearing|expansion/.test(t)) return 'Bearings / expansion joints';
  if (/strand|cable|hts/.test(t)) return 'Cables / strands (PSC)';
  return 'General';
}

export const letterText = (po: any, mats: any[], place: string) =>
  `Dear Sir / Madam,

We request you to kindly carry out third-party inspection and testing of the materials listed below${po ? `, supplied by ${po.vendor} against our Purchase Order ${po.documentNo}` : ''}, for use on our bridge work.

Samples will be drawn in presence of your representative${place ? ` at ${place}` : ''} as per the relevant IS / IRC / MoRTH specification. Please test the samples for the parameters listed and issue your test report with results, the applicable specification limits and a clear pass / fail remark for each parameter.

Kindly quote our reference number on your report and invoice. The report may be sent to the undersigned.

Thanking you,`;

export function TpiList() {
  const { project } = useCtx();
  const q = useQuery({ queryKey: ['tpi-list', project?.id], queryFn: () => api('/third-party-inspections' + (project ? `?project=${project.id}` : '')) });
  return <><PageHeader title="Third-party inspection" sub="Agency inspection requests, letters and reports" />
    {q.isError && <Alert type="error" message={errorText(q.error)} />}
    <Card className="card"><Table rowKey="id" loading={q.isLoading} dataSource={q.data?.items} scroll={{ x: 800 }} pagination={{ defaultPageSize: 20, hideOnSinglePage: true }} columns={[
      { title: 'Request', render: (_, x: any) => <Link to={`${BASE}/${x.id}`}>{x.documentNo}</Link> },
      { title: 'Agency', dataIndex: 'agencyName' }, { title: 'PO', dataIndex: 'poNo' },
      { title: 'Materials', render: (_, x: any) => x.materials.map((m: any) => m.item).join(', ') },
      { title: 'Status', render: (_, x: any) => <Tag color={x.status === 'closed' ? 'green' : x.status === 'sent' ? 'blue' : 'default'}>{x.status}</Tag> },
      { title: 'Result', render: (_, x: any) => x.result ? <Tag color={x.result === 'pass' ? 'green' : x.result === 'fail' ? 'red' : 'orange'}>{x.result.toUpperCase()}</Tag> : '—' }]} /></Card></>;
}

function TestPicker({ value = [], onChange, preset }: { value?: string[]; onChange?: (v: string[]) => void; preset: string }) {
  const [set, setSet] = useState(preset); const [custom, setCustom] = useState('');
  useEffect(() => setSet(preset), [preset]);
  const extra = value.filter(t => !TEST_SETS[set].includes(t));
  return <div className="tpi-tests">
    <Segmented size="small" options={Object.keys(TEST_SETS)} value={set} onChange={v => setSet(String(v))} />
    <Checkbox.Group value={value} onChange={v => onChange?.(v as string[])} options={[...TEST_SETS[set], ...extra]} />
    <Space.Compact style={{ maxWidth: 420 }}><Input placeholder="Add another test" value={custom} onChange={e => setCustom(e.target.value)} onPressEnter={e => { e.preventDefault(); if (custom.trim()) { onChange?.([...value, custom.trim()]); setCustom(''); } }} />
      <Button onClick={() => { if (custom.trim()) { onChange?.([...value, custom.trim()]); setCustom(''); } }}>Add</Button></Space.Compact>
  </div>;
}

export function TpiForm() {
  const [sp] = useSearchParams(); const nav = useNavigate(); const { message } = App.useApp(); const [form] = Form.useForm(); const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  const qcId = sp.get('qc'); const { project } = useCtx();
  const q = useQuery({ queryKey: ['tpi-cand', qcId, project?.id], queryFn: () => api(`/third-party-inspections/candidates?${qcId ? `qc=${qcId}` : `project=${project?.id ?? ''}`}`) });
  const d = q.data; const sel: string[] = Form.useWatch('inspectionIds', form) ?? [];
  const mats = useMemo(() => (d?.items ?? []).filter((x: any) => sel.includes(x.id)), [d, sel]);
  useEffect(() => {
    if (!d) return;
    const start = d.start ? [d.start] : [];
    const samePo = d.po ? d.items.filter((x: any) => x.poNo === d.po.documentNo).map((x: any) => x.id) : start;
    const ids = Array.from(new Set([...start, ...samePo]));
    const m = d.items.filter((x: any) => ids.includes(x.id));
    form.setFieldsValue({ inspectionIds: ids, tests: TEST_SETS[guessSet(m)].slice(0, 5), agencyName: d.lastAgency?.agency_name, agencyAddress: d.lastAgency?.agency_address, agencyContact: d.lastAgency?.agency_contact,
      subject: `Request for third-party inspection & testing of material${d.po ? ` — PO ${d.po.documentNo}` : ''}`, letterBody: letterText(d.po, m, '') });
  }, [d, form]);
  if (q.isError) return <Alert type="error" message={errorText(q.error)} />;
  return <Space direction="vertical" size="middle" style={{ width: '100%' }}>
    <PageHeader title="Submit for third-party inspection" sub={d?.po ? `${d.po.documentNo} · ${d.po.vendor}` : undefined} crumbs={[{ label: 'Third-party inspection', to: BASE }, { label: 'New' }]} />
    {d?.po?.labTestRequired && <Alert type="info" showIcon message="This PO requires third-party lab test" />}
    {error && <Alert type="error" message={error} closable onClose={() => setError('')} />}
    <Form form={form} layout="vertical" onFinish={async v => {
      setBusy(true); try { const r = await api('/third-party-inspections', { method: 'POST', idempotencyKey: newKey(), body: v }); message.success(`${r.documentNo} created`); nav(`${BASE}/${r.id}`); } catch (e) { setError(errorText(e)); } finally { setBusy(false); }
    }}>
      <Card className="card" title="Materials to inspect" loading={q.isLoading}>
        <Form.Item name="inspectionIds" rules={[{ required: true, message: 'Select at least one material' }]} noStyle>
          <Checkbox.Group className="tpi-mats">{(d?.items ?? []).map((x: any) => <Checkbox key={x.id} value={x.id}><b>{x.item}</b> <span className="muted">{[x.spec, `${x.qty} ${x.uom}`, x.grnNo, x.heat && `heat ${x.heat}`].filter(Boolean).join(' · ')}</span></Checkbox>)}</Checkbox.Group>
        </Form.Item>
        {d && !d.items.length && <Alert type="info" message="No pending QC to send" />}
      </Card>
      <Card className="card" title="Tests required"><Form.Item name="tests" rules={[{ required: true, message: 'Select the tests' }]}><TestPicker preset={guessSet(mats)} /></Form.Item></Card>
      <Card className="card" title="Inspection agency">
        <div className="form-grid">
          <Form.Item name="agencyName" label="Agency / lab" rules={[{ required: true }]}><Input placeholder="e.g. NABL lab / RITES / IIT" /></Form.Item>
          <Form.Item name="agencyContact" label="Contact (person, phone, email)"><Input /></Form.Item>
          <Form.Item name="place" label="Place of inspection / sampling"><Input placeholder="Site store / vendor works" /></Form.Item>
        </div>
        <Form.Item name="agencyAddress" label="Address"><Input.TextArea autoSize={{ minRows: 2 }} /></Form.Item>
      </Card>
      <Card className="card" title="Letter (editable)">
        <Form.Item name="subject" label="Subject"><Input /></Form.Item>
        <Form.Item name="letterBody" label="Body"><Input.TextArea autoSize={{ minRows: 8 }} /></Form.Item>
        <Button size="small" onClick={() => form.setFieldValue('letterBody', letterText(d?.po, mats, form.getFieldValue('place') || ''))}>Reset to standard letter</Button>
      </Card>
      <Button type="primary" htmlType="submit" loading={busy} disabled={!sel.length}>Create request</Button>
    </Form>
  </Space>;
}

export function TpiDetail() {
  const { id } = useParams(); const qc = useQueryClient(); const { message } = App.useApp(); const [form] = Form.useForm(); const [res] = Form.useForm();
  const [error, setError] = useState(''); const [busy, setBusy] = useState(false); const [open, setOpen] = useState(false); const [edit, setEdit] = useState(false);
  const q = useQuery({ queryKey: ['tpi', id], queryFn: () => api(`/third-party-inspections/${id}`) }); const d = q.data;
  const call = async (fn: () => Promise<any>, ok: string) => { setBusy(true); try { await fn(); message.success(ok); qc.invalidateQueries(); return true; } catch (e) { setError(errorText(e)); return false; } finally { setBusy(false); } };
  if (q.isError) return <Alert type="error" message={errorText(q.error)} />; if (!d) return <Card loading />;
  const can = d.permissions.edit;
  return <Space direction="vertical" size="middle" style={{ width: '100%' }}>
    <PageHeader title={<>{d.documentNo} <Tag>{d.status}</Tag>{d.result && <Tag color={d.result === 'pass' ? 'green' : d.result === 'fail' ? 'red' : 'orange'}>{d.result.toUpperCase()}</Tag>}</>} sub={[d.agencyName, d.poNo, d.vendor].filter(Boolean).join(' · ')}
      crumbs={[{ label: 'Third-party inspection', to: BASE }, { label: d.documentNo }]}
      actions={<Space wrap>
        <Button icon={<PrinterOutlined />} onClick={() => window.open(`/print/tpi/${d.id}`, '_blank')}>Print letter</Button>
        {can && <Button onClick={() => { form.setFieldsValue(d); setEdit(true); }}>Edit letter</Button>}
        {can && d.status === 'draft' && <Button type="primary" loading={busy} onClick={() => call(() => api(`/third-party-inspections/${id}/send`, { method: 'POST', body: { expectedVersion: d.version } }), 'Marked as sent to agency')}>Mark sent to agency</Button>}
        {can && <Button type={d.status === 'sent' ? 'primary' : 'default'} onClick={() => { res.setFieldsValue({ result: 'pass', reportDate: dayjs() }); setOpen(true); }}>Record report</Button>}
      </Space>} />
    <Card className="card doc-top"><DocSteps steps={[{ key: 'draft', label: 'Request & letter' }, { key: 'sent', label: 'With agency' }, { key: 'closed', label: 'Report received' }]} status={d.status} /></Card>
    {error && <Alert type="error" message={error} closable onClose={() => setError('')} />}
    {d.status === 'closed' && <Alert type={d.result === 'pass' ? 'success' : 'warning'} showIcon message={`Report ${d.reportNo} dated ${dayjs(d.reportDate).format('DD MMM YYYY')}: ${d.result.toUpperCase()}`} description={<>Linked QC updated with the report. Complete disposition on each QC: {d.materials.map((m: any) => <Link key={m.id} to={`${QC}/${m.id}`} style={{ marginRight: 8 }}>{m.documentNo}</Link>)}{d.remarks && <p>{d.remarks}</p>}</>} />}
    <Card className="card" title="Materials"><Table rowKey="id" pagination={false} dataSource={d.materials} scroll={{ x: 700 }} columns={[
      { title: 'QC', render: (_, m: any) => <Link to={`${QC}/${m.id}`}>{m.documentNo}</Link> }, { title: 'Material', render: (_, m: any) => <>{m.item}<div className="muted">{m.spec}</div></> },
      { title: 'Qty', render: (_, m: any) => `${m.qty} ${m.uom}` }, { title: 'GRN', dataIndex: 'grnNo' }, { title: 'Heat / batch', render: (_, m: any) => [m.heat, m.batch].filter(Boolean).join(' / ') || '—' }]} /></Card>
    <Card className="card" title="Tests"><Space wrap>{d.tests.map((t: string) => <Tag key={t}>{t}</Tag>)}</Space></Card>
    <RecordAttachments record={d.id} entity={d.entityId} ownerType="procurement.thirdpartyinspection" editable={can} quickButtons={[{ label: 'Agency test report', type: 'lab_report' }, { label: 'Inspection report', type: 'inspection_report' }, { label: 'Sample photo', type: 'material_photo', accept: 'image/*' }]} basePath={`${BASE}/${d.id}`} backLabel="Back to request" title="Agency report & evidence" />
    <Modal open={edit} title="Edit request" width={760} okText="Save" confirmLoading={busy} onCancel={() => setEdit(false)} onOk={() => form.submit()}>
      <Form form={form} layout="vertical" onFinish={async v => { if (await call(() => api(`/third-party-inspections/${id}`, { method: 'PATCH', body: { ...v, expectedVersion: d.version } }), 'Saved')) setEdit(false); }}>
        <div className="form-grid"><Form.Item name="agencyName" label="Agency / lab"><Input /></Form.Item><Form.Item name="agencyContact" label="Contact"><Input /></Form.Item><Form.Item name="place" label="Place"><Input /></Form.Item></div>
        <Form.Item name="agencyAddress" label="Address"><Input.TextArea autoSize={{ minRows: 2 }} /></Form.Item>
        <Form.Item name="tests" label="Tests"><TestPicker preset={guessSet(d.materials)} /></Form.Item>
        <Form.Item name="subject" label="Subject"><Input /></Form.Item>
        <Form.Item name="letterBody" label="Body"><Input.TextArea autoSize={{ minRows: 8 }} /></Form.Item>
      </Form>
    </Modal>
    <Modal open={open} title="Record third-party report" okText="Save report" confirmLoading={busy} onCancel={() => setOpen(false)} onOk={() => res.submit()}>
      {!d.reportFiles && <Alert type="warning" showIcon message="Upload the agency report above first" style={{ marginBottom: 12 }} />}
      <Form form={res} layout="vertical" onFinish={async v => { if (await call(() => api(`/third-party-inspections/${id}/result`, { method: 'POST', body: { ...v, reportDate: v.reportDate.format('YYYY-MM-DD'), expectedVersion: d.version } }), 'Report recorded; QC updated')) setOpen(false); }}>
        <Form.Item name="result" label="Result" rules={[{ required: true }]}><Segmented options={[{ label: 'Pass', value: 'pass' }, { label: 'Partial', value: 'partial' }, { label: 'Fail', value: 'fail' }]} /></Form.Item>
        <div className="form-grid"><Form.Item name="reportNo" label="Report no." rules={[{ required: true }]}><Input /></Form.Item><Form.Item name="reportDate" label="Report date" rules={[{ required: true }]}><DatePicker format="DD MMM YYYY" style={{ width: '100%' }} /></Form.Item></div>
        <Form.Item name="remarks" label="Remarks"><Input.TextArea autoSize={{ minRows: 2 }} /></Form.Item>
      </Form>
    </Modal>
  </Space>;
}
