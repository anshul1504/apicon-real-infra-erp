import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { App, Button, Drawer, Dropdown, Empty, Image, Input, Modal, Popover, Segmented, Select, Spin, Switch, Tooltip } from "antd";
import {
  ArrowLeftOutlined, AudioOutlined, CaretRightFilled, CheckOutlined, CloseOutlined, DeleteOutlined, EditOutlined, FileOutlined, MessageOutlined, MoreOutlined, PauseOutlined,
  PaperClipOutlined, PushpinOutlined, SearchOutlined, SendOutlined, SmileOutlined, SoundOutlined, TeamOutlined, UsergroupAddOutlined,
  StarFilled, StarOutlined, BgColorsOutlined, LockOutlined, ShareAltOutlined, CheckSquareOutlined, InfoCircleOutlined, NotificationOutlined, ApartmentOutlined, VideoCameraOutlined,
} from "@ant-design/icons";
import { useNavigate, useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { useDocumentTitle } from "../../lib/title";
import UserAvatar from "../../components/UserAvatar";
import ProfilePhotoActions from "../../components/ProfilePhotoActions";

/** Chat wallpaper: each person picks their own (saved on this device). */
const WALLS: { key: string; label: string; css: React.CSSProperties }[] = [
  { key: "bridge", label: "Bridge", css: {} },
  { key: "plain", label: "Plain", css: { background: "#F3F5FA" } },
  { key: "blue", label: "Blue", css: { background: "linear-gradient(160deg,#E8ECF8,#D5DCF0)" } },
  { key: "sand", label: "Sand", css: { background: "linear-gradient(160deg,#FBF3E4,#F2E6CF)" } },
  { key: "green", label: "Green", css: { background: "linear-gradient(160deg,#E7F2E9,#D3E7D6)" } },
  { key: "dark", label: "Dark", css: { background: "#1B2233 url('/chat-bridge-bg.svg') repeat", backgroundSize: "360px 240px", backgroundBlendMode: "soft-light" } },
];
const wallKey = (uid?: string) => `bl-chat-wall:${uid || ""}`;
function wallStyle(v: string | null): React.CSSProperties {
  if (!v) return {};
  if (v.startsWith("data:image/")) return { background: `#F3F5FA url("${v}") center / cover no-repeat` };
  return WALLS.find(w => w.key === v)?.css || {};
}
async function shrink(file: File): Promise<string> {
  const img = await createImageBitmap(file);
  const k = Math.min(1, 1280 / Math.max(img.width, img.height));
  const c = document.createElement("canvas"); c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
  c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.72);
}

type Person = { id: string; name: string; jobTitle?: string; hasAvatar?: boolean; version?: number; online?: boolean };
type Msg = { id: string; conversationId: string; kind: "text" | "file" | "voice" | "system" | "call"; body: string; deleted: boolean; sender: Person | null; mine: boolean; at: string;
  call?: { title: string; start: string; end: string; live: boolean; canEnd: boolean };
  editedAt?: string; mentions: string[]; seq: number; replyTo?: { id: string; senderName: string; text: string } | null;
  file?: { name: string; size: number; type: string; image: boolean; url: string; voice?: boolean; duration?: number } | null; reactions: { emoji: string; count: number; mine: boolean; names: string[] }[];
  pending?: boolean; failed?: boolean; clientId?: string; forwarded?: boolean; starred?: boolean };
type Conv = { id: string; kind: "direct" | "group"; title: string; description?: string; person?: Person | null; memberCount: number; unread: number; muted: boolean;
  pinned: boolean; role: string; lastMessage?: { id: string; text: string; senderName: string; senderId?: string; at: string; kind: string } | null; lastMessageAt: string;
  members?: (Person & { role: string; self: boolean })[]; reads?: Record<string, number>; canManage?: boolean;
  projectId?: string | null; announce?: boolean; canPost?: boolean; canPin?: boolean; pinnedMessageId?: string | null;
  pinnedMessage?: { id: string; text: string; senderName: string } | null };

const EMOJI = ["👍", "❤️", "😂", "😮", "🙏", "✅"];
const uuid = () => crypto.randomUUID?.() ?? "10000000-1000-4000-8000-100000000000".replace(/[018]/g, c => (+c ^ crypto.getRandomValues(new Uint8Array(1))[0] & 15 >> +c / 4).toString(16));
const size = (n: number) => n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
const when = (t?: string) => { if (!t) return ""; const d = dayjs(t); return d.isSame(dayjs(), "day") ? d.format("h:mm A") : d.isSame(dayjs().subtract(1, "day"), "day") ? "Yesterday" : d.isSame(dayjs(), "year") ? d.format("DD MMM") : d.format("DD/MM/YY"); };
const dayLabel = (t: string) => { const d = dayjs(t); return d.isSame(dayjs(), "day") ? "Today" : d.isSame(dayjs().subtract(1, "day"), "day") ? "Yesterday" : d.format("dddd, DD MMM YYYY"); };
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const VOICE_MAX = 300;
const voiceMime = () => typeof MediaRecorder === "undefined" ? "" : ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"].find(t => MediaRecorder.isTypeSupported?.(t)) ?? "";
const last = <T,>(a?: T[]) => (a && a.length ? a[a.length - 1] : undefined);
const sortConvs = (a: Conv, b: Conv) => Number(b.pinned) - Number(a.pinned) || dayjs(b.lastMessageAt).valueOf() - dayjs(a.lastMessageAt).valueOf();

function Avatar({ c, size: s = 42 }: { c: Conv; size?: number }) {
  if (c.kind === "group") return <span className="ch-gav" style={{ width: s, height: s }}><TeamOutlined /></span>;
  return <span className="ch-av"><UserAvatar id={c.person?.id || ""} name={c.title} hasAvatar={c.person?.hasAvatar} version={c.person?.version} size={s} />{c.person?.online && <i className="on" />}</span>;
}

