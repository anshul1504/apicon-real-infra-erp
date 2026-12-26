import { useEffect, useMemo, useRef, useState } from "react";
import { App, Button, Checkbox, DatePicker, Empty, Input, Modal, Segmented, Select, Spin, Switch, TimePicker, Tooltip } from "antd";
import {
  CalendarOutlined, CheckCircleFilled, CheckSquareOutlined, ClockCircleOutlined, CloseCircleFilled, CopyOutlined, DeleteOutlined, DownloadOutlined,
  EditOutlined, EnvironmentOutlined, LeftOutlined, PlusOutlined, QuestionCircleFilled, RightOutlined, SyncOutlined, TeamOutlined, VideoCameraOutlined,
  BellOutlined, StarFilled,
} from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import dayjs, { Dayjs } from "dayjs";
import { api, errorText } from "../../lib/api";
import { useDocumentTitle } from "../../lib/title";
import UserAvatar from "../../components/UserAvatar";

type Item = { id: string; kind: "event" | "task" | "todo" | "occasion" | "policy" | "due"; group?: string; label?: string; occasion?: string; designation?: string; key: string; title: string; start: string; end: string; allDay: boolean; online?: boolean; location?: string;
  repeat?: string; color?: string; organizer?: string; mine?: string | null; people?: number; occurrence?: string; link?: string; overdue?: boolean; important?: boolean };
type Person = { id: string; name: string; jobTitle?: string; hasAvatar?: boolean; version?: number };
type Detail = { id: string; title: string; description: string; location: string; start: string; end: string; allDay: boolean; online: boolean; joinUrl: string; shareUrl?: string;
  repeat: string; repeatUntil: string | null; reminder: number; color: string; project: string; cancelled: boolean; organizer: Person; isOrganizer: boolean;
  myResponse: string | null; attendees: (Person & { response: string; note: string })[]; counts: Record<string, number>; version: number };
type View = "month" | "week" | "day" | "list";

const HOUR = 48;
const REPEAT: Record<string, string> = { none: "Does not repeat", daily: "Every day", weekdays: "Every weekday (Mon–Fri)", weekly: "Every week", monthly: "Every month" };
const REMIND = [{ value: 0, label: "No reminder" }, { value: 5, label: "5 minutes before" }, { value: 10, label: "10 minutes before" }, { value: 15, label: "15 minutes before" },
  { value: 30, label: "30 minutes before" }, { value: 60, label: "1 hour before" }, { value: 1440, label: "1 day before" }];
const COLORS = ["#465AA3", "#1E8E4E", "#C5532F", "#8E5BD0", "#0E8C7F", "#D4A017"];
const tfmt = (d: Dayjs) => d.format(d.minute() ? "h:mm A" : "h A");
const span = (s: Dayjs, e: Dayjs) => `${tfmt(s)} – ${tfmt(e)}`;

function range(view: View, d: Dayjs): [Dayjs, Dayjs] {
  if (view === "day") return [d.startOf("day"), d.startOf("day").add(1, "day")];
  if (view === "week") { const s = d.startOf("day").subtract((d.day() + 6) % 7, "day"); return [s, s.add(7, "day")]; }
  if (view === "list") return [d.startOf("day"), d.startOf("day").add(30, "day")];
  const first = d.startOf("month"); const s = first.subtract((first.day() + 6) % 7, "day");
  return [s, s.add(42, "day")];
}
const dateOnly = (i: Item) => i.kind === "todo" || i.kind === "occasion" || i.kind === "policy" || i.kind === "due";
const DUE: Record<string, string> = { contract: "#465AA3", purchase: "#0B7BC1", asset: "#367A3F", plant: "#E8590C", people: "#C2255C", finance: "#7048E8" };
const color = (i: Item) => i.kind === "due" ? (i.overdue ? "#DC3545" : DUE[i.group ?? ""] ?? "#4D5765") : i.kind === "policy" ? "#DC3545" : i.kind === "occasion" ? (i.occasion === "birthday" ? "#E64980" : "#FFB539") : i.kind === "task" ? (i.overdue ? "#DC3545" : "#8E5BD0") : i.kind === "todo" ? "#D4A017" : i.color || (i.online ? "#465AA3" : "#1E8E4E");

