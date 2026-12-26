/** ⭐ HR-20 Daily work report (EOD): write today's work; the reporting manager rates it; HR sees the year summary for appraisals. */
import { useEffect, useState } from "react";
import dayjs, { type Dayjs } from "dayjs";
import { Alert, App, Button, Card, DatePicker, Descriptions, Drawer, Empty, Form, Input, InputNumber, Radio, Rate, Select, Space, Table as AntTable, Tabs, Tag } from "antd";
import { DeleteOutlined, DownloadOutlined, EditOutlined, PlusOutlined, RollbackOutlined, SendOutlined, StarOutlined, ThunderboltOutlined } from "@ant-design/icons";
import { useCtx } from "../../lib/context";
import RecordAttachments from "../../components/RecordAttachments";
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

type Line = { activity: string; projectId?: string | null; siteId?: string | null; hours?: number | null; qty?: number | null; unit?: string; taskId?: string | null; task?: string };
const blank = (projectId?: string | null): Line => ({ activity: "", projectId: projectId ?? null, siteId: null, hours: null, qty: null, unit: "" });

function ReportForm({ report, onSaved, onCancel, defaultDate }: { report?: any; onSaved: (x: any) => void; onCancel?: () => void; defaultDate?: Dayjs }) {
  const { entities, project } = useCtx();
  const projects = entities.flatMap(e => e.projects);
  const [lines, setLines] = useState<Line[]>(() => report?.lines?.length ? report.lines.map((l: any) => ({ ...l, hours: l.hours != null ? Number(l.hours) : null, qty: l.qty != null ? Number(l.qty) : null }))
    : report ? [] : [blank(project?.id)]);
  const [date, setDate] = useState<Dayjs>(defaultDate ?? dayjs());
  const [text, setText] = useState<string>(report && !report.lines?.length ? report.workDone : "");
  const [blockers, setBlockers] = useState(report?.blockers ?? ""), [plan, setPlan] = useState(report?.planNext ?? "");
  const [err, setErr] = useState(""), [busy, setBusy] = useState(false), [more, setMore] = useState(!!(report?.blockers || report?.planNext));
  const set = (i: number, patch: Partial<Line>) => setLines(v => v.map((l, j) => j === i ? { ...l, ...patch } : l));
  const fill = async () => {
    try {
      const r = await api<{ items: Line[] }>(`${A}/today-tasks?date=${date.format("YYYY-MM-DD")}`);
      if (!r.items.length) { setErr("No task updates on this day — add lines yourself"); return; }
      setLines(v => [...v.filter(l => l.activity.trim()), ...r.items.filter(x => !v.some(l => l.taskId && l.taskId === x.taskId)).map(x => ({ ...blank(x.projectId), ...x }))]);
      setErr("");
    } catch (e) { setErr(errorText(e)); }
  };
  const total = lines.reduce((n, l) => n + (l.hours ?? 0), 0);
  const save = async () => {
    const ls = lines.filter(l => l.activity.trim());
    if (!ls.length && !text.trim()) { setErr("Write at least one line of work"); return; }
    setBusy(true); setErr("");
    const body: any = { lines: ls.map(l => ({ activity: l.activity, projectId: l.projectId || null, siteId: l.siteId || null, hours: l.hours ?? null, qty: l.qty ?? null, unit: l.unit ?? "", taskId: l.taskId || null })),
      blockers, planNext: plan, ...(ls.length ? {} : { workDone: text, hours: null }) };
    if (ls.length && text.trim()) body.workDone = [ls.map(l => `• ${l.activity}`).join("\n"), text.trim()].join("\n");
    try {
      onSaved(report ? await api<any>(`${A}/${report.id}`, { method: "PATCH", body: { ...body, expectedVersion: report.version } })
        : await api<any>(A, { method: "POST", body: { ...body, date: date.format("YYYY-MM-DD") }, idempotencyKey: newKey() }));
      if (!report) { setLines([blank(project?.id)]); setText(""); setBlockers(""); setPlan(""); }
    } catch (e: any) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  return <div className="wr-form">
    {err && <Alert type="error" showIcon message={err} className="mb-12" />}
    {report?.status === "returned" && <Alert type="warning" showIcon className="mb-12" message="Sent back by your manager" description={report.returnNote} />}
    <div className="wr-top">
      {!report && <DatePicker format="DD-MM-YYYY" allowClear={false} value={date} onChange={(v) => v && setDate(v)} disabledDate={(d) => d.isAfter(dayjs(), "day") || d.isBefore(dayjs().subtract(7, "day"), "day")} />}
      <Button icon={<ThunderboltOutlined />} onClick={fill}>Fill from my tasks</Button>
      {total > 0 && <Tag color="blue">{total} h total</Tag>}
    </div>
    {lines.map((l, i) => { const p = projects.find(x => x.id === l.projectId); return <div key={i} className="wr-line">
      <Input.TextArea autoSize={{ minRows: 1, maxRows: 4 }} value={l.activity} onChange={e => set(i, { activity: e.target.value })} maxLength={500} placeholder={i ? "Next work" : "e.g. Pier P3 shuttering checked with AE"} autoFocus={!report && i === 0} />
      <div className="wr-line-meta">
        {projects.length > 0 && <Select allowClear placeholder="Project" value={l.projectId || undefined} onChange={(v) => set(i, { projectId: v ?? null, siteId: null })} options={projects.map(x => ({ value: x.id, label: x.code }))} style={{ width: 120 }} showSearch optionFilterProp="label" />}
        {p && p.sites.length > 0 && <Select allowClear placeholder="Site" value={l.siteId || undefined} onChange={(v) => set(i, { siteId: v ?? null })} options={p.sites.map(x => ({ value: x.id, label: x.name }))} style={{ width: 130 }} />}
        <InputNumber min={0} max={24} step={0.5} placeholder="Hours" value={l.hours ?? undefined} onChange={(v) => set(i, { hours: v ?? null })} style={{ width: 90 }} />
        <Space.Compact><InputNumber placeholder="Qty" value={l.qty ?? undefined} onChange={(v) => set(i, { qty: v ?? null })} style={{ width: 80 }} /><Input placeholder="cum / MT / nos" value={l.unit} onChange={e => set(i, { unit: e.target.value })} maxLength={20} style={{ width: 110 }} /></Space.Compact>
        {l.task && <Tag color="purple">{l.task}</Tag>}
        {lines.length > 1 && <Button type="text" icon={<DeleteOutlined />} onClick={() => setLines(v => v.filter((_, j) => j !== i))} />}
      </div>
    </div>; })}
    <Button type="dashed" icon={<PlusOutlined />} onClick={() => setLines(v => [...v, blank(v[v.length - 1]?.projectId ?? project?.id)])} block>Add work</Button>
    {(report && !report.lines?.length) || text ? <Input.TextArea className="mt-12" rows={3} value={text} onChange={e => setText(e.target.value)} maxLength={4000} placeholder="Other notes" /> : null}
    {!more ? <Button type="link" onClick={() => setMore(true)} style={{ paddingInline: 0 }}>+ Problems / plan for tomorrow</Button> : <div className="wr-more">
      <Input value={blockers} onChange={e => setBlockers(e.target.value)} maxLength={1000} placeholder="Problems / help needed — e.g. cement short at site" />
      <Input value={plan} onChange={e => setPlan(e.target.value)} maxLength={1000} placeholder="Plan for tomorrow" />
    </div>}
    <Space className="mt-12"><Button type="primary" loading={busy} icon={<SendOutlined />} onClick={save}>{report ? (report.status === "returned" ? "Send corrected report" : "Save") : "Submit report"}</Button>{onCancel && <Button onClick={onCancel}>Cancel</Button>}</Space>
  </div>;
}

const FLAG: Record<string, [string, string]> = { on_leave: ["On approved leave", "orange"], absent: ["Absent in attendance", "red"], hours_over_attendance: ["Hours more than attendance", "gold"] };

function ReportDetail({ id, onClose, onChanged }: { id?: string; onClose: () => void; onChanged: () => void }) {
  const { message } = App.useApp();
  const d = useQuery({ queryKey: ["work-report", id], queryFn: () => api<any>(`${A}/${id}`), enabled: !!id });
  const x = d.data, [editing, setEditing] = useState(false), [rating, setRating] = useState(0), [remark, setRemark] = useState(""), [busy, setBusy] = useState(false), [back, setBack] = useState("");
  const sendBack = async () => {
    setBusy(true);
    try { await api(`${A}/${id}/return`, { method: "POST", body: { note: back, expectedVersion: x.version } }); message.success("Sent back for correction"); setBack(""); d.refetch(); onChanged(); }
    catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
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
        <Space wrap>{x.status === "reviewed" ? stars(x.rating) : x.status === "returned" ? <Tag color="red">Sent back</Tag> : <Tag color="orange">Waiting for manager</Tag>}{x.late && <Tag>Written late</Tag>}{x.project && <Tag color="blue">{x.project}</Tag>}
          {x.flags.map((f: string) => <Tag key={f} color={FLAG[f]?.[1]}>{FLAG[f]?.[0] ?? f}</Tag>)}{x.attendance && <Tag>Attendance: {x.attendance.status.replace("_", " ")}{x.attendance.hours ? ` · ${x.attendance.hours} h` : ""}</Tag>}</Space>
        {x.status === "returned" && <Alert type="warning" showIcon message="Sent back for correction" description={x.returnNote} />}
        {x.lines?.length ? <Card size="small" title="Work done"><AntTable size="small" rowKey={(_: any, i?: number) => String(i)} pagination={false} dataSource={x.lines} columns={[
          { title: "Work", dataIndex: "activity", render: (v: string, l: any) => <>{v}{l.task && <Tag color="purple" style={{ marginLeft: 6 }}>{l.task}</Tag>}</> },
          { title: "Project / site", width: 150, render: (_: any, l: any) => [l.project, l.site].filter(Boolean).join(" / ") || "—" },
          { title: "Qty", width: 100, render: (_: any, l: any) => l.qty ? `${Number(l.qty)} ${l.unit}` : "—" },
          { title: "Hours", dataIndex: "hours", width: 70, align: "right" as const, render: (v: string) => v ?? "—" }]} /></Card>
          : <Card size="small" title="Work done"><div style={{ whiteSpace: "pre-wrap" }}>{x.workDone}</div></Card>}
        <RecordAttachments inline record={x.id} entity={x.entityId} ownerType="hr.workreport" editable={x.can.edit} basePath={`/work-report/${x.id}`} title="Site photos & files" />
        <Descriptions size="small" bordered column={1} items={[
          { key: "e", label: "Employee", children: `${x.employee.code} · ${x.employee.name} · ${x.employee.designation}` },
          { key: "m", label: "Reporting manager", children: x.manager || "—" },
          { key: "h", label: "Hours", children: x.hours ?? "—" },
          ...(x.blockers ? [{ key: "b", label: "Problems", children: x.blockers }] : []),
          ...(x.planNext ? [{ key: "p", label: "Plan for tomorrow", children: x.planNext }] : []),
          ...(x.status === "reviewed" ? [{ key: "r", label: "Manager remark", children: `${x.managerRemark || "—"} · ${x.reviewedBy}, ${dayjs(x.reviewedAt).format("DD-MM-YYYY HH:mm")}` }] : []),
        ]} />
        {x.can.return && <Card size="small" title="Something missing?"><Space.Compact className="full-width">
          <Input value={back} onChange={e => setBack(e.target.value)} maxLength={1000} placeholder="What to correct — e.g. add pour quantity for P3" />
          <Button danger disabled={!back.trim()} loading={busy} icon={<RollbackOutlined />} onClick={sendBack}>Send back</Button></Space.Compact></Card>}
        {(x.can.review || x.can.rerate) && <Card size="small" title={x.status === "reviewed" ? "Change rating" : "Rate this report"}>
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
          options={[{ value: "pending", label: "Not rated" }, { value: "returned", label: "Sent back" }, { value: "reviewed", label: "Rated" }, { value: "all", label: "All" }]} /></div></div>
    </RegisterToolbar>
    <Table rowKey="id" size="middle" bulk={bulk} onBulkDone={() => qc.invalidateQueries({ queryKey: ["work-reports"] })} loading={r.isLoading} dataSource={items}
      pagination={{ defaultPageSize: 50 }} scroll={{ x: 900 }} onRow={(x) => ({ onClick: () => onOpen(x.id), style: { cursor: "pointer" } })}
      locale={{ emptyText: <Empty description={scope === "team" ? (meta?.counts?.teamSize ? "Nothing to show" : "No one reports to you in HR records") : "No reports yet"} /> }}
      columns={[
        { title: "Day", dataIndex: "date", width: 110, render: day, sorter: (a: any, b: any) => a.date.localeCompare(b.date) },
        ...(scope === "team" ? [{ title: "Employee", dataIndex: ["employee", "name"], width: 200, render: (_: any, x: any) => <div className="vd-name"><b>{x.employee.name}</b><small>{x.employee.code} · {x.employee.designation}</small></div> }] : []),
        { title: "Work done", dataIndex: "workDone", ellipsis: true },
        { title: "Hours", dataIndex: "hours", width: 80, align: "right" as const, render: (v: string) => v ?? "—" },
        { title: "Rating", dataIndex: "rating", width: 150, render: (v: number, x: any) => x.status === "reviewed" ? stars(v) : x.status === "returned" ? <Tag color="red">Sent back</Tag> : <Tag color="orange">Not rated</Tag> },
        { title: "Check", width: 140, render: (_: any, x: any) => x.flags?.length ? x.flags.map((f: string) => <Tag key={f} color={FLAG[f]?.[1]}>{FLAG[f]?.[0] ?? f}</Tag>) : null },
      ]} />
  </Card>;
}

function Missing() {
  const [d, setD] = useState<Dayjs>(dayjs()), [text, setText] = useState("");
  const r = useQuery({ queryKey: ["work-reports", "missing", d.format("YYYY-MM-DD")], queryFn: () => api<any>(`${A}/missing?date=${d.format("YYYY-MM-DD")}`) });
  const items = (r.data?.items ?? []).filter((x: any) => !text.trim() || `${x.employee.name} ${x.employee.code} ${x.manager}`.toLowerCase().includes(text.trim().toLowerCase()));
  return <Card className="card register-card">
    <RegisterToolbar text={text} onSearch={setText} title={`Not sent · ${r.data ? `${r.data.submitted} of ${r.data.total} sent` : ""}`} count={items.length} onRefresh={() => r.refetch()} loading={r.isFetching}>
      <div className="filter-bar"><div className="filter-field"><label>Day</label><DatePicker size="small" format="DD-MM-YYYY" allowClear={false} value={d} onChange={(v) => v && setD(v)} disabledDate={(x) => x.isAfter(dayjs(), "day")} /></div></div>
    </RegisterToolbar>
    <Table rowKey={(x: any) => x.employee.id} size="middle" noSelect loading={r.isLoading} dataSource={items} pagination={{ defaultPageSize: 50 }} scroll={{ x: 700 }}
      locale={{ emptyText: <Empty description="Everyone has sent the report" /> }}
      columns={[
        { title: "Employee", render: (_: any, x: any) => <div className="vd-name"><b>{x.employee.name}</b><small>{x.employee.code} · {x.employee.designation}</small></div> },
        { title: "Reporting manager", dataIndex: "manager", width: 170, render: (v: string) => v || "—" },
        { title: "Attendance", width: 170, render: (_: any, x: any) => x.onLeave ? <Tag color="orange">On leave</Tag> : x.holiday ? <Tag>Holiday</Tag>
          : x.attendance ? <Tag color={x.attendance === "present" ? "green" : x.attendance === "absent" ? "red" : "gold"}>{x.attendance.replace("_", " ")}{x.workedHours ? ` · ${x.workedHours} h` : ""}</Tag> : <Tag>No punch</Tag> },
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
      {c.returned > 0 && <Alert type="warning" showIcon message={`${c.returned} report${c.returned > 1 ? "s" : ""} sent back by your manager — open and correct`} />}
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
    ...(can.team ? [{ key: "missing", label: "Not sent", children: <Missing /> }] : []),
    ...(can.team ? [{ key: "summary", label: "Appraisal summary", children: <Summary /> }] : []),
  ];
  return <Space direction="vertical" className="full-width">
    <PageHeader title="Daily Work Report" sub="Write what you did today — your reporting manager rates it and HR uses the year's record in appraisals"
      crumbs={loc.pathname.startsWith("/hr/") ? [{ label: "HR", to: "/hr" }, { label: "Work reports (EOD)" }] : [{ label: "Daily Work Report" }]} />
    {can.team && <RegisterOverview loading={!meta} metrics={[
      { label: "Not rated", value: c.pendingReview ?? 0, hint: "team reports waiting for you", tone: c.pendingReview ? "amber" : "slate", onClick: () => setTab("team") },
      { label: "Team today", value: c.teamToday ?? 0, hint: `reports today · ${c.teamSize ?? 0} in your team`, tone: "blue", onClick: () => setTab("missing") },
      ...(can.submit ? [{ label: "My report today", value: meta?.todayDone ? "Sent" : "Pending", hint: "submit before you leave", tone: (meta?.todayDone ? "green" : "amber") as any, onClick: () => setTab("mine") }] : []),
    ]} />}
    {meta && !tabs.length ? <Card><Empty description="Your login is not linked to an employee record — ask HR to link it to write daily reports." /></Card>
      : <Tabs activeKey={active} onChange={setTab} items={tabs} destroyOnHidden />}
    <ReportDetail id={open} onClose={() => setOpen(undefined)} onChanged={refresh} />
  </Space>;
}