/** Team chat: one-to-one and group conversations between Apicon staff. Updates arrive by polling every 3 s while open. */
export default function Chat() {
  const { message: toast, modal } = App.useApp();
  const { me } = useCtx();
  const [params, setParams] = useSearchParams();
  const openId = params.get("c");
  const [convs, setConvs] = useState<Record<string, Conv>>({});
  const [msgs, setMsgs] = useState<Record<string, Msg[]>>({});
  const [more, setMore] = useState<Record<string, boolean>>({});
  const [reads, setReads] = useState<Record<string, Record<string, number>>>({});
  const [typing, setTyping] = useState<string[]>([]);
  const [online, setOnline] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState("");
  const [found, setFound] = useState<any[] | null>(null);
  const [newChat, setNewChat] = useState(false);
  const [info, setInfo] = useState(false);
  const [fwd, setFwd] = useState<Msg | null>(null);
  const [stars, setStars] = useState(false);
  const [settings, setSettings] = useState(false);
  const [wall, setWall] = useState<string | null>(() => localStorage.getItem(wallKey(me?.id)));
  useEffect(() => { setWall(localStorage.getItem(wallKey(me?.id))); }, [me?.id]);
  const pickWall = (v: string | null) => { try { if (v) localStorage.setItem(wallKey(me?.id), v); else localStorage.removeItem(wallKey(me?.id)); setWall(v); } catch { toast.error("This photo is too big for this device — choose a smaller one"); } };
  const cursor = useRef<number | null>(null);
  const conv = openId ? convs[openId] : undefined;
  const totalUnread = Object.values(convs).reduce((n, c) => n + (c.muted ? 0 : c.unread), 0);
  useDocumentTitle(totalUnread ? `(${totalUnread}) Team Chat` : "Team Chat");

  const open = (id: string | null) => { const p = new URLSearchParams(params); if (id) p.set("c", id); else p.delete("c"); setParams(p, { replace: !id }); };
  const putConvs = (list: Conv[]) => setConvs(prev => { const n = { ...prev }; list.forEach(c => { n[c.id] = { ...n[c.id], ...c }; }); return n; });
  const putMsgs = useCallback((list: Msg[]) => setMsgs(prev => {
    const n = { ...prev };
    list.forEach(m => {
      const arr = n[m.conversationId]; if (!arr) return;
      const i = arr.findIndex(x => x.id === m.id || (m.mine && x.pending && x.clientId && x.body === m.body && !x.file === !m.file));
      const next = [...arr];
      if (i >= 0) { if (!next[i].seq || next[i].pending || next[i].seq <= m.seq) next[i] = m; } else next.push(m);
      n[m.conversationId] = next.sort((a, b) => (a.pending ? 1e15 : +a.id) - (b.pending ? 1e15 : +b.id));
    });
    return n;
  }), []);

  // first load
  useEffect(() => {
    api<{ items: Conv[] }>("/chat/conversations").then(d => { putConvs(d.items); setLoading(false); }).catch(() => setLoading(false));
  }, []);

  // polling
  useEffect(() => {
    let stop = false, t: any;
    const tick = async () => {
      try {
        const q = new URLSearchParams(cursor.current === null ? {} : { since: String(cursor.current) });
        if (openId) q.set("open", openId);
        const d = await api<any>(`/chat/updates?${q}`);
        if (stop) return;
        cursor.current = d.cursor;
        if (d.conversations.length) putConvs(d.conversations);
        if (d.messages.length) putMsgs(d.messages);
        if (d.removed.length) setConvs(prev => { const n = { ...prev }; d.removed.forEach((id: string) => delete n[id]); return n; });
        if (Object.keys(d.reads).length) setReads(prev => { const n = { ...prev }; Object.entries(d.reads).forEach(([c, r]: any) => { n[c] = { ...n[c], ...r }; }); return n; });
        setTyping(d.typing); setOnline(new Set(d.online));
      } catch { /* offline: try again on the next tick */ }
      if (!stop) t = setTimeout(tick, document.visibilityState === "visible" ? 3000 : 15000);
    };
    tick();
    return () => { stop = true; clearTimeout(t); };
  }, [openId, putMsgs]);

  // open a chat: details + latest messages
  useEffect(() => {
    if (!openId) return;
    api<Conv>(`/chat/conversations/${openId}`).then(d => { putConvs([d]); setReads(r => ({ ...r, [openId]: d.reads || {} })); }).catch(() => { toast.error("This chat is not available"); open(null); });
    if (!msgs[openId]) api<{ items: Msg[]; hasMore: boolean }>(`/chat/conversations/${openId}/messages`).then(d => {
      setMsgs(m => ({ ...m, [openId]: d.items })); setMore(m => ({ ...m, [openId]: d.hasMore }));
    });
  }, [openId]);

  const loadOlder = async () => {
    if (!openId) return;
    const first = msgs[openId]?.find(m => !m.pending);
    const d = await api<{ items: Msg[]; hasMore: boolean }>(`/chat/conversations/${openId}/messages?before=${first?.id ?? ""}`);
    setMsgs(m => ({ ...m, [openId]: [...d.items, ...(m[openId] || [])] })); setMore(m => ({ ...m, [openId]: d.hasMore }));
  };

  // mark as read when the chat is on screen
  const list = openId ? msgs[openId] : undefined;
  const lastId = last(list?.filter(m => !m.pending))?.id;
  useEffect(() => {
    if (!openId || !lastId || !conv?.unread || document.visibilityState !== "visible") return;
    api(`/chat/conversations/${openId}/read`, { method: "POST", body: { upto: Number(lastId) } }).then(() => putConvs([{ ...conv, unread: 0 }])).catch(() => {});
  }, [openId, lastId, conv?.unread]);

  useEffect(() => { if (!filter.trim() || filter.trim().length < 2) { setFound(null); return; }
    const t = setTimeout(() => api<any>(`/chat/search?q=${encodeURIComponent(filter.trim())}`).then(d => setFound(d.items)).catch(() => setFound([])), 350);
    return () => clearTimeout(t); }, [filter]);

  const sorted = useMemo(() => Object.values(convs).sort(sortConvs).filter(c => !filter.trim() || c.title.toLowerCase().includes(filter.trim().toLowerCase())), [convs, filter]);
  const withOnline = (c: Conv): Conv => c.person ? { ...c, person: { ...c.person, online: online.has(c.person.id) || (online.size === 0 && c.person.online) } } : c;

  return (
    <div className={`ch ${openId ? "ch--open" : ""}`}>
      <aside className="ch-list">
        <div className="ch-list-head">
          <h2>Chats</h2>
          <span className="ch-list-acts">
            <Tooltip title="Chat settings — wallpaper, photo"><Button type="text" shape="circle" icon={<BgColorsOutlined />} onClick={() => setSettings(true)} aria-label="Chat settings" /></Tooltip>
            <Tooltip title="Starred messages"><Button type="text" shape="circle" icon={<StarOutlined />} onClick={() => setStars(true)} aria-label="Starred messages" /></Tooltip>
            <Tooltip title="New chat, group or project team"><Button type="primary" shape="circle" icon={<MessageOutlined />} onClick={() => setNewChat(true)} /></Tooltip>
          </span>
        </div>
        <div className="ch-filter"><Input allowClear prefix={<SearchOutlined />} placeholder="Search chats and messages" value={filter} onChange={e => setFilter(e.target.value)} /></div>
        <div className="ch-rows">
          {loading && <Spin style={{ margin: 30 }} />}
          {!loading && !sorted.length && !found?.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={filter ? "No chats match" : "No chats yet"}>
            {!filter && <Button type="primary" onClick={() => setNewChat(true)}>Start a chat</Button>}</Empty>}
          {sorted.map(c0 => { const c = withOnline(c0); return (
            <button key={c.id} className={`ch-row ${c.id === openId ? "on" : ""}`} onClick={() => open(c.id)}>
              <Avatar c={c} />
              <span className="ch-row-main">
                <span className="ch-row-top"><b>{c.title}</b><small className={c.unread && !c.muted ? "new" : ""}>{when(c.lastMessage?.at || c.lastMessageAt)}</small></span>
                <span className="ch-row-bot">
                  <span className="txt">{typing.length && c.id === openId ? <em>typing…</em> : c.lastMessage ? <>{c.kind === "group" && c.lastMessage.kind !== "system" && c.lastMessage.senderName ? `${c.lastMessage.senderId === me?.id ? "You" : c.lastMessage.senderName.split(" ")[0]}: ` : ""}{c.lastMessage.text}</> : <i>No messages yet</i>}</span>
                  {c.pinned && <PushpinOutlined className="pin" />}{c.muted && <SoundOutlined className="mute" />}
                  {c.unread > 0 && <span className={`ch-count ${c.muted ? "muted" : ""}`}>{c.unread}</span>}
                </span>
              </span>
            </button>); })}
          {found && found.length > 0 && <div className="ch-found"><div className="ch-sec">Messages</div>
            {found.map(m => <button key={m.id} className="ch-row ch-row--msg" onClick={() => { setFilter(""); open(m.conversationId); }}>
              <span className="ch-row-main"><span className="ch-row-top"><b>{m.conversationTitle || (m.mine ? "You" : m.sender?.name)}</b><small>{when(m.at)}</small></span>
                <span className="ch-row-bot"><span className="txt">{m.body || m.file?.name}</span></span></span>
            </button>)}</div>}
        </div>
      </aside>

      <section className="ch-thread" style={wallStyle(wall)}>
        {conv ? <Thread key={conv.id} conv={withOnline(conv)} msgs={list} hasMore={!!more[conv.id]} onOlder={loadOlder} reads={reads[conv.id] || conv.reads || {}}
          typing={typing} meId={me?.id} onBack={() => open(null)} onInfo={() => setInfo(true)} put={putMsgs} onForward={setFwd} onConv={(c) => putConvs([c])}
          addPending={(m) => setMsgs(x => ({ ...x, [conv.id]: [...(x[conv.id] || []), m] }))}
          dropPending={(cid, fail) => setMsgs(x => ({ ...x, [conv.id]: (x[conv.id] || []).map(m => m.clientId === cid ? { ...m, failed: fail } : m).filter(m => fail || m.clientId !== cid) }))} />
          : <div className="ch-empty"><span className="ch-empty-ic"><MessageOutlined /></span><h3>BridgeLink Team Chat</h3>
              <p>Message a colleague or a project team. Photos, PDFs and Excel files up to 25 MB.</p>
              <Button type="primary" icon={<MessageOutlined />} onClick={() => setNewChat(true)}>Start a chat</Button></div>}
      </section>

      <Forward msg={fwd} convs={Object.values(convs).sort(sortConvs).filter(c => c.canPost !== false)} onClose={() => setFwd(null)} onDone={(items) => { putMsgs(items); setFwd(null); }} />
      <ChatSettings open={settings} onClose={() => setSettings(false)} wall={wall} onWall={pickWall} />
      <Starred open={stars} onClose={() => setStars(false)} onOpen={(id) => { setStars(false); open(id); }} />
      <NewChat open={newChat} onClose={() => setNewChat(false)} onOpened={(c) => { putConvs([c]); setNewChat(false); open(c.id); }} />
      {conv && <Info open={info} conv={conv} onClose={() => setInfo(false)} onChanged={(c) => putConvs([c])}
        onLeft={() => { setInfo(false); setConvs(p => { const n = { ...p }; delete n[conv.id]; return n; }); open(null); }} confirm={modal.confirm} />}
    </div>
  );
}