/** Calendar and meetings: personal calendar, invitations with answers, repeats, reminders, Jitsi online meetings; work tasks and to-dos shown too. */
export default function CalendarPage() {
  const { message: toast } = App.useApp();
  const qc = useQueryClient();
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const view = (params.get("v") as View) || (window.innerWidth < 700 ? "list" : "week");
  const date = params.get("d") ? dayjs(params.get("d")) : dayjs();
  const openId = params.get("e");
  const [edit, setEdit] = useState<Partial<Detail> & { startAt?: Dayjs } | null>(null);
  const [meetNow, setMeetNow] = useState(false);
  const [showTasks, setShowTasks] = useState(() => localStorage.getItem("bs.calTasks") !== "0");
  const [showDue, setShowDue] = useState(() => localStorage.getItem("bs.calDue") !== "0");
  const set = (ch: Record<string, string | null>) => { const p = new URLSearchParams(params); Object.entries(ch).forEach(([k, v]) => (v ? p.set(k, v) : p.delete(k))); setParams(p); };
  const [from, to] = range(view, date);
  const q = useQuery({ queryKey: ["cal", from.toISOString(), to.toISOString(), showTasks, showDue], placeholderData: (p) => p, refetchInterval: 120_000,
    queryFn: () => api<{ items: Item[] }>(`/calendar/events?${new URLSearchParams({ start: from.toISOString(), end: to.toISOString(), tasks: showTasks ? "1" : "0", due: showDue ? "1" : "0", policies: showDue ? "1" : "0" })}`) });
  const items = q.data?.items ?? [];
  useDocumentTitle("Calendar");
  const refresh = () => qc.invalidateQueries({ queryKey: ["cal"] });

  const step = (n: number) => set({ d: (view === "month" ? date.add(n, "month") : view === "week" ? date.add(7 * n, "day") : view === "list" ? date.add(30 * n, "day") : date.add(n, "day")).format("YYYY-MM-DD") });
  const title = view === "month" ? date.format("MMMM YYYY") : view === "day" ? date.format("dddd, DD MMMM YYYY")
    : `${from.format("DD MMM")} – ${to.subtract(1, "day").format(from.month() === to.subtract(1, "day").month() ? "DD MMM YYYY" : "DD MMM YYYY")}`;
  const open = (i: Item) => { if (i.kind === "event") set({ e: i.id, o: i.repeat && i.repeat !== "none" ? i.occurrence || null : null }); else if (i.link) nav(i.link); };
  const newAt = (t: Dayjs, allDay = false) => setEdit({ startAt: t, allDay });
  const today = items.filter(i => i.kind === "event" && dayjs(i.end).isAfter(dayjs()) && dayjs(i.start).isBefore(dayjs().endOf("day")));

  return (
    <div className="cal">
      <div className="cal-bar">
        <Button onClick={() => set({ d: null })}>Today</Button>
        <span className="cal-nav"><Button type="text" icon={<LeftOutlined />} onClick={() => step(-1)} /><Button type="text" icon={<RightOutlined />} onClick={() => step(1)} /></span>
        <h2 className="cal-title">{title}</h2>
        {q.isFetching && <Spin size="small" />}
        <span className="cal-grow" />
        <Checkbox checked={showTasks} onChange={e => { setShowTasks(e.target.checked); localStorage.setItem("bs.calTasks", e.target.checked ? "1" : "0"); }} className="cal-taskbox">Tasks</Checkbox>
        <Checkbox checked={showDue} onChange={e => { setShowDue(e.target.checked); localStorage.setItem("bs.calDue", e.target.checked ? "1" : "0"); }} className="cal-taskbox">Due dates</Checkbox>
        <Segmented value={view} onChange={v => set({ v: String(v) })} options={[{ label: "Day", value: "day" }, { label: "Week", value: "week" }, { label: "Month", value: "month" }, { label: "List", value: "list" }]} />
        <Button icon={<VideoCameraOutlined />} onClick={() => setMeetNow(true)}>Meet now</Button>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => newAt(nextSlot(date))}>New</Button>
      </div>
      {today.length > 0 && view !== "list" && <div className="cal-today">
        {today.slice(0, 3).map(i => {
          const live = dayjs(i.start).isBefore(dayjs()) && dayjs(i.end).isAfter(dayjs());
          return <button key={i.key} className={`cal-up ${live ? "live" : ""}`} onClick={() => open(i)}>
            {i.online ? <VideoCameraOutlined /> : <CalendarOutlined />}<b>{i.allDay ? "Today" : live ? "Now" : tfmt(dayjs(i.start))}</b><span>{i.title}</span></button>;
        })}
      </div>}
      <div className="cal-body">
        {view === "month" ? <Month from={from} date={date} items={items} onOpen={open} onNew={d => newAt(d.hour(10))} onDay={d => set({ v: "day", d: d.format("YYYY-MM-DD") })} />
          : view === "list" ? <Agenda from={from} items={items} onOpen={open} loading={q.isLoading} />
          : <Grid days={view === "week" ? 7 : 1} from={from} items={items} onOpen={open} onNew={newAt} onDay={d => set({ v: "day", d: d.format("YYYY-MM-DD") })} />}
      </div>
      {openId && <EventView id={openId} onClose={() => set({ e: null, o: null })} onEdit={d => { set({ e: null, o: null }); setEdit(d); }} onChanged={refresh} />}
      {edit && <Editor init={edit} onClose={() => setEdit(null)} onSaved={id => { setEdit(null); refresh(); set({ e: id }); }} />}
      {meetNow && <MeetNow onClose={() => setMeetNow(false)} onDone={() => { setMeetNow(false); refresh(); toast.success("Meeting started"); }} />}
    </div>
  );
}

