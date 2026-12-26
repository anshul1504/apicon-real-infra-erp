import { useEffect, useState } from "react";
import { Alert, App, Avatar, Button, DatePicker, Drawer, Empty, Input, InputNumber, Popconfirm, Select, Skeleton, Switch, Tag, TimePicker } from "antd";
import { CheckSquareOutlined, CloseOutlined, DeleteOutlined, PlusOutlined, SafetyCertificateOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs, { type Dayjs } from "dayjs";
import { api, errorText } from "../../lib/api";
import { initials } from "../../lib/nav";

export const CATS: Record<string, string> = {
  general: "General", site_execution: "Site execution", billing: "Billing / RA bill", purchase: "Purchase", qc: "Quality", design: "Design / drawings",
  plant: "Plant & machinery", hr: "HR", accounts: "Accounts", compliance: "Statutory / compliance", govt_liaison: "Govt liaison / NOC", tender: "Tender",
  safety: "Safety", other: "Other",
};
export const catOptions = Object.entries(CATS).map(([value, label]) => ({ value, label }));
type Person = { id: string; name: string; jobTitle?: string; role?: string; self?: boolean; recent?: boolean };

/** People picker shared by assign / repeating / watchers (watch = anyone in the company). */
export function PeopleSelect({ value, onChange, multiple, watch, placeholder, exclude }: { value?: any; onChange: (v: any) => void; multiple?: boolean; watch?: boolean; placeholder?: string; exclude?: string[] }) {
  const [search, setSearch] = useState("");
  const q = useQuery({ queryKey: ["wt-people", search, !!watch], queryFn: () => api<{ items: Person[] }>(`/work-tasks/people?q=${encodeURIComponent(search)}${watch ? "&for=watch" : ""}`) });
  return <Select mode={multiple ? "multiple" : undefined} showSearch value={value} onChange={onChange} onSearch={setSearch} filterOption={false} placeholder={placeholder ?? "Search a person"}
    style={{ width: "100%" }} size="large" loading={q.isFetching} maxTagCount="responsive" allowClear={multiple}
    options={(q.data?.items ?? []).filter(p => !exclude?.includes(p.id)).map(p => ({ value: p.id, title: p.name,
      label: <span className="wt-opt"><Avatar size={24} style={{ background: "#EEF1FA", color: "#465AA3", fontSize: 11 }}>{initials(p.name)}</Avatar><span><b>{p.name}{p.self ? " (me)" : ""}</b><small>{p.jobTitle || p.role}{p.recent ? " · recent" : ""}</small></span></span> }))} />;
}

function Steps({ steps, setSteps }: { steps: string[]; setSteps: (f: (v: string[]) => string[]) => void }) {
  const [step, setStep] = useState("");
  const add = () => { const s = step.trim(); if (s && steps.length < 50) { setSteps(v => [...v, s]); setStep(""); } };
  return <>
    {steps.map((s, i) => <div key={i} className="wt-step"><CheckSquareOutlined /><span>{s}</span><CloseOutlined onClick={() => setSteps(v => v.filter((_, j) => j !== i))} /></div>)}
    <Input value={step} onChange={e => setStep(e.target.value)} onPressEnter={add} onBlur={add} maxLength={200} placeholder="Add a step — press Enter" prefix={<PlusOutlined />} />
  </>;
}

/* ---------------- Dashboard ---------------- */
export function TaskDashboard({ onPerson }: { onPerson: (id: string) => void }) {
  const [range, setRange] = useState<[Dayjs, Dayjs]>([dayjs().subtract(30, "day"), dayjs()]);
  const q = useQuery({ queryKey: ["wt-dash", range[0].format("YYYY-MM-DD"), range[1].format("YYYY-MM-DD")],
    queryFn: () => api<any>(`/work-tasks/dashboard?from=${range[0].format("YYYY-MM-DD")}&to=${range[1].format("YYYY-MM-DD")}`) });
  const d = q.data;
  if (q.isError) return <Alert type="error" showIcon message={errorText(q.error)} />;
  const t = d?.totals ?? {};
  const max = Math.max(1, ...(d?.byCategory ?? []).map((x: any) => x.active));
  return <div className="wt-dash">
    <div className="wt-bar"><DatePicker.RangePicker value={range} allowClear={false} format="DD MMM YY" onChange={(v) => v && setRange(v as [Dayjs, Dayjs])} /><small className="muted">Assigned, done & on-time count tasks given in this period · Active / overdue are as of now</small></div>
    {q.isLoading ? <div className="wt-card"><Skeleton active style={{ padding: 20 }} /></div> : <>
      <div className="wt-stats">
        {[["Active", t.active, "blue"], ["Overdue", t.overdue, "red"], ["Escalated", t.escalated, "red"], ["Assigned", t.assigned, "blue"], ["Done", t.done, "green"],
          ["On time", t.onTime == null ? "–" : `${t.onTime}%`, "green"], ["Extensions", t.extensions, "amber"]].map(([l, n, tone]) =>
          <div key={l as string} className={`wt-stat wt-stat--${tone}`}><span><b>{n ?? 0}</b><small>{l}</small></span></div>)}
      </div>
      <div className="wt-dash-grid">
        <div className="wt-card wt-dash-people">
          <h4>People</h4>
          <table className="wt-table"><thead><tr><th>#</th><th>Person</th><th>Active</th><th>Overdue</th><th>Oldest late</th><th>Assigned</th><th>Done</th><th>On time</th><th>Ext.</th></tr></thead>
            <tbody>{(d?.people ?? []).map((p: any, i: number) => <tr key={p.id} onClick={() => onPerson(p.id)}>
              <td>{i + 1}</td><td><b>{p.name}</b><small>{p.jobTitle}</small></td><td>{p.active}</td><td className={p.overdue ? "late" : ""}>{p.overdue || "–"}</td>
              <td className={p.oldestDays > 7 ? "late" : ""}>{p.oldestDays ? `${p.oldestDays} d` : "–"}</td><td>{p.assigned}</td><td>{p.done}</td>
              <td>{p.onTime == null ? "–" : <Tag color={p.onTime >= 80 ? "green" : p.onTime >= 50 ? "gold" : "red"}>{p.onTime}%</Tag>}</td><td>{p.extensions || "–"}</td></tr>)}
              {!d?.people?.length && <tr><td colSpan={9}><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No tasks in this period" /></td></tr>}</tbody></table>
        </div>
        <div className="wt-dash-side">
          <div className="wt-card"><h4>Overdue ageing</h4>
            {Object.entries(d?.ageing ?? {}).map(([k, n]: any) => <div key={k} className="wt-bar-row"><span>{k} days</span><i style={{ width: `${Math.min(100, n * 10)}%`, background: k === "15+" ? "#DC3545" : k === "8-15" ? "#E08E0B" : "#FFB539" }} /><b>{n}</b></div>)}</div>
          <div className="wt-card"><h4>By kind of work</h4>
            {(d?.byCategory ?? []).map((c: any) => <div key={c.key} className="wt-bar-row"><span>{CATS[c.key] ?? c.key}</span><i style={{ width: `${100 * c.active / max}%` }} /><b>{c.active}{c.overdue ? <em> · {c.overdue} late</em> : null}</b></div>)}
            {!d?.byCategory?.length && <small className="muted">No active work</small>}</div>
          <div className="wt-card"><h4>By department</h4>
            {(d?.byDepartment ?? []).map((c: any) => <div key={c.key} className="wt-bar-row"><span style={{ textTransform: "capitalize" }}>{String(c.key).replace(/_/g, " ")}</span><i style={{ width: `${100 * c.active / Math.max(1, d.byDepartment[0].active)}%` }} /><b>{c.active}{c.overdue ? <em> · {c.overdue} late</em> : null}</b></div>)}</div>
        </div>
      </div>
    </>}
  </div>;
}

export function PersonDrawer({ id, onClose }: { id: string | null; onClose: () => void }) {
  const [range, setRange] = useState<[Dayjs, Dayjs]>([dayjs().startOf("year").month() >= 3 ? dayjs().month(3).startOf("month") : dayjs().subtract(1, "year").month(3).startOf("month"), dayjs()]);
  const q = useQuery({ queryKey: ["wt-person", id, range[0].format("YYYY-MM-DD"), range[1].format("YYYY-MM-DD")], enabled: !!id,
    queryFn: () => api<any>(`/work-tasks/person/${id}?from=${range[0].format("YYYY-MM-DD")}&to=${range[1].format("YYYY-MM-DD")}`) });
  const d = q.data;
  return <Drawer open={!!id} onClose={onClose} width={460} title={d?.person?.name ?? "Work record"} destroyOnHidden>
    <DatePicker.RangePicker value={range} allowClear={false} format="DD MMM YY" onChange={(v) => v && setRange(v as [Dayjs, Dayjs])} style={{ width: "100%", marginBottom: 12 }} />
    {q.isError ? <Alert type="error" message={errorText(q.error)} /> : !d ? <Skeleton active /> : <div className="wt-facts">
      {[["Tasks given", d.assigned], ["Finished", d.done], ["On time (with approved extensions)", d.onTime == null ? "–" : `${d.onTime}%`],
        ["First target kept", d.firstDateKept == null ? "–" : `${d.firstDateKept}%`], ["Extensions asked", d.extensions], ["Average delay", `${d.avgDelayDays} days`], ["Still open & late", d.openLate]].map(([l, v]) =>
        <div key={l as string}><span>{l}</span><b>{v}</b></div>)}
      <div><span>Kind of work</span><b>{Object.entries(d.byCategory ?? {}).map(([k, n]) => `${CATS[k] ?? k} ${n}`).join(" · ") || "–"}</b></div>
    </div>}
    <small className="muted">Also shown to HR and the reviewer inside the appraisal.</small>
  </Drawer>;
}

/* ---------------- Repeating duties ---------------- */
const FREQ: Record<string, string> = { daily: "Every day", weekly: "Every week", monthly: "Every month", quarterly: "Every quarter", yearly: "Every year" };
const WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const ruleText = (r: any) => r.freq === "daily" ? "Every day (Mon–Sat)" : r.freq === "weekly" ? `Every ${WD[r.weekday ?? 0]}` : r.freq === "monthly" ? `Monthly on ${r.dayOfMonth === 31 ? "last day" : r.dayOfMonth}`
  : r.freq === "quarterly" ? `Quarterly on ${r.dayOfMonth} (from ${MON[(r.month ?? 1) - 1]})` : `Yearly on ${r.dayOfMonth} ${MON[(r.month ?? 4) - 1]}`;
/** Common duties of a govt bridge contractor, one tap to fill. */
const PRESETS: { title: string; category: string; freq: string; weekday?: number; dayOfMonth?: number; month?: number; leadDays: number; checklist?: string[] }[] = [
  { title: "Daily progress report (DPR) with site photos", category: "site_execution", freq: "daily", leadDays: 0 },
  { title: "Weekly site safety walk", category: "safety", freq: "weekly", weekday: 5, leadDays: 0, checklist: ["Barricading & signage", "PPE", "Scaffold / staging", "Electrical"] },
  { title: "Monthly RA bill to client", category: "billing", freq: "monthly", dayOfMonth: 25, leadDays: 5, checklist: ["Joint measurement", "MB entries", "Abstract & covering letter", "Submit & take receipt"] },
  { title: "GST return (GSTR-3B)", category: "compliance", freq: "monthly", dayOfMonth: 20, leadDays: 3 },
  { title: "TDS deposit", category: "compliance", freq: "monthly", dayOfMonth: 7, leadDays: 2 },
  { title: "PF / ESI deposit", category: "compliance", freq: "monthly", dayOfMonth: 15, leadDays: 2 },
  { title: "Quarterly TDS return", category: "compliance", freq: "quarterly", dayOfMonth: 31, month: 1, leadDays: 7 },
];

export function Recurring({ canAssign }: { canAssign: boolean }) {
  const { message } = App.useApp(); const qc = useQueryClient();
  const q = useQuery({ queryKey: ["wt-rec"], queryFn: () => api<{ items: any[] }>("/work-tasks/recurring") });
  const [edit, setEdit] = useState<any>(null);
  const toggle = async (r: any, active: boolean) => { try { await api(`/work-tasks/recurring/${r.id}`, { method: "PATCH", body: { active } }); qc.invalidateQueries({ queryKey: ["wt-rec"] }); } catch (e) { message.error(errorText(e)); } };
  return <>
    <div className="wt-bar">{canAssign && <Button type="primary" icon={<PlusOutlined />} onClick={() => setEdit({})}>Repeating duty</Button>}<small className="muted">A task is created for each person before every due date · Sunday / holiday moves to the previous working day</small></div>
    <div className="wt-card">
      {q.isLoading ? <Skeleton active style={{ padding: 20 }} /> : !q.data?.items.length ? <Empty style={{ padding: 40 }} image={Empty.PRESENTED_IMAGE_SIMPLE} description="No repeating duties" /> :
        q.data.items.map(r => <div key={r.id} className={`wt-row ${r.active ? "" : "is-off"}`} onClick={() => canAssign && setEdit(r)}>
          <i className="wt-pri" style={{ background: r.active ? "#465AA3" : "#C9CFDD" }} />
          <div className="wt-main"><b>{r.title}{r.proofRequired && <SafetyCertificateOutlined style={{ color: "#367A3F", marginLeft: 6 }} />}</b>
            <small>{ruleText(r)} · {dayjs(`2000-01-01T${r.dueTime}`).format("h:mm A")} · {CATS[r.category]} · {r.assignees.map((a: any) => a.name).join(", ")}</small></div>
          <span className="wt-due">Next: {r.active ? dayjs(r.nextDue).format("DD MMM") : "paused"}</span>
          {canAssign && <span onClick={e => e.stopPropagation()}><Switch size="small" checked={r.active} onChange={(v) => toggle(r, v)} /></span>}
        </div>)}
    </div>
    <RecurringDrawer r={edit} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); qc.invalidateQueries({ queryKey: ["wt-rec"] }); }} />
  </>;
}

