/** ⭐ SEC-01..08 Security & Guards: dashboard, visitor / vehicle gate registers, duty roster with handover, QR patrol, incident book,
 *  posts & checkpoints (printable QR) and guards. Forms use the project chosen in the header, so a guard fills only what the gate needs. */
import { useState } from "react";
import dayjs from "dayjs";
import { Alert, App, Button, Card, Checkbox, DatePicker, Descriptions, Empty, Form, Input, InputNumber, Modal, QRCode, Radio, Select, Space, Switch, Tag } from "antd";
import { Table } from "../../components/DataTable";
import { CameraOutlined, CarOutlined, CheckOutlined, CopyOutlined, DownloadOutlined, LogoutOutlined, PlusOutlined, PrinterOutlined, ScanOutlined, UserAddOutlined, WarningOutlined } from "@ant-design/icons";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorText, newKey } from "../../lib/api";
import { useCtx } from "../../lib/context";
import PageHeader from "../../components/PageHeader";
import RegisterOverview, { RegisterToolbar, searchRows } from "../../components/RegisterOverview";
import RecordAttachments from "../../components/RecordAttachments";
import { downloadCsv } from "../contracts/WorkOrders";

const CRUMB = { label: "Security & Guards", to: "/security" };
const A = "/security";
const t = (v?: string) => (v ? dayjs(v).format("DD MMM, h:mm A") : "—");
const mins = (m: number) => (m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} m` : `${m} m`);
const SEV: Record<string, string> = { critical: "red", high: "volcano", medium: "gold", low: "default" };
const STATE: Record<string, string> = { open: "red", investigating: "gold", closed: "green", in: "blue", out: "default", planned: "default", on_duty: "green", relieved: "cyan", absent: "red" };
const tag = (v: string, l?: string) => <Tag color={STATE[v] ?? SEV[v]}>{l ?? v.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase())}</Tag>;

/** Project of the header; every list is filtered by it and every form saves to it. */
function useProject() {
  const { project, site } = useCtx();
  return { pid: project?.id, code: project?.code, siteId: site?.id, q: project?.id ? `project=${project.id}` : "" };
}
function NoProject() { return <Alert type="info" showIcon message="Choose a project in the header to work on its gate and guards." />; }
const save = async (path: string, body: any) => api(path, { method: "POST", body, idempotencyKey: newKey() });
function useList(key: string, path: string, enabled = true) { return useQuery({ queryKey: [key, path], queryFn: () => api<any>(path), enabled }); }

// ---------------------------------------------------------------- dashboard

export function SecurityDashboard() {
  const nav = useNavigate(), { pid, code, q } = useProject();
  const d = useList("sec-dash", `${A}/dashboard?${q}`).data;
  return <Space direction="vertical" className="full-width">
    <PageHeader title="Security dashboard" sub={code ? `Live gate & guard status · ${code}` : "Live gate & guard status"} crumbs={[CRUMB, { label: "Dashboard" }]}
      actions={<Space><Button icon={<UserAddOutlined />} onClick={() => nav("/security/visitors?new=1")}>Visitor in</Button><Button type="primary" icon={<CarOutlined />} onClick={() => nav("/security/vehicles?new=1")}>Vehicle in</Button></Space>} />
    {!pid && <NoProject />}
    <RegisterOverview loading={!d} metrics={[
      { label: "Visitors inside", value: d?.visitorsInside ?? 0, hint: `${d?.visitorsToday ?? 0} came today`, tone: "blue", onClick: () => nav("/security/visitors") },
      { label: "Vehicles inside", value: d?.vehiclesInside ?? 0, hint: `${d?.vehiclesToday ?? 0} came today`, tone: "blue", onClick: () => nav("/security/vehicles") },
      { label: `Guards on duty (${d?.shift ?? ""})`, value: `${d?.guardsOnDuty ?? 0}/${d?.guardsRequired ?? 0}`, hint: d?.absentToday ? `${d.absentToday} absent today` : `${d?.plannedNotMarked ?? 0} not marked yet`, tone: (d?.guardsOnDuty ?? 0) < (d?.guardsRequired ?? 0) ? "amber" : "green", onClick: () => nav("/security/roster") },
      { label: "Open incidents", value: d?.openIncidents ?? 0, hint: d?.seriousOpen ? `${d.seriousOpen} high / critical` : "none serious", tone: d?.seriousOpen ? "amber" : "slate", onClick: () => nav("/security/incidents") },
    ]} />
    <div className="sec-grid">
      <Card className="card" title={<span>Patrol checkpoints <span className="muted">· scan every {d?.patrolGapHours ?? 4} h</span></span>} extra={<Link to="/security/patrol">Patrol log</Link>}>
        {!d?.checkpoints?.length ? <Empty description={<span>No checkpoints yet — add them in <Link to="/security/posts">Posts & checkpoints</Link></span>} /> :
          <Table size="small" pagination={false} rowKey="id" dataSource={d.checkpoints} columns={[{ title: "Checkpoint", dataIndex: "name" }, { title: "Last scan", dataIndex: "lastScan", render: t },
            { title: "", render: (_: any, r: any) => r.missed ? <Tag color="red">Missed</Tag> : <Tag color="green">OK</Tag> }]} />}
      </Card>
      <Card className="card" title="Recent incidents" extra={<Link to="/security/incidents">Incident book</Link>}>
        {!d?.recentIncidents?.length ? <Empty description="No incidents" /> :
          <Table size="small" pagination={false} rowKey="id" dataSource={d.recentIncidents} onRow={(r: any) => ({ onClick: () => nav(`/security/incidents/${r.id}`), style: { cursor: "pointer" } })}
            columns={[{ title: "No", dataIndex: "documentNo" }, { title: "Type", dataIndex: "kind" }, { title: "Severity", dataIndex: "severity", render: (v: string) => tag(v) }, { title: "State", dataIndex: "status", render: (v: string) => tag(v) }]} />}
      </Card>
      {!!d?.longStay?.length && <Card className="card" title={<span><WarningOutlined style={{ color: "#DC3545" }} /> Vehicles inside over 12 h</span>}>
        <Table size="small" pagination={false} rowKey="id" dataSource={d.longStay} columns={[{ title: "Vehicle", dataIndex: "vehicleNo" }, { title: "In", dataIndex: "inAt", render: t }, { title: "Project", dataIndex: "project" }]} />
      </Card>}
    </div>
  </Space>;
}

// ---------------------------------------------------------------- gate registers

function GateRegister({ kind }: { kind: "visitors" | "vehicles" }) {
  const { message } = App.useApp(), qc = useQueryClient(), { pid, siteId, q } = useProject();
  const [status, setStatus] = useState<string>("in"), [text, setText] = useState(""), [open, setOpen] = useState(() => new URLSearchParams(location.search).get("new") === "1");
  const [outRow, setOutRow] = useState<any>(), [files, setFiles] = useState<any>(), [form] = Form.useForm(), [oform] = Form.useForm(), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const path = `${A}/${kind}?${[q, status !== "all" ? `status=${status}` : ""].filter(Boolean).join("&")}`;
  const r = useList(`sec-${kind}`, path), rows = searchRows(r.data?.items ?? [], text), vis = kind === "visitors";
  const people = useQuery({ queryKey: ["cal-people"], queryFn: () => api<any>("/calendar/people"), enabled: vis && open });
  const posts = useList("sec-posts", `${A}/posts?${q}&active=1`, open && !!pid);
  const refresh = () => qc.invalidateQueries({ queryKey: [`sec-${kind}`] }).then(() => qc.invalidateQueries({ queryKey: ["sec-dash"] }));
  const add = async (v: any) => { setBusy(true); setErr(""); try { await save(`${A}/${kind}`, { ...v, projectId: pid, siteId }); message.success(vis ? "Visitor marked in" : "Vehicle marked in"); setOpen(false); form.resetFields(); refresh(); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); } };
  const markOut = async (row: any, extra: any = {}) => { try { await api(`${A}/${kind}/${row.id}/out`, { method: "POST", body: { expectedVersion: row.version, ...extra } }); message.success("Marked out"); setOutRow(undefined); oform.resetFields(); refresh(); } catch (e) { message.error(errorText(e)); } };
  const gatePosts = (posts.data?.items ?? []).filter((p: any) => !p.checkpoint).map((p: any) => ({ value: p.id, label: p.name }));
  const purpose = Form.useWatch("purpose", form);
  const cols = vis ? [
    { title: "Visitor", render: (_: any, x: any) => <div className="vd-name"><b>{x.name}</b><small>{[x.company, x.mobile].filter(Boolean).join(" · ")}</small></div> },
    { title: "Purpose", render: (_: any, x: any) => <div className="vd-name"><span>{x.purposeLabel}</span><small>{x.host ? `To meet ${x.host}` : ""}{x.people > 1 ? ` · ${x.people} people` : ""}</small></div> },
    { title: "Vehicle / badge", render: (_: any, x: any) => [x.vehicleNo, x.badgeNo && `Badge ${x.badgeNo}`].filter(Boolean).join(" · ") || "—" },
  ] : [
    { title: "Vehicle", render: (_: any, x: any) => <div className="vd-name"><b>{x.vehicleNo}</b><small>{x.vehicleTypeLabel}{x.driverName ? ` · ${x.driverName}` : ""}{x.driverMobile ? ` · ${x.driverMobile}` : ""}</small></div> },
    { title: "Purpose", render: (_: any, x: any) => <div className="vd-name"><span>{x.purposeLabel}</span><small>{[x.material, x.transporter].filter(Boolean).join(" · ")}</small></div> },
    { title: "Challan / gate pass", render: (_: any, x: any) => x.referenceNo || "—" },
  ];
  return <Space direction="vertical" className="full-width">
    <PageHeader title={vis ? "Visitor register" : "Vehicle register"} sub={vis ? "Who came, whom they met, when they left" : "Every vehicle in and out, with challan / gate pass and load check"}
      crumbs={[CRUMB, { label: vis ? "Visitors" : "Vehicles" }]} actions={r.data?.canCreate && pid && <Button type="primary" icon={vis ? <UserAddOutlined /> : <CarOutlined />} onClick={() => { setErr(""); setOpen(true); }}>{vis ? "Visitor in" : "Vehicle in"}</Button>} />
    {!pid && <NoProject />}
    <Card className="card register-card">
      <RegisterToolbar title={vis ? "Visitors" : "Vehicles"} count={rows.length} text={text} onSearch={setText} onRefresh={() => r.refetch()} loading={r.isFetching}
        actions={<Button icon={<DownloadOutlined />} onClick={() => downloadCsv(`${A}/${kind}?${q}&export=csv`, `${kind}.csv`).catch((e) => message.error(errorText(e)))}>Export</Button>}>
        <Radio.Group value={status} onChange={(e) => setStatus(e.target.value)} optionType="button" options={[{ value: "in", label: "Inside now" }, { value: "out", label: "Left" }, { value: "all", label: "All" }]} />
      </RegisterToolbar>
      <Table rowKey="id" size="middle" loading={r.isLoading} dataSource={rows} scroll={{ x: 900 }} pagination={{ defaultPageSize: 20, hideOnSinglePage: true }} locale={{ emptyText: <Empty description={status === "in" ? "Nobody inside" : "No entries"} /> }}
        columns={[{ title: "No", dataIndex: "documentNo", render: (v: string, x: any) => <div className="vd-name"><span>{v}</span><small>{x.project}{x.post ? ` · ${x.post.name}` : ""}</small></div> }, ...cols,
          { title: "In / out", render: (_: any, x: any) => <div className="vd-name"><span>{t(x.inAt)} → {x.outAt ? t(x.outAt) : <b>inside</b>}</span><small>{mins(x.minutesInside)}</small></div> },
          { title: "", width: 190, render: (_: any, x: any) => <Space>
            <Button size="small" icon={<CameraOutlined />} onClick={() => setFiles(x)}>Photos</Button>
            {x.canCheckout && <Button size="small" type="primary" icon={<LogoutOutlined />} onClick={() => vis ? markOut(x) : (setOutRow(x), oform.setFieldsValue({ loadChecked: !["material_out", "scrap_out"].includes(x.purpose) }))}>Out</Button>}</Space> }]} />
    </Card>
    <Modal open={open} title={vis ? "Visitor in" : "Vehicle in"} onCancel={() => setOpen(false)} onOk={() => form.submit()} okText="Mark in" confirmLoading={busy} destroyOnHidden>
      {err && <Alert type="error" showIcon message={err} className="mb-12" />}
      <Form form={form} layout="vertical" onFinish={add} initialValues={vis ? { purpose: "meeting", people: 1, safetyBriefed: true } : { vehicleType: "truck", purpose: "material_in" }}>
        {gatePosts.length > 1 && <Form.Item name="postId" label="Gate"><Select options={gatePosts} allowClear /></Form.Item>}
        {vis ? <>
          <Form.Item name="name" label="Visitor name" rules={[{ required: true }]}><Input autoFocus /></Form.Item>
          <Space.Compact className="full-width"><Form.Item name="mobile" label="Mobile" style={{ width: "50%" }}><Input inputMode="numeric" maxLength={10} /></Form.Item>
            <Form.Item name="company" label="Company / from" style={{ width: "50%" }}><Input /></Form.Item></Space.Compact>
          <Form.Item name="purpose" label="Purpose"><Radio.Group optionType="button" size="small" options={(r.data?.purposes ?? []).slice(0, 6)} /></Form.Item>
          <Form.Item name="hostId" label="To meet"><Select showSearch allowClear optionFilterProp="label" options={(people.data?.items ?? []).map((p: any) => ({ value: p.id, label: p.jobTitle ? `${p.name} · ${p.jobTitle}` : p.name }))} /></Form.Item>
          <Space wrap><Form.Item name="people" label="People"><InputNumber min={1} max={200} /></Form.Item><Form.Item name="vehicleNo" label="Vehicle no."><Input /></Form.Item><Form.Item name="badgeNo" label="Badge"><Input style={{ width: 90 }} /></Form.Item></Space>
          <Space wrap><Form.Item name="idType" label="ID shown"><Select allowClear style={{ width: 160 }} options={r.data?.idTypes ?? []} /></Form.Item><Form.Item name="idNumber" label="ID number (only last 4 kept)"><Input /></Form.Item></Space>
          <Form.Item name="safetyBriefed" valuePropName="checked"><Checkbox>Safety briefing given & PPE issued</Checkbox></Form.Item>
        </> : <>
          <Form.Item name="vehicleNo" label="Vehicle number" rules={[{ required: true }]}><Input autoFocus placeholder="MP09HG1234" style={{ textTransform: "uppercase" }} /></Form.Item>
          <Form.Item name="purpose" label="Purpose"><Radio.Group optionType="button" size="small" options={r.data?.purposes ?? []} /></Form.Item>
          <Form.Item name="vehicleType" label="Type"><Select options={r.data?.types ?? []} /></Form.Item>
          <Form.Item name="referenceNo" label="Challan / e-way bill / gate pass no." rules={[{ required: ["material_out", "scrap_out"].includes(purpose), message: "Needed for material going out" }]}><Input /></Form.Item>
          <Form.Item name="material" label="Material / load"><Input /></Form.Item>
          <Space.Compact className="full-width"><Form.Item name="driverName" label="Driver" style={{ width: "50%" }}><Input /></Form.Item><Form.Item name="driverMobile" label="Driver mobile" style={{ width: "50%" }}><Input inputMode="numeric" maxLength={10} /></Form.Item></Space.Compact>
          <Space wrap><Form.Item name="transporter" label="Transporter"><Input /></Form.Item><Form.Item name="sealNo" label="Seal no."><Input /></Form.Item></Space>
        </>}
      </Form>
    </Modal>
    <Modal open={!!outRow} title={`Vehicle out · ${outRow?.vehicleNo ?? ""}`} onCancel={() => setOutRow(undefined)} onOk={() => oform.validateFields().then((v) => markOut(outRow, v))} okText="Mark out">
      {outRow?.referenceNo && <Descriptions size="small" column={1} items={[{ label: "Gate pass / challan", children: outRow.referenceNo }, { label: "Load", children: outRow.material || "—" }]} />}
      <Form form={oform} layout="vertical"><Form.Item name="loadChecked" valuePropName="checked"><Checkbox>Load checked against the gate pass</Checkbox></Form.Item><Form.Item name="remarks" label="Remarks"><Input /></Form.Item></Form>
    </Modal>
    <Modal open={!!files} title={`Photos · ${files?.documentNo ?? ""}`} footer={null} onCancel={() => setFiles(undefined)} destroyOnHidden>
      {files && <RecordAttachments ownerType={vis ? "security.visitorentry" : "security.vehicleentry"} record={files.id} entity={files.entityId} editable inline title="Photos & documents" />}
    </Modal>
  </Space>;
}
export const Visitors = () => <GateRegister kind="visitors" />;
export const Vehicles = () => <GateRegister kind="vehicles" />;

// ---------------------------------------------------------------- roster

export function Roster() {
  const { message } = App.useApp(), qc = useQueryClient(), { pid, q } = useProject();
  const [day, setDay] = useState(dayjs()), [open, setOpen] = useState(false), [mark, setMark] = useState<{ row: any; status: string }>(), [form] = Form.useForm(), [mform] = Form.useForm(), [err, setErr] = useState("");
  const ds = day.format("YYYY-MM-DD");
  const r = useList("sec-duty", `${A}/duties?${q}&from=${ds}&to=${ds}`), rows = r.data?.items ?? [];
  const posts = useList("sec-posts", `${A}/posts?${q}&active=1`, !!pid), guards = useList("sec-guards", `${A}/guards?${q}&active=1`, !!pid);
  const refresh = () => qc.invalidateQueries({ queryKey: ["sec-duty"] }).then(() => qc.invalidateQueries({ queryKey: ["sec-dash"] }));
  const add = async (v: any) => { setErr(""); try { const res: any = await save(`${A}/duties`, { ...v, projectId: pid, date: ds }); message.success(`${res.items.length} added${res.skipped.length ? ` · already on duty: ${res.skipped.join(", ")}` : ""}`); setOpen(false); form.resetFields(); refresh(); } catch (e) { setErr(errorText(e)); } };
  const doMark = async (row: any, status: string, extra: any = {}) => { try { await api(`${A}/duties/${row.id}/mark`, { method: "POST", body: { expectedVersion: row.version, status, ...extra } }); setMark(undefined); mform.resetFields(); refresh(); } catch (e) { message.error(errorText(e)); } };
  const copy = async () => { try { const res: any = await api(`${A}/duties/copy`, { method: "POST", body: { projectId: pid, fromDate: day.subtract(1, "day").format("YYYY-MM-DD"), toDate: ds } }); message.success(`${res.created} duties copied from yesterday`); refresh(); } catch (e) { message.error(errorText(e)); } };
  const count = (s: string) => rows.filter((x: any) => x.status === s).length;
  return <Space direction="vertical" className="full-width">
    <PageHeader title="Duty roster" sub="Who guards which post in each shift; mark on duty, relieve with handover notes, or absent" crumbs={[CRUMB, { label: "Duty roster" }]}
      actions={r.data?.canCreate && pid && <Space><Button icon={<CopyOutlined />} onClick={copy}>Copy yesterday</Button><Button type="primary" icon={<PlusOutlined />} onClick={() => { setErr(""); setOpen(true); }}>Add duty</Button></Space>} />
    {!pid && <NoProject />}
    <RegisterOverview loading={r.isLoading} metrics={[{ label: "On duty", value: count("on_duty"), hint: ds, tone: "green" }, { label: "Planned", value: count("planned"), hint: "not marked yet", tone: "slate" },
      { label: "Relieved", value: count("relieved"), hint: "with handover", tone: "blue" }, { label: "Absent", value: count("absent"), hint: "arrange relief", tone: count("absent") ? "amber" : "slate" }]} />
    <Card className="card register-card" title={<Space><DatePicker value={day} onChange={(d) => d && setDay(d)} allowClear={false} format="DD MMM YYYY" /><span className="muted">{rows.length} duties</span></Space>}
      extra={<Button icon={<DownloadOutlined />} onClick={() => downloadCsv(`${A}/duties?${q}&from=${day.startOf("month").format("YYYY-MM-DD")}&to=${day.endOf("month").format("YYYY-MM-DD")}&export=csv`, `guard-duty-${day.format("YYYY-MM")}.csv`).catch((e) => message.error(errorText(e)))}>Month export</Button>}>
      <Table rowKey="id" size="middle" loading={r.isLoading} dataSource={rows} pagination={false} scroll={{ x: 800 }} locale={{ emptyText: <Empty description="No duty for this day — add duties or copy yesterday" /> }}
        columns={[{ title: "Shift", dataIndex: "shiftLabel" }, { title: "Post", render: (_: any, x: any) => x.post?.name }, { title: "Guard", render: (_: any, x: any) => <div className="vd-name"><b>{x.guard?.name}</b><small>{x.guardMobile}</small></div> },
          { title: "Status", render: (_: any, x: any) => <div className="vd-name">{tag(x.status)}<small>{x.checkInAt ? `In ${t(x.checkInAt)}` : ""}{x.checkOutAt ? ` · Out ${t(x.checkOutAt)}` : ""}</small></div> },
          { title: "Handover", dataIndex: "handoverNotes", render: (v: string) => v || <span className="muted">—</span> },
          { title: "", width: 220, render: (_: any, x: any) => x.canMark && <Space>
            {["planned", "absent"].includes(x.status) && <Button size="small" type="primary" icon={<CheckOutlined />} onClick={() => doMark(x, "on_duty")}>On duty</Button>}
            {x.status === "planned" && <Button size="small" danger onClick={() => doMark(x, "absent")}>Absent</Button>}
            {x.status === "on_duty" && <Button size="small" onClick={() => setMark({ row: x, status: "relieved" })}>Relieve</Button>}</Space> }]} />
    </Card>
    <Modal open={open} title={`Add duty · ${day.format("DD MMM")}`} onCancel={() => setOpen(false)} onOk={() => form.submit()} okText="Add" destroyOnHidden>
      {err && <Alert type="error" showIcon message={err} className="mb-12" />}
      {!posts.data?.items?.length ? <Alert type="warning" showIcon message={<span>Add a post first in <Link to="/security/posts">Posts & checkpoints</Link></span>} /> :
        <Form form={form} layout="vertical" onFinish={add} initialValues={{ shift: "day" }}>
          <Form.Item name="shift" label="Shift"><Radio.Group optionType="button" options={r.data?.shifts ?? []} /></Form.Item>
          <Form.Item name="postId" label="Post" rules={[{ required: true }]}><Select options={posts.data.items.filter((p: any) => !p.checkpoint).map((p: any) => ({ value: p.id, label: `${p.name} · day ${p.guardsDay} / night ${p.guardsNight}` }))} /></Form.Item>
          <Form.Item name="guardIds" label="Guards" rules={[{ required: true }]}><Select mode="multiple" optionFilterProp="label" options={(guards.data?.items ?? []).map((g: any) => ({ value: g.id, label: `${g.name}${g.source ? ` · ${g.source}` : ""}` }))} /></Form.Item>
        </Form>}
    </Modal>
    <Modal open={!!mark} title={`Relieve ${mark?.row.guard?.name ?? ""}`} onCancel={() => setMark(undefined)} onOk={() => mform.validateFields().then((v) => doMark(mark!.row, "relieved", v))} okText="Relieve">
      <Form form={mform} layout="vertical"><Form.Item name="handoverNotes" label="Handover to next guard" rules={[{ required: true, message: "Write what you hand over (keys, vehicles inside, issues)" }]}><Input.TextArea rows={3} placeholder="Keys, vehicles inside, anything to watch" /></Form.Item></Form>
    </Modal>
  </Space>;
}

// ---------------------------------------------------------------- patrol

export function Patrol() {
  const { message } = App.useApp(), qc = useQueryClient(), { pid, q } = useProject(), nav = useNavigate();
  const [open, setOpen] = useState(false), [form] = Form.useForm(), [issues, setIssues] = useState(false);
  const r = useList("sec-patrol", `${A}/patrols?${q}${issues ? "&issues=1" : ""}`), rows = r.data?.items ?? [];
  const posts = useList("sec-posts", `${A}/posts?${q}&active=1`, !!pid), guards = useList("sec-guards", `${A}/guards?${q}&active=1`, open && !!pid);
  const add = async (v: any) => { try { await save(`${A}/patrols`, v); message.success("Round logged"); setOpen(false); form.resetFields(); qc.invalidateQueries({ queryKey: ["sec-patrol"] }); qc.invalidateQueries({ queryKey: ["sec-dash"] }); } catch (e) { message.error(errorText(e)); } };
  const ok = Form.useWatch("allOk", form);
  return <Space direction="vertical" className="full-width">
    <PageHeader title="Patrol rounds" sub="Guards scan the QR at each checkpoint; issues alert the security officer and project manager" crumbs={[CRUMB, { label: "Patrol" }]}
      actions={r.data?.canCreate && pid && <Space><Button icon={<ScanOutlined />} onClick={() => nav("/security/posts")}>Print checkpoint QRs</Button><Button type="primary" icon={<PlusOutlined />} onClick={() => setOpen(true)}>Log round</Button></Space>} />
    {!pid && <NoProject />}
    <Card className="card register-card" title={<span>Last 2 days <span className="muted">· {rows.length}</span></span>} extra={<Checkbox checked={issues} onChange={(e) => setIssues(e.target.checked)}>Issues only</Checkbox>}>
      <Table rowKey="id" size="middle" loading={r.isLoading} dataSource={rows} pagination={{ defaultPageSize: 30, hideOnSinglePage: true }} locale={{ emptyText: <Empty description="No rounds logged" /> }}
        columns={[{ title: "When", dataIndex: "scannedAt", render: t }, { title: "Checkpoint", render: (_: any, x: any) => x.post?.name }, { title: "Guard", render: (_: any, x: any) => x.guard?.name ?? x.createdBy },
          { title: "", render: (_: any, x: any) => <Space>{x.byQr ? <Tag color="blue">QR</Tag> : <Tag>Manual</Tag>}{x.allOk ? <Tag color="green">All OK</Tag> : <Tag color="red">Issue</Tag>}</Space> }, { title: "Note", dataIndex: "note" }]} />
    </Card>
    <Modal open={open} title="Log patrol round" onCancel={() => setOpen(false)} onOk={() => form.submit()} okText="Log" destroyOnHidden>
      <Form form={form} layout="vertical" onFinish={add} initialValues={{ allOk: true }}>
        <Form.Item name="postId" label="Checkpoint" rules={[{ required: true }]}><Select options={(posts.data?.items ?? []).map((p: any) => ({ value: p.id, label: p.name }))} /></Form.Item>
        <Form.Item name="guardId" label="Guard"><Select allowClear options={(guards.data?.items ?? []).map((g: any) => ({ value: g.id, label: g.name }))} /></Form.Item>
        <Form.Item name="allOk" label="Everything OK?" valuePropName="checked"><Switch checkedChildren="OK" unCheckedChildren="Issue" /></Form.Item>
        <Form.Item name="note" label={ok === false ? "What is wrong" : "Note"} rules={[{ required: ok === false, message: "Describe the issue" }]}><Input /></Form.Item>
      </Form>
    </Modal>
  </Space>;
}

/** Opened from the QR on a checkpoint (phone camera): logs the scan in one tap. */
export function PatrolScanPage() {
  const { qr } = useParams(), { message } = App.useApp(), nav = useNavigate();
  const [done, setDone] = useState<any>(), [issue, setIssue] = useState(false), [note, setNote] = useState(""), [busy, setBusy] = useState(false);
  const send = async () => { setBusy(true); try { setDone(await save(`${A}/patrols`, { qr, allOk: !issue, note })); } catch (e) { message.error(errorText(e)); } finally { setBusy(false); } };
  return <Card className="card" style={{ maxWidth: 460, margin: "24px auto" }} title={<span><ScanOutlined /> Patrol checkpoint</span>}>
    {done ? <Space direction="vertical"><Alert type="success" showIcon message={`Logged at ${done.post?.name} · ${t(done.scannedAt)}`} /><Button onClick={() => nav("/security/patrol")}>Patrol log</Button></Space> :
      <Space direction="vertical" className="full-width">
        <Switch checked={!issue} onChange={(v) => setIssue(!v)} checkedChildren="All OK" unCheckedChildren="Issue found" />
        {issue && <Input.TextArea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="What is wrong (lock broken, light off, fence cut…)" />}
        <Button type="primary" size="large" block loading={busy} disabled={issue && !note.trim()} onClick={send}>Log this round</Button>
      </Space>}
  </Card>;
}

// ---------------------------------------------------------------- incidents

function IncidentForm({ open, onClose, onSaved }: { open: boolean; onClose: () => void; onSaved: (d: any) => void }) {
  const { pid, siteId, q } = useProject(), [form] = Form.useForm(), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const meta = useList("sec-inc-meta", `${A}/incidents?${q}&status=closed&search=__none__`, open);
  const posts = useList("sec-posts", `${A}/posts?${q}&active=1`, open && !!pid);
  const police = Form.useWatch("policeInformed", form);
  const run = async (v: any) => { setBusy(true); setErr(""); try { onSaved(await save(`${A}/incidents`, { ...v, projectId: pid, siteId, occurredAt: v.occurredAt?.toISOString() })); form.resetFields(); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); } };
  return <Modal open={open} title="Report incident" onCancel={onClose} onOk={() => form.submit()} okText="Report" confirmLoading={busy} destroyOnHidden width={560}>
    {err && <Alert type="error" showIcon message={err} className="mb-12" />}
    <Form form={form} layout="vertical" onFinish={run} initialValues={{ kind: "theft", severity: "medium", occurredAt: dayjs() }}>
      <Form.Item name="kind" label="What happened"><Select options={meta.data?.kinds ?? []} /></Form.Item>
      <Form.Item name="severity" label="Severity"><Radio.Group optionType="button" options={meta.data?.severities ?? []} /></Form.Item>
      <Form.Item name="description" label="Details" rules={[{ required: true }]}><Input.TextArea rows={4} placeholder="What, who, how it was noticed" /></Form.Item>
      <Space wrap><Form.Item name="occurredAt" label="When"><DatePicker showTime format="DD MMM YYYY, h:mm A" disabledDate={(d) => d.isAfter(dayjs())} /></Form.Item>
        <Form.Item name="postId" label="Post"><Select allowClear style={{ width: 180 }} options={(posts.data?.items ?? []).map((p: any) => ({ value: p.id, label: p.name }))} /></Form.Item></Space>
      <Form.Item name="location" label="Exact place"><Input /></Form.Item>
      <Space wrap><Form.Item name="lossAmount" label="Loss (₹)"><InputNumber min={0} style={{ width: 140 }} /></Form.Item><Form.Item name="peopleInvolved" label="People involved"><Input /></Form.Item></Space>
      <Space wrap><Form.Item name="policeInformed" valuePropName="checked"><Checkbox>Police informed</Checkbox></Form.Item>{police && <Form.Item name="firNo" label="FIR / DD no."><Input /></Form.Item>}</Space>
    </Form>
  </Modal>;
}

export function Incidents() {
  const { message } = App.useApp(), nav = useNavigate(), { pid, q } = useProject();
  const [status, setStatus] = useState("active"), [text, setText] = useState(""), [open, setOpen] = useState(false);
  const r = useList("sec-inc", `${A}/incidents?${q}&status=${status}`), rows = searchRows(r.data?.items ?? [], text);
  return <Space direction="vertical" className="full-width">
    <PageHeader title="Incident book" sub="Theft, trespass, fire, accidents and anything unusual — reported, investigated and closed with the action taken" crumbs={[CRUMB, { label: "Incidents" }]}
      actions={r.data?.canCreate && pid && <Button type="primary" danger icon={<WarningOutlined />} onClick={() => setOpen(true)}>Report incident</Button>} />
    {!pid && <NoProject />}
    <Card className="card register-card">
      <RegisterToolbar title="Incidents" count={rows.length} text={text} onSearch={setText} onRefresh={() => r.refetch()} loading={r.isFetching}
        actions={<Button icon={<DownloadOutlined />} onClick={() => downloadCsv(`${A}/incidents?${q}&export=csv`, "security-incidents.csv").catch((e) => message.error(errorText(e)))}>Export</Button>}>
        <Radio.Group value={status} onChange={(e) => setStatus(e.target.value)} optionType="button" options={[{ value: "active", label: "Open" }, { value: "closed", label: "Closed" }, { value: "", label: "All" }]} />
      </RegisterToolbar>
      <Table rowKey="id" loading={r.isLoading} dataSource={rows} scroll={{ x: 900 }} pagination={{ defaultPageSize: 20, hideOnSinglePage: true }} onRow={(x: any) => ({ onClick: () => nav(`/security/incidents/${x.id}`), style: { cursor: "pointer" } })}
        locale={{ emptyText: <Empty description="No incidents" /> }}
        columns={[{ title: "No", render: (_: any, x: any) => <div className="vd-name"><Link to={`/security/incidents/${x.id}`} onClick={(e) => e.stopPropagation()}>{x.documentNo}</Link><small>{x.project}</small></div> },
          { title: "What", render: (_: any, x: any) => <div className="vd-name"><b>{x.kindLabel}</b><small>{x.description.slice(0, 90)}</small></div> },
          { title: "Severity", dataIndex: "severity", render: (v: string) => tag(v) }, { title: "When", dataIndex: "occurredAt", render: t },
          { title: "Loss", dataIndex: "lossAmount", render: (v: string) => v ? `₹${Number(v).toLocaleString("en-IN")}` : "—" }, { title: "State", dataIndex: "status", render: (v: string) => tag(v) }]} />
    </Card>
    <IncidentForm open={open} onClose={() => setOpen(false)} onSaved={(d) => { setOpen(false); nav(`/security/incidents/${d.id}`); }} />
  </Space>;
}

export function IncidentDetail() {
  const { id } = useParams(), { message } = App.useApp(), qc = useQueryClient(), [act, setAct] = useState<string>(), [form] = Form.useForm();
  const r = useQuery({ queryKey: ["sec-incident", id], queryFn: () => api<any>(`${A}/incidents/${id}`) }), d = r.data;
  if (!d) return <Alert type={r.error ? "error" : "info"} message={r.error ? errorText(r.error) : "Loading…"} />;
  const run = async (v: any) => { try { await api(`${A}/incidents/${id}/transitions`, { method: "POST", body: { action: act, expectedVersion: d.version, actionTaken: v.actionTaken ?? "" } }); setAct(undefined); form.resetFields(); qc.invalidateQueries({ queryKey: ["sec-incident", id] }); qc.invalidateQueries({ queryKey: ["sec-inc"] }); message.success("Updated"); } catch (e) { message.error(errorText(e)); } };
  const NAMES: Record<string, string> = { investigate: "Start investigation", close: "Close with action taken", reopen: "Reopen" };
  return <Space direction="vertical" className="full-width">
    <PageHeader title={`${d.documentNo} · ${d.kindLabel}`} sub={`${d.project ?? ""} · ${t(d.occurredAt)}`} crumbs={[CRUMB, { label: "Incidents", to: "/security/incidents" }, { label: d.documentNo }]}
      actions={<Space>{tag(d.severity)}{tag(d.status)}{d.actions.map((a: string) => <Button key={a} type={a === "close" ? "primary" : "default"} onClick={() => { setAct(a); form.setFieldsValue({ actionTaken: d.actionTaken }); }}>{NAMES[a]}</Button>)}</Space>} />
    <div className="sec-grid">
      <Card className="card" title="What happened"><Descriptions column={1} size="small" items={[
        { label: "Details", children: <span style={{ whiteSpace: "pre-wrap" }}>{d.description}</span> }, { label: "Place", children: [d.post?.name, d.location].filter(Boolean).join(" · ") || "—" },
        { label: "People involved", children: d.peopleInvolved || "—" }, { label: "Loss", children: d.lossAmount ? `₹${Number(d.lossAmount).toLocaleString("en-IN")}` : "—" },
        { label: "Police", children: d.policeInformed ? `Informed${d.firNo ? ` · FIR ${d.firNo}` : ""}` : "Not informed" }, { label: "Reported by", children: `${d.createdBy} · ${t(d.createdAt)}` }]} /></Card>
      <Card className="card" title="Action taken">{d.actionTaken ? <p style={{ whiteSpace: "pre-wrap" }}>{d.actionTaken}</p> : <span className="muted">Not yet</span>}
        {d.closedAt && <p className="muted">Closed by {d.closedBy} · {t(d.closedAt)}</p>}</Card>
      <Card className="card" title="Photos & FIR copy"><RecordAttachments ownerType="security.incident" record={d.id} entity={d.entityId} editable={d.status !== "closed"} inline title="Photos & FIR copy" /></Card>
    </div>
    <Modal open={!!act} title={act ? NAMES[act] : ""} onCancel={() => setAct(undefined)} onOk={() => form.submit()}>
      <Form form={form} layout="vertical" onFinish={run}>{act !== "reopen" && <Form.Item name="actionTaken" label="Action taken" rules={[{ required: act === "close", message: "Write what was done" }]}><Input.TextArea rows={4} /></Form.Item>}</Form>
    </Modal>
  </Space>;
}

// ---------------------------------------------------------------- setup

export function Posts() {
  const { message } = App.useApp(), qc = useQueryClient(), { pid, siteId, q, code } = useProject();
  const [edit, setEdit] = useState<any>(), [print, setPrint] = useState(false), [form] = Form.useForm(), [err, setErr] = useState("");
  const r = useList("sec-posts", `${A}/posts?${q}`), rows = r.data?.items ?? [];
  const run = async (v: any) => { setErr(""); try {
    if (edit?.id) await api(`${A}/posts/${edit.id}`, { method: "PATCH", body: { ...v, expectedVersion: edit.version } }); else await save(`${A}/posts`, { ...v, projectId: pid, siteId });
    setEdit(undefined); form.resetFields(); qc.invalidateQueries({ queryKey: ["sec-posts"] }); message.success("Saved"); } catch (e) { setErr(errorText(e)); } };
  const cps = rows.filter((p: any) => p.checkpoint && p.active);
  return <Space direction="vertical" className="full-width">
    <PageHeader title="Posts & checkpoints" sub="Gates and yards that need guards (with guards per shift) and patrol checkpoints with a printable QR" crumbs={[CRUMB, { label: "Posts" }]}
      actions={<Space>{cps.length > 0 && <Button icon={<PrinterOutlined />} onClick={() => setPrint(true)}>Print checkpoint QRs</Button>}{r.data?.canCreate && pid && <Button type="primary" icon={<PlusOutlined />} onClick={() => { setErr(""); setEdit({}); form.setFieldsValue({ kind: "main_gate", guardsDay: 1, guardsNight: 1, active: true }); }}>Add post</Button>}</Space>} />
    {!pid && <NoProject />}
    <Card className="card register-card"><Table rowKey="id" loading={r.isLoading} dataSource={rows} pagination={false} locale={{ emptyText: <Empty description="No posts — add the main gate first" /> }}
      columns={[{ title: "Post", render: (_: any, x: any) => <div className="vd-name"><b>{x.name}</b><small>{x.kindLabel}{x.site ? ` · ${x.site}` : ""}</small></div> },
        { title: "Guards (day / night)", render: (_: any, x: any) => x.checkpoint ? <Tag color="blue">Patrol QR</Tag> : `${x.guardsDay} / ${x.guardsNight}` },
        { title: "Instructions", dataIndex: "instructions", render: (v: string) => v || <span className="muted">—</span> }, { title: "", render: (_: any, x: any) => !x.active && <Tag>Inactive</Tag> },
        { title: "", width: 80, render: (_: any, x: any) => x.canEdit && <Button size="small" onClick={() => { setErr(""); setEdit(x); form.setFieldsValue(x); }}>Edit</Button> }]} /></Card>
    <Modal open={!!edit} title={edit?.id ? `Edit ${edit.name}` : "Add post"} onCancel={() => setEdit(undefined)} onOk={() => form.submit()} destroyOnHidden>
      {err && <Alert type="error" showIcon message={err} className="mb-12" />}
      <Form form={form} layout="vertical" onFinish={run}>
        <Form.Item name="name" label="Name" rules={[{ required: true }]}><Input placeholder="Main gate, Cement godown, Labour camp…" /></Form.Item>
        <Form.Item name="kind" label="Type"><Select options={r.data?.kinds ?? []} /></Form.Item>
        <Space><Form.Item name="guardsDay" label="Guards — day"><InputNumber min={0} max={50} /></Form.Item><Form.Item name="guardsNight" label="Guards — night"><InputNumber min={0} max={50} /></Form.Item></Space>
        <Form.Item name="instructions" label="Standing instructions"><Input.TextArea rows={3} placeholder="Check every truck's gate pass; no entry without helmet…" /></Form.Item>
        {edit?.id && <Form.Item name="active" label="Active" valuePropName="checked"><Switch /></Form.Item>}
      </Form>
    </Modal>
    <Modal open={print} title="Checkpoint QR codes" width={760} onCancel={() => setPrint(false)} footer={<Button type="primary" icon={<PrinterOutlined />} onClick={() => window.print()}>Print</Button>}>
      <div className="asset-labels">{cps.map((p: any) => <div key={p.id} className="asset-label"><QRCode type="svg" value={`${window.location.origin}/security/scan/${p.qr}`} size={120} bordered={false} errorLevel="M" />
        <div><b>{p.name}</b><small>{code} · Patrol checkpoint</small><small>Scan with phone camera on every round</small></div></div>)}</div>
    </Modal>
  </Space>;
}

export function Guards() {
  const { message } = App.useApp(), qc = useQueryClient(), { pid, q } = useProject();
  const [edit, setEdit] = useState<any>(), [form] = Form.useForm(), [err, setErr] = useState(""), [text, setText] = useState("");
  const r = useList("sec-guards", `${A}/guards?${q}`), rows = searchRows(r.data?.items ?? [], text);
  const run = async (v: any) => { setErr(""); try {
    const body = { ...v, policeVerifiedOn: v.policeVerifiedOn ? v.policeVerifiedOn.format("YYYY-MM-DD") : null };
    if (edit?.id) await api(`${A}/guards/${edit.id}`, { method: "PATCH", body: { ...body, expectedVersion: edit.version } }); else await save(`${A}/guards`, { ...body, projectId: pid });
    setEdit(undefined); form.resetFields(); qc.invalidateQueries({ queryKey: ["sec-guards"] }); message.success("Saved"); } catch (e) { setErr(errorText(e)); } };
  const verified = Form.useWatch("policeVerified", form);
  return <Space direction="vertical" className="full-width">
    <PageHeader title="Guards" sub="Own security staff and agency guards: contact, ID (last 4 digits), police verification and licence" crumbs={[CRUMB, { label: "Guards" }]}
      actions={r.data?.canCreate && pid && <Button type="primary" icon={<PlusOutlined />} onClick={() => { setErr(""); setEdit({}); form.setFieldsValue({ active: true }); }}>Add guard</Button>} />
    {!pid && <NoProject />}
    <RegisterOverview loading={r.isLoading} metrics={[{ label: "Active guards", value: (r.data?.items ?? []).filter((g: any) => g.active).length, hint: "on this project", tone: "green" },
      { label: "Not police verified", value: (r.data?.items ?? []).filter((g: any) => g.active && !g.policeVerified).length, hint: "get verification done", tone: "amber" },
      { label: "Supervisors", value: (r.data?.items ?? []).filter((g: any) => g.isSupervisor).length, hint: "shift in-charge", tone: "blue" }]} />
    <Card className="card register-card"><RegisterToolbar title="Guards" count={rows.length} text={text} onSearch={setText} onRefresh={() => r.refetch()} loading={r.isFetching} />
      <Table rowKey="id" loading={r.isLoading} dataSource={rows} pagination={{ defaultPageSize: 30, hideOnSinglePage: true }} locale={{ emptyText: <Empty description="No guards yet" /> }}
        columns={[{ title: "Guard", render: (_: any, x: any) => <div className="vd-name"><b>{x.name}{x.isSupervisor && <Tag color="blue" className="ml-6">Supervisor</Tag>}</b><small>{x.mobile}</small></div> },
          { title: "From", dataIndex: "source" }, { title: "ID", render: (_: any, x: any) => x.idLast4 ? `${(x.idType || "ID").replace(/_/g, " ")} ••${x.idLast4}` : "—" },
          { title: "Police verification", render: (_: any, x: any) => x.policeVerified ? <Tag color="green">Verified{x.policeVerifiedOn ? ` · ${dayjs(x.policeVerifiedOn).format("DD MMM YY")}` : ""}</Tag> : <Tag color="orange">Pending</Tag> },
          { title: "", render: (_: any, x: any) => !x.active && <Tag>Inactive</Tag> },
          { title: "", width: 80, render: (_: any, x: any) => x.canEdit && <Button size="small" onClick={() => { setErr(""); setEdit(x); form.setFieldsValue({ ...x, agencyName: x.agency ? undefined : x.agencyName, policeVerifiedOn: x.policeVerifiedOn ? dayjs(x.policeVerifiedOn) : undefined }); }}>Edit</Button> }]} /></Card>
    <Modal open={!!edit} title={edit?.id ? `Edit ${edit.name}` : "Add guard"} onCancel={() => setEdit(undefined)} onOk={() => form.submit()} destroyOnHidden>
      {err && <Alert type="error" showIcon message={err} className="mb-12" />}
      <Form form={form} layout="vertical" onFinish={run}>
        <Form.Item name="name" label="Name" rules={[{ required: true }]}><Input /></Form.Item>
        <Space.Compact className="full-width"><Form.Item name="mobile" label="Mobile" style={{ width: "50%" }}><Input inputMode="numeric" maxLength={10} /></Form.Item>
          <Form.Item name="agencyName" label="Security agency (blank = own staff)" style={{ width: "50%" }}><Input /></Form.Item></Space.Compact>
        <Space wrap><Form.Item name="idType" label="ID"><Select allowClear style={{ width: 160 }} options={r.data?.idTypes ?? []} /></Form.Item><Form.Item name="idNumber" label="ID number (last 4 kept)"><Input /></Form.Item></Space>
        <Space wrap><Form.Item name="policeVerified" valuePropName="checked"><Checkbox>Police verified</Checkbox></Form.Item>{verified && <Form.Item name="policeVerifiedOn" label="On"><DatePicker format="DD MMM YYYY" /></Form.Item>}</Space>
        <Form.Item name="licenceNo" label="Guard licence / training certificate"><Input /></Form.Item>
        <Space><Form.Item name="isSupervisor" valuePropName="checked"><Checkbox>Shift supervisor</Checkbox></Form.Item>{edit?.id && <Form.Item name="active" valuePropName="checked"><Checkbox>Active</Checkbox></Form.Item>}</Space>
      </Form>
    </Modal>
  </Space>;
}