function nextSlot(d: Dayjs) {
  const now = dayjs();
  const base = d.isSame(now, "day") ? now.add(1, "hour").startOf("hour") : d.hour(10).minute(0);
  return base.second(0).millisecond(0);
}

function Chip({ i, onOpen, compact }: { i: Item; onOpen: (i: Item) => void; compact?: boolean }) {
  const s = dayjs(i.start);
  const c = color(i);
  const pending = i.mine === "pending" || i.mine === "maybe";
  return (
    <button className={`cal-chip ${pending ? "pend" : ""} ${i.allDay || i.kind !== "event" ? "solid" : ""}`} style={{ ["--c" as any]: c }} onClick={e => { e.stopPropagation(); onOpen(i); }}
      title={i.title}>
      {i.kind === "task" ? <CheckSquareOutlined /> : i.kind === "todo" ? (i.important ? <StarFilled /> : <CheckCircleFilled />) : !i.allDay && <i className="dot" />}
      {!compact && !i.allDay && !dateOnly(i) && <span className="t">{tfmt(s)}</span>}
      <span className="n">{i.title}</span>
    </button>
  );
}

function Month({ from, date, items, onOpen, onNew, onDay }: { from: Dayjs; date: Dayjs; items: Item[]; onOpen: (i: Item) => void; onNew: (d: Dayjs) => void; onDay: (d: Dayjs) => void }) {
  const days = Array.from({ length: 42 }, (_, k) => from.add(k, "day"));
  const byDay = useMemo(() => {
    const m: Record<string, Item[]> = {};
    items.forEach(i => {
      const s = dayjs(i.start), e = dayjs(i.end);
      const last = e.isAfter(s) ? e.subtract(1, "millisecond") : s;
      for (let d = s.startOf("day"), n = 0; n < 15 && !d.isAfter(last, "day"); n++, d = d.add(1, "day")) (m[d.format("YYYY-MM-DD")] ||= []).push(i);
    });
    Object.values(m).forEach(l => l.sort((a, b) => Number(b.allDay) - Number(a.allDay) || dayjs(a.start).valueOf() - dayjs(b.start).valueOf()));
    return m;
  }, [items]);
  return (
    <div className="cal-month">
      {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map(d => <div key={d} className="cal-wd">{d}</div>)}
      {days.map(d => {
        const list = byDay[d.format("YYYY-MM-DD")] || [];
        return (
          <div key={d.valueOf()} className={`cal-cell ${d.month() !== date.month() ? "out" : ""} ${d.isSame(dayjs(), "day") ? "today" : ""} ${d.day() === 0 ? "sun" : ""}`} onClick={() => onNew(d)}>
            <button className="cal-dn" onClick={e => { e.stopPropagation(); onDay(d); }}>{d.date() === 1 ? d.format("D MMM") : d.date()}</button>
            {list.slice(0, 3).map(i => <Chip key={i.key} i={i} onOpen={onOpen} />)}
            {list.length > 3 && <button className="cal-more" onClick={e => { e.stopPropagation(); onDay(d); }}>+{list.length - 3} more</button>}
          </div>
        );
      })}
    </div>
  );
}

function lanes(list: Item[]) {
  const sorted = [...list].sort((a, b) => dayjs(a.start).valueOf() - dayjs(b.start).valueOf() || dayjs(b.end).valueOf() - dayjs(a.end).valueOf());
  const out: { i: Item; lane: number; of: number }[] = [];
  let group: { i: Item; lane: number }[] = [], groupEnd = 0;
  const flush = () => { const of = Math.max(1, ...group.map(g => g.lane + 1)); group.forEach(g => out.push({ ...g, of })); group = []; };
  sorted.forEach(i => {
    const s = dayjs(i.start).valueOf(), e = Math.max(dayjs(i.end).valueOf(), s + 30 * 60000);
    if (group.length && s >= groupEnd) { flush(); groupEnd = 0; }
    const used = new Set(group.filter(g => Math.max(dayjs(g.i.end).valueOf(), dayjs(g.i.start).valueOf() + 30 * 60000) > s).map(g => g.lane));
    let lane = 0; while (used.has(lane)) lane++;
    group.push({ i, lane }); groupEnd = Math.max(groupEnd, e);
  });
  flush();
  return out;
}