function Thread({ conv, msgs, hasMore, onOlder, reads, typing, meId, onBack, onInfo, put, addPending, dropPending, onForward, onConv }: {
  conv: Conv; msgs?: Msg[]; hasMore: boolean; onOlder: () => Promise<void>; reads: Record<string, number>; typing: string[]; meId?: string;
  onBack: () => void; onInfo: () => void; put: (m: Msg[]) => void; addPending: (m: Msg) => void; dropPending: (clientId: string, fail: boolean) => void;
  onForward: (m: Msg) => void; onConv: (c: Conv) => void;
}) {
  const { message: toast } = App.useApp();
  const nav = useNavigate();
  const [readBy, setReadBy] = useState<{ read: string[]; notRead: string[] } | null>(null);
  const [text, setText] = useState("");
  const [reply, setReply] = useState<Msg | null>(null);
  const [editing, setEditing] = useState<Msg | null>(null);
  const [older, setOlder] = useState(false);
  const box = useRef<HTMLDivElement>(null), input = useRef<any>(null), fileIn = useRef<HTMLInputElement>(null);
  const atBottom = useRef(true), lastTyping = useRef(0);
  const [rec, setRec] = useState<number | null>(null);  // seconds recorded, null when not recording
  const recorder = useRef<MediaRecorder | null>(null), recStart = useRef(0), recKeep = useRef(true), recTimer = useRef<number>();
  const others = Object.values(reads);
  const seenUpTo = others.length ? Math.min(...others) : 0;

  useEffect(() => { input.current?.focus(); }, []);
  useEffect(() => { const el = box.current; if (el && atBottom.current) el.scrollTop = el.scrollHeight; }, [msgs?.length, last(msgs)?.id]);
  const onScroll = async () => {
    const el = box.current; if (!el) return;
    atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
    if (el.scrollTop < 60 && hasMore && !older) { const h = el.scrollHeight; setOlder(true); await onOlder(); setOlder(false); requestAnimationFrame(() => { el.scrollTop = el.scrollHeight - h; }); }
  };

  const ping = () => { if (Date.now() - lastTyping.current > 3000) { lastTyping.current = Date.now(); api(`/chat/conversations/${conv.id}/typing`, { method: "POST" }).catch(() => {}); } };

  const stopRec = (keep: boolean) => { recKeep.current = keep; if (recorder.current?.state === "recording") recorder.current.stop(); };
  useEffect(() => () => stopRec(false), []);
  const startRec = async () => {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") { toast.error("This browser cannot record voice"); return; }
    let stream: MediaStream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
    catch { toast.error("Allow the microphone to record a voice message"); return; }
    const mime = voiceMime();
    const r = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined), parts: Blob[] = [];
    r.ondataavailable = e => { if (e.data.size) parts.push(e.data); };
    r.onstop = () => {
      stream.getTracks().forEach(t => t.stop()); window.clearInterval(recTimer.current); setRec(null); recorder.current = null;
      const secs = Math.min(VOICE_MAX, Math.round((Date.now() - recStart.current) / 1000));
      if (!recKeep.current) return;
      if (secs < 1 || !parts.length) { toast.info("Hold on a little longer to record"); return; }
      const type = (r.mimeType || mime || "audio/webm").split(";")[0], ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
      send(new File(parts, `voice.${ext}`, { type }), secs);
    };
    recorder.current = r; recKeep.current = true; recStart.current = Date.now(); setRec(0);
    r.start(1000);
    recTimer.current = window.setInterval(() => { const s = Math.floor((Date.now() - recStart.current) / 1000); setRec(s); if (s >= VOICE_MAX) stopRec(true); }, 250);
  };

  const send = async (file?: File, voice?: number) => {
    const body = text.trim();
    if (editing) {
      if (!body) return;
      try { put([await api<Msg>(`/chat/messages/${editing.id}`, { method: "PATCH", body: { body } })]); setEditing(null); setText(""); } catch (e) { toast.error(errorText(e)); }
      return;
    }
    if (!body && !file) return;
    const clientId = uuid();
    addPending({ id: `p-${clientId}`, conversationId: conv.id, kind: voice ? "voice" : file ? "file" : "text", body: voice ? "" : body, deleted: false, sender: null, mine: true, at: new Date().toISOString(), mentions: [], seq: 0,
      replyTo: reply ? { id: reply.id, senderName: reply.sender?.name || "", text: reply.body } : null, reactions: [], pending: true, clientId,
      file: file ? { name: file.name, size: file.size, type: file.type, image: false, url: "", voice: !!voice, duration: voice } : null });
    if (!voice) setText("");
    setReply(null); atBottom.current = true;
    try {
      let saved: Msg;
      if (file) { const f = new FormData(); f.append("file", file); if (body && !voice) f.append("body", body); if (reply) f.append("replyTo", reply.id); f.append("clientId", clientId);
        if (voice) { f.append("voice", "1"); f.append("duration", String(voice)); }
        saved = await api<Msg>(`/chat/conversations/${conv.id}/messages`, { method: "POST", body: f }); }
      else saved = await api<Msg>(`/chat/conversations/${conv.id}/messages`, { method: "POST", body: { body, replyTo: reply?.id, clientId } });
      dropPending(clientId, false); put([saved]);
    } catch (e) { dropPending(clientId, true); toast.error(errorText(e)); }
  };

  const act = async (m: Msg, what: string) => {
    try {
      if (what === "reply") { setReply(m); setEditing(null); input.current?.focus(); }
      if (what === "edit") { setEditing(m); setReply(null); setText(m.body); input.current?.focus(); }
      if (what === "delete") put([await api<Msg>(`/chat/messages/${m.id}`, { method: "DELETE" })]);
      if (what === "copy") { await navigator.clipboard.writeText(m.body); toast.success("Copied"); }
      if (what === "forward") onForward(m);
      if (what === "task") nav(`/tasks?assign=1&label=${encodeURIComponent((m.body || m.file?.name || "Chat message").slice(0, 80))}&link=${encodeURIComponent(`/chat?c=${conv.id}`)}`);
      if (what === "star" || what === "unstar") { put([await api<Msg>(`/chat/messages/${m.id}/star`, { method: "POST", body: { on: what === "star" } })]); toast.success(what === "star" ? "Starred" : "Removed from starred"); }
      if (what === "pin" || what === "unpin") onConv(await api<Conv>(`/chat/conversations/${conv.id}/pin`, { method: "POST", body: { messageId: what === "pin" ? Number(m.id) : null } }));
      if (what === "info") setReadBy(await api(`/chat/messages/${m.id}/info`));
    } catch (e) { toast.error(errorText(e)); }
  };
  const meeting = async (m?: Msg) => {
    // Open the tab now (popup blockers allow it only on the click), then send it to the room.
    const w = window.open("about:blank", "_blank");
    try {
      if (m) { const r = await api<{ joinUrl: string }>(`/chat/messages/${m.id}/join`, { method: "POST" }); if (w) w.location.href = r.joinUrl; else window.open(r.joinUrl, "_blank"); }
      else { const r = await api<{ message: Msg; joinUrl: string; created: boolean }>(`/chat/conversations/${conv.id}/call`, { method: "POST" });
        put([r.message]); atBottom.current = true; if (w) w.location.href = r.joinUrl; else window.open(r.joinUrl, "_blank");
        if (!r.created) toast.info("Joining the meeting already on in this chat"); }
    } catch (e) { w?.close(); toast.error(errorText(e)); }
  };
  const endMeeting = async (m: Msg) => { try { put([await api<Msg>(`/chat/messages/${m.id}/end-call`, { method: "POST" })]); toast.success("Meeting ended"); } catch (e) { toast.error(errorText(e)); } };
  const react = async (m: Msg, emoji: string) => { try { put([await api<Msg>(`/chat/messages/${m.id}/react`, { method: "POST", body: { emoji } })]); } catch (e) { toast.error(errorText(e)); } };

  const sub = conv.kind === "group" ? (typing.length ? `${typing.join(", ")} typing…` : (conv.members || []).map(m => m.self ? "You" : m.name.split(" ")[0]).join(", ") || `${conv.memberCount} members`)
    : typing.length ? "typing…" : conv.person?.online ? "online" : conv.person?.jobTitle || "";

  return (
    <>
      <header className="ch-head">
        <Button type="text" className="ch-back" icon={<ArrowLeftOutlined />} onClick={onBack} aria-label="Back to chats" />
        <button className="ch-head-who" onClick={onInfo}><Avatar c={conv} size={38} /><span><b>{conv.title}</b><small className={typing.length ? "typing" : ""}>{sub}</small></span></button>
        <Tooltip title="Meeting — video, audio, screen sharing"><Button type="text" icon={<VideoCameraOutlined />} onClick={() => meeting()} aria-label="Start meeting" /></Tooltip>
        <Button type="text" icon={<MoreOutlined />} onClick={onInfo} aria-label="Chat info" />
      </header>
      {conv.pinnedMessage && <div className="ch-pinned"><PushpinOutlined /><span><b>{conv.pinnedMessage.senderName}</b>{conv.pinnedMessage.text}</span>
        {conv.canPin && <Button type="text" size="small" icon={<CloseOutlined />} aria-label="Unpin" onClick={() => act({ id: conv.pinnedMessage!.id } as Msg, "unpin")} />}</div>}
      <div className="ch-msgs" ref={box} onScroll={onScroll}>
        {older && <div className="ch-older"><Spin size="small" /></div>}
        {!msgs && <div className="ch-older"><Spin /></div>}
        {msgs && !msgs.length && <div className="ch-sys"><span>Say hello 👋 Messages are visible only to people in this chat.</span></div>}
        {msgs?.map((m, i) => {
          const prev = msgs[i - 1];
          const newDay = !prev || !dayjs(prev.at).isSame(m.at, "day");
          const grouped = prev && !newDay && prev.kind !== "system" && prev.sender?.id === m.sender?.id && prev.mine === m.mine && dayjs(m.at).diff(prev.at, "minute") < 5;
          return <div key={m.id}>
            {newDay && <div className="ch-day"><span>{dayLabel(m.at)}</span></div>}
            {m.kind === "system" ? <div className="ch-sys"><span>{m.body}</span></div>
              : m.kind === "call" && m.call ? <div className={`ch-call${m.call.live ? " live" : ""}`}><VideoCameraOutlined />
                  <span><b>{m.mine ? "You started a meeting" : m.body}</b><small>{m.call.live ? `On now · started ${dayjs(m.call.start).format("h:mm A")} · screen sharing inside` : `Ended · ${dayjs(m.call.start).format("h:mm A")}–${dayjs(m.call.end).format("h:mm A")}`}</small></span>
                  {m.call.live && <Button type="primary" size="small" onClick={() => meeting(m)}>Join</Button>}
                  {m.call.live && m.call.canEnd && <Button size="small" onClick={() => endMeeting(m)}>End</Button>}</div>
              : <Bubble m={m} group={conv.kind === "group"} grouped={!!grouped} seen={m.mine && !m.pending && +m.id <= seenUpTo} meId={meId} onAct={act} onReact={react}
                  pinned={conv.pinnedMessageId === m.id} canPin={!!conv.canPin} />}
          </div>;
        })}
      </div>
      <footer className="ch-compose">
        {(reply || editing) && <div className="ch-reply-bar">
          <span><b>{editing ? "Edit message" : `Replying to ${reply?.mine ? "yourself" : reply?.sender?.name}`}</b>{(editing || reply)?.body || (reply?.file?.name ?? "")}</span>
          <Button type="text" size="small" icon={<CloseOutlined />} onClick={() => { setReply(null); if (editing) { setEditing(null); setText(""); } }} />
        </div>}
        {conv.canPost === false ? <div className="ch-readonly"><NotificationOutlined /> Only group admins can send messages</div> : rec !== null ? <div className="ch-input ch-rec">
          <Tooltip title="Discard"><Button type="text" danger icon={<DeleteOutlined />} onClick={() => stopRec(false)} aria-label="Discard recording" /></Tooltip>
          <span className="ch-rec-live"><i />{clock(rec)}<small>Recording… max {clock(VOICE_MAX)}</small></span>
          <Button type="primary" shape="circle" icon={<SendOutlined />} onClick={() => stopRec(true)} aria-label="Send voice message" />
        </div> : <div className="ch-input">
          {!editing && <Tooltip title="Send a photo or file (max 25 MB)"><Button type="text" icon={<PaperClipOutlined />} onClick={() => fileIn.current?.click()} /></Tooltip>}
          <input ref={fileIn} type="file" hidden accept="image/jpeg,image/png,image/webp,application/pdf,.docx,.xlsx,.pptx,.txt,.csv"
            onChange={e => { const f = e.target.files?.[0]; e.target.value = ""; if (f) { if (f.size > 25 * 1048576) toast.error("Choose a file up to 25 MB"); else send(f); } }} />
          <Input.TextArea ref={input} value={text} autoSize={{ minRows: 1, maxRows: 6 }} maxLength={4000} placeholder={conv.kind === "group" ? "Message the group — type @name to mention" : "Type a message"}
            onChange={e => { setText(e.target.value); ping(); }}
            onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } if (e.key === "Escape") { setReply(null); setEditing(null); } }}
            onPaste={e => { const f = Array.from(e.clipboardData.files)[0]; if (f) { e.preventDefault(); send(f); } }} />
          {!text.trim() && !editing
            ? <Tooltip title="Record a voice message"><Button type="primary" shape="circle" icon={<AudioOutlined />} onClick={startRec} aria-label="Record voice message" /></Tooltip>
            : <Button type="primary" shape="circle" icon={editing ? <CheckOutlined /> : <SendOutlined />} disabled={!text.trim()} onClick={() => send()} aria-label="Send" />}
        </div>}
      </footer>
      <Modal open={!!readBy} onCancel={() => setReadBy(null)} footer={null} title="Message info" width={360}>
        <div className="ch-sec">Read by · {readBy?.read.length}</div>
        {readBy?.read.map(n => <div key={n} className="ch-readby"><span className="tick seen">✓✓</span> {n}</div>)}
        {!!readBy?.notRead.length && <><div className="ch-sec">Not read yet · {readBy.notRead.length}</div>
          {readBy.notRead.map(n => <div key={n} className="ch-readby"><span className="tick">✓</span> {n}</div>)}</>}
      </Modal>
    </>
  );
}

