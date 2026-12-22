import { useEffect, useMemo, useState } from "react";
import { Alert, App, Avatar, Button, Checkbox, DatePicker, Drawer, Empty, Input, Progress, Segmented, Select, Skeleton, Space, Spin, Tag, Timeline, Tooltip } from "antd";
import { AppstoreOutlined, BarsOutlined, CheckCircleOutlined, CheckSquareOutlined, ClockCircleOutlined, CloseOutlined, FireOutlined, LinkOutlined,
  PlayCircleOutlined, PlusOutlined, RedoOutlined, SendOutlined, SwapOutlined, UnorderedListOutlined, WarningOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import dayjs, { type Dayjs } from "dayjs";
import { api, errorText } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import { initials } from "../../lib/nav";
import TodoPanel from "./Todo";

type Person = { id: string; name: string; jobTitle?: string; role?: string; recent?: boolean; self?: boolean };
type Item = { id: string; text: string; done: boolean; doneBy: string; doneAt?: string };
type Task = { id: string; documentNo: string; title: string; description: string; status: string; priority: string; dueAt: string; overdue: boolean;
  assignee: Person; assignedBy: Person; createdAt: string; doneAt?: string; closedAt?: string; startedAt?: string; project: string; link: string; linkLabel: string;
  version: number; mine: boolean; can: string[]; checklist: { done: number; total: number };
  updates?: { kind: string; note: string; at: string; by: string }[]; items?: Item[]; canEditItems?: boolean };

const PRI: Record<string, string> = { urgent: "#DC3545", high: "#E08E0B", normal: "#465AA3", low: "#9AA5C9" };
const ST: Record<string, [string, string]> = { open: ["Open", "blue"], in_progress: ["In progress", "processing"], done: ["To check", "gold"], closed: ["Closed", "success"], cancelled: ["Cancelled", "default"] };
const KIND: Record<string, string> = { assigned: "Assigned", started: "Started", done: "Marked done", reopened: "Reopened", closed: "Checked & closed", cancelled: "Cancelled", reassigned: "Reassigned", comment: "Comment" };
const COLS: [string, string, string][] = [["open", "Open", "#465AA3"], ["in_progress", "In progress", "#2F80ED"], ["done", "To check", "#E08E0B"], ["closed", "Closed", "#367A3F"]];
const due = (d: string) => { const x = dayjs(d); return x.isSame(dayjs(), "day") ? `Today ${x.format("h:mm A")}` : x.isSame(dayjs().add(1, "day"), "day") ? `Tomorrow ${x.format("h:mm A")}` : x.isSame(dayjs().subtract(1, "day"), "day") ? `Yesterday ${x.format("h:mm A")}` : x.format("DD MMM, h:mm A"); };
const when = (t: Task) => { if (t.status !== "open" && t.status !== "in_progress") return "x"; const d = dayjs(t.dueAt), now = dayjs();
  return d.isBefore(now) ? "overdue" : d.isSame(now, "day") ? "today" : d.isSame(now.add(1, "day"), "day") ? "tomorrow" : d.isBefore(now.endOf("week")) ? "week" : "later"; };
const BUCKETS: [string, string][] = [["overdue", "Overdue"], ["today", "Due today"], ["tomorrow", "Tomorrow"], ["week", "This week"], ["later", "Later"], ["x", ""]];

export default function Tasks() {
  const [params, setParams] = useSearchParams();
  const view = params.get("view") || "mine";
  const status = params.get("status") || "active";
  const layout = params.get("layout") || "list";
  const [q, setQ] = useState("");
  const [assign, setAssign] = useState(params.get("assign") === "1");
  const openId = params.get("id");
  const qc = useQueryClient();
  const setP = (k: Record<string, string>) => { const p = new URLSearchParams(params); Object.entries(k).forEach(([a, b]) => b ? p.set(a, b) : p.delete(a)); setParams(p, { replace: true }); };
  const isTodo = view === "todo";
  const st = layout === "board" ? "board" : status;
  const list = useQuery({ queryKey: ["work-tasks", view, st, q], enabled: !isTodo, queryFn: () => api<any>(`/work-tasks?box=${view}&status=${st}&q=${encodeURIComponent(q)}`) });
  const meta = useQuery({ queryKey: ["work-tasks", "meta"], queryFn: () => api<any>(`/work-tasks?box=mine&status=active&limit=1`), staleTime: 60_000 });
  const d = list.data;
  const canAssign = !!(d ?? meta.data)?.canAssign, isAdmin = !!(d ?? meta.data)?.isAdmin;
  const refresh = () => qc.invalidateQueries({ queryKey: ["work-tasks"] });
  const open = (id: string | null) => setP({ id: id || "" });
  const c = d?.counts;

  const STATS = [
    { k: "active", label: "Active", n: c?.active, icon: <UnorderedListOutlined />, tone: "blue" },
    { k: "today", label: "Due today", n: c?.today, icon: <ClockCircleOutlined />, tone: "amber" },
    { k: "overdue", label: "Overdue", n: c?.overdue, icon: <WarningOutlined />, tone: "red" },
    { k: "done", label: view === "mine" ? "Waiting for check" : "To check", n: c?.done, icon: <CheckCircleOutlined />, tone: "gold" },
    { k: "closed", label: "Closed this week", n: c?.closedWeek, icon: <CheckSquareOutlined />, tone: "green" },
  ];

  return (
    <div className="wt">
      <PageHeader title="Work Tasks" sub="Your to-do list and the work you give or receive" crumbs={[{ label: "Workspace" }, { label: "Work Tasks" }]}
        actions={canAssign && <Button type="primary" icon={<PlusOutlined />} onClick={() => setAssign(true)}>Assign task</Button>} />

      <nav className="wt-views">
        {[["todo", "My To-Do"], ["mine", "My tasks"], ...(canAssign ? [["assigned", "Assigned by me"]] : []), ...(isAdmin ? [["all", "Everyone"]] : [])].map(([k, l]) =>
          <button key={k} className={view === k ? "on" : ""} onClick={() => setP({ view: k === "mine" ? "" : k, status: "", id: "" })}>{l}</button>)}
      </nav>

      {isTodo ? <TodoPanel canAssign={canAssign} /> : <>
        <div className="wt-stats">
          {STATS.map(s => <button key={s.k} className={`wt-stat wt-stat--${s.tone} ${layout !== "board" && status === s.k ? "on" : ""}`} onClick={() => setP({ status: s.k === "active" ? "" : s.k, layout: "" })}>
            <span className="wt-stat-ic">{s.icon}</span><span><b>{s.n ?? "–"}</b><small>{s.label}</small></span></button>)}
        </div>

        <div className="wt-bar">
          {layout !== "board" && <Segmented value={status} onChange={(v) => setP({ status: v === "active" ? "" : String(v) })}
            options={[{ label: "Active", value: "active" }, { label: "Today", value: "today" }, { label: "Overdue", value: "overdue" }, { label: "To check", value: "done" }, { label: "Closed", value: "closed" }, { label: "Cancelled", value: "cancelled" }]} />}
          <Input.Search allowClear placeholder="Search task, number or person" onSearch={setQ} style={{ maxWidth: 280 }} />
          <Segmented className="wt-layout" value={layout} onChange={(v) => setP({ layout: v === "list" ? "" : String(v) })}
            options={[{ value: "list", icon: <BarsOutlined />, label: "List" }, { value: "board", icon: <AppstoreOutlined />, label: "Board" }]} />
        </div>

        {list.isError && <Alert type="error" showIcon message={errorText(list.error)} />}
        {list.isLoading ? <div className="wt-card"><Skeleton active paragraph={{ rows: 6 }} style={{ padding: 20 }} /></div>
          : layout === "board" ? <Board items={d?.items ?? []} view={view} onOpen={open} onDone={refresh} />
          : <ListView items={d?.items ?? []} view={view} status={status} onOpen={open} onDone={refresh} />}
      </>}

      <AssignDrawer open={assign} onClose={() => { setAssign(false); setP({ assign: "", link: "", label: "" }); }}
        prefill={{ link: params.get("link") || "", label: params.get("label") || "" }} onSaved={(id) => { setAssign(false); refresh(); setP({ view: "assigned", status: "", layout: "", id, assign: "" }); }} />
      <TaskDrawer id={openId} onClose={() => open(null)} onChanged={refresh} />
    </div>
  );
}

function ListView({ items, view, status, onOpen, onDone }: { items: Task[]; view: string; status: string; onOpen: (id: string) => void; onDone: () => void }) {
  if (!items.length) return <div className="wt-card"><Empty style={{ padding: 48 }} image={Empty.PRESENTED_IMAGE_SIMPLE}
    description={view === "mine" ? (status === "active" ? "No work assigned to you" : "Nothing here") : "No tasks"} /></div>;
  const grouped = status === "active" ? BUCKETS.map(([k, l]) => [k, l, items.filter(t => when(t) === k)] as const).filter(([, , l]) => l.length) : [["x", "", items] as const];
  return <div className="wt-card">
    {grouped.map(([k, l, list]) => <section key={k}>
      {l && <div className={`wt-group wt-group--${k}`}>{k === "overdue" ? <FireOutlined /> : null}{l}<b>{list.length}</b></div>}
      {list.map(t => <TaskRow key={t.id} t={t} view={view} onOpen={() => onOpen(t.id)} onDone={onDone} />)}
    </section>)}
  </div>;
}

function Board({ items, view, onOpen, onDone }: { items: Task[]; view: string; onOpen: (id: string) => void; onDone: () => void }) {
  const act = useAct(onDone);
  return <div className="wt-board">
    {COLS.map(([k, l, color]) => { const col = items.filter(t => t.status === k); return (
      <div key={k} className="wt-col">
        <div className="wt-col-head"><i style={{ background: color }} />{l}<b>{col.length}</b></div>
        <div className="wt-col-body">
          {col.length === 0 && <div className="wt-col-empty">Nothing</div>}
          {col.map(t => <div key={t.id} className={`wt-kcard ${t.overdue ? "late" : ""}`} onClick={() => onOpen(t.id)}>
            <div className="wt-kcard-top"><span className="wt-pri-dot" style={{ background: PRI[t.priority] }} title={`${t.priority} priority`} />{t.documentNo}{t.project && <em>{t.project}</em>}</div>
            <b>{t.title}</b>
            {t.checklist.total > 0 && <Progress percent={Math.round(100 * t.checklist.done / t.checklist.total)} size="small" format={() => `${t.checklist.done}/${t.checklist.total}`} strokeColor={color} />}
            <div className="wt-kcard-foot">
              <Who p={view === "mine" ? t.assignedBy : t.assignee} small />
              <span className={`wt-due ${t.overdue ? "late" : ""}`}><ClockCircleOutlined /> {k === "closed" && t.closedAt ? dayjs(t.closedAt).format("DD MMM") : due(t.dueAt)}</span>
            </div>
            {(t.can.includes("start") || t.can.includes("done") || t.can.includes("close")) && <div className="wt-kcard-acts" onClick={e => e.stopPropagation()}>
              {t.can.includes("start") && <Button size="small" icon={<PlayCircleOutlined />} onClick={() => act(t, "start")}>Start</Button>}
              {t.can.includes("done") && <Button size="small" type="primary" icon={<CheckCircleOutlined />} onClick={() => act(t, "done")}>Done</Button>}
              {t.can.includes("close") && <Button size="small" type="primary" onClick={() => act(t, "close")}>Close</Button>}
            </div>}
          </div>)}
        </div>
      </div>); })}
  </div>;
}

function Who({ p, small }: { p: Person; small?: boolean }) {
  return <span className="wt-who"><Avatar size={small ? 20 : 22} style={{ background: "#EEF1FA", color: "#465AA3", fontSize: small ? 10 : 11 }}>{initials(p?.name)}</Avatar>{p?.name}</span>;
}

function useAct(onDone: () => void) {
  const { message } = App.useApp();
  return async (t: Task, action: string, extra: any = {}) => {
    try {
      const out = await api<Task>(`/work-tasks/${t.id}/act`, { method: "POST", body: { action, expectedVersion: t.version, ...extra } });
      message.success({ start: "Started", done: "Marked done — assigner will check", close: "Checked & closed", reopen: "Reopened", cancel: "Cancelled", reassign: "Reassigned", comment: "Comment added" }[action] ?? "Done");
      onDone(); return out;
    } catch (e) { message.error(errorText(e)); }
  };
}

function TaskRow({ t, view, onOpen, onDone }: { t: Task; view: string; onOpen: () => void; onDone: () => void }) {
  const act = useAct(onDone);
  const [s, c] = ST[t.status] ?? [t.status, "default"];
  return (
    <div className={`wt-row ${t.overdue ? "late" : ""}`} onClick={onOpen}>
      <i className="wt-pri" style={{ background: PRI[t.priority] }} />
      <div className="wt-main">
        <b>{t.title}{(t.priority === "urgent" || t.priority === "high") && <span className="wt-pri-tag" style={{ color: PRI[t.priority], borderColor: PRI[t.priority] }}>{t.priority}</span>}</b>
        <small>{t.documentNo}{t.project ? ` · ${t.project}` : ""} · {view === "mine" ? <>from <Who p={t.assignedBy} small /></> : <>to <Who p={t.assignee} small /></>}{t.link && <> · <LinkOutlined /> {t.linkLabel || "record"}</>}</small>
      </div>
      {t.checklist.total > 0 && <Tooltip title="Checklist"><span className="wt-prog"><Progress type="circle" size={22} percent={Math.round(100 * t.checklist.done / t.checklist.total)} showInfo={false} strokeWidth={12} />{t.checklist.done}/{t.checklist.total}</span></Tooltip>}
      <span className={`wt-due ${t.overdue ? "late" : ""}`}><ClockCircleOutlined /> {due(t.dueAt)}</span>
      <Tag color={c} className="wt-tag">{s}</Tag>
      <span className="wt-acts" onClick={(e) => e.stopPropagation()}>
        {t.can.includes("start") && <Button size="small" icon={<PlayCircleOutlined />} onClick={() => act(t, "start")}>Start</Button>}
        {t.can.includes("done") && <Button size="small" type="primary" icon={<CheckCircleOutlined />} onClick={() => act(t, "done")}>Done</Button>}
        {t.can.includes("close") && <Button size="small" type="primary" onClick={() => act(t, "close")}>Close</Button>}
      </span>
    </div>
  );
}

function AssignDrawer({ open, onClose, onSaved, prefill }: { open: boolean; onClose: () => void; onSaved: (id: string) => void; prefill: { link: string; label: string } }) {
  const { message } = App.useApp();
  const [title, setTitle] = useState(""); const [who, setWho] = useState<string>(); const [when, setWhen] = useState<string>("tomorrow");
  const [date, setDate] = useState<Dayjs | null>(null); const [pri, setPri] = useState("normal"); const [more, setMore] = useState(false);
  const [desc, setDesc] = useState(""); const [busy, setBusy] = useState(false); const [search, setSearch] = useState("");
  const [steps, setSteps] = useState<string[]>([]); const [step, setStep] = useState("");
  const people = useQuery({ queryKey: ["wt-people", search], enabled: open, queryFn: () => api<{ items: Person[] }>(`/work-tasks/people?q=${encodeURIComponent(search)}`) });
  useEffect(() => { if (open) { setTitle(prefill.label ? `Follow up: ${prefill.label}` : ""); setWho(undefined); setWhen("tomorrow"); setDate(null); setPri("normal"); setMore(!!prefill.link); setDesc(""); setSteps([]); setStep(""); } }, [open]);
  const dueAt = useMemo(() => when === "today" ? dayjs().hour(18).minute(0).second(0) : when === "week" ? dayjs().endOf("week").hour(18).minute(0) : when === "pick" ? date : null, [when, date]);
  const addStep = () => { const s = step.trim(); if (s && steps.length < 50) { setSteps(v => [...v, s]); setStep(""); } };
  const save = async () => {
    if (!title.trim() || !who) { message.warning("Write the task and choose a person"); return; }
    setBusy(true);
    try {
      const all = step.trim() ? [...steps, step.trim()] : steps;
      const t = await api<Task>("/work-tasks", { method: "POST", body: { title, assigneeId: who, priority: pri, description: desc, ...(dueAt ? { dueAt: dueAt.toISOString() } : {}),
        ...(all.length ? { checklist: all } : {}), ...(prefill.link ? { link: prefill.link, linkLabel: prefill.label } : {}) } });
      message.success(`Assigned ${t.documentNo} — ${t.assignee.name} is notified`); onSaved(t.id);
    } catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <Drawer open={open} onClose={onClose} title="Assign task" width={480} destroyOnHidden
      extra={<Button type="primary" icon={<SendOutlined />} loading={busy} onClick={save}>Assign</Button>}>
      <div className="wt-form">
        <label>What needs to be done</label>
        <Input.TextArea autoFocus value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} autoSize={{ minRows: 2, maxRows: 4 }} placeholder="e.g. Collect cube test reports for pier P3" />
        <label>Assign to</label>
        <Select showSearch value={who} onChange={setWho} onSearch={setSearch} filterOption={false} placeholder="Search a person" style={{ width: "100%" }} size="large"
          loading={people.isFetching} notFoundContent={people.isFetching ? <Spin size="small" /> : "No one found"}
          options={(people.data?.items ?? []).map((p) => ({ value: p.id, label: <span className="wt-opt"><Avatar size={24} style={{ background: "#EEF1FA", color: "#465AA3", fontSize: 11 }}>{initials(p.name)}</Avatar><span><b>{p.name}{p.self ? " (me)" : ""}</b><small>{p.jobTitle || p.role}{p.recent ? " · recent" : ""}</small></span></span> }))} />
        <label>Due</label>
        <div className="wt-chips">
          {[["today", "Today 6 PM"], ["tomorrow", "Tomorrow 6 PM"], ["week", "This week"], ["pick", "Pick date"]].map(([k, l]) =>
            <button key={k} type="button" className={when === k ? "on" : ""} onClick={() => setWhen(k)}>{l}</button>)}
        </div>
        {when === "pick" && <DatePicker showTime={{ format: "h:mm A", minuteStep: 15 }} format="DD MMM YYYY, h:mm A" value={date} onChange={setDate} style={{ width: "100%" }} disabledDate={(d) => d.isBefore(dayjs(), "day")} />}
        <label>Priority</label>
        <div className="wt-chips">
          {["normal", "high", "urgent", "low"].map((p) => <button key={p} type="button" className={pri === p ? "on" : ""} style={pri === p ? { background: PRI[p], borderColor: PRI[p] } : {}} onClick={() => setPri(p)}>{p[0].toUpperCase() + p.slice(1)}</button>)}
        </div>
        {!more ? <Button type="link" style={{ padding: 0, alignSelf: "flex-start" }} onClick={() => setMore(true)}>+ Details or checklist</Button> : <>
          <label>Checklist (optional)</label>
          {steps.map((s, i) => <div key={i} className="wt-step"><CheckSquareOutlined /><span>{s}</span><CloseOutlined onClick={() => setSteps(v => v.filter((_, j) => j !== i))} /></div>)}
          <Input value={step} onChange={e => setStep(e.target.value)} onPressEnter={addStep} maxLength={200} placeholder="Add a step — press Enter" prefix={<PlusOutlined />} />
          <label>Details (optional)</label>
          <Input.TextArea value={desc} onChange={(e) => setDesc(e.target.value)} autoSize={{ minRows: 3 }} maxLength={4000} />
          {prefill.link && <div className="wt-link"><LinkOutlined /> About: <Link to={prefill.link}>{prefill.label || prefill.link}</Link></div>}
        </>}
      </div>
    </Drawer>
  );
}

