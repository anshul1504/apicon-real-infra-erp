import { useMemo, useRef, useState } from "react";
import { App, Avatar, Button, DatePicker, Dropdown, Empty, Input, Modal, Select, Skeleton } from "antd";
import { CalendarOutlined, CheckOutlined, DeleteOutlined, DownOutlined, MoreOutlined, PlusOutlined, RightOutlined, SendOutlined, StarFilled, StarOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs, { type Dayjs } from "dayjs";
import { api, errorText } from "../../lib/api";
import { initials } from "../../lib/nav";

export type Todo = { id: string; text: string; note: string; dueDate: string | null; important: boolean; done: boolean; doneAt?: string; createdAt: string };
type List = { items: Todo[]; today: string; counts: { open: number; today: number; important: number; done: number } };

const ISO = "YYYY-MM-DD";
const label = (d: string | null) => {
  if (!d) return "";
  const x = dayjs(d), t = dayjs().startOf("day");
  if (x.isSame(t, "day")) return "Today";
  if (x.isSame(t.add(1, "day"), "day")) return "Tomorrow";
  if (x.isSame(t.subtract(1, "day"), "day")) return "Yesterday";
  return x.year() === t.year() ? x.format("ddd, DD MMM") : x.format("DD MMM YYYY");
};
const bucket = (t: Todo) => {
  if (t.done) return "done";
  if (!t.dueDate) return "someday";
  const d = dayjs(t.dueDate), today = dayjs().startOf("day");
  if (d.isBefore(today, "day")) return "overdue";
  if (d.isSame(today, "day")) return "today";
  if (d.isSame(today.add(1, "day"), "day")) return "tomorrow";
  return "later";
};
const GROUPS: [string, string][] = [["overdue", "Overdue"], ["today", "Today"], ["tomorrow", "Tomorrow"], ["later", "Upcoming"], ["someday", "No date"], ["done", "Completed"]];
const QUICK: [string, () => Dayjs | null][] = [["Today", () => dayjs()], ["Tomorrow", () => dayjs().add(1, "day")], ["Next week", () => dayjs().add(1, "week").startOf("week").add(1, "day")]];
const FILTERS = [["all", "All"], ["today", "Today"], ["important", "Important"], ["planned", "Planned"]] as const;

/** Personal to-do list (private to the user): quick add, star, due date, tick, hand over as a work task. */
export default function TodoPanel({ canAssign }: { canAssign: boolean }) {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const key = ["todos"];
  const q = useQuery({ queryKey: key, queryFn: () => api<List>("/todos") });
  const [text, setText] = useState(""); const [due, setDue] = useState<Dayjs | null>(null); const [star, setStar] = useState(false);
  const [pickOpen, setPickOpen] = useState(false);
  const [filter, setFilter] = useState<(typeof FILTERS)[number][0]>("all");
  const [showDone, setShowDone] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [handover, setHandover] = useState<Todo | null>(null);
  const input = useRef<any>(null);

  const patchLocal = (id: string, p: Partial<Todo> | null) => qc.setQueryData<List>(key, (old) => old && ({
    ...old, items: p === null ? old.items.filter(i => i.id !== id) : old.items.map(i => i.id === id ? { ...i, ...p } : i) }));
  const sync = () => qc.invalidateQueries({ queryKey: key });

  const add = async () => {
    const t = text.trim(); if (!t) return;
    setText("");
    try {
      const item = await api<Todo>("/todos", { method: "POST", body: { text: t, important: star || filter === "important", dueDate: (due ?? (filter === "today" ? dayjs() : null))?.format(ISO) ?? null } });
      qc.setQueryData<List>(key, old => old && ({ ...old, items: [item, ...old.items] }));
      setDue(null); setStar(false); sync();
    } catch (e) { setText(t); message.error(errorText(e)); }
    input.current?.focus();
  };
  const update = async (t: Todo, p: Partial<Todo>) => {
    patchLocal(t.id, { ...p, ...(p.done ? { doneAt: new Date().toISOString() } : {}) });
    try { await api(`/todos/${t.id}`, { method: "PATCH", body: p }); } catch (e) { message.error(errorText(e)); }
    sync();
  };
  const remove = async (t: Todo) => {
    patchLocal(t.id, null);
    try { await api(`/todos/${t.id}`, { method: "DELETE" }); message.success({ content: "Deleted", key: "todo-del" }); } catch (e) { message.error(errorText(e)); }
    sync();
  };
  const clearDone = async () => { try { const r = await api<{ deleted: number }>("/todos/clear-done", { method: "POST" }); message.success(`${r.deleted} completed removed`); } catch (e) { message.error(errorText(e)); } sync(); };

  const items = q.data?.items ?? [];
  const shown = useMemo(() => items.filter(t => filter === "all" || t.done ||
    (filter === "today" && !!t.dueDate && !dayjs(t.dueDate).isAfter(dayjs(), "day")) ||
    (filter === "important" && t.important) || (filter === "planned" && !!t.dueDate)), [items, filter]);
  const groups = GROUPS.map(([k, l]) => [k, l, shown.filter(t => bucket(t) === k)] as const).filter(([, , list]) => list.length);
  const c = q.data?.counts;
  const openCount = (f: string) => !c ? "" : f === "all" ? c.open : f === "today" ? c.today : f === "important" ? c.important : items.filter(t => !t.done && t.dueDate).length;

  return (
    <div className="td">
      <div className="td-filters">
        {FILTERS.map(([k, l]) => <button key={k} className={filter === k ? "on" : ""} onClick={() => setFilter(k)}>{l}<b>{openCount(k) || ""}</b></button>)}
      </div>

      <div className="td-add">
        <span className="td-add-ic"><PlusOutlined /></span>
        <Input ref={input} variant="borderless" value={text} onChange={e => setText(e.target.value)} onPressEnter={add} maxLength={300}
          placeholder={filter === "today" ? "Add a to-do for today" : filter === "important" ? "Add an important to-do" : "Add a to-do — press Enter"} />
        <div className="td-add-tools">
          {QUICK.map(([l, f]) => { const v = f(); const on = !!due && !!v && due.isSame(v, "day"); return <button key={l} className={on ? "on" : ""} onClick={() => setDue(on ? null : v)}>{l}</button>; })}
          <DatePicker open={pickOpen} onOpenChange={setPickOpen} value={due} onChange={v => { setDue(v); setPickOpen(false); }} format="DD MMM"
            className="td-pick" variant="borderless" suffixIcon={<CalendarOutlined />} placeholder="" allowClear={false} inputReadOnly
            disabledDate={d => d.isBefore(dayjs(), "day")} />
          {due && !QUICK.some(([, f]) => f()?.isSame(due, "day")) && <span className="td-chip on" onClick={() => setDue(null)}>{label(due.format(ISO))} ✕</span>}
          <button className={`td-star ${star ? "on" : ""}`} onClick={() => setStar(v => !v)} aria-label="Important">{star ? <StarFilled /> : <StarOutlined />}</button>
          <Button type="primary" size="small" disabled={!text.trim()} onClick={add}>Add</Button>
        </div>
      </div>

      {q.isLoading && <Skeleton active paragraph={{ rows: 5 }} />}
      {q.isSuccess && groups.filter(([k]) => k !== "done").length === 0 && <Empty className="td-empty" image={<CheckOutlined className="td-empty-ic" />}
        description={filter === "all" ? "Nothing on your list. Add what you need to do." : "Nothing here"} />}

      {groups.map(([k, l, list]) => k === "done" ? (
        <section key={k} className="td-group">
          <div className="td-group-head td-done-head">
            <button onClick={() => setShowDone(v => !v)}>{showDone ? <DownOutlined /> : <RightOutlined />} Completed <b>{c?.done ?? list.length}</b></button>
            {showDone && <Button size="small" type="text" danger onClick={clearDone}>Clear completed</Button>}
          </div>
          {showDone && list.map(t => <Row key={t.id} t={t} editing={editing === t.id} setEditing={setEditing} update={update} remove={remove} canAssign={canAssign} onHandover={setHandover} />)}
        </section>
      ) : (
        <section key={k} className={`td-group td-g-${k}`}>
          <div className="td-group-head"><span>{l}</span><b>{list.length}</b></div>
          {list.map(t => <Row key={t.id} t={t} editing={editing === t.id} setEditing={setEditing} update={update} remove={remove} canAssign={canAssign} onHandover={setHandover} />)}
        </section>
      ))}
      <Handover todo={handover} onClose={() => setHandover(null)} onDone={() => { setHandover(null); sync(); qc.invalidateQueries({ queryKey: ["work-tasks"] }); }} />
    </div>
  );
}

function Row({ t, editing, setEditing, update, remove, canAssign, onHandover }: { t: Todo; editing: boolean; setEditing: (id: string | null) => void;
  update: (t: Todo, p: Partial<Todo>) => void; remove: (t: Todo) => void; canAssign: boolean; onHandover: (t: Todo) => void }) {
  const [val, setVal] = useState(t.text);
  const [pick, setPick] = useState(false);
  const late = !t.done && t.dueDate && dayjs(t.dueDate).isBefore(dayjs(), "day");
  const save = () => { const v = val.trim(); setEditing(null); if (v && v !== t.text) update(t, { text: v }); else setVal(t.text); };
  const menu = [
    { key: "today", label: "Due today", onClick: () => update(t, { dueDate: dayjs().format(ISO) }) },
    { key: "tomorrow", label: "Due tomorrow", onClick: () => update(t, { dueDate: dayjs().add(1, "day").format(ISO) }) },
    { key: "pick", label: "Pick a date…", onClick: () => setPick(true) },
    ...(t.dueDate ? [{ key: "clear", label: "Remove due date", onClick: () => update(t, { dueDate: null }) }] : []),
    ...(canAssign && !t.done ? [{ type: "divider" as const }, { key: "assign", icon: <SendOutlined />, label: "Assign as a work task…", onClick: () => onHandover(t) }] : []),
    { type: "divider" as const },
    { key: "del", icon: <DeleteOutlined />, danger: true, label: "Delete", onClick: () => remove(t) },
  ];
  return (
    <div className={`td-row ${t.done ? "is-done" : ""}`}>
      <button className="td-check" onClick={() => update(t, { done: !t.done })} aria-label={t.done ? "Mark not done" : "Mark done"}><CheckOutlined /></button>
      <div className="td-body" onDoubleClick={() => !t.done && setEditing(t.id)}>
        {editing ? <Input autoFocus size="small" value={val} onChange={e => setVal(e.target.value)} onPressEnter={save} onBlur={save} maxLength={300}
          onKeyDown={e => { if (e.key === "Escape") { setVal(t.text); setEditing(null); } }} />
          : <span className="td-text" onClick={() => !t.done && setEditing(t.id)}>{t.text}</span>}
        {(t.dueDate || (t.done && t.doneAt)) && <small className={late ? "late" : ""}>
          {t.done ? `Done ${dayjs(t.doneAt).format("DD MMM, h:mm A")}` : <><CalendarOutlined /> {label(t.dueDate)}</>}</small>}
      </div>
      {pick && <DatePicker open autoFocus className="td-hidden-pick" onOpenChange={o => !o && setPick(false)} onChange={v => { setPick(false); if (v) update(t, { dueDate: v.format(ISO) }); }} />}
      <button className={`td-star ${t.important ? "on" : ""}`} onClick={() => update(t, { important: !t.important })} aria-label="Important">{t.important ? <StarFilled /> : <StarOutlined />}</button>
      <Dropdown trigger={["click"]} menu={{ items: menu }} placement="bottomRight"><Button type="text" size="small" icon={<MoreOutlined />} className="td-more" /></Dropdown>
    </div>
  );
}

/** Hand a personal to-do over to a colleague as a tracked work task. */
function Handover({ todo, onClose, onDone }: { todo: Todo | null; onClose: () => void; onDone: () => void }) {
  const { message } = App.useApp();
  const [who, setWho] = useState<string>(); const [search, setSearch] = useState(""); const [busy, setBusy] = useState(false);
  const people = useQuery({ queryKey: ["wt-people", search], enabled: !!todo, queryFn: () => api<{ items: any[] }>(`/work-tasks/people?q=${encodeURIComponent(search)}`) });
  const go = async () => {
    if (!todo || !who) return; setBusy(true);
    try {
      const due = todo.dueDate ? dayjs(todo.dueDate).hour(18).minute(0).second(0).toISOString() : undefined;
      const t = await api<any>(`/todos/${todo.id}/assign`, { method: "POST", body: { assigneeId: who, ...(due && dayjs(due).isAfter(dayjs()) ? { dueAt: due } : {}) } });
      message.success(`Assigned ${t.documentNo} to ${t.assignee.name}`); setWho(undefined); onDone();
    } catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <Modal open={!!todo} onCancel={onClose} title="Assign as a work task" okText="Assign" onOk={go} okButtonProps={{ disabled: !who, loading: busy }} destroyOnHidden width={440}>
      <p className="td-ho-text">{todo?.text}</p>
      <Select showSearch value={who} onChange={setWho} onSearch={setSearch} filterOption={false} placeholder="Choose a person" style={{ width: "100%" }} size="large" autoFocus
        options={(people.data?.items ?? []).map(p => ({ value: p.id, label: <span className="wt-opt"><Avatar size={24} style={{ background: "#EEF1FA", color: "#465AA3", fontSize: 11 }}>{initials(p.name)}</Avatar><span><b>{p.name}{p.self ? " (me)" : ""}</b><small>{p.jobTitle || p.role}</small></span></span> }))} />
      <p className="muted" style={{ marginTop: 10, fontSize: 12 }}>The to-do is ticked off here and tracked in Work Tasks.</p>
    </Modal>
  );
}