function Bubble({ m, group, grouped, seen, meId, onAct, onReact, pinned, canPin }: { m: Msg; group: boolean; grouped: boolean; seen: boolean; meId?: string;
  onAct: (m: Msg, a: string) => void; onReact: (m: Msg, e: string) => void; pinned: boolean; canPin: boolean }) {
  const canEdit = m.mine && !m.deleted && !m.pending && dayjs().diff(m.at, "hour") < 24;
  const items = [{ key: "reply", label: "Reply" }, { key: "forward", label: "Forward", icon: <ShareAltOutlined /> },
    { key: "task", label: "Make a work task", icon: <CheckSquareOutlined /> },
    m.starred ? { key: "unstar", label: "Unstar", icon: <StarFilled /> } : { key: "star", label: "Star", icon: <StarOutlined /> },
    ...(canPin ? [pinned ? { key: "unpin", label: "Unpin", icon: <PushpinOutlined /> } : { key: "pin", label: "Pin in chat", icon: <PushpinOutlined /> }] : []),
    ...(m.mine ? [{ key: "info", label: "Info (read by)", icon: <InfoCircleOutlined /> }] : []),
    ...(m.body ? [{ key: "copy", label: "Copy text" }] : []),
    ...(canEdit && m.kind === "text" ? [{ key: "edit", label: "Edit", icon: <EditOutlined /> }] : []), ...(canEdit ? [{ key: "delete", label: "Delete for everyone", icon: <DeleteOutlined />, danger: true }] : [])];
  const body = m.body.split(/(@[A-Z][\w.]*(?: [A-Z][\w.]*)?)/g).map((p, i) => p.startsWith("@") ? <b key={i} className="ch-at">{p}</b> : p);
  return (
    <div className={`ch-b-row ${m.mine ? "mine" : ""} ${grouped ? "grouped" : ""}`}>
      <div className={`ch-b ${m.deleted ? "deleted" : ""} ${m.failed ? "failed" : ""} ${m.mentions.includes(meId || "") ? "mention" : ""}`}>
        {group && !m.mine && !grouped && <div className="ch-b-who">{m.sender?.name}</div>}
        {m.forwarded && !m.deleted && <div className="ch-b-fwd"><ShareAltOutlined /> Forwarded</div>}
        {m.replyTo && <div className="ch-b-quote"><b>{m.replyTo.senderName}</b><span>{m.replyTo.text}</span></div>}
        {m.deleted ? <i>This message was deleted</i> : <>
          {m.file && (m.file.voice ? <VoiceNote m={m} /> : m.file.image ? <ChatImage m={m} /> : <FileCard m={m} />)}
          {m.body && <div className="ch-b-text">{body}</div>}
        </>}
        <span className="ch-b-meta">{m.starred && <StarFilled className="ch-star" />}{m.editedAt && !m.deleted && "edited · "}{dayjs(m.at).format("h:mm A")}
          {m.mine && !m.deleted && (m.failed ? <span className="fail"> · not sent</span> : m.pending ? <span className="tick">🕓</span> : <span className={`tick ${seen ? "seen" : ""}`}>{seen ? "✓✓" : "✓"}</span>)}</span>
        {m.reactions.length > 0 && <div className="ch-b-reacts">{m.reactions.map(r => <Tooltip key={r.emoji} title={r.names.join(", ")}>
          <button className={r.mine ? "mine" : ""} onClick={() => onReact(m, r.emoji)}>{r.emoji}{r.count > 1 && <small>{r.count}</small>}</button></Tooltip>)}</div>}
      </div>
      {!m.deleted && !m.pending && <div className="ch-b-tools">
        <Popover trigger="click" placement="top" content={<div className="ch-emoji">{EMOJI.map(e => <button key={e} onClick={() => onReact(m, e)}>{e}</button>)}</div>}>
          <Button size="small" type="text" icon={<SmileOutlined />} aria-label="React" /></Popover>
        <Dropdown trigger={["click"]} menu={{ items, onClick: ({ key }) => onAct(m, key) }}><Button size="small" type="text" icon={<MoreOutlined />} aria-label="Message actions" /></Dropdown>
      </div>}
    </div>
  );
}

