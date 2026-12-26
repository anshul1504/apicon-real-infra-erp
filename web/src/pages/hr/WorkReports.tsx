/** ⭐ HR-20 Daily work report (EOD): write today's work; the reporting manager rates it; HR sees the year summary for appraisals. */
import { useEffect, useState } from "react";
import dayjs, { type Dayjs } from "dayjs";
import { Alert, App, Button, Card, DatePicker, Descriptions, Drawer, Empty, Form, Input, InputNumber, Radio, Rate, Space, Table as AntTable, Tabs, Tag } from "antd";
import { DownloadOutlined, EditOutlined, SendOutlined, StarOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useSearchParams } from "react-router-dom";
import { Table, type BulkAction } from "../../components/DataTable";
import { api, errorText, newKey } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import RegisterOverview, { RegisterToolbar } from "../../components/RegisterOverview";
import { downloadCsv } from "../contracts/WorkOrders";

const A = "/work-reports";
const day = (v?: string | null) => v ? dayjs(v).format("DD-MM-YYYY") : "—";
const stars = (v?: number | null) => v ? <Rate disabled value={v} style={{ fontSize: 13 }} /> : <Tag>Not rated</Tag>;

function ReportForm({ report, onSaved, onCancel, defaultDate }: { report?: any; onSaved: (x: any) => void; onCancel?: () => void; defaultDate?: Dayjs }) {
  const [form] = Form.useForm(), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [more, setMore] = useState(!!(report?.blockers || report?.planNext));
  const save = async (v: any) => {
    setBusy(true); setErr("");
    const body = { workDone: v.workDone, hours: v.hours ?? null, blockers: v.blockers ?? "", planNext: v.planNext ?? "" };
    try {
      onSaved(report ? await api<any>(`${A}/${report.id}`, { method: "PATCH", body: { ...body, expectedVersion: report.version } })
        : await api<any>(A, { method: "POST", body: { ...body, date: (v.date as Dayjs).format("YYYY-MM-DD") }, idempotencyKey: newKey() }));
      if (!report) form.resetFields();
    } catch (e: any) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  return <Form form={form} layout="vertical" onFinish={save}
    initialValues={report ? { workDone: report.workDone, hours: report.hours != null ? Number(report.hours) : undefined, blockers: report.blockers, planNext: report.planNext } : { date: defaultDate ?? dayjs(), hours: 8 }}>
    {err && <Alert type="error" showIcon message={err} className="mb-12" />}
    {!report && <Form.Item name="date" label="Day" style={{ marginBottom: 12 }}>
      <DatePicker format="DD-MM-YYYY" allowClear={false} disabledDate={(d) => d.isAfter(dayjs(), "day") || d.isBefore(dayjs().subtract(7, "day"), "day")} /></Form.Item>}
    <Form.Item name="workDone" label="What did you do today?" rules={[{ required: true, whitespace: true, message: "Write your work" }]}>
      <Input.TextArea rows={4} maxLength={4000} showCount placeholder="e.g. Pier P3 shuttering checked, BBS for P4 sent to store, RA bill 5 measurements with client" autoFocus={!report} /></Form.Item>
    <Space wrap align="start">
      <Form.Item name="hours" label="Hours"><InputNumber min={0} max={24} step={0.5} style={{ width: 110 }} /></Form.Item>
      {!more && <Button type="link" onClick={() => setMore(true)} style={{ marginTop: 30 }}>+ Problems / plan for tomorrow</Button>}
    </Space>
    {more && <>
      <Form.Item name="blockers" label="Problems / help needed"><Input maxLength={1000} placeholder="e.g. Cement short at site" /></Form.Item>
      <Form.Item name="planNext" label="Plan for tomorrow"><Input maxLength={1000} /></Form.Item>
    </>}
    <div><Space><Button type="primary" htmlType="submit" loading={busy} icon={<SendOutlined />}>{report ? "Save" : "Submit report"}</Button>{onCancel && <Button onClick={onCancel}>Cancel</Button>}</Space></div>
  </Form>;
}

function ReportDetail({ id, onClose, onChanged }: { id?: string; onClose: () => void; onChanged: () => void }) {
  const { message } = App.useApp();
  const d = useQuery({ queryKey: ["work-report", id], queryFn: () => api<any>(`${A}/${id}`), enabled: !!id });
  const x = d.data, [editing, setEditing] = useState(false), [rating, setRating] = useState(0), [remark, setRemark] = useState(""), [busy, setBusy] = useState(false);
  useEffect(() => { setRating(x?.rating ?? 0); setRemark(x?.managerRemark ?? ""); setEditing(false); }, [x?.id, x?.version]);
  const review = async () => {
    setBusy(true);
    try { await api(`${A}/${id}/review`, { method: "POST", body: { rating, remark, expectedVersion: x.version } }); message.success("Rated"); d.refetch(); onChanged(); }
    catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  return <Drawer open={!!id} onClose={onClose} width={640} destroyOnHidden title={x ? `${x.employee.name} · ${day(x.date)}` : "Work report"}
    extra={x?.can.edit && !editing && <Button icon={<EditOutlined />} onClick={() => setEditing(true)}>Edit</Button>}>
    {!x ? <Empty description={d.isLoading ? "Loading…" : errorText(d.error)} /> : editing
      ? <ReportForm report={x} onCancel={() => setEditing(false)} onSaved={() => { message.success("Saved"); d.refetch(); onChanged(); }} />
      : <Space direction="vertical" className="full-width" size={16}>
        <Space wrap>{x.status === "reviewed" ? stars(x.rating) : <Tag color="orange">Waiting for manager</Tag>}{x.late && <Tag>Written late</Tag>}{x.project && <Tag color="blue">{x.project}</Tag>}</Space>
        <Card size="small" title="Work done"><div style={{ whiteSpace: "pre-wrap" }}>{x.workDone}</div></Card>
        <Descriptions size="small" bordered column={1} items={[
          { key: "e", label: "Employee", children: `${x.employee.code} · ${x.employee.name} · ${x.employee.designation}` },
          { key: "m", label: "Reporting manager", children: x.manager || "—" },
          { key: "h", label: "Hours", children: x.hours ?? "—" },
          ...(x.blockers ? [{ key: "b", label: "Problems", children: x.blockers }] : []),
          ...(x.planNext ? [{ key: "p", label: "Plan for tomorrow", children: x.planNext }] : []),
          ...(x.status === "reviewed" ? [{ key: "r", label: "Manager remark", children: `${x.managerRemark || "—"} · ${x.reviewedBy}, ${dayjs(x.reviewedAt).format("DD-MM-YYYY HH:mm")}` }] : []),
        ]} />
        {x.can.review && <Card size="small" title={x.status === "reviewed" ? "Change rating" : "Rate this report"}>
          <Space direction="vertical" className="full-width">
            <Rate value={rating} onChange={setRating} />
            <Input.TextArea rows={2} maxLength={1000} value={remark} onChange={(e) => setRemark(e.target.value)} placeholder="Remark (optional) — shown to the employee and HR" />
            <Button type="primary" icon={<StarOutlined />} disabled={!rating} loading={busy} onClick={review}>Save rating</Button>
          </Space></Card>}
      </Space>}
  </Drawer>;
}

function Reports({ scope, meta, onOpen }: { scope: "mine" | "team"; meta: any; onOpen: (id: string) => void }) {
  const qc = useQueryClient(), [st, setSt] = useState(scope === "team" ? "pending" : "all"), [text, setText] = useState("");
  const qs = new URLSearchParams({ scope, ...(st !== "all" ? { status: st } : {}), ...(text.trim() ? { search: text.trim() } : {}) }).toString();
  const r = useQuery({ queryKey: ["work-reports", qs], queryFn: () => api<any>(`${A}?${qs}`), placeholderData: (p) => p });
  const items = r.data?.items ?? [];
  const bulk: BulkAction<any>[] = scope === "team" ? [{ key: "rate", label: "Rate", icon: <StarOutlined />, when: (x: any) => x.can.review,
    form: <><Form.Item name="rating" label="Rating" rules={[{ required: true, message: "Give stars" }]}><Rate /></Form.Item><Form.Item name="remark" label="Remark"><Input maxLength={1000} /></Form.Item></>,
    run: (x: any, v: any) => api(`${A}/${x.id}/review`, { method: "POST", body: { rating: v.rating, remark: v.remark ?? "", expectedVersion: x.version } }) }] : [];
  return <Card className="card register-card">
    <RegisterToolbar title={scope === "mine" ? "My reports" : "Team reports"} count={items.length} text={text} onSearch={setText} onRefresh={() => r.refetch()} loading={r.isFetching}>
      <div className="filter-bar"><div className="filter-field"><label>Status</label>
        <Radio.Group size="small" value={st} onChange={(e) => setSt(e.target.value)} optionType="button" buttonStyle="solid"
          options={[{ value: "pending", label: "Not rated" }, { value: "reviewed", label: "Rated" }, { value: "all", label: "All" }]} /></div></div>
    </RegisterToolbar>
    <Table rowKey="id" size="middle" bulk={bulk} onBulkDone={() => qc.invalidateQueries({ queryKey: ["work-reports"] })} loading={r.isLoading} dataSource={items}
      pagination={{ defaultPageSize: 50 }} scroll={{ x: 900 }} onRow={(x) => ({ onClick: () => onOpen(x.id), style: { cursor: "pointer" } })}
      locale={{ emptyText: <Empty description={scope === "team" ? (meta?.counts?.teamSize ? "Nothing to show" : "No one reports to you in HR records") : "No reports yet"} /> }}
      columns={[
        { title: "Day", dataIndex: "date", width: 110, render: day, sorter: (a: any, b: any) => a.date.localeCompare(b.date) },
        ...(scope === "team" ? [{ title: "Employee", dataIndex: ["employee", "name"], width: 200, render: (_: any, x: any) => <div className="vd-name"><b>{x.employee.name}</b><small>{x.employee.code} · {x.employee.designation}</small></div> }] : []),
        { title: "Work done", dataIndex: "workDone", ellipsis: true },
        { title: "Hours", dataIndex: "hours", width: 80, align: "right" as const, render: (v: string) => v ?? "—" },
        { title: "Rating", dataIndex: "rating", width: 150, render: (v: number, x: any) => x.status === "reviewed" ? stars(v) : <Tag color="orange">Not rated</Tag> },
      ]} />
  </Card>;
}

function Summary() {
  const { message } = App.useApp();
  const fy = dayjs().month() >= 3 ? dayjs().month(3).date(1) : dayjs().subtract(1, "year").month(3).date(1);
  const [range, setRange] = useState<[Dayjs, Dayjs]>([fy, dayjs()]), [text, setText] = useState(""), [who, setWho] = useState<string>();
  const qs = `from=${range[0].format("YYYY-MM-DD")}&to=${range[1].format("YYYY-MM-DD")}`;
  const r = useQuery({ queryKey: ["work-report-summary", qs], queryFn: () => api<any>(`${A}/summary?${qs}`), placeholderData: (p) => p });
  const one = useQuery({ queryKey: ["work-report-summary", qs, who], queryFn: () => api<any>(`${A}/summary?${qs}&employee=${who}`), enabled: !!who });
  const items = (r.data?.items ?? []).filter((x: any) => !text.trim() || `${x.employee.name} ${x.employee.code} ${x.manager}`.toLowerCase().includes(text.trim().toLowerCase()));
  const p = one.data?.items?.[0];
  return <Card className="card register-card">
    <RegisterToolbar title="Appraisal summary" count={items.length} text={text} onSearch={setText} onRefresh={() => r.refetch()} loading={r.isFetching}
      actions={<Button icon={<DownloadOutlined />} onClick={() => downloadCsv(`${A}/summary?${qs}&export=csv`, "work-report-summary.csv").catch((e) => message.error(errorText(e)))}>Export</Button>}>
      <div className="filter-bar"><div className="filter-field"><label>Period</label>
        <DatePicker.RangePicker size="small" format="DD-MM-YYYY" allowClear={false} value={range} onChange={(v) => v && setRange(v as [Dayjs, Dayjs])} /></div></div>
    </RegisterToolbar>
    <Table rowKey={(x: any) => x.employee.id} size="middle" noSelect loading={r.isLoading} dataSource={items} pagination={{ defaultPageSize: 50 }} scroll={{ x: 900 }}
      onRow={(x: any) => ({ onClick: () => setWho(x.employee.id), style: { cursor: "pointer" } })}
      columns={[
        { title: "Employee", render: (_: any, x: any) => <div className="vd-name"><b>{x.employee.name}</b><small>{x.employee.code} · {x.employee.designation}</small></div> },
        { title: "Reporting manager", dataIndex: "manager", width: 170, render: (v: string) => v || "—" },
        { title: "Reports", width: 120, sorter: (a: any, b: any) => a.submitted - b.submitted, render: (_: any, x: any) => `${x.submitted} / ${x.workingDays}` },
        { title: "Filled", dataIndex: "submittedPct", width: 90, align: "right" as const, sorter: (a: any, b: any) => (a.submittedPct ?? -1) - (b.submittedPct ?? -1), render: (v: number) => v == null ? "—" : `${v}%` },
        { title: "On time", dataIndex: "onTime", width: 90, align: "right" as const },
        { title: "Avg rating", dataIndex: "avgRating", width: 120, sorter: (a: any, b: any) => (a.avgRating ?? 0) - (b.avgRating ?? 0), render: (v: number) => v == null ? "—" : `★ ${v}` },
        { title: "Hours", dataIndex: "hours", width: 90, align: "right" as const },
      ]} />
    <Drawer open={!!who} onClose={() => setWho(undefined)} width={640} title={p ? `${p.employee.name} · ${day(range[0].toISOString())} – ${day(range[1].toISOString())}` : "Summary"} destroyOnHidden>
      {!p ? <Empty description={one.isLoading ? "Loading…" : errorText(one.error)} /> : <Space direction="vertical" className="full-width" size={16}>
        <RegisterOverview metrics={[
          { label: "Reports", value: `${p.submitted}/${p.workingDays}`, hint: `${p.submittedPct ?? 0}% of working days`, tone: "blue" },
          { label: "Avg rating", value: p.avgRating ?? "—", hint: `${p.rated} rated`, tone: "green" },
          { label: "Missed days", value: p.missed, hint: `${p.onTime} on time`, tone: p.missed ? "amber" : "slate" },
        ]} />
        <Card size="small" title="Month-wise"><AntTable size="small" rowKey="month" pagination={false} dataSource={p.months}
          columns={[{ title: "Month", dataIndex: "month", render: (v: string) => dayjs(`${v}-01`).format("MMM YYYY") }, { title: "Reports", dataIndex: "submitted", align: "right" as const },
            { title: "Avg rating", dataIndex: "avgRating", align: "right" as const, render: (v: number) => v == null ? "—" : `★ ${v}` }]} /></Card>
        <Card size="small" title="Manager remarks">{p.remarks.length ? p.remarks.map((m: any, i: number) => <div key={i} className="mb-8"><b>{day(m.date)}</b> {m.rating ? `★ ${m.rating}` : ""} — {m.remark}</div>) : <Empty description="No remarks yet" />}</Card>
      </Space>}
    </Drawer>
  </Card>;
}

export default function WorkReports() {
  const { message } = App.useApp(), qc = useQueryClient(), loc = useLocation(), [sp, setSp] = useSearchParams();
  const meta = useQuery({ queryKey: ["work-reports", "meta"], queryFn: () => api<any>(`${A}?scope=mine&status=pending`) }).data;
  const [open, setOpen] = useState<string | undefined>(sp.get("open") ?? undefined);
  useEffect(() => { if (sp.get("open")) { const n = new URLSearchParams(sp); n.delete("open"); setSp(n, { replace: true }); } }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const can = meta?.can ?? {}, c = meta?.counts ?? {};
  const [tab, setTab] = useState<string>(), [earlier, setEarlier] = useState(false);
  const active = tab ?? (loc.pathname.startsWith("/hr/") && can.team ? "team" : can.submit ? "mine" : "team");
  const refresh = () => { qc.invalidateQueries({ queryKey: ["work-reports"] }); qc.invalidateQueries({ queryKey: ["work-report"] }); qc.invalidateQueries({ queryKey: ["work-report-summary"] }); };
  const tabs = [
    ...(can.submit ? [{ key: "mine", label: "My reports", children: <Space direction="vertical" className="full-width">
      <Card className="card" title={meta?.todayDone ? "Today's report sent ✓" : "Today's work"} size="small"
        extra={meta?.todayDone && !earlier && <Button size="small" onClick={() => setEarlier(true)}>Report for an earlier day</Button>}>
        {!meta?.me?.manager && <Alert type="warning" showIcon className="mb-12" message="No reporting manager set in your HR record — ask HR to add one so your reports get rated." />}
        {meta?.todayDone && !earlier ? <span className="muted">{meta?.me?.manager ? `${meta.me.manager} will rate it.` : "Sent."} Open it below to edit until it is rated.</span>
          : <ReportForm key={meta?.todayDone ? "earlier" : "today"} defaultDate={meta?.todayDone ? dayjs().subtract(1, "day") : dayjs()}
            onCancel={earlier ? () => setEarlier(false) : undefined} onSaved={() => { message.success("Report submitted"); setEarlier(false); refresh(); }} />}
      </Card>
      <Reports scope="mine" meta={meta} onOpen={setOpen} />
    </Space> }] : []),
    ...(can.team ? [{ key: "team", label: <span>Team reports{c.pendingReview ? <Tag color="orange" style={{ marginLeft: 6 }}>{c.pendingReview}</Tag> : null}</span>, children: <Reports scope="team" meta={meta} onOpen={setOpen} /> }] : []),
    ...(can.team ? [{ key: "summary", label: "Appraisal summary", children: <Summary /> }] : []),
  ];
  return <Space direction="vertical" className="full-width">
    <PageHeader title="Daily Work Report" sub="Write what you did today — your reporting manager rates it and HR uses the year's record in appraisals"
      crumbs={loc.pathname.startsWith("/hr/") ? [{ label: "HR", to: "/hr" }, { label: "Work reports (EOD)" }] : [{ label: "Daily Work Report" }]} />
    {can.team && <RegisterOverview loading={!meta} metrics={[
      { label: "Not rated", value: c.pendingReview ?? 0, hint: "team reports waiting for you", tone: c.pendingReview ? "amber" : "slate", onClick: () => setTab("team") },
      { label: "Team today", value: c.teamToday ?? 0, hint: `reports today · ${c.teamSize ?? 0} in your team`, tone: "blue" },
      ...(can.submit ? [{ label: "My report today", value: meta?.todayDone ? "Sent" : "Pending", hint: "submit before you leave", tone: (meta?.todayDone ? "green" : "amber") as any, onClick: () => setTab("mine") }] : []),
    ]} />}
    {meta && !tabs.length ? <Card><Empty description="Your login is not linked to an employee record — ask HR to link it to write daily reports." /></Card>
      : <Tabs activeKey={active} onChange={setTab} items={tabs} destroyOnHidden />}
    <ReportDetail id={open} onClose={() => setOpen(undefined)} onChanged={refresh} />
  </Space>;
}