function Checklist({ t, onChanged }: { t: Task; onChanged: () => void }) {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const items = t.items ?? [];
  const put = (d: Task) => { qc.setQueryData(["work-task", t.id], d); onChanged(); };
  const call = async (path: string, method: string, body?: any) => { try { put(await api<Task>(path, { method, body })); } catch (e) { message.error(errorText(e)); } };
  const add = () => { const s = text.trim(); if (!s) return; setText(""); call(`/work-tasks/${t.id}/items`, "POST", { texts: [s] }); };
  if (!items.length && !t.canEditItems) return null;
  const pct = items.length ? Math.round(100 * items.filter(i => i.done).length / items.length) : 0;
  return <div className="wt-cl">
    <div className="wt-cl-head"><h4><CheckSquareOutlined /> Checklist</h4>{items.length > 0 && <span>{items.filter(i => i.done).length} of {items.length}</span>}</div>
    {items.length > 0 && <Progress percent={pct} size="small" showInfo={false} strokeColor={pct === 100 ? "#367A3F" : "#465AA3"} />}
    {items.map(i => <div key={i.id} className={`wt-cl-row ${i.done ? "is-done" : ""}`}>
      <Checkbox checked={i.done} disabled={!t.canEditItems} onChange={e => call(`/work-tasks/${t.id}/items/${i.id}`, "PATCH", { done: e.target.checked })}>{i.text}</Checkbox>
      {i.done && i.doneBy && <small>{i.doneBy} · {dayjs(i.doneAt).format("DD MMM")}</small>}
      {t.canEditItems && <Button type="text" size="small" icon={<CloseOutlined />} className="wt-cl-del" onClick={() => call(`/work-tasks/${t.id}/items/${i.id}`, "DELETE")} />}
    </div>)}
    {t.canEditItems && <Input variant="borderless" className="wt-cl-add" value={text} onChange={e => setText(e.target.value)} onPressEnter={add} maxLength={200} placeholder="Add a step" prefix={<PlusOutlined />} />}
  </div>;
}