function useBlob(url?: string) {
  const [src, setSrc] = useState<string>();
  useEffect(() => { if (!url) return; let u = ""; api<Blob>(url, { responseType: "blob" }).then(b => { u = URL.createObjectURL(b); setSrc(u); }).catch(() => {}); return () => { if (u) URL.revokeObjectURL(u); }; }, [url]);
  return src;
}

function ChatImage({ m }: { m: Msg }) {
  const src = useBlob(m.file?.url ? `${m.file.url}?inline=1` : undefined);
  return <div className="ch-img">{src ? <Image src={src} alt={m.file?.name} /> : <Spin size="small" />}</div>;
}

function VoiceNote({ m }: { m: Msg }) {
  const { message: toast } = App.useApp();
  const audio = useRef<HTMLAudioElement | null>(null), url = useRef("");
  const [playing, setPlaying] = useState(false), [at, setAt] = useState(0), [loading, setLoading] = useState(false);
  const total = m.file?.duration || 0;
  useEffect(() => () => { audio.current?.pause(); if (url.current) URL.revokeObjectURL(url.current); }, []);
  const toggle = async () => {
    if (!m.file?.url) return;
    if (!audio.current) {
      setLoading(true);
      try {
        url.current = URL.createObjectURL(await api<Blob>(`${m.file.url}?inline=1`, { responseType: "blob" }));
        const a = new Audio(url.current);
        a.ontimeupdate = () => setAt(a.currentTime);
        a.onended = () => { setPlaying(false); setAt(0); };
        a.onpause = () => setPlaying(false); a.onplay = () => setPlaying(true);
        audio.current = a;
      } catch (e) { toast.error(errorText(e)); return; } finally { setLoading(false); }
    }
    const a = audio.current;
    if (a.paused) { document.querySelectorAll("audio").forEach(x => x !== a && x.pause()); a.play().catch(() => toast.error("Could not play this voice message")); } else a.pause();
  };
  const seek = (e: React.MouseEvent<HTMLDivElement>) => {
    const a = audio.current; if (!a || !total) return;
    const r = e.currentTarget.getBoundingClientRect(); a.currentTime = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * total;
  };
  const pct = total ? Math.min(100, (at / total) * 100) : 0;
  return <div className="ch-voice">
    <Button shape="circle" type="primary" loading={loading} disabled={!m.file?.url} icon={playing ? <PauseOutlined /> : <CaretRightFilled />} onClick={toggle} aria-label={playing ? "Pause" : "Play voice message"} />
    <div className="ch-voice-bar" onClick={seek}><span style={{ width: `${pct}%` }} /><i style={{ left: `${pct}%` }} /></div>
    <small>{m.file?.url ? clock(playing || at ? at : total) : "Sending…"}</small>
  </div>;
}

