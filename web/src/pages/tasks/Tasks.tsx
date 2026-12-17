import { useEffect, useMemo, useState } from "react";
import { Alert, App, Avatar, Button, Card, DatePicker, Drawer, Empty, Input, Segmented, Select, Space, Spin, Tag, Timeline, Tooltip } from "antd";
import { CheckCircleOutlined, ClockCircleOutlined, LinkOutlined, PlayCircleOutlined, PlusOutlined, RedoOutlined, SendOutlined, SwapOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import dayjs, { type Dayjs } from "dayjs";
import { api, errorText } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import { initials } from "../../lib/nav";

type Person = { id: string; name: string; jobTitle?: string; role?: string; recent?: boolean; self?: boolean };
type Task = { id: string; documentNo: string; title: string; description: string; status: string; priority: string; dueAt: string; overdue: boolean;
  assignee: Person; assignedBy: Person; createdAt: string; doneAt?: string; project: string; link: string; linkLabel: string; version: number; mine: boolean; can: string[];
  updates?: { kind: string; note: string; at: string; by: string }[] };

const PRI: Record<string, string> = { urgent: "#DC3545", high: "#E08E0B", normal: "#465AA3", low: "#9AA5C9" };
const ST: Record<string, [string, string]> = { open: ["Open", "blue"], in_progress: ["In progress", "processing"], done: ["Done · check", "gold"], closed: ["Closed", "success"], cancelled: ["Cancelled", "default"] };
const KIND: Record<string, string> = { assigned: "Assigned", started: "Started", done: "Marked done", reopened: "Reopened", closed: "Checked & closed", cancelled: "Cancelled", reassigned: "Reassigned", comment: "Comment" };
const due = (d: string) => { const x = dayjs(d); return x.isSame(dayjs(), "day") ? `Today ${x.format("h:mm A")}` : x.isSame(dayjs().add(1, "day"), "day") ? `Tomorrow ${x.format("h:mm A")}` : x.format("DD MMM, h:mm A"); };

export default function Tasks() {
  const [params, setParams] = useSearchParams();
  const [box, setBox] = useState<string>("mine");
  const [status, setStatus] = useState<string>("active");
  const [q, setQ] = useState("");
  const [assign, setAssign] = useState(params.get("assign") === "1");
  const openId = params.get("id");
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["work-tasks", box, status, q], queryFn: () => api<any>(`/work-tasks?box=${box}&status=${status}&q=${encodeURIComponent(q)}`) });
  const d = list.data;
  const refresh = () => qc.invalidateQueries({ queryKey: ["work-tasks"] });
  const open = (id: string | null) => { const p = new URLSearchParams(params); if (id) p.set("id", id); else p.delete("id"); setParams(p, { replace: true }); };

  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      <PageHeader title="Work Tasks" sub="Assign work, track it and close it after checking" crumbs={[{ label: "Workspace" }, { label: "Work Tasks" }]}
        actions={d?.canAssign && <Button type="primary" icon={<PlusOutlined />} onClick={() => setAssign(true)}>Assign task</Button>} />
      <div className="wt-bar">
        <Segmented value={box} onChange={(v) => setBox(String(v))} options={[{ label: "My tasks", value: "mine" }, ...(d?.canAssign ? [{ label: "Assigned by me", value: "assigned" }] : []), ...(d?.isAdmin ? [{ label: "Everyone", value: "all" }] : [])]} />
        <Segmented value={status} onChange={(v) => setStatus(String(v))} options={[{ label: `Active${d ? ` · ${d.counts.active}` : ""}`, value: "active" }, { label: `To check${d ? ` · ${d.counts.done}` : ""}`, value: "done" }, { label: "Closed", value: "closed" }]} />
        <Input.Search allowClear placeholder="Search task, number or person" onSearch={setQ} style={{ maxWidth: 280 }} />
        {d?.counts.overdue > 0 && <Tag color="red" icon={<ClockCircleOutlined />}>{d.counts.overdue} overdue</Tag>}
      </div>
      {list.isError && <Alert type="error" showIcon message={errorText(list.error)} />}
      <Card className="card" styles={{ body: { padding: 0 } }} loading={list.isLoading}>
        {d?.items?.length ? d.items.map((t: Task) => <TaskRow key={t.id} t={t} box={box} onOpen={() => open(t.id)} onDone={refresh} />)
          : <Empty style={{ padding: 40 }} description={box === "mine" ? (status === "active" ? "No work assigned to you" : "Nothing here") : "No tasks"} />}
      </Card>
      <AssignDrawer open={assign} onClose={() => { setAssign(false); const p = new URLSearchParams(params); p.delete("assign"); setParams(p, { replace: true }); }}
        prefill={{ link: params.get("link") || "", label: params.get("label") || "" }} onSaved={(id) => { setAssign(false); refresh(); setBox("assigned"); open(id); }} />
      <TaskDrawer id={openId} onClose={() => open(null)} onChanged={refresh} />
    </Space>
  );
}