function Grid({ days, from, items, onOpen, onNew, onDay }: { days: number; from: Dayjs; items: Item[]; onOpen: (i: Item) => void; onNew: (t: Dayjs, allDay?: boolean) => void; onDay: (d: Dayjs) => void }) {
  const cols = Array.from({ length: days }, (_, k) => from.add(k, "day"));
  const scroller = useRef<HTMLDivElement>(null);
  const [now, setNow] = useState(dayjs());
  useEffect(() => { const t = setInterval(() => setNow(dayjs()), 60000); return () => clearInterval(t); }, []);
  useEffect(() => { if (scroller.current) scroller.current.scrollTop = HOUR * Math.max(0, Math.min(dayjs().hour(), 17) - 1.5); }, [days, from.valueOf()]);
  const allDay = (d: Dayjs) => items.filter(i => (i.allDay || dateOnly(i)) && !dayjs(i.start).isAfter(d.endOf("day")) && (dateOnly(i) ? dayjs(i.start).isSame(d, "day") : dayjs(i.end).isAfter(d.startOf("day"))));
  const timed = (d: Dayjs) => items.filter(i => !i.allDay && !dateOnly(i) && dayjs(i.start).isBefore(d.endOf("day")) && (dayjs(i.end).isAfter(d.startOf("day")) || dayjs(i.start).isSame(d, "day")));
  const hasAllDay = cols.some(d => allDay(d).length > 0);
  return (
    <div className="cal-grid" style={{ ["--cols" as any]: days }}>
      <div className="cal-ghead">
        <div className="cal-gutter" />
        {cols.map(d => <button key={d.valueOf()} className={`cal-gday ${d.isSame(dayjs(), "day") ? "today" : ""}`} onClick={() => onDay(d)}><span>{d.format("ddd")}</span><b>{d.date()}</b></button>)}
      </div>
      {hasAllDay && <div className="cal-allday">
        <div className="cal-gutter"><small>All day</small></div>
        {cols.map(d => <div key={d.valueOf()} className="cal-adcol" onClick={() => onNew(d, true)}>{allDay(d).map(i => <Chip key={i.key} i={i} onOpen={onOpen} compact />)}</div>)}
      </div>}
      <div className="cal-scroll" ref={scroller}>
        <div className="cal-hours">
          <div className="cal-gutter">{Array.from({ length: 24 }, (_, h) => <div key={h} className="cal-hl" style={{ height: HOUR }}>{h ? dayjs().hour(h).format("h A") : ""}</div>)}</div>
          {cols.map(d => (
            <div key={d.valueOf()} className="cal-col" style={{ height: HOUR * 24 }}
              onClick={e => { const y = e.clientY - (e.currentTarget as HTMLDivElement).getBoundingClientRect().top; const m = Math.floor(y / (HOUR / 2)) * 30; onNew(d.startOf("day").add(m, "minute")); }}>
              {Array.from({ length: 24 }, (_, h) => <div key={h} className="cal-slot" style={{ top: h * HOUR, height: HOUR }} />)}
              {lanes(timed(d)).map(({ i, lane, of }) => {
                const s = dayjs(i.start).isBefore(d.startOf("day")) ? d.startOf("day") : dayjs(i.start);
                const e = dayjs(i.end).isAfter(d.endOf("day")) ? d.endOf("day") : dayjs(i.end);
                const top = (s.hour() * 60 + s.minute()) / 60 * HOUR;
                const h = Math.max(i.kind === "task" ? 22 : 24, (e.diff(s, "minute") / 60) * HOUR - 2);
                const pending = i.mine === "pending" || i.mine === "maybe";
                return (
                  <button key={i.key} className={`cal-ev ${pending ? "pend" : ""} ${i.kind}`} style={{ top, height: h, left: `calc(${(lane / of) * 100}% + 2px)`, width: `calc(${100 / of}% - 6px)`, ["--c" as any]: color(i) }}
                    onClick={ev => { ev.stopPropagation(); onOpen(i); }}>
                    <b>{i.kind === "task" && <CheckSquareOutlined />} {i.title}</b>
                    {h > 34 && i.kind === "event" && <span>{span(dayjs(i.start), dayjs(i.end))}{i.online ? " · Online" : i.location ? ` · ${i.location}` : ""}</span>}
                    {i.kind === "task" && h > 34 && <span>Due {tfmt(dayjs(i.start))}</span>}
                  </button>
                );
              })}
              {d.isSame(now, "day") && <div className="cal-now" style={{ top: (now.hour() * 60 + now.minute()) / 60 * HOUR }} />}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function Agenda({ from, items, onOpen, loading }: { from: Dayjs; items: Item[]; onOpen: (i: Item) => void; loading: boolean }) {
  const groups = useMemo(() => {
    const m = new Map<string, Item[]>();
    items.forEach(i => { const d = dayjs(i.start).isBefore(from) ? from : dayjs(i.start); const k = d.format("YYYY-MM-DD"); m.set(k, [...(m.get(k) || []), i]); });
    return [...m.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [items, from]);
  if (loading) return <div className="cal-load"><Spin /></div>;
  if (!groups.length) return <Empty className="cal-empty" image={Empty.PRESENTED_IMAGE_SIMPLE} description="Nothing planned in the next 30 days" />;
  return (
    <div className="cal-agenda">
      {groups.map(([k, list]) => {
        const d = dayjs(k);
        return (
          <div key={k} className={`cal-ag-day ${d.isSame(dayjs(), "day") ? "today" : ""}`}>
            <div className="cal-ag-date"><b>{d.date()}</b><span>{d.format("ddd, MMM")}</span><small>{d.isSame(dayjs(), "day") ? "Today" : d.isSame(dayjs().add(1, "day"), "day") ? "Tomorrow" : ""}</small></div>
            <div className="cal-ag-list">
              {list.map(i => (
                <button key={i.key} className={`cal-ag-row ${i.mine === "pending" ? "pend" : ""}`} onClick={() => onOpen(i)} style={{ ["--c" as any]: color(i) }}>
                  <i className="bar" />
                  <span className="tm">{i.allDay || dateOnly(i) ? "All day" : i.kind === "task" ? `Due ${tfmt(dayjs(i.start))}` : span(dayjs(i.start), dayjs(i.end))}</span>
                  <span className="ti">{i.kind === "task" ? <CheckSquareOutlined /> : i.kind === "todo" ? <CheckCircleFilled /> : i.online ? <VideoCameraOutlined /> : null} {i.title}</span>
                  <span className="mt">{i.kind === "event" ? [i.mine === "pending" ? "Not answered" : i.mine === "maybe" ? "Maybe" : "", i.location, (i.people || 0) > 1 ? `${i.people} people` : ""].filter(Boolean).join(" · ") : i.kind === "task" ? "Work task" : i.kind === "policy" ? "Insurance renewal" : i.kind === "due" ? (i.label ?? "Due") : i.kind === "occasion" ? (i.designation || (i.occasion === "birthday" ? "Birthday" : "Work anniversary")) : "To-do"}</span>
                </button>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function RespIcon({ r }: { r: string }) {
  return r === "yes" ? <CheckCircleFilled style={{ color: "#367A3F" }} /> : r === "no" ? <CloseCircleFilled style={{ color: "#DC3545" }} /> : r === "maybe" ? <QuestionCircleFilled style={{ color: "#D4A017" }} /> : <ClockCircleOutlined style={{ color: "#9AA1AE" }} />;
}

function whenText(d: { start: string; end: string; allDay: boolean }) {
  const s = dayjs(d.start), e = dayjs(d.end);
  if (d.allDay) { const last = e.subtract(1, "day"); return last.isSame(s, "day") ? s.format("dddd, DD MMMM YYYY") : `${s.format("DD MMM")} – ${last.format("DD MMM YYYY")}`; }
  return s.isSame(e, "day") ? `${s.format("dddd, DD MMMM")} · ${span(s, e)}` : `${s.format("DD MMM, h:mm A")} – ${e.format("DD MMM, h:mm A")}`;
}

function EventView({ id, onClose, onEdit, onChanged }: { id: string; onClose: () => void; onEdit: (d: Detail) => void; onChanged: () => void }) {
  const { message: toast, modal } = App.useApp();
  const q = useQuery({ queryKey: ["cal-ev", id], queryFn: () => api<Detail>(`/calendar/events/${id}`), retry: false });
  const d = q.data;
  const [params] = useSearchParams();
  const respond = async (r: string) => {
    try { await api(`/calendar/events/${id}/respond`, { method: "POST", body: { response: r } }); q.refetch(); onChanged(); }
    catch (e) { toast.error(errorText(e)); }
  };
  const cancel = () => {
    if (!d) return;
    const run = async (occurrence?: string) => { await api(`/calendar/events/${id}/cancel`, { method: "POST", body: occurrence ? { occurrence } : {} }); onChanged(); onClose(); toast.success("Cancelled — invitees were told"); };
    const occ = params.get("o");
    const inst = modal.confirm({ title: `Cancel “${d.title}”?`, content: d.attendees.length ? "Everyone invited gets a notification." : undefined, okText: d.repeat !== "none" && occ ? "Only this day" : "Cancel event",
      okButtonProps: { danger: true }, cancelText: "Keep",
      ...(d.repeat !== "none" && occ ? { footer: (_: any, { CancelBtn }: any) => <><CancelBtn /><Button danger onClick={() => { inst.destroy(); run(occ); }}>Only this day</Button><Button danger type="primary" onClick={() => { inst.destroy(); run(); }}>All days</Button></> } : {}),
      onOk: () => run() });
  };
  const ics = async () => {
    try { const b = await api<Blob>(`/calendar/events/${id}/ics`, { responseType: "blob" }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = `${d?.title || "meeting"}.ics`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000); }
    catch (e) { toast.error(errorText(e)); }
  };
  const live = d && dayjs(d.start).subtract(15, "minute").isBefore(dayjs()) && dayjs(d.end).isAfter(dayjs());
  return (
    <Modal open onCancel={onClose} footer={null} width={520} className="cal-view" title={null} destroyOnHidden>
      {q.isLoading ? <div className="cal-load"><Spin /></div> : q.error ? <Empty description={errorText(q.error)} /> : d && <>
        <div className="cal-v-head">
          <i className="sw" style={{ background: d.color || (d.online ? "#465AA3" : "#1E8E4E") }} />
          <div><h3 className={d.cancelled ? "x" : ""}>{d.title}</h3><div className="cal-v-when">{whenText(d)}</div>
            {d.repeat !== "none" && <div className="cal-v-sub"><SyncOutlined /> {REPEAT[d.repeat]}{d.repeatUntil ? ` until ${dayjs(d.repeatUntil).format("DD MMM YYYY")}` : ""}</div>}
            {d.cancelled && <div className="cal-v-cancel">Cancelled</div>}</div>
        </div>
        {d.online && d.joinUrl && <div className="cal-v-join">
          <Button type="primary" size="large" icon={<VideoCameraOutlined />} href={d.joinUrl} target="_blank" rel="noopener noreferrer" className={live ? "live" : ""}>Join meeting</Button>
          <Tooltip title="Copy link"><Button size="large" icon={<CopyOutlined />} onClick={() => { navigator.clipboard?.writeText((d.shareUrl || d.joinUrl).split("#")[0]); toast.success("Link copied"); }} /></Tooltip>
          <span className="cal-v-jit">Jitsi · {d.joinUrl.split(/[?#]/)[0].replace(/^https?:\/\//, "")}</span>
          {d.joinUrl.includes("meet.jit.si") && <span className="cal-v-jit">Public Jitsi: the first person to join taps “Log-in” (Google) to start the room</span>}
        </div>}
        <div className="cal-v-rows">
          {d.location && <div><EnvironmentOutlined /><span>{d.location}</span></div>}
          {d.project && <div><CalendarOutlined /><span>{d.project}</span></div>}
          <div><TeamOutlined /><span>{d.attendees.length + 1} people · {d.counts.yes + 1} going{d.counts.maybe ? `, ${d.counts.maybe} maybe` : ""}{d.counts.no ? `, ${d.counts.no} not going` : ""}{d.counts.pending ? `, ${d.counts.pending} not answered` : ""}</span></div>
          <div className="cal-v-people">
            <div className="cal-v-p"><UserAvatar id={d.organizer.id} name={d.organizer.name} hasAvatar={d.organizer.hasAvatar} version={d.organizer.version} size={28} /><span className="nm">{d.organizer.name}<small>Organiser</small></span><CheckCircleFilled style={{ color: "#367A3F" }} /></div>
            {d.attendees.map(a => <div key={a.id} className="cal-v-p"><UserAvatar id={a.id} name={a.name} hasAvatar={a.hasAvatar} version={a.version} size={28} /><span className="nm">{a.name}{a.note && <small>“{a.note}”</small>}</span><RespIcon r={a.response} /></div>)}
          </div>
          {d.reminder > 0 && <div><BellOutlined /><span>{REMIND.find(r => r.value === d.reminder)?.label}</span></div>}
          {d.description && <div className="cal-v-desc">{d.description}</div>}
        </div>
        {!d.cancelled && !d.isOrganizer && d.myResponse && <div className="cal-v-rsvp"><span>Going?</span>
          <Segmented value={d.myResponse === "pending" ? undefined as any : d.myResponse} onChange={v => respond(String(v))}
            options={[{ label: "Yes", value: "yes" }, { label: "Maybe", value: "maybe" }, { label: "No", value: "no" }]} /></div>}
        <div className="cal-v-foot">
          <Button icon={<DownloadOutlined />} onClick={ics}>Add to phone calendar</Button>
          <span style={{ flex: 1 }} />
          {d.isOrganizer && !d.cancelled && <>
            <Tooltip title="Cancel event"><Button danger icon={<DeleteOutlined />} onClick={cancel} /></Tooltip>
            <Button icon={<EditOutlined />} onClick={() => onEdit(d)}>Edit</Button>
          </>}
        </div>
      </>}
    </Modal>
  );
}

function usePeople() {
  return useQuery({ queryKey: ["cal-people"], queryFn: () => api<{ items: Person[] }>("/calendar/people"), staleTime: 300_000 });
}

function PeoplePick({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const people = usePeople();
  return <Select mode="multiple" value={value} onChange={onChange} placeholder="Add people" optionFilterProp="label" style={{ width: "100%" }} loading={people.isLoading} maxTagCount="responsive"
    options={(people.data?.items ?? []).map(p => ({ value: p.id, label: p.name, desc: p.jobTitle }))}
    optionRender={o => <span className="cal-po"><UserAvatar id={String(o.value)} name={String(o.label)} size={22} /><span>{o.label}<small>{(o.data as any).desc}</small></span></span>} />;
}

function Editor({ init, onClose, onSaved }: { init: Partial<Detail> & { startAt?: Dayjs }; onClose: () => void; onSaved: (id: string) => void }) {
  const { message: toast } = App.useApp();
  const editing = !!init.id;
  const s0 = init.start ? dayjs(init.start) : init.startAt || nextSlot(dayjs());
  const e0 = init.end ? dayjs(init.end) : s0.add(init.allDay ? 1 : 1, init.allDay ? "day" : "hour");
  const [title, setTitle] = useState(init.title || "");
  const [day, setDay] = useState<Dayjs>(s0);
  const [time, setTime] = useState<Dayjs>(s0);
  const [mins, setMins] = useState<number>(Math.max(15, e0.diff(s0, "minute")));
  const [allDay, setAllDay] = useState(!!init.allDay);
  const [endDay, setEndDay] = useState<Dayjs>(init.allDay ? e0.subtract(1, "day") : s0);
  const [people, setPeople] = useState<string[]>((init.attendees || []).map(a => a.id));
  const [online, setOnline] = useState(init.online ?? true);
  const [location, setLocation] = useState(init.location || "");
  const [more, setMore] = useState(!!(editing && (init.description || (init.repeat && init.repeat !== "none"))));
  const [repeat, setRepeat] = useState(init.repeat || "none");
  const [until, setUntil] = useState<Dayjs | null>(init.repeatUntil ? dayjs(init.repeatUntil) : null);
  const [reminder, setReminder] = useState(init.reminder ?? 15);
  const [description, setDescription] = useState(init.description || "");
  const [colour, setColour] = useState(init.color || "");
  const [busy, setBusy] = useState(false);
  const [errs, setErrs] = useState<Record<string, string[]>>({});
  const start = day.hour(time.hour()).minute(time.minute()).second(0).millisecond(0);
  const end = start.add(mins, "minute");
  const pq = usePeople();
  const names = Object.fromEntries((pq.data?.items ?? []).map(p => [p.id, p.name]));
  const busyQ = useQuery({ queryKey: ["cal-busy", people.join(","), start.toISOString(), mins, allDay], enabled: people.length > 0 && !allDay,
    queryFn: () => api<{ busy: Record<string, { start: string; end: string }[]> }>(`/calendar/busy?${new URLSearchParams({ userIds: people.join(","), start: start.startOf("day").toISOString(), end: start.startOf("day").add(1, "day").toISOString(), ...(init.id ? { exclude: init.id } : {}) })}`) });
  const clash = Object.entries(busyQ.data?.busy ?? {}).filter(([, b]) => b.some(x => dayjs(x.start).isBefore(end) && dayjs(x.end).isAfter(start))).map(([id]) => names[id] || "Someone");
  const save = async () => {
    setBusy(true); setErrs({});
    const body: any = { title, allDay, attendeeIds: people, online, location, description, repeat, repeatUntil: repeat !== "none" && until ? until.format("YYYY-MM-DD") : null, reminder, color: colour,
      start: allDay ? day.format("YYYY-MM-DD") : start.format(), end: allDay ? endDay.format("YYYY-MM-DD") : end.format() };
    if (editing) body.expectedVersion = init.version;
    try { const r = await api<Detail>(editing ? `/calendar/events/${init.id}` : "/calendar/events", { method: editing ? "PATCH" : "POST", body }); toast.success(editing ? "Saved — invitees were told" : people.length ? "Invitations sent" : "Saved"); onSaved(r.id); }
    catch (e: any) { setErrs(e?.fieldErrors || {}); toast.error(errorText(e)); }
    finally { setBusy(false); }
  };
  const fe = (k: string) => errs[k]?.[0];
  const DUR = [15, 30, 60, 90, 120];
  return (
    <Modal open onCancel={onClose} title={editing ? "Edit event" : "New event"} width={560} destroyOnHidden
      footer={<><Button onClick={onClose}>Cancel</Button><Button type="primary" loading={busy} onClick={save} disabled={!title.trim()}>{editing ? "Save" : people.length ? "Send invite" : "Save"}</Button></>}>
      <div className="cal-ed">
        <Input size="large" autoFocus placeholder="Add title, e.g. Pier P3 pour review" value={title} onChange={e => setTitle(e.target.value)} status={fe("title") ? "error" : undefined} onPressEnter={() => title.trim() && save()} />
        <div className="cal-ed-row"><ClockCircleOutlined />
          <div className="cal-ed-when">
            <DatePicker value={day} onChange={v => v && (setDay(v), endDay.isBefore(v, "day") && setEndDay(v))} format="ddd, DD MMM YYYY" allowClear={false} />
            {allDay ? <><span>to</span><DatePicker value={endDay} onChange={v => v && setEndDay(v)} format="ddd, DD MMM" allowClear={false} disabledDate={d => d.isBefore(day, "day")} /></>
              : <TimePicker value={time} onChange={v => v && setTime(v)} format="h:mm A" use12Hours minuteStep={5} allowClear={false} needConfirm={false} />}
            <Checkbox checked={allDay} onChange={e => setAllDay(e.target.checked)}>All day</Checkbox>
          </div>
        </div>
        {!allDay && <div className="cal-ed-row sub"><span />
          <div className="cal-ed-dur">{DUR.map(m => <button key={m} className={mins === m ? "on" : ""} onClick={() => setMins(m)}>{m < 60 ? `${m} min` : `${m / 60} h`.replace(".5 h", "½ h")}</button>)}
            <span className="cal-ed-end">ends {tfmt(end)}{!end.isSame(start, "day") ? ` ${end.format("DD MMM")}` : ""}</span>
            {!DUR.includes(mins) && <span className="cal-ed-end">({Math.round(mins / 6) / 10} h)</span>}</div></div>}
        {fe("end") && <div className="cal-ed-err">{fe("end")}</div>}
        <div className="cal-ed-row"><TeamOutlined /><div style={{ flex: 1 }}><PeoplePick value={people} onChange={setPeople} />
          {clash.length > 0 && <div className="cal-ed-warn">Busy at this time: {clash.join(", ")}</div>}
          {fe("attendeeIds") && <div className="cal-ed-err">{fe("attendeeIds")}</div>}</div></div>
        <div className="cal-ed-row"><VideoCameraOutlined /><div className="cal-ed-online"><Switch checked={online} onChange={setOnline} size="small" /><span>Online meeting (Jitsi link)</span></div></div>
        <div className="cal-ed-row"><EnvironmentOutlined /><Input placeholder="Place, e.g. Site office, Pier P3" value={location} onChange={e => setLocation(e.target.value)} variant="filled" /></div>
        {!more ? <a className="cal-ed-more" onClick={() => setMore(true)}>+ Repeat, reminder, notes</a> : <>
          <div className="cal-ed-row"><SyncOutlined /><div className="cal-ed-when">
            <Select value={repeat} onChange={setRepeat} style={{ minWidth: 210 }} options={Object.entries(REPEAT).map(([value, label]) => ({ value, label }))} />
            {repeat !== "none" && <DatePicker value={until} onChange={setUntil} placeholder="Until (optional)" format="DD MMM YYYY" disabledDate={d => d.isBefore(day, "day")} />}
          </div></div>
          {fe("repeat") && <div className="cal-ed-err">{fe("repeat")}</div>}
          <div className="cal-ed-row"><BellOutlined /><Select value={reminder} onChange={setReminder} options={REMIND} style={{ minWidth: 210 }} /></div>
          <div className="cal-ed-row"><EditOutlined /><Input.TextArea placeholder="Agenda or notes" value={description} onChange={e => setDescription(e.target.value)} autoSize={{ minRows: 2, maxRows: 6 }} variant="filled" /></div>
          <div className="cal-ed-row"><span className="sw" style={{ background: colour || "#465AA3" }} /><div className="cal-ed-colors">
            {COLORS.map(c => <button key={c} style={{ background: c }} className={(colour || "") === c ? "on" : ""} onClick={() => setColour(c === "#465AA3" ? "" : c)} />)}</div></div>
        </>}
      </div>
    </Modal>
  );
}

function MeetNow({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const { message: toast } = App.useApp();
  const [people, setPeople] = useState<string[]>([]);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const start = async () => {
    const w = window.open("about:blank", "_blank");  // opened inside the click so the browser does not block it
    setBusy(true);
    try {
      const d = await api<Detail>("/calendar/meet-now", { method: "POST", body: { title: title.trim() || undefined, attendeeIds: people } });
      if (w) { w.opener = null; w.location.href = d.joinUrl; } else window.location.href = d.joinUrl;
      onDone();
    } catch (e) { w?.close(); toast.error(errorText(e)); }
    finally { setBusy(false); }
  };
  return (
    <Modal open onCancel={onClose} title="Meet now" width={460} destroyOnHidden okText="Start meeting" onOk={start} confirmLoading={busy} okButtonProps={{ icon: <VideoCameraOutlined /> }}>
      <div className="cal-ed">
        <Input placeholder="Topic (optional)" value={title} onChange={e => setTitle(e.target.value)} />
        <PeoplePick value={people} onChange={setPeople} />
        <div className="cal-ed-note">Starts now for 30 minutes. People you add get a notification with the join link.</div>
      </div>
    </Modal>
  );
}