function FileCard({ m, sub }: { m: Msg; sub?: string }) {
  const { message: toast } = App.useApp();
  const download = async () => {
    if (!m.file?.url) return;
    try { const b = await api<Blob>(m.file.url, { responseType: "blob" }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = m.file.name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); }
    catch (e) { toast.error(errorText(e)); }
  };
  return <button className="ch-file" onClick={download} disabled={!m.file?.url}><FileOutlined /><span><b>{m.file?.name}</b><small>{sub ? `${sub} · ` : ""}{m.file ? size(m.file.size) : ""}{m.file?.url ? " · Download" : " · Sending…"}</small></span></button>;
}

function PeoplePicker({ value, onChange, multiple, exclude = [] }: { value: string[]; onChange: (v: string[], people: Person[]) => void; multiple?: boolean; exclude?: string[] }) {
  const [q, setQ] = useState(""), [rows, setRows] = useState<Person[]>([]), [busy, setBusy] = useState(false);
  useEffect(() => { setBusy(true); const t = setTimeout(() => api<{ items: Person[] }>(`/chat/people?q=${encodeURIComponent(q)}`).then(d => setRows(d.items)).finally(() => setBusy(false)), 250); return () => clearTimeout(t); }, [q]);
  const list = rows.filter(p => !exclude.includes(p.id));
  const toggle = (p: Person) => { const has = value.includes(p.id); const v = multiple ? (has ? value.filter(x => x !== p.id) : [...value, p.id]) : [p.id]; onChange(v, rows.filter(r => v.includes(r.id))); };
  return <div className="ch-pick">
    <Input autoFocus allowClear prefix={<SearchOutlined />} placeholder="Search name, job title or email" value={q} onChange={e => setQ(e.target.value)} />
    <div className="ch-pick-rows">
      {busy && !rows.length && <Spin style={{ margin: 20 }} />}
      {!busy && !list.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Nobody found" />}
      {list.map(p => <button key={p.id} className={`ch-pick-row ${value.includes(p.id) ? "on" : ""}`} onClick={() => toggle(p)}>
        <span className="ch-av"><UserAvatar id={p.id} name={p.name} hasAvatar={p.hasAvatar} version={p.version} size={36} />{p.online && <i className="on" />}</span>
        <span className="who"><b>{p.name}</b><small>{p.jobTitle || (p.online ? "online" : "")}</small></span>
        {multiple && <span className="tickbox">{value.includes(p.id) && <CheckOutlined />}</span>}
      </button>)}
    </div>
  </div>;
}

function NewChat({ open, onClose, onOpened }: { open: boolean; onClose: () => void; onOpened: (c: Conv) => void }) {
  const { message: toast } = App.useApp();
  const [mode, setMode] = useState<"direct" | "group" | "project">("direct");
  const { entities } = useCtx();
  const [pid, setPid] = useState<string>();
  const projects = entities.flatMap(e => e.projects.map(p => ({ value: p.id, label: `${p.code} · ${p.name}`, entity: e.code })));
  const team = async () => { setBusy(true); try { const c = await api<Conv & { added: number }>("/chat/project-group", { method: "POST", body: { projectId: pid } }); if (c.added) toast.success(`${c.added} people added from project access`); onOpened(c); } catch (e) { toast.error(errorText(e)); } finally { setBusy(false); } };
  const [ids, setIds] = useState<string[]>([]), [title, setTitle] = useState(""), [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setMode("direct"); setIds([]); setTitle(""); } }, [open]);
  const start = async (v: string[]) => {
    if (mode === "direct") { setBusy(true); try { onOpened(await api<Conv>("/chat/conversations", { method: "POST", body: { kind: "direct", userId: v[0] } })); } catch (e) { toast.error(errorText(e)); } finally { setBusy(false); } }
  };
  const make = async () => { setBusy(true); try { onOpened(await api<Conv>("/chat/conversations", { method: "POST", body: { kind: "group", title, memberIds: ids } })); } catch (e) { toast.error(errorText(e)); } finally { setBusy(false); } };
  return <Modal open={open} onCancel={onClose} title="New chat" width={460} destroyOnHidden
    footer={mode === "group" ? <Button type="primary" loading={busy} disabled={!title.trim() || !ids.length} onClick={make}>Create group · {ids.length + 1} people</Button>
      : mode === "project" ? <Button type="primary" loading={busy} disabled={!pid} onClick={team}>Open project group</Button> : null}>
    <Segmented block value={mode} onChange={v => { setMode(v as any); setIds([]); }} options={[{ label: "Person", value: "direct" }, { label: <><UsergroupAddOutlined /> Group</>, value: "group" },
      { label: <><ApartmentOutlined /> Project team</>, value: "project" }]} style={{ marginBottom: 12 }} />
    {mode === "project" ? <>
      <Select showSearch optionFilterProp="label" placeholder="Choose project" style={{ width: "100%" }} value={pid} onChange={setPid} options={projects} />
      <p className="ch-hint">Everyone with access to this project joins. Opening it again adds people given access later.</p>
    </> : <>
    {mode === "group" && <Input placeholder="Group name, e.g. SKY bridge site team" maxLength={80} value={title} onChange={e => setTitle(e.target.value)} style={{ marginBottom: 10 }} />}
    <Spin spinning={busy}><PeoplePicker multiple={mode === "group"} value={ids} onChange={(v) => { setIds(v); if (mode === "direct" && v[0]) start(v); }} /></Spin>
    </>}
  </Modal>;
}

