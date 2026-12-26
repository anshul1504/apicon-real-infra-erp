/** ⭐ POL-01 Insurance & policies — every company policy (EC, mediclaim, accident, gratuity, fire, marine, CAR, liability, vehicles)
 *  with the policy copy attached, days left, renewal chain and role-wise add / edit / renew / cancel. */
import { useEffect, useState } from "react";
import dayjs from "dayjs";
import { Alert, App, Button, Card, DatePicker, Descriptions, Drawer, Empty, Form, Input, InputNumber, Modal, Popconfirm, Radio, Select, Space, Tag, Timeline } from "antd";
import { DeleteOutlined, DownloadOutlined, EditOutlined, PlusOutlined, StopOutlined, SyncOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { Table, type BulkAction } from "../../components/DataTable";
import { api, errorText, newKey } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import RegisterOverview, { RegisterToolbar } from "../../components/RegisterOverview";
import RecordAttachments from "../../components/RecordAttachments";
import { downloadCsv } from "../contracts/WorkOrders";

const A = "/company-policies";
const STATE: Record<string, [string, string]> = { valid: ["green", "Valid"], due: ["orange", "Due ≤ 30 days"], expired: ["red", "Expired"], renewed: ["default", "Renewed"], cancelled: ["default", "Cancelled"] };
const inr = (v?: string | null) => v == null ? "—" : `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const day = (v?: string | null) => v ? dayjs(v).format("DD-MM-YYYY") : "—";
const left = (x: any) => x.daysLeft == null ? <span className="muted">No expiry</span>
  : <Tag color={STATE[x.state]?.[0]}>{x.state === "renewed" || x.state === "cancelled" ? STATE[x.state][1] : x.daysLeft < 0 ? `Expired ${-x.daysLeft} d ago` : `${x.daysLeft} days left`}</Tag>;

function PolicyForm({ open, policy, renew, meta, onClose, onSaved }: { open: boolean; policy?: any; renew?: boolean; meta: any; onClose: () => void; onSaved: (x: any) => void }) {
  const [form] = Form.useForm(), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const save = async (v: any) => {
    setBusy(true); setErr("");
    const d = (x: any) => x ? x.format("YYYY-MM-DD") : null;
    const body = { ...v, startDate: d(v.startDate), endDate: d(v.endDate) };
    try {
      const r = renew ? await api<any>(`${A}/${policy.id}/renew`, { method: "POST", body: { ...body, expectedVersion: policy.version } })
        : policy ? await api<any>(`${A}/${policy.id}`, { method: "PATCH", body: { ...body, expectedVersion: policy.version } })
        : await api<any>(A, { method: "POST", body, idempotencyKey: newKey() });
      onSaved(r);
    } catch (e: any) {
      setErr(errorText(e));
      const fe = e?.body?.fieldErrors ?? e?.fieldErrors; if (fe) form.setFields(Object.entries(fe).map(([name, errors]: any) => ({ name, errors: Array.isArray(errors) ? errors : [String(errors)] })));
    } finally { setBusy(false); }
  };
  const p = policy;
  const init = renew ? { policyNo: p.policyNo, insurer: p.insurer, startDate: p.endDate ? dayjs(p.endDate).add(1, "day") : dayjs(), endDate: p.endDate ? dayjs(p.endDate).add(1, "year") : undefined,
      sumInsured: p.sumInsured != null ? Number(p.sumInsured) : undefined }
    : p ? { kind: p.kind, title: p.title, policyNo: p.policyNo, insurer: p.insurer, agentName: p.agentName, agentPhone: p.agentPhone, covered: p.covered, projectId: p.projectId ?? undefined,
      startDate: p.startDate ? dayjs(p.startDate) : undefined, endDate: p.endDate ? dayjs(p.endDate) : undefined, premium: p.premium != null ? Number(p.premium) : undefined,
      sumInsured: p.sumInsured != null ? Number(p.sumInsured) : undefined, remarks: p.remarks }
    : { kind: meta?.onlyKinds?.[0] ?? "motor", entityId: meta?.entities?.[0]?.value, startDate: dayjs(), endDate: dayjs().add(1, "year").subtract(1, "day") };
  return <Modal open={open} title={renew ? `Renew · ${p.title}` : p ? `Edit · ${p.title}` : "Add policy"} onCancel={onClose} onOk={() => form.submit()} confirmLoading={busy} destroyOnHidden width={640}
    okText={renew ? "Renew policy" : p ? "Save changes" : "Add policy"}>
    {err && <Alert type="error" showIcon message={err} className="mb-12" />}
    {renew && <Alert type="info" showIcon className="mb-12" message="The current policy is kept as history (Renewed); the new period starts the day after it ends." />}
    <Form form={form} layout="vertical" onFinish={save} initialValues={init}>
      {!renew && <>
        <Form.Item name="kind" label="Type" rules={[{ required: true }]}><Select options={(meta?.kinds ?? []).filter((k: any) => !meta?.onlyKinds || meta.onlyKinds.includes(k.value)).map((k: any) => ({ value: k.value, label: k.label }))} /></Form.Item>
        <Form.Item name="title" label="Policy name" rules={[{ required: true, message: "Name the policy" }]}><Input maxLength={200} placeholder="e.g. Thar MP-04-ED-7435 / Fire & burglary – Indore office" autoFocus /></Form.Item>
      </>}
      <Space wrap align="start">
        <Form.Item name="policyNo" label="Policy no."><Input style={{ width: 240 }} maxLength={80} /></Form.Item>
        <Form.Item name="insurer" label="Insurance company"><Input style={{ width: 300 }} maxLength={160} placeholder="e.g. ICICI Lombard" /></Form.Item>
      </Space>
      <Space wrap align="start">
        <Form.Item name="startDate" label="From"><DatePicker format="DD-MM-YYYY" style={{ width: 160 }} /></Form.Item>
        <Form.Item name="endDate" label="To (expiry)" rules={renew ? [{ required: true, message: "Give the new expiry" }] : []}><DatePicker format="DD-MM-YYYY" style={{ width: 160 }} /></Form.Item>
        <Form.Item name="premium" label="Premium (₹)"><InputNumber min={0} style={{ width: 150 }} /></Form.Item>
        <Form.Item name="sumInsured" label="Sum insured (₹)"><InputNumber min={0} style={{ width: 170 }} /></Form.Item>
      </Space>
      {!renew && <>
        <Space wrap align="start">
          <Form.Item name="covered" label="Covers (vehicle no. / site)"><Input style={{ width: 240 }} maxLength={160} placeholder="e.g. MP-09-DQ-9088" /></Form.Item>
          <Form.Item name="agentName" label="Agent"><Input style={{ width: 190 }} maxLength={120} /></Form.Item>
          <Form.Item name="agentPhone" label="Agent phone"><Input style={{ width: 150 }} maxLength={60} /></Form.Item>
        </Space>
        <Space wrap align="start">
          {!p && (meta?.entities ?? []).length > 1 && <Form.Item name="entityId" label="Company"><Select style={{ width: 260 }} options={meta?.entities} /></Form.Item>}
          <Form.Item name="projectId" label="Project (CAR / EC)"><Select allowClear showSearch optionFilterProp="label" style={{ width: 300 }} options={meta?.projects ?? []} placeholder="Company-wide" /></Form.Item>
        </Space>
        <Form.Item name="remarks" label="Remarks"><Input maxLength={500} /></Form.Item>
      </>}
    </Form>
  </Modal>;
}

function PolicyDetail({ id, meta, onClose, onChanged, onOpen }: { id?: string; meta: any; onClose: () => void; onChanged: () => void; onOpen: (id: string) => void }) {
  const { message } = App.useApp();
  const d = useQuery({ queryKey: ["company-policy", id], queryFn: () => api<any>(`${A}/${id}`), enabled: !!id });
  const x = d.data, mine = !meta?.onlyKinds || meta.onlyKinds.includes(x?.kind), perms = mine ? (x?.permissions ?? {}) : {};
  const [mode, setMode] = useState<"" | "edit" | "renew">(""), [off, setOff] = useState(false), [reason, setReason] = useState("");
  const cancel = async () => { try { await api(`${A}/${id}/cancel`, { method: "POST", body: { reason, expectedVersion: x.version } }); message.success("Policy cancelled"); setOff(false); setReason(""); d.refetch(); onChanged(); } catch (e) { message.error(errorText(e)); } };
  const del = async () => { try { await api(`${A}/${id}`, { method: "DELETE" }); message.success("Policy deleted"); onChanged(); onClose(); } catch (e) { message.error(errorText(e)); } };
  return <Drawer open={!!id} onClose={onClose} width={760} title={x ? `${x.title}` : "Policy"} destroyOnHidden extra={x && <Space wrap>
    {perms.renew && x.status === "active" && <Button type="primary" icon={<SyncOutlined />} onClick={() => setMode("renew")}>Renew</Button>}
    {perms.edit && x.status !== "cancelled" && <Button icon={<EditOutlined />} onClick={() => setMode("edit")}>Edit</Button>}
    {perms.cancel && x.status === "active" && <Button danger icon={<StopOutlined />} onClick={() => setOff(true)}>Cancel</Button>}
    {perms.delete && <Popconfirm title="Delete this policy for good?" description="Only for a wrong entry — use Cancel for a policy that ended." okText="Delete" okButtonProps={{ danger: true }} onConfirm={del}>
      <Button danger type="text" icon={<DeleteOutlined />} aria-label="Delete policy" /></Popconfirm>}
  </Space>}>
    {!x ? <Empty description={d.isLoading ? "Loading…" : errorText(d.error)} /> : <Space direction="vertical" className="full-width" size={16}>
      <Space wrap>{left(x)}<Tag>{x.kindLabel}</Tag>{x.project && <Tag color="blue">{x.project}</Tag>}</Space>
      <Descriptions size="small" bordered column={2} items={[
        { key: "no", label: "Policy no.", children: x.policyNo || "—" }, { key: "ins", label: "Insurer", children: x.insurer || "—" },
        { key: "from", label: "From", children: day(x.startDate) }, { key: "to", label: "To", children: day(x.endDate) },
        { key: "pr", label: "Premium", children: inr(x.premium) }, { key: "si", label: "Sum insured", children: inr(x.sumInsured) },
        { key: "cov", label: "Covers", children: x.covered || "—" }, { key: "ag", label: "Agent", children: [x.agentName, x.agentPhone].filter(Boolean).join(" · ") || "—" },
        ...(x.remarks ? [{ key: "rm", label: "Remarks", span: 2, children: x.remarks }] : []),
      ]} />
      {x.renewedBy && <Alert type="info" showIcon message={<span>Renewed — the running policy is <a onClick={() => onOpen(x.renewedBy.id)}>{x.renewedBy.policyNo || "the next period"}</a></span>} />}
      <RecordAttachments inline record={x.id} entity={x.entityId} editable={!!perms.edit && x.status !== "cancelled"} ownerType="assets.companypolicy" basePath={`${A}/${x.id}`} title="Policy copy, endorsements & RC" />
      {x.previous?.length > 0 && <Card size="small" title="Earlier periods"><Table size="small" rowKey="id" pagination={false} dataSource={x.previous}
        onRow={(r: any) => ({ onClick: () => onOpen(r.id), style: { cursor: "pointer" } })}
        columns={[{ title: "Policy no.", dataIndex: "policyNo", render: (v: string) => v || "—" }, { title: "From", dataIndex: "startDate", render: day }, { title: "To", dataIndex: "endDate", render: day }, { title: "Premium", dataIndex: "premium", align: "right" as const, render: inr }]} /></Card>}
      <Card size="small" title="History"><Timeline items={(x.history ?? []).map((h: any) => ({ children: <span><b>{h.action}</b> · {h.by} · {dayjs(h.at).format("DD-MM-YYYY HH:mm")}{h.reason ? ` — ${h.reason}` : ""}</span> }))} /></Card>
    </Space>}
    {x && mode && <PolicyForm open policy={x} renew={mode === "renew"} meta={meta} onClose={() => setMode("")}
      onSaved={(r) => { setMode(""); message.success(mode === "renew" ? "Policy renewed" : "Saved"); onChanged(); if (mode === "renew") onOpen(r.id); else d.refetch(); }} />}
    <Modal open={off} title="Cancel this policy" onCancel={() => setOff(false)} okText="Cancel policy" okButtonProps={{ danger: true, disabled: !reason.trim() }} onOk={cancel}>
      <Input.TextArea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason, e.g. vehicle sold / policy surrendered" maxLength={300} />
    </Modal>
  </Drawer>;
}

export default function Policies() {
  const { message } = App.useApp(), qc = useQueryClient(), [sp, setSp] = useSearchParams();
  const [st, setSt] = useState("live"), [kind, setKind] = useState<string>(), [text, setText] = useState("");
  const [adding, setAdding] = useState(false), [open, setOpen] = useState<string | undefined>(sp.get("open") ?? undefined);
  useEffect(() => { if (sp.get("open")) { const n = new URLSearchParams(sp); n.delete("open"); setSp(n, { replace: true }); } }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const qs = new URLSearchParams({ state: st, ...(kind ? { kind } : {}), ...(text.trim() ? { search: text.trim() } : {}) }).toString();
  const r = useQuery({ queryKey: ["company-policies", qs], queryFn: () => api<any>(`${A}?${qs}`), placeholderData: (p) => p });
  const meta = r.data, perms = meta?.permissions ?? {}, c = meta?.counts;
  const refresh = () => { qc.invalidateQueries({ queryKey: ["company-policies"] }); qc.invalidateQueries({ queryKey: ["company-policy"] }); };
  const kindName = meta?.kinds?.find((k: any) => k.value === kind)?.label;
  const chips = [
    ...(st !== "live" ? [{ key: "s", label: `Status: ${st === "all" ? "All" : STATE[st]?.[1] ?? st}`, clear: () => setSt("live") }] : []),
    ...(kind ? [{ key: "k", label: `Type: ${kindName ?? "…"}`, clear: () => setKind(undefined) }] : []),
    ...(text.trim() ? [{ key: "t", label: `Search: ${text.trim()}`, clear: () => setText("") }] : []),
  ];
  const bulk: BulkAction<any>[] = perms.cancel ? [{ key: "cancel", label: "Cancel", icon: <StopOutlined />, danger: true, when: (x: any) => x.status === "active",
    form: <Form.Item name="reason" label="Reason" rules={[{ required: true, message: "Write why" }]}><Input.TextArea rows={2} maxLength={300} /></Form.Item>,
    run: (x: any, v: any) => api(`${A}/${x.id}/cancel`, { method: "POST", body: { reason: v.reason, expectedVersion: x.version } }) }] : [];
  return <Space direction="vertical" className="full-width">
    <PageHeader title="Insurance & policies" sub="Every company policy with its copy, expiry and renewal — employees' compensation, mediclaim, accident, gratuity, fire, marine, CAR, liability and vehicles"
      crumbs={[{ label: "Assets", to: "/assets" }, { label: "Insurance & policies" }]}
      actions={<Space wrap>
        <Button icon={<DownloadOutlined />} onClick={() => downloadCsv(`${A}?${qs}&export=csv`, "insurance-policies.csv").catch((e) => message.error(errorText(e)))}>Export</Button>
        {perms.create && <Button type="primary" icon={<PlusOutlined />} onClick={() => setAdding(true)}>Add policy</Button>}
      </Space>} />
    <RegisterOverview loading={!meta} metrics={[
      { label: "Running policies", value: c?.live ?? 0, hint: "active, any expiry", tone: "blue", onClick: () => setSt("live") },
      { label: "Due in 30 days", value: c?.due ?? 0, hint: "renew before expiry", tone: c?.due ? "amber" : "slate", onClick: () => setSt("due") },
      { label: "Expired", value: c?.expired ?? 0, hint: "not renewed yet", tone: c?.expired ? "amber" : "slate", onClick: () => setSt("expired") },
      { label: "Premium this FY", value: inr(c?.premiumFy), hint: "policies starting since 1 April", tone: "green" },
    ]} />
    <Card className="card register-card">
      <RegisterToolbar title="Policies" count={meta?.items.length ?? 0} text={text} onSearch={setText} onRefresh={() => r.refetch()} loading={r.isFetching}>
        <div className="filter-bar">
          <div className="filter-field"><label>Status</label>
            <Radio.Group size="small" value={st} onChange={(e) => setSt(e.target.value)} optionType="button" buttonStyle="solid"
              options={[{ value: "live", label: "Running" }, { value: "due", label: "Due" }, { value: "expired", label: "Expired" }, { value: "renewed", label: "Renewed" }, { value: "all", label: "All" }]} /></div>
          <div className="filter-field"><label>Type</label>
            <Select size="small" allowClear placeholder="All types" style={{ width: 230 }} value={kind} onChange={setKind}
              options={(meta?.kinds ?? []).map((k: any) => ({ value: k.value, label: `${k.label} · ${k.count}` }))} /></div>
          {chips.length > 0 && <div className="filter-chips">{chips.map((f) => <Tag key={f.key} closable onClose={(e) => { e.preventDefault(); f.clear(); }}>{f.label}</Tag>)}
            <Button size="small" type="link" onClick={() => { setSt("live"); setKind(undefined); setText(""); }}>Clear all</Button></div>}
        </div>
      </RegisterToolbar>
      <Table rowKey="id" size="middle" noExport bulk={bulk} onBulkDone={refresh} loading={r.isLoading} dataSource={meta?.items ?? []} pagination={{ defaultPageSize: 50 }} scroll={{ x: 1000 }}
        onRow={(x) => ({ onClick: () => setOpen(x.id), style: { cursor: "pointer" } })}
        locale={{ emptyText: <Empty description={perms.create ? "No policies — add the first one" : "No policies match"} /> }}
        columns={[
          { title: "Policy", dataIndex: "title", sorter: (a: any, b: any) => a.title.localeCompare(b.title), render: (v: string, x: any) => <div className="vd-name"><b>{v}</b><small>{x.kindLabel}{x.covered ? ` · ${x.covered}` : ""}</small></div> },
          { title: "Policy no.", dataIndex: "policyNo", width: 190, render: (v: string) => v || "—" },
          { title: "Insurer", dataIndex: "insurer", width: 190, render: (v: string) => v || "—" },
          { title: "Expiry", dataIndex: "endDate", width: 120, sorter: (a: any, b: any) => (a.endDate ?? "9").localeCompare(b.endDate ?? "9"), render: day },
          { title: "Days left", width: 150, render: (_: any, x: any) => left(x) },
          { title: "Premium", dataIndex: "premium", width: 120, align: "right" as const, render: inr },
        ]} />
    </Card>
    {adding && <PolicyForm open meta={meta} onClose={() => setAdding(false)} onSaved={(x) => { setAdding(false); message.success("Policy added — attach the policy copy"); refresh(); setOpen(x.id); }} />}
    <PolicyDetail id={open} meta={meta} onClose={() => setOpen(undefined)} onChanged={refresh} onOpen={setOpen} />
  </Space>;
}