function Who({ p }: { p: Person }) {
  return <span className="wt-who"><Avatar size={22} style={{ background: "#EEF1FA", color: "#465AA3", fontSize: 11 }}>{initials(p?.name)}</Avatar>{p?.name}</span>;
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

function TaskRow({ t, box, onOpen, onDone }: { t: Task; box: string; onOpen: () => void; onDone: () => void }) {
  const act = useAct(onDone);
  const [s, c] = ST[t.status] ?? [t.status, "default"];
  return (
    <div className={`wt-row ${t.overdue ? "late" : ""}`} onClick={onOpen}>
      <i className="wt-pri" style={{ background: PRI[t.priority] }} />
      <div className="wt-main">
        <b>{t.title}</b>
        <small>{t.documentNo}{t.project ? ` · ${t.project}` : ""} · {box === "mine" ? <>from <Who p={t.assignedBy} /></> : <>to <Who p={t.assignee} /></>}</small>
      </div>
      <span className={`wt-due ${t.overdue ? "late" : ""}`}><ClockCircleOutlined /> {due(t.dueAt)}</span>
      <Tag color={c}>{s}</Tag>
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
  const people = useQuery({ queryKey: ["wt-people", search], enabled: open, queryFn: () => api<{ items: Person[] }>(`/work-tasks/people?q=${encodeURIComponent(search)}`) });
  useEffect(() => { if (open) { setTitle(prefill.label ? `Follow up: ${prefill.label}` : ""); setWho(undefined); setWhen("tomorrow"); setDate(null); setPri("normal"); setMore(!!prefill.link); setDesc(""); } }, [open]);
  const dueAt = useMemo(() => when === "today" ? dayjs().hour(18).minute(0).second(0) : when === "week" ? dayjs().endOf("week").hour(18).minute(0) : when === "pick" ? date : null, [when, date]);
  const save = async () => {
    if (!title.trim() || !who) { message.warning("Write the task and choose a person"); return; }
    setBusy(true);
    try {
      const t = await api<Task>("/work-tasks", { method: "POST", body: { title, assigneeId: who, priority: pri, description: desc, ...(dueAt ? { dueAt: dueAt.toISOString() } : {}),
        ...(prefill.link ? { link: prefill.link, linkLabel: prefill.label } : {}) } });
      message.success(`Assigned ${t.documentNo} — ${t.assignee.name} is notified`); onSaved(t.id);
    } catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <Drawer open={open} onClose={onClose} title="Assign task" width={460} destroyOnHidden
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
        {!more ? <Button type="link" style={{ padding: 0 }} onClick={() => setMore(true)}>+ Add details</Button> : <>
          <label>Details (optional)</label>
          <Input.TextArea value={desc} onChange={(e) => setDesc(e.target.value)} autoSize={{ minRows: 3 }} maxLength={4000} />
          {prefill.link && <div className="wt-link"><LinkOutlined /> About: <Link to={prefill.link}>{prefill.label || prefill.link}</Link></div>}
        </>}
      </div>
    </Drawer>
  );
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
  return (
    <Drawer open={!!id} onClose={onClose} width={520} title={t ? <Space>{t.documentNo}<Tag color={c}>{s}</Tag></Space> : "Task"} destroyOnHidden>
      {!t ? <Spin /> : <div className="wt-detail">
        <h2 style={{ borderLeft: `4px solid ${PRI[t.priority]}` }}>{t.title}</h2>
        <div className="wt-facts">
          <div><span>Assigned to</span><Who p={t.assignee} /></div>
          <div><span>Assigned by</span><Who p={t.assignedBy} /></div>
          <div><span>Due</span><b className={t.overdue ? "late" : ""}>{due(t.dueAt)}{t.overdue ? " · overdue" : ""}</b></div>
          <div><span>Priority</span><b style={{ color: PRI[t.priority] }}>{t.priority[0].toUpperCase() + t.priority.slice(1)}</b></div>
        </div>
        {t.description && <p className="wt-desc">{t.description}</p>}
        {t.link && <div className="wt-link"><LinkOutlined /> About: <Link to={t.link}>{t.linkLabel || "Open record"}</Link></div>}
        {t.can.length > 0 && <div className="wt-box">
          <Input.TextArea value={note} onChange={(e) => setNote(e.target.value)} autoSize={{ minRows: 2 }} placeholder={t.can.includes("done") ? "Note (optional) — what was done" : "Note"} maxLength={2000} />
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