function Info({ open, conv, onClose, onChanged, onLeft, confirm }: { open: boolean; conv: Conv; onClose: () => void; onChanged: (c: Conv) => void; onLeft: () => void; confirm: any }) {
  const { message: toast } = App.useApp();
  const [adding, setAdding] = useState<string[]>([]), [title, setTitle] = useState(conv.title), [showAdd, setShowAdd] = useState(false);
  useEffect(() => { setTitle(conv.title); setShowAdd(false); setAdding([]); }, [conv.id, open]);
  const run = async (fn: () => Promise<any>, done?: string) => { try { const r = await fn(); if (r?.id) onChanged(r); if (done) toast.success(done); return r; } catch (e) { toast.error(errorText(e)); } };
  const patch = (body: any, done?: string) => run(() => api<Conv>(`/chat/conversations/${conv.id}`, { method: "PATCH", body }), done);
  const member = (uid: string, action: string) => run(() => api<Conv>(`/chat/conversations/${conv.id}/members/${uid}`, { method: "POST", body: { action } }));
  return <Drawer open={open} onClose={onClose} title={conv.kind === "group" ? "Group info" : "Contact info"} width={380}>
    <div className="ch-info-top"><Avatar c={conv} size={72} />
      {conv.kind === "group" && conv.canManage
        ? <Input value={title} maxLength={80} onChange={e => setTitle(e.target.value)} onBlur={() => title.trim() && title.trim() !== conv.title && patch({ title }, "Group renamed")} onPressEnter={e => (e.target as HTMLInputElement).blur()} />
        : <h3>{conv.title}</h3>}
      <small>{conv.kind === "group" ? `${conv.memberCount} members` : conv.person?.jobTitle}</small>
    </div>
    <div className="ch-info-acts">
      <Button icon={<PushpinOutlined />} onClick={() => patch({ pinned: !conv.pinned }, conv.pinned ? "Unpinned" : "Pinned to top")}>{conv.pinned ? "Unpin" : "Pin"}</Button>
      <Button icon={<SoundOutlined />} onClick={() => patch({ muted: !conv.muted }, conv.muted ? "Notifications on" : "Muted")}>{conv.muted ? "Unmute" : "Mute"}</Button>
    </div>
    {conv.kind === "group" && conv.canManage && <div className="ch-info-row"><span><NotificationOutlined /> Only admins can send messages</span>
      <Switch size="small" checked={!!conv.announce} onChange={v => patch({ announce: v }, v ? "Announcement group" : "Everyone can post")} /></div>}
    <ChatFiles convId={conv.id} open={open} />
    {conv.kind === "group" && <>
      <div className="ch-sec">Members · {conv.members?.length}{conv.canManage && <Button size="small" type="link" icon={<UsergroupAddOutlined />} onClick={() => setShowAdd(s => !s)}>Add</Button>}</div>
      {showAdd && <div style={{ marginBottom: 12 }}><PeoplePicker multiple value={adding} exclude={(conv.members || []).map(m => m.id)} onChange={setAdding} />
        <Button type="primary" block disabled={!adding.length} style={{ marginTop: 8 }} onClick={async () => { const r = await run(() => api<Conv>(`/chat/conversations/${conv.id}/members`, { method: "POST", body: { userIds: adding } }), "Added"); if (r) { setShowAdd(false); setAdding([]); } }}>Add {adding.length || ""}</Button></div>}
      {(conv.members || []).map(m => <div key={m.id} className="ch-member">
        <span className="ch-av"><UserAvatar id={m.id} name={m.name} hasAvatar={m.hasAvatar} version={m.version} size={34} />{m.online && <i className="on" />}</span>
        <span className="who"><b>{m.self ? "You" : m.name}</b><small>{m.jobTitle}</small></span>
        {m.role === "admin" && <span className="ch-admin">Admin</span>}
        {conv.canManage && !m.self && <Dropdown trigger={["click"]} menu={{ items: [m.role === "admin" ? { key: "remove_admin", label: "Remove as admin" } : { key: "make_admin", label: "Make admin" }, { key: "remove", label: "Remove from group", danger: true }],
          onClick: ({ key }) => member(m.id, key) }}><Button size="small" type="text" icon={<MoreOutlined />} /></Dropdown>}
      </div>)}
      <Button danger block style={{ marginTop: 16 }} onClick={() => confirm({ title: `Leave “${conv.title}”?`, content: "You will stop getting its messages.", okText: "Leave", okButtonProps: { danger: true },
        onOk: async () => { const r = await run(() => api(`/chat/conversations/${conv.id}/leave`, { method: "POST" })); if (r) onLeft(); } })}>Leave group</Button>
    </>}
  </Drawer>;
}