function RecurringDrawer({ r, onClose, onSaved }: { r: any; onClose: () => void; onSaved: () => void }) {
  const { message } = App.useApp();
  const [f, setF] = useState<any>({}); const [steps, setSteps] = useState<string[]>([]); const [busy, setBusy] = useState(false);
  useEffect(() => { if (r) { setF(r.id ? { ...r, assigneeIds: r.assignees.map((a: any) => a.id) } : { freq: "monthly", dayOfMonth: 25, weekday: 5, month: 4, dueTime: "18:00", leadDays: 2, category: "general", priority: "normal", assigneeIds: [] }); setSteps(r.checklist ?? []); } }, [r]);
  const set = (k: string, v: any) => setF((x: any) => ({ ...x, [k]: v }));
  const save = async () => {
    if (!f.title?.trim() || !f.assigneeIds?.length) { message.warning("Write the duty and choose who does it"); return; }
    setBusy(true);
    try {
      const body = { title: f.title, description: f.description ?? "", category: f.category, priority: f.priority, assigneeIds: f.assigneeIds, freq: f.freq, weekday: f.weekday, dayOfMonth: f.dayOfMonth,
        month: f.month, dueTime: typeof f.dueTime === "string" ? f.dueTime.slice(0, 5) : f.dueTime, leadDays: f.leadDays, checklist: steps, proofRequired: !!f.proofRequired };
      await api(r.id ? `/work-tasks/recurring/${r.id}` : "/work-tasks/recurring", { method: r.id ? "PATCH" : "POST", body });
      message.success("Saved"); onSaved();
    } catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  return <Drawer open={!!r} onClose={onClose} width={480} title={r?.id ? "Repeating duty" : "New repeating duty"} destroyOnHidden extra={<Button type="primary" loading={busy} onClick={save}>Save</Button>}>
    <div className="wt-form">
      {!r?.id && <div className="wt-chips wt-presets">{PRESETS.map(p => <button key={p.title} type="button" onClick={() => { setF((x: any) => ({ ...x, ...p })); setSteps(p.checklist ?? []); }}>{p.title}</button>)}</div>}
      <label>Duty</label>
      <Input value={f.title} onChange={e => set("title", e.target.value)} maxLength={200} placeholder="e.g. Monthly RA bill to client" />
      <label>Who does it</label>
      <PeopleSelect multiple value={f.assigneeIds} onChange={(v) => set("assigneeIds", v)} />
      <label>Repeats</label>
      <div className="wt-chips">{Object.entries(FREQ).map(([k, l]) => <button key={k} type="button" className={f.freq === k ? "on" : ""} onClick={() => set("freq", k)}>{l}</button>)}</div>
      {f.freq === "weekly" && <div className="wt-chips">{WD.map((w, i) => <button key={w} type="button" className={f.weekday === i ? "on" : ""} onClick={() => set("weekday", i)}>{w}</button>)}</div>}
      {["monthly", "quarterly", "yearly"].includes(f.freq) && <div className="wt-inline">
        <span>Day</span><InputNumber min={1} max={31} value={f.dayOfMonth} onChange={(v) => set("dayOfMonth", v)} />
        {f.freq !== "monthly" && <><span>{f.freq === "quarterly" ? "Starting month" : "Month"}</span><Select value={f.month} onChange={(v) => set("month", v)} style={{ width: 90 }} options={MON.map((m, i) => ({ value: i + 1, label: m }))} /></>}
      </div>}
      <div className="wt-inline">
        <span>Target time</span><TimePicker format="h:mm A" use12Hours minuteStep={15} allowClear={false} value={dayjs(`2000-01-01T${String(f.dueTime ?? "18:00").slice(0, 5)}`)} onChange={(v) => v && set("dueTime", v.format("HH:mm"))} />
        <span>Give task</span><InputNumber min={0} max={30} value={f.leadDays} onChange={(v) => set("leadDays", v ?? 0)} addonAfter="days before" style={{ width: 150 }} />
      </div>
      <label>Kind of work</label>
      <Select value={f.category} onChange={(v) => set("category", v)} options={catOptions} />
      <label className="wt-switch"><Switch size="small" checked={!!f.proofRequired} onChange={(v) => set("proofRequired", v)} /> Proof needed to mark done (photo / receipt / challan)</label>
      <label>Checklist</label>
      <Steps steps={steps} setSteps={setSteps} />
      {r?.id && <Popconfirm title="Stop this duty? Tasks already made stay." onConfirm={async () => { await api(`/work-tasks/recurring/${r.id}`, { method: "DELETE" }); onSaved(); }}>
        <Button danger icon={<DeleteOutlined />} style={{ alignSelf: "flex-start" }}>Stop duty</Button></Popconfirm>}
    </div>
  </Drawer>;
}

/* ---------------- Templates ---------------- */
export function Templates({ canAssign, onUse }: { canAssign: boolean; onUse: (id: string) => void }) {
  const qc = useQueryClient(); const { message } = App.useApp();
  const q = useQuery({ queryKey: ["wt-tpl"], queryFn: () => api<{ items: any[] }>("/work-tasks/templates") });
  const [edit, setEdit] = useState<any>(null); const [steps, setSteps] = useState<string[]>([]); const [busy, setBusy] = useState(false);
  useEffect(() => { if (edit) setSteps(edit.checklist ?? []); }, [edit]);
  const save = async () => {
    if (!edit.name?.trim()) { message.warning("Name the template"); return; }
    setBusy(true);
    try {
      await api(edit.id ? `/work-tasks/templates/${edit.id}` : "/work-tasks/templates", { method: edit.id ? "PATCH" : "POST",
        body: { name: edit.name, category: edit.category ?? "general", description: edit.description ?? "", priority: edit.priority ?? "normal", days: edit.days ?? 1, checklist: steps, proofRequired: !!edit.proofRequired } });
      setEdit(null); qc.invalidateQueries({ queryKey: ["wt-tpl"] });
    } catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  return <>
    <div className="wt-bar">{canAssign && <Button type="primary" icon={<PlusOutlined />} onClick={() => setEdit({ days: 1, category: "general" })}>Template</Button>}<small className="muted">Ready-made tasks with checklist — pick one while assigning</small></div>
    <div className="wt-card">
      {q.isLoading ? <Skeleton active style={{ padding: 20 }} /> : !q.data?.items.length ? <Empty style={{ padding: 40 }} image={Empty.PRESENTED_IMAGE_SIMPLE} description="No templates" /> :
        q.data.items.map(t => <div key={t.id} className="wt-row" onClick={() => canAssign && setEdit(t)}>
          <i className="wt-pri" style={{ background: "#465AA3" }} />
          <div className="wt-main"><b>{t.name}</b><small>{CATS[t.category]} · {t.days} day{t.days > 1 ? "s" : ""} · {t.checklist.length} steps{t.proofRequired ? " · proof" : ""}</small></div>
          {canAssign && <span className="wt-acts" onClick={e => e.stopPropagation()}><Button size="small" type="primary" onClick={() => onUse(t.id)}>Assign</Button></span>}
        </div>)}
    </div>
    <Drawer open={!!edit} onClose={() => setEdit(null)} width={460} title={edit?.id ? "Template" : "New template"} destroyOnHidden
      extra={<Button type="primary" loading={busy} onClick={save}>Save</Button>}>
      {edit && <div className="wt-form">
        <label>Name</label><Input value={edit.name} onChange={e => setEdit({ ...edit, name: e.target.value })} maxLength={120} placeholder="e.g. Forest / railway NOC follow-up" />
        <label>Kind of work</label><Select value={edit.category} onChange={(v) => setEdit({ ...edit, category: v })} options={catOptions} />
        <div className="wt-inline"><span>Days to finish</span><InputNumber min={1} max={365} value={edit.days} onChange={(v) => setEdit({ ...edit, days: v ?? 1 })} /></div>
        <label className="wt-switch"><Switch size="small" checked={!!edit.proofRequired} onChange={(v) => setEdit({ ...edit, proofRequired: v })} /> Proof needed to mark done</label>
        <label>Checklist</label><Steps steps={steps} setSteps={setSteps} />
        <label>Details</label><Input.TextArea value={edit.description} onChange={e => setEdit({ ...edit, description: e.target.value })} autoSize={{ minRows: 2 }} />
        {edit.id && <Popconfirm title="Delete template?" onConfirm={async () => { await api(`/work-tasks/templates/${edit.id}`, { method: "DELETE" }); setEdit(null); qc.invalidateQueries({ queryKey: ["wt-tpl"] }); }}>
          <Button danger icon={<DeleteOutlined />} style={{ alignSelf: "flex-start" }}>Delete</Button></Popconfirm>}
      </div>}
    </Drawer>
  </>;
}
