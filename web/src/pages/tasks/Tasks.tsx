import { useEffect, useMemo, useState } from "react";
import { Alert, App, Avatar, Button, Checkbox, DatePicker, Drawer, Empty, Input, Progress, Segmented, Select, Skeleton, Slider, Space, Spin, Switch, Tag, Timeline, Tooltip } from "antd";
import { AppstoreOutlined, BarsOutlined, CheckCircleOutlined, CheckSquareOutlined, ClockCircleOutlined, CloseOutlined, EyeOutlined, FireOutlined, LinkOutlined, NodeIndexOutlined,
  PlayCircleOutlined, PlusOutlined, RedoOutlined, RiseOutlined, SafetyCertificateOutlined, SendOutlined, SwapOutlined, UnorderedListOutlined, WarningOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import dayjs, { type Dayjs } from "dayjs";
import { api, errorText } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import { initials } from "../../lib/nav";
import TodoPanel from "./Todo";
import RecordAttachments from "../../components/RecordAttachments";
import { CATS, PeopleSelect, PersonDrawer, Recurring, TaskDashboard, Templates, catOptions } from "./TaskInsights";

type Person = { id: string; name: string; jobTitle?: string; role?: string; recent?: boolean; self?: boolean };
type Item = { id: string; text: string; done: boolean; doneBy: string; doneAt?: string };
type Task = { id: string; documentNo: string; title: string; description: string; status: string; priority: string; dueAt: string; overdue: boolean;
  assignee: Person; assignedBy: Person; createdAt: string; doneAt?: string; closedAt?: string; startedAt?: string; project: string; link: string; linkLabel: string;
  version: number; mine: boolean; can: string[]; checklist: { done: number; total: number };
  category: string; department: string; progress: number; originalDueAt?: string; parentId?: string | null; proofRequired: boolean; source: string; escalated: number;
  grouped: boolean; entityId: string; lastUpdateAt?: string; subtaskCount?: number | null;
  updates?: { kind: string; note: string; at: string; by: string; progress?: number | null }[]; items?: Item[]; canEditItems?: boolean;
  watchers?: Person[]; extensions?: { id: number; fromDue: string; toDue: string; reason: string; status: string; note: string; by: string; decidedBy: string; at: string }[];
  subtasks?: Task[]; parent?: { id: string; title: string; documentNo: string } | null; proofCount?: number; canAttach?: boolean; group?: number };

const PRI: Record<string, string> = { urgent: "#DC3545", high: "#E08E0B", normal: "#465AA3", low: "#9AA5C9" };
const ST: Record<string, [string, string]> = { open: ["Open", "blue"], in_progress: ["In progress", "processing"], done: ["To check", "gold"], closed: ["Closed", "success"], cancelled: ["Cancelled", "default"] };
const KIND: Record<string, string> = { assigned: "Assigned", started: "Started", progress: "Update", done: "Marked done", reopened: "Reopened", closed: "Checked & closed", cancelled: "Cancelled",
  reassigned: "Reassigned", comment: "Comment", extension_asked: "More time asked", extension_approved: "Extension approved", extension_rejected: "Extension not approved",
  redated: "Target date changed", watchers: "Watchers", escalated: "Escalated" };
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
  const cat = params.get("category") || "";
  const special = ["todo", "dashboard", "recurring", "templates"].includes(view);
  const list = useQuery({ queryKey: ["work-tasks", view, st, q, cat], enabled: !special, queryFn: () => api<any>(`/work-tasks?box=${view}&status=${st}&q=${encodeURIComponent(q)}${cat ? `&category=${cat}` : ""}`) });
  const [person, setPerson] = useState<string | null>(null); const [tpl, setTpl] = useState<string>();
  const meta = useQuery({ queryKey: ["work-tasks", "meta"], queryFn: () => api<any>(`/work-tasks?box=mine&status=active&limit=1`), staleTime: 60_000 });
  const d = list.data;
  const m = d ?? meta.data;
  const canAssign = !!m?.canAssign, isAdmin = !!m?.isAdmin, seesAll = !!m?.seesAll, hasTeam = !!m?.hasTeam, pendingExt = m?.pendingExtensions ?? 0;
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
        actions={canAssign && <Button type="primary" icon={<PlusOutlined />} onClick={() => { setTpl(undefined); setAssign(true); }}>Assign task</Button>} />

      <nav className="wt-views">
        {[["todo", "My To-Do"], ["mine", "My tasks"], ...(canAssign ? [["assigned", "Assigned by me"]] : []), ...(hasTeam ? [["team", "My team"]] : []), ["watching", "Watching"],
          ...(isAdmin || seesAll ? [["all", "Everyone"]] : []), ...(canAssign || hasTeam || seesAll ? [["dashboard", "Dashboard"]] : []), ["recurring", "Repeating"], ...(canAssign ? [["templates", "Templates"]] : [])].map(([k, l]) =>
          <button key={k} className={view === k ? "on" : ""} onClick={() => setP({ view: k === "mine" ? "" : k, status: "", id: "", category: "" })}>{l}{k === "assigned" && pendingExt > 0 && <b className="wt-badge">{pendingExt}</b>}</button>)}
      </nav>

      {isTodo ? <TodoPanel canAssign={canAssign} /> : view === "dashboard" ? <TaskDashboard onPerson={setPerson} /> : view === "recurring" ? <Recurring canAssign={canAssign} />
        : view === "templates" ? <Templates canAssign={canAssign} onUse={(id) => { setTpl(id); setAssign(true); }} /> : <>
        <div className="wt-stats">
          {STATS.map(s => <button key={s.k} className={`wt-stat wt-stat--${s.tone} ${layout !== "board" && status === s.k ? "on" : ""}`} onClick={() => setP({ status: s.k === "active" ? "" : s.k, layout: "" })}>
            <span className="wt-stat-ic">{s.icon}</span><span><b>{s.n ?? "–"}</b><small>{s.label}</small></span></button>)}
        </div>

        <div className="wt-bar">
          {layout !== "board" && <Segmented value={status} onChange={(v) => setP({ status: v === "active" ? "" : String(v) })}
            options={[{ label: "Active", value: "active" }, { label: "Today", value: "today" }, { label: "Overdue", value: "overdue" }, { label: "To check", value: "done" },
              { label: "More time asked", value: "extension" }, { label: "Escalated", value: "escalated" }, { label: "Closed", value: "closed" }, { label: "Cancelled", value: "cancelled" }]} />}
          <Select allowClear placeholder="Kind of work" value={cat || undefined} onChange={(v) => setP({ category: v || "" })} options={catOptions} style={{ width: 170 }} />
          <Input.Search allowClear placeholder="Search task, number or person" onSearch={setQ} style={{ maxWidth: 260 }} />
          <Segmented className="wt-layout" value={layout} onChange={(v) => setP({ layout: v === "list" ? "" : String(v) })}
            options={[{ value: "list", icon: <BarsOutlined />, label: "List" }, { value: "board", icon: <AppstoreOutlined />, label: "Board" }]} />
        </div>

        {list.isError && <Alert type="error" showIcon message={errorText(list.error)} />}
        {list.isLoading ? <div className="wt-card"><Skeleton active paragraph={{ rows: 6 }} style={{ padding: 20 }} /></div>
          : layout === "board" ? <Board items={d?.items ?? []} view={view} onOpen={open} onDone={refresh} />
          : <ListView items={d?.items ?? []} view={view} status={status} onOpen={open} onDone={refresh} />}
      </>}

      <AssignDrawer open={assign} template={tpl} onClose={() => { setAssign(false); setP({ assign: "", link: "", label: "", meeting: "" }); }}
        prefill={{ link: params.get("link") || "", label: params.get("label") || "", meeting: params.get("meeting") || "" }} onSaved={(id) => { setAssign(false); refresh(); setP({ view: "assigned", status: "", layout: "", id, assign: "", meeting: "" }); }} />
      <TaskDrawer id={openId} onClose={() => open(null)} onChanged={refresh} onOpen={open} />
      <PersonDrawer id={person} onClose={() => setPerson(null)} />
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
            {(t.progress > 0 || t.checklist.total > 0) && <Progress percent={t.progress || Math.round(100 * t.checklist.done / t.checklist.total)} size="small" strokeColor={color} />}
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
      message.success({ start: "Started", done: "Marked done — assigner will check", close: "Checked & closed", reopen: "Reopened", cancel: "Cancelled", reassign: "Reassigned", comment: "Comment added",
        progress: "Update sent", extend: "Asked for more time", approve_extension: "Extension approved", reject_extension: "Extension not approved", redate: "Target date changed", watchers: "Watchers saved" }[action] ?? "Done");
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
        <small>{t.documentNo}{t.category !== "general" ? ` · ${CATS[t.category] ?? t.category}` : ""}{t.project ? ` · ${t.project}` : ""} · {view === "mine" ? <>from <Who p={t.assignedBy} small /></> : <>to <Who p={t.assignee} small /></>}
          {t.link && <> · <LinkOutlined /> {t.linkLabel || "record"}</>}{!!t.subtaskCount && <> · <NodeIndexOutlined /> {t.subtaskCount}</>}{t.proofRequired && <> · <SafetyCertificateOutlined /> proof</>}
          {t.escalated > 0 && <Tag color="red" className="wt-mini">Escalated</Tag>}</small>
      </div>
      {(t.progress > 0 || t.checklist.total > 0) && <Tooltip title={t.checklist.total ? `Checklist ${t.checklist.done}/${t.checklist.total}` : "Progress"}><span className="wt-prog"><Progress type="circle" size={22} percent={t.progress || Math.round(100 * t.checklist.done / t.checklist.total)} showInfo={false} strokeWidth={12} />{t.progress || Math.round(100 * t.checklist.done / t.checklist.total)}%</span></Tooltip>}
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

function AssignDrawer({ open, onClose, onSaved, prefill, template, parent }: { open: boolean; onClose: () => void; onSaved: (id: string) => void;
  prefill: { link: string; label: string; meeting?: string }; template?: string; parent?: Task }) {
  const { message } = App.useApp();
  const [title, setTitle] = useState(""); const [who, setWho] = useState<string[]>([]); const [when, setWhen] = useState<string>("tomorrow");
  const [date, setDate] = useState<Dayjs | null>(null); const [pri, setPri] = useState("normal"); const [more, setMore] = useState(false);
  const [desc, setDesc] = useState(""); const [busy, setBusy] = useState(false); const [cat, setCat] = useState("general"); const [proof, setProof] = useState(false);
  const [watch, setWatch] = useState<string[]>([]); const [tplId, setTplId] = useState<string>();
  const [steps, setSteps] = useState<string[]>([]); const [step, setStep] = useState("");
  const tpls = useQuery({ queryKey: ["wt-tpl"], enabled: open && !parent, queryFn: () => api<{ items: any[] }>("/work-tasks/templates") });
  const me = useQuery({ queryKey: ["wt-people", "", false], enabled: open && !!parent, queryFn: () => api<{ items: Person[] }>("/work-tasks/people") , retry: false });
  useEffect(() => { if (open) { setTitle(prefill.label ? `Follow up: ${prefill.label}` : ""); setWho([]); setWhen("tomorrow"); setDate(null); setPri("normal"); setMore(!!prefill.link);
    setDesc(""); setSteps([]); setStep(""); setCat(parent?.category ?? "general"); setProof(false); setWatch([]); setTplId(template); } }, [open]);
  const tpl = tpls.data?.items.find(x => x.id === tplId);
  useEffect(() => { if (tpl) { setTitle(tpl.name); setCat(tpl.category); setProof(tpl.proofRequired); setSteps(tpl.checklist ?? []); setDesc(tpl.description ?? ""); setPri(tpl.priority); setWhen(tpl.days > 1 ? "pick" : "tomorrow");
    setDate(dayjs().add(tpl.days, "day").hour(18).minute(0).second(0)); } }, [tplId, tpls.data]);
  const dueAt = useMemo(() => when === "today" ? dayjs().hour(18).minute(0).second(0) : when === "week" ? dayjs().endOf("week").hour(18).minute(0) : when === "pick" ? date : null, [when, date]);
  const addStep = () => { const s = step.trim(); if (s && steps.length < 50) { setSteps(v => [...v, s]); setStep(""); } };
  const save = async () => {
    if (!title.trim() || !who.length) { message.warning("Write the task and choose a person"); return; }
    setBusy(true);
    try {
      const all = step.trim() ? [...steps, step.trim()] : steps;
      const t = await api<Task & { created: number }>("/work-tasks", { method: "POST", body: { title, assigneeIds: who, priority: pri, description: desc, category: cat, proofRequired: proof,
        ...(watch.length ? { watcherIds: watch } : {}), ...(dueAt ? { dueAt: dueAt.toISOString() } : {}), ...(all.length ? { checklist: all } : {}),
        ...(tplId && tpl ? { templateId: tplId } : {}), ...(parent ? { parentId: parent.id } : {}), ...(prefill.meeting ? { meetingId: prefill.meeting } : {}),
        ...(prefill.link ? { link: prefill.link, linkLabel: prefill.label } : {}) } });
      message.success(t.created > 1 ? `Assigned to ${t.created} people — each is notified` : `Assigned ${t.documentNo} — ${t.assignee.name} is notified`); onSaved(t.id);
    } catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  const selfOnly = !!parent && me.isError;
  return (
    <Drawer open={open} onClose={onClose} title={parent ? `Sub-task of ${parent.documentNo}` : "Assign task"} width={500} destroyOnHidden
      extra={<Button type="primary" icon={<SendOutlined />} loading={busy} onClick={save}>Assign</Button>}>
      <div className="wt-form">
        {!parent && (tpls.data?.items.length ?? 0) > 0 && <Select allowClear placeholder="Start from a template (optional)" value={tplId} onChange={setTplId}
          options={tpls.data!.items.map(x => ({ value: x.id, label: `${x.name} · ${CATS[x.category]}` }))} />}
        <label>What needs to be done</label>
        <Input.TextArea autoFocus value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} autoSize={{ minRows: 2, maxRows: 4 }} placeholder="e.g. Collect cube test reports for pier P3" />
        <label>Assign to {who.length > 1 && <small className="muted">— one task each</small>}</label>
        {selfOnly ? <Button onClick={() => parent && setWho([parent.assignee.id])} type={who.length ? "primary" : "default"}>Myself</Button>
          : <PeopleSelect multiple value={who} onChange={setWho} placeholder="Search one or more people" />}
        <label>Target date</label>
        <div className="wt-chips">
          {[["today", "Today 6 PM"], ["tomorrow", "Tomorrow 6 PM"], ["week", "This week"], ["pick", "Pick date"]].map(([k, l]) =>
            <button key={k} type="button" className={when === k ? "on" : ""} onClick={() => setWhen(k)}>{l}</button>)}
        </div>
        {when === "pick" && <DatePicker showTime={{ format: "h:mm A", minuteStep: 15 }} format="DD MMM YYYY, h:mm A" value={date} onChange={setDate} style={{ width: "100%" }} disabledDate={(d) => d.isBefore(dayjs(), "day")} />}
        <label>Priority</label>
        <div className="wt-chips">
          {["normal", "high", "urgent", "low"].map((p) => <button key={p} type="button" className={pri === p ? "on" : ""} style={pri === p ? { background: PRI[p], borderColor: PRI[p] } : {}} onClick={() => setPri(p)}>{p[0].toUpperCase() + p.slice(1)}</button>)}
        </div>
        <label>Kind of work</label>
        <Select value={cat} onChange={setCat} options={catOptions} showSearch optionFilterProp="label" />
        <label className="wt-switch"><Switch size="small" checked={proof} onChange={setProof} /> Proof needed to mark done (photo / receipt / letter)</label>
        {!more ? <Button type="link" style={{ padding: 0, alignSelf: "flex-start" }} onClick={() => setMore(true)}>+ Checklist, details or watchers</Button> : <>
          <label>Checklist (optional)</label>
          {steps.map((s, i) => <div key={i} className="wt-step"><CheckSquareOutlined /><span>{s}</span><CloseOutlined onClick={() => setSteps(v => v.filter((_, j) => j !== i))} /></div>)}
          <Input value={step} onChange={e => setStep(e.target.value)} onPressEnter={addStep} maxLength={200} placeholder="Add a step — press Enter" prefix={<PlusOutlined />} />
          <label>Keep informed (optional)</label>
          <PeopleSelect multiple watch value={watch} onChange={setWatch} placeholder="Director, PM, HOD…" />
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

function TaskDrawer({ id, onClose, onChanged, onOpen }: { id: string | null; onClose: () => void; onChanged: () => void; onOpen: (id: string) => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["work-task", id], enabled: !!id, queryFn: () => api<Task>(`/work-tasks/${id}`) });
  const act = useAct(() => { onChanged(); qc.invalidateQueries({ queryKey: ["work-task", id] }); qc.invalidateQueries({ queryKey: ["attachments", id] }); });
  const [note, setNote] = useState(""); const [to, setTo] = useState<string>(); const [pct, setPct] = useState(0); const [newDue, setNewDue] = useState<Dayjs | null>(null);
  const [mode, setMode] = useState(""); const [watch, setWatch] = useState<string[]>(); const [sub, setSub] = useState(false);
  const t = q.data;
  useEffect(() => { if (t) { setPct(t.progress); setWatch(undefined); } }, [t?.id, t?.version]);
  useEffect(() => { setMode(""); setNote(""); setNewDue(null); }, [id]);
  const go = async (a: string, extra: any = {}) => { if (t && await act(t, a, { note, ...extra })) { setNote(""); setTo(undefined); setMode(""); setNewDue(null); } };
  const [s, c] = t ? (ST[t.status] ?? [t.status, "default"]) : ["", ""];
  const steps = t ? [["Assigned", t.createdAt], ["Started", t.startedAt], ["Done", t.doneAt], ["Closed", t.closedAt]] as const : [];
  const has = (a: string) => !!t?.can.includes(a);
  const pendingExt = t?.extensions?.find(x => x.status === "pending");
  const moved = t && t.originalDueAt && !dayjs(t.originalDueAt).isSame(t.dueAt, "minute");
  return (
    <Drawer open={!!id} onClose={onClose} width={600} title={t ? <Space>{t.documentNo}<Tag color={c}>{s}</Tag>{t.escalated > 0 && <Tag color="red">Escalated</Tag>}</Space> : "Task"} destroyOnHidden>
      {!t ? <Spin /> : <div className="wt-detail">
        {t.parent && <div className="wt-link"><NodeIndexOutlined /> Part of: <a onClick={() => onOpen(t.parent!.id)}>{t.parent.documentNo} · {t.parent.title}</a></div>}
        <h2 style={{ borderLeft: `4px solid ${PRI[t.priority]}` }}>{t.title}</h2>
        {t.status !== "cancelled" && <div className="wt-flow">{steps.map(([l, at], i) => <div key={l} className={at ? "on" : ""}><i>{at ? <CheckCircleOutlined /> : i + 1}</i><span>{l}</span>{at && <small>{dayjs(at).format("DD MMM")}</small>}</div>)}</div>}
        <Progress percent={t.progress} strokeColor={t.progress === 100 ? "#367A3F" : "#465AA3"} />
        <div className="wt-facts">
          <div><span>Assigned to</span><Who p={t.assignee} /></div>
          <div><span>Assigned by</span><Who p={t.assignedBy} /></div>
          <div><span>Target</span><b className={t.overdue ? "late" : ""}>{due(t.dueAt)}{t.overdue ? ` · ${dayjs().diff(t.dueAt, "day")} d late` : ""}</b>{moved && <small className="muted">First target {dayjs(t.originalDueAt).format("DD MMM")}</small>}</div>
          <div><span>Priority</span><b style={{ color: PRI[t.priority] }}>{t.priority[0].toUpperCase() + t.priority.slice(1)}</b></div>
          <div><span>Kind of work</span><b>{CATS[t.category] ?? t.category}</b></div>
          {t.project && <div><span>Project</span><b>{t.project}</b></div>}
          {!!t.watchers?.length && <div><span>Watching</span><b>{t.watchers.map(w => w.name).join(", ")}</b></div>}
          {!!t.group && <div><span>Same work given to</span><b>{t.group} more</b></div>}
        </div>
        {t.description && <p className="wt-desc">{t.description}</p>}
        {t.link && <div className="wt-link"><LinkOutlined /> About: <Link to={t.link}>{t.linkLabel || "Open record"}</Link></div>}
        {pendingExt && <Alert type="warning" showIcon message={<span><b>{pendingExt.by}</b> asks for time till <b>{dayjs(pendingExt.toDue).format("DD MMM, h:mm A")}</b></span>} description={pendingExt.reason}
          action={has("approve_extension") && <Space direction="vertical"><Button size="small" type="primary" onClick={() => go("approve_extension")}>Approve</Button>
            <Tooltip title="Write the reason in the note box"><Button size="small" danger disabled={!note.trim()} onClick={() => go("reject_extension")}>Reject</Button></Tooltip></Space>} />}
        <Checklist t={t} onChanged={onChanged} />
        {(!!t.subtasks?.length || has("subtask")) && <div className="wt-cl">
          <div className="wt-cl-head"><h4><NodeIndexOutlined /> Sub-tasks</h4>{has("subtask") && <Button size="small" type="link" icon={<PlusOutlined />} onClick={() => setSub(true)}>Add</Button>}</div>
          {(t.subtasks ?? []).map(x => <div key={x.id} className="wt-sub" onClick={() => onOpen(x.id)}><Tag color={(ST[x.status] ?? ["", "default"])[1]}>{(ST[x.status] ?? [x.status])[0]}</Tag><span>{x.title}</span><Who p={x.assignee} small /><small className={x.overdue ? "late" : ""}>{dayjs(x.dueAt).format("DD MMM")}</small></div>)}
        </div>}
        {(t.canAttach || (t.proofCount ?? 0) > 0) && <div className="wt-proof">
          {t.proofRequired && !t.proofCount && <Alert type="info" showIcon icon={<SafetyCertificateOutlined />} message="Proof needed before Done — add a photo, receipt or letter" style={{ marginBottom: 8 }} />}
          <RecordAttachments inline record={t.id} entity={t.entityId} ownerType="worktasks.worktask" editable={!!t.canAttach} basePath={`/tasks/${t.id}`} title="Proof & files" />
        </div>}
        {t.can.length > 0 && <div className="wt-box">
          {has("progress") && <div className="wt-pbox"><span><RiseOutlined /> Progress</span><Slider value={pct} onChange={setPct} step={5} style={{ flex: 1 }} tooltip={{ formatter: v => `${v}%` }} /><b>{pct}%</b></div>}
          <Input.TextArea value={note} onChange={(e) => setNote(e.target.value)} autoSize={{ minRows: 2 }} maxLength={2000}
            placeholder={mode === "extend" ? "Why more time is needed" : has("progress") ? "What was done today / note" : "Write a note or comment"} />
          {(mode === "extend" || mode === "redate") && <DatePicker showTime={{ format: "h:mm A", minuteStep: 15 }} format="DD MMM YYYY, h:mm A" value={newDue} onChange={setNewDue} placeholder="New target date"
            style={{ width: "100%" }} disabledDate={(d) => d.isBefore(dayjs(), "day")} />}
          <Space wrap>
            {mode ? <>
              <Button type="primary" disabled={!newDue || !note.trim()} onClick={() => go(mode, { dueAt: newDue!.toISOString() })}>{mode === "extend" ? "Ask for more time" : "Change target date"}</Button>
              <Button onClick={() => setMode("")}>Back</Button></> : <>
              {has("start") && <Button icon={<PlayCircleOutlined />} onClick={() => go("start")}>Start</Button>}
              {has("progress") && <Button icon={<RiseOutlined />} disabled={!note.trim() || pct === t.progress && pct === 0} onClick={() => go("progress", { progress: pct })}>Send update</Button>}
              {has("done") && <Button type="primary" icon={<CheckCircleOutlined />} onClick={() => go("done")}>Mark done</Button>}
              {has("close") && <Button type="primary" icon={<CheckCircleOutlined />} onClick={() => go("close")}>Checked — close</Button>}
              {has("reopen") && <Tooltip title="Needs a note"><Button icon={<RedoOutlined />} disabled={!note.trim()} onClick={() => go("reopen")}>Reopen</Button></Tooltip>}
              {has("extend") && <Button icon={<ClockCircleOutlined />} onClick={() => setMode("extend")}>Need more time</Button>}
              {has("redate") && <Button icon={<ClockCircleOutlined />} onClick={() => setMode("redate")}>Change date</Button>}
              {has("comment") && <Button disabled={!note.trim()} onClick={() => go("comment")}>Comment</Button>}
              {has("cancel") && <Tooltip title="Needs a note"><Button danger disabled={!note.trim()} onClick={() => go("cancel")}>Cancel task</Button></Tooltip>}
            </>}
          </Space>
          {has("reassign") && !mode && <div className="wt-inline"><div style={{ flex: 1 }}><PeopleSelect value={to} onChange={setTo} placeholder="Reassign to…" exclude={[t.assignee.id]} /></div>
            <Button icon={<SwapOutlined />} disabled={!to} onClick={() => go("reassign", { assigneeId: to })}>Reassign</Button></div>}
          {has("watchers") && !mode && <div className="wt-inline"><div style={{ flex: 1 }}><PeopleSelect multiple watch value={watch ?? (t.watchers ?? []).map(w => w.id)} onChange={setWatch} placeholder="Keep informed…" exclude={[t.assignee.id]} /></div>
            <Button icon={<EyeOutlined />} disabled={!watch} onClick={() => go("watchers", { watcherIds: watch })}>Save</Button></div>}
        </div>}
        <h4>Activity</h4>
        <Timeline items={(t.updates ?? []).slice().reverse().map((u) => ({ color: u.kind === "closed" ? "green" : ["reopened", "cancelled", "escalated", "extension_rejected"].includes(u.kind) ? "red" : u.kind.startsWith("extension") ? "orange" : "blue",
          children: <div><b>{KIND[u.kind] ?? u.kind}{u.progress != null ? ` · ${u.progress}%` : ""}</b> · {u.by}<div className="muted">{dayjs(u.at).format("DD MMM, h:mm A")}</div>{u.note && <div className="wt-note">“{u.note}”</div>}</div> }))} />
      </div>}
      {t && <AssignDrawer open={sub} parent={t} prefill={{ link: "", label: "" }} onClose={() => setSub(false)} onSaved={() => { setSub(false); qc.invalidateQueries({ queryKey: ["work-task", id] }); onChanged(); }} />}
    </Drawer>
  );
}