function TaskDrawer({ id, onClose, onChanged }: { id: string | null; onClose: () => void; onChanged: () => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["work-task", id], enabled: !!id, queryFn: () => api<Task>(`/work-tasks/${id}`) });
  const act = useAct(() => { onChanged(); qc.invalidateQueries({ queryKey: ["work-task", id] }); });
  const [note, setNote] = useState(""); const [to, setTo] = useState<string>();
  const people = useQuery({ queryKey: ["wt-people", ""], enabled: !!q.data?.can.includes("reassign"), queryFn: () => api<{ items: Person[] }>(`/work-tasks/people`) });
  const t = q.data;
  const go = async (a: string, extra: any = {}) => { if (t && await act(t, a, { note, ...extra })) { setNote(""); setTo(undefined); } };
  const [s, c] = t ? (ST[t.status] ?? [t.status, "default"]) : ["", ""];
  const steps = t ? [["Assigned", t.createdAt], ["Started", t.startedAt], ["Done", t.doneAt], ["Closed", t.closedAt]] as const : [];
  return (
    <Drawer open={!!id} onClose={onClose} width={560} title={t ? <Space>{t.documentNo}<Tag color={c}>{s}</Tag></Space> : "Task"} destroyOnHidden>
      {!t ? <Spin /> : <div className="wt-detail">
        <h2 style={{ borderLeft: `4px solid ${PRI[t.priority]}` }}>{t.title}</h2>
        {t.status !== "cancelled" && <div className="wt-flow">{steps.map(([l, at], i) => <div key={l} className={at ? "on" : ""}><i>{at ? <CheckCircleOutlined /> : i + 1}</i><span>{l}</span>{at && <small>{dayjs(at).format("DD MMM")}</small>}</div>)}</div>}
        <div className="wt-facts">
          <div><span>Assigned to</span><Who p={t.assignee} /></div>
          <div><span>Assigned by</span><Who p={t.assignedBy} /></div>
          <div><span>Due</span><b className={t.overdue ? "late" : ""}>{due(t.dueAt)}{t.overdue ? " · overdue" : ""}</b></div>
          <div><span>Priority</span><b style={{ color: PRI[t.priority] }}>{t.priority[0].toUpperCase() + t.priority.slice(1)}</b></div>
          {t.project && <div><span>Project</span><b>{t.project}</b></div>}
        </div>
        {t.description && <p className="wt-desc">{t.description}</p>}
        {t.link && <div className="wt-link"><LinkOutlined /> About: <Link to={t.link}>{t.linkLabel || "Open record"}</Link></div>}
        <Checklist t={t} onChanged={onChanged} />
        {t.can.length > 0 && <div className="wt-box">
          <Input.TextArea value={note} onChange={(e) => setNote(e.target.value)} autoSize={{ minRows: 2 }} placeholder={t.can.includes("done") ? "Note (optional) — what was done" : "Write a note or comment"} maxLength={2000} />
          <Space wrap>
            {t.can.includes("start") && <Button icon={<PlayCircleOutlined />} onClick={() => go("start")}>Start</Button>}
            {t.can.includes("done") && <Button type="primary" icon={<CheckCircleOutlined />} onClick={() => go("done")}>Mark done</Button>}
            {t.can.includes("close") && <Button type="primary" icon={<CheckCircleOutlined />} onClick={() => go("close")}>Checked — close</Button>}
            {t.can.includes("reopen") && <Tooltip title="Needs a note"><Button icon={<RedoOutlined />} disabled={!note.trim()} onClick={() => go("reopen")}>Reopen</Button></Tooltip>}
            {t.can.includes("comment") && <Button disabled={!note.trim()} onClick={() => go("comment")}>Comment</Button>}
            {t.can.includes("cancel") && <Tooltip title="Needs a note"><Button danger disabled={!note.trim()} onClick={() => go("cancel")}>Cancel task</Button></Tooltip>}
          </Space>
          {t.can.includes("reassign") && <Space.Compact style={{ width: "100%" }}>
            <Select showSearch optionFilterProp="label" value={to} onChange={setTo} placeholder="Reassign to…" style={{ flex: 1 }}
              options={(people.data?.items ?? []).filter((p) => p.id !== t.assignee.id).map((p) => ({ value: p.id, label: p.name }))} />
            <Button icon={<SwapOutlined />} disabled={!to} onClick={() => go("reassign", { assigneeId: to })}>Reassign</Button>
          </Space.Compact>}
        </div>}
        <h4>Activity</h4>
        <Timeline items={(t.updates ?? []).slice().reverse().map((u) => ({ color: u.kind === "closed" ? "green" : u.kind === "reopened" || u.kind === "cancelled" ? "red" : "blue",
          children: <div><b>{KIND[u.kind] ?? u.kind}</b> · {u.by}<div className="muted">{dayjs(u.at).format("DD MMM, h:mm A")}</div>{u.note && <div className="wt-note">“{u.note}”</div>}</div> }))} />
      </div>}
    </Drawer>
  );
}