function ChatFiles({ convId, open }: { convId: string; open: boolean }) {
  const [rows, setRows] = useState<any[] | null>(null);
  useEffect(() => { if (open) api<{ items: any[] }>(`/chat/conversations/${convId}/files`).then(d => setRows(d.items)).catch(() => setRows([])); }, [convId, open]);
  if (!rows?.length) return null;
  return <>
    <div className="ch-sec">Media & files · {rows.length}</div>
    <div className="ch-files">{rows.slice(0, 30).map(f => <FileCard key={f.id} m={{ file: f } as Msg} sub={`${f.senderName} · ${when(f.at)}`} />)}</div>
  </>;
}

function Forward({ msg, convs, onClose, onDone }: { msg: Msg | null; convs: Conv[]; onClose: () => void; onDone: (m: Msg[]) => void }) {
  const { message: toast } = App.useApp();
  const [ids, setIds] = useState<string[]>([]), [q, setQ] = useState(""), [busy, setBusy] = useState(false);
  useEffect(() => { setIds([]); setQ(""); }, [msg?.id]);
  const list = convs.filter(c => !q.trim() || c.title.toLowerCase().includes(q.trim().toLowerCase()));
  const go = async () => { if (!msg) return; setBusy(true);
    try { const d = await api<{ items: Msg[] }>(`/chat/messages/${msg.id}/forward`, { method: "POST", body: { conversationIds: ids } }); toast.success(`Forwarded to ${ids.length} chat${ids.length > 1 ? "s" : ""}`); onDone(d.items); }
    catch (e) { toast.error(errorText(e)); } finally { setBusy(false); } };
  return <Modal open={!!msg} onCancel={onClose} title="Forward to" width={420} destroyOnHidden
    footer={<Button type="primary" icon={<ShareAltOutlined />} loading={busy} disabled={!ids.length} onClick={go}>Forward{ids.length ? ` · ${ids.length}` : ""}</Button>}>
    <Input allowClear prefix={<SearchOutlined />} placeholder="Search chats" value={q} onChange={e => setQ(e.target.value)} style={{ marginBottom: 8 }} />
    <div className="ch-pick-rows">{list.map(c => { const on = ids.includes(c.id); return (
      <button key={c.id} className={`ch-pick-row ${on ? "on" : ""}`} onClick={() => setIds(v => on ? v.filter(x => x !== c.id) : v.length >= 10 ? v : [...v, c.id])}>
        <Avatar c={c} size={36} /><span className="who"><b>{c.title}</b><small>{c.kind === "group" ? `${c.memberCount} members` : c.person?.jobTitle}</small></span>
        <span className="tickbox">{on && <CheckOutlined />}</span>
      </button>); })}</div>
  </Modal>;
}

function Starred({ open, onClose, onOpen }: { open: boolean; onClose: () => void; onOpen: (convId: string) => void }) {
  const [rows, setRows] = useState<any[] | null>(null);
  useEffect(() => { if (open) { setRows(null); api<{ items: any[] }>("/chat/starred").then(d => setRows(d.items)).catch(() => setRows([])); } }, [open]);
  return <Drawer open={open} onClose={onClose} title="Starred messages" width={380}>
    {!rows && <Spin />}
    {rows && !rows.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Star a message to find it here" />}
    {rows?.map(m => <button key={m.id} className="ch-row ch-row--msg" onClick={() => onOpen(m.conversationId)}>
      <span className="ch-row-main"><span className="ch-row-top"><b>{m.conversationTitle}</b><small>{when(m.at)}</small></span>
        <span className="ch-row-bot"><span className="txt">{m.mine ? "You" : m.sender?.name?.split(" ")[0]}: {m.body || m.file?.name}</span></span></span>
    </button>)}
  </Drawer>;
}

function ChatSettings({ open, onClose, wall, onWall }: { open: boolean; onClose: () => void; wall: string | null; onWall: (v: string | null) => void }) {
  const { me } = useCtx();
  const { message: toast } = App.useApp();
  const fileIn = useRef<HTMLInputElement>(null);
  const cur = wall || "bridge";
  return <Drawer open={open} onClose={onClose} title="Chat settings" width={380}>
    {me && <><div className="ch-sec">Profile photo</div>
      <div className="ch-set-me"><UserAvatar id={me.id} name={me.name} hasAvatar={me.has_avatar} version={me.version} size={56} />
        <span><b>{me.name}</b><ProfilePhotoActions user={me as any} /></span></div></>}
    <div className="ch-sec">Wallpaper</div>
    <div className="ch-walls">
      {WALLS.map(w => <button key={w.key} className={`ch-wall ${cur === w.key ? "on" : ""}`} onClick={() => onWall(w.key === "bridge" ? null : w.key)}>
        <span className={`sw sw-${w.key}`} style={w.key === "bridge" ? undefined : w.css} /><small>{w.label}</small></button>)}
      <button className={`ch-wall ${cur.startsWith("data:") ? "on" : ""}`} onClick={() => fileIn.current?.click()}>
        <span className="sw" style={cur.startsWith("data:") ? { background: `url("${cur}") center / cover` } : undefined}>{!cur.startsWith("data:") && <PaperClipOutlined />}</span><small>My photo</small></button>
    </div>
    <input ref={fileIn} type="file" hidden accept="image/jpeg,image/png,image/webp" onChange={async e => { const f = e.target.files?.[0]; e.target.value = "";
      if (!f) return; if (f.size > 10 * 1048576) { toast.error("Choose a photo up to 10 MB"); return; }
      try { onWall(await shrink(f)); } catch { toast.error("Could not use this photo"); } }} />
    <div className="ch-sec"><span><LockOutlined /> Privacy</span></div>
    <ul className="ch-secure">
      <li>Only people in a chat can read it or open its files; vendors, clients and labour logins have no chat.</li>
      <li>A person added to a group does not see older messages; a person removed loses access at once.</li>
      <li>Everything travels over HTTPS; files open only after sign-in and are never public links.</li>
      <li>"Delete for everyone" removes the message and file for all members.</li>
    </ul>
  </Drawer>;
}
