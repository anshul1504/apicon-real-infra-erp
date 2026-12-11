import { Fragment, useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Input, Tooltip } from "antd";
import { AuditOutlined, BulbOutlined, CheckOutlined, CloseOutlined, CopyOutlined, DeleteOutlined, ExpandAltOutlined, FileSearchOutlined, MessageOutlined, PlusCircleOutlined, RobotOutlined, SendOutlined, ShrinkOutlined, ThunderboltOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, errorText } from "../lib/api";
import { useCtx } from "../lib/context";

type Opt = { label: string; next?: string; go?: string; ask?: string; event?: string; mod?: string };
type Msg = { role: "user" | "assistant"; content: string; at?: number; options?: Opt[] };

/** Guided chat flow: button menus that open screens, ask Span or search records. Options are filtered by the user's modules. */
const FLOW: Record<string, { text: string; options: Opt[] }> = {
  menu: { text: "What would you like to do?", options: [
    { label: "Approvals", next: "approvals" }, { label: "Create something", next: "create" }, { label: "Find a record", next: "find" },
    { label: "Reports & dashboards", next: "reports" }, { label: "How do I…", next: "howto" }, { label: "Report an issue to IT", event: "bs:report-issue" }, { label: "Notification settings", go: "/me/notifications" }] },
  approvals: { text: "Approvals:", options: [
    { label: "What is waiting on me?", ask: "What is waiting for my approval?" }, { label: "Open approvals inbox", go: "/inbox" },
    { label: "Notifications", go: "/notifications" }, { label: "Change reminder timing", go: "/me/notifications" }] },
  create: { text: "What do you want to create?", options: [
    { label: "Material request", go: "/procurement/material-requests/new", mod: "procurement" }, { label: "Indent", go: "/procurement/indents/new", mod: "procurement" },
    { label: "Goods receipt (GRN)", go: "/procurement/grn/new", mod: "procurement" }, { label: "Daily progress report", go: "/projects/dpr/new", mod: "projects" },
    { label: "Snag", go: "/quality/snags/new", mod: "quality" }, { label: "Inspection checklist", go: "/quality/checklists/new", mod: "quality" },
    { label: "Measurement", go: "/contracts/measurements/new", mod: "contracts" }, { label: "RA bill", go: "/sales/running-bills/new", mod: "sales" },
    { label: "Journal voucher", go: "/accounts/journals/new", mod: "accounts" }, { label: "Vendor payment", go: "/accounts/vendor-payments/new", mod: "accounts" },
    { label: "Labour attendance", go: "/labour/attendance/new", mod: "labour" }, { label: "Machine log", go: "/plant/fuel/new", mod: "plant" }, { label: "Diesel issue", go: "/plant/fuel-issue/new", mod: "plant" },
    { label: "Leave request", go: "/hr/leaves/new", mod: "hr" }, { label: "Expense claim", go: "/hr/claims/new", mod: "hr" }, { label: "IT ticket", event: "bs:report-issue" }] },
  find: { text: "Type a document number, name or code (e.g. MR/APC/2026-27/00004, a vendor or an employee).", options: [] },
  reports: { text: "Reports:", options: [
    { label: "My dashboard", go: "/dashboard" }, { label: "Report Center", go: "/reports/center" }, { label: "Procurement MIS", go: "/procurement/mis", mod: "procurement" },
    { label: "Projects MIS", go: "/projects/mis", mod: "projects" }, { label: "Sales MIS", go: "/sales/mis", mod: "sales" }, { label: "Trial balance", go: "/accounts/trial-balance", mod: "accounts" },
    { label: "HR MIS", go: "/hr/mis", mod: "hr" }, { label: "My exports", go: "/reports/exports" }] },
  howto: { text: "Pick a topic:", options: [
    { label: "Raise and track a material request", ask: "Material request kaise banate hain aur track kaise karte hain?", mod: "procurement" },
    { label: "File today's DPR", ask: "How do I file a daily progress report (DPR)?", mod: "projects" },
    { label: "Close a snag", ask: "How do I close a snag with evidence?", mod: "quality" },
    { label: "RA bill → certificate → receipt", ask: "Explain the RA bill → client certificate → receipt flow", mod: "sales" },
    { label: "Vendor payment & bank reco", ask: "How do vendor payments, release and bank reconciliation work?", mod: "accounts" },
    { label: "Labour attendance & wages", ask: "How do labour attendance and wage runs work?", mod: "labour" },
    { label: "Machine log & diesel", ask: "How do I record a machine daily log and diesel issue?", mod: "plant" },
    { label: "Apply for leave", ask: "Leave kaise apply karte hain?", mod: "hr" },
    { label: "Which modules can I use?", ask: "Which modules are live for my role?" }] },
};
const KEY = "bs.chat";
function readHistory(key: string): Msg[] {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(key) || "[]");
    return Array.isArray(value) ? value.filter((m): m is Msg =>
      m && (m.role === "user" || m.role === "assistant") && typeof m.content === "string"
    ).slice(-40) : [];
  } catch { return []; }
}
/** Starter cards: shown by the role's modules so a storekeeper and an accountant see different, relevant starters. */
const STARTERS: { mod?: string; icon: ReactNode; title: string; q: string }[] = [
  { icon: <AuditOutlined />, title: "What is waiting on me?", q: "What is waiting for my approval?" },
  { mod: "procurement", icon: <PlusCircleOutlined />, title: "Raise a material request", q: "Material request kaise banate hain?" },
  { mod: "procurement", icon: <FileSearchOutlined />, title: "My latest material requests", q: "Show my latest material requests" },
  { mod: "projects", icon: <ThunderboltOutlined />, title: "How do I file today's DPR?", q: "How do I file a daily progress report (DPR)?" },
  { mod: "quality", icon: <FileSearchOutlined />, title: "Open snags on my project", q: "Show open snags on my project" },
  { mod: "sales", icon: <FileSearchOutlined />, title: "RA bill to certificate flow", q: "Explain the RA bill → client certificate → receipt flow" },
  { mod: "accounts", icon: <BulbOutlined />, title: "How do vendor payments work?", q: "How do vendor payments, release and bank reconciliation work?" },
  { mod: "hr", icon: <PlusCircleOutlined />, title: "Apply for leave", q: "Leave kaise apply karte hain?" },
  { mod: "labour", icon: <BulbOutlined />, title: "Labour attendance & wages", q: "How do labour attendance and wage runs work?" },
  { mod: "plant", icon: <BulbOutlined />, title: "Machine log & diesel", q: "How do I record a machine daily log and diesel issue?" },
  { icon: <BulbOutlined />, title: "Which modules can I use?", q: "Which modules are live for my role?" },
];
const FOLLOW = ["Show me step by step", "Where is this screen?", "Hindi mein samjhao"];

const AUTH_SUGGESTIONS = ["How do I sign in?", "OTP not received", "Forgot password", "Code expired or invalid"];
function authHelp(question: string): string {
  const q = question.toLowerCase();
  if (/forgot|reset|password bhool/.test(q)) return "Open [Forgot password](/forgot-password), enter your registered work email and request a reset code. Enter the latest code and your new password on the reset screen. Never share your password or OTP here.";
  if (/expired|invalid|wrong|expire/.test(q)) return "Use the latest 6-digit code from your email. Check the expiry timer on the verification screen. If it expired, use Resend code when available; older codes may no longer work. If the session ended or is locked, return to [Sign in](/login) and start again.";
  if (/otp|code|email|mail|nahi|nhi/.test(q)) return "Check your work inbox and Spam/Junk folder, and confirm the email address on the sign-in screen. Wait for the resend countdown, then choose Resend code. Use only the latest email. If delivery still fails, contact your company administrator. Do not paste your OTP here.";
  if (/sign.?in|log.?in|login|password|device/.test(q)) return "On [Sign in](/login), enter your registered work email, then your password. You can also choose Sign in with email code. Correct email and password sign you in directly. If you choose email-code sign-in, enter the code only on the verification screen.";
  return "I can help with sign-in, email OTP, expired codes and password reset on this page. For ERP records or approvals, sign in first. Please do not share passwords or verification codes in chat.";
}

/** Tiny, safe markdown: paragraphs, bullet/numbered lists, **bold**, *italic*, `code`, [label](/app/path). */
function Md({ text, onLink }: { text: string; onLink: (href: string) => void }) {
  const inline = (s: string, k: string): ReactNode[] => {
    const out: ReactNode[] = [];
    const re = /\[([^\]]+)\]\(([^)\s]+)\)|\*\*([^*]+)\*\*|\*([^*]+)\*|_([^_]+)_|`([^`]+)`/g;
    let last = 0, m: RegExpExecArray | null, i = 0;
    while ((m = re.exec(s))) {
      if (m.index > last) out.push(s.slice(last, m.index));
      const key = `${k}-${i++}`;
      if (m[1]) {
        const href = m[2];
        out.push(href.startsWith("/") && !href.startsWith("//")
          ? <a key={key} href={href} onClick={(e) => { e.preventDefault(); onLink(href); }}>{m[1]}</a>
          : /^https?:\/\//i.test(href) ? <a key={key} href={href} target="_blank" rel="noreferrer">{m[1]}</a> : <span key={key}>{m[1]}</span>);
      } else if (m[3]) out.push(<b key={key}>{m[3]}</b>);
      else if (m[4] || m[5]) out.push(<i key={key}>{m[4] || m[5]}</i>);
      else if (m[6]) out.push(<code key={key}>{m[6]}</code>);
      last = re.lastIndex;
    }
    if (last < s.length) out.push(s.slice(last));
    return out;
  };
  const blocks: ReactNode[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;
  const flush = () => {
    if (!list) return;
    const L = list.ordered ? "ol" : "ul";
    blocks.push(<L key={`l${blocks.length}`}>{list.items.map((t, j) => <li key={j}>{inline(t, `li${blocks.length}-${j}`)}</li>)}</L>);
    list = null;
  };
  text.split("\n").forEach((line, n) => {
    const b = line.match(/^\s*[-*•]\s+(.*)/), o = line.match(/^\s*\d+[.)]\s+(.*)/);
    if (b || o) {
      const ordered = !!o;
      if (!list || list.ordered !== ordered) { flush(); list = { ordered, items: [] }; }
      list.items.push((b || o)![1]);
    } else {
      flush();
      if (line.trim()) blocks.push(<p key={`p${n}`}>{inline(line.replace(/^#+\s*/, ""), `p${n}`)}</p>);
    }
  });
  flush();
  return <>{blocks}</>;
}

export default function Assistant({ authOnly = false }: { authOnly?: boolean }) {
  const { me } = useCtx();
  useEffect(() => { try { sessionStorage.removeItem(KEY); } catch { /* Storage may be unavailable. */ } }, []);
  if (authOnly) return <UserAssistant key="auth-help" storageKey="bs.auth-help" authOnly />;
  return me ? <UserAssistant key={me.id} storageKey={`${KEY}.${me.id}`} /> : null;
}

function UserAssistant({ storageKey, authOnly = false }: { storageKey: string; authOnly?: boolean }) {
  const nav = useNavigate();
  const { me, entity, project, site } = useCtx();
  const [open, setOpen] = useState(false), [wide, setWide] = useState(() => localStorage.getItem("bs.botWide") === "1"), [copied, setCopied] = useState<number>();
  useEffect(() => { const f = () => setOpen(true); window.addEventListener("bs:assistant-open", f); return () => window.removeEventListener("bs:assistant-open", f); }, []);
  const [mode, setMode] = useState<"chat" | "find">("chat");
  const allowed = (o: Opt) => !o.mod || (me?.modules ?? []).includes(o.mod);
  const flow = (id: string, userLabel?: string) => {
    const node = FLOW[id];
    const opts = node.options.filter(allowed);
    setMode(id === "find" ? "find" : "chat");
    setMsgs(m => [...m, ...(userLabel ? [{ role: "user" as const, content: userLabel, at: Date.now() }] : []),
      { role: "assistant" as const, content: node.text, at: Date.now(), options: id === "menu" ? opts : [...opts, { label: "Main menu", next: "menu" }] }]);
  };
  const pick = (o: Opt) => {
    if (o.next) return flow(o.next, o.label);
    if (o.ask) return send(o.ask);
    if (o.event) { window.dispatchEvent(new Event(o.event)); return; }
    if (o.go) go(o.go);
  };
  const find = async (content: string) => {
    setMsgs(m => [...m, { role: "user", content, at: Date.now() }]); setText(""); setBusy(true);
    try {
      const r = await api<any>(`/search?${new URLSearchParams({ q: content, ...(entity ? { entity: entity.id } : {}) })}`);
      const items = (r.items ?? []).slice(0, 8);
      setMsgs(m => [...m, { role: "assistant", at: Date.now(), content: items.length ? `Found ${r.total} record${r.total === 1 ? "" : "s"}${r.total > 8 ? " — top 8" : ""}:` : `No record matches “${content}” in your access. Try another number or name.`,
        options: [...items.map((x: any) => ({ label: `${x.documentNo} · ${x.register}${x.status ? ` · ${x.status.replace(/_/g, " ")}` : ""}`, go: x.link })), { label: "Search again", next: "find" }, { label: "Main menu", next: "menu" }] }]);
    } catch (e) { setMsgs(m => [...m, { role: "assistant", content: `Search failed — ${errorText(e)}`, at: Date.now(), options: [{ label: "Main menu", next: "menu" }] }]); }
    finally { setBusy(false); setMode("chat"); }
  };
  const starters = STARTERS.filter(x => !x.mod || (me?.modules ?? []).includes(x.mod)).slice(0, 6);
  const copy = (t: string, i: number) => { navigator.clipboard?.writeText(t).then(() => { setCopied(i); setTimeout(() => setCopied(undefined), 1500); }).catch(() => undefined); };
  const time = (at?: number) => at ? new Date(at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }) : "";
  const [msgs, setMsgs] = useState<Msg[]>(() => authOnly ? [] : readHistory(storageKey));
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const status = useQuery({ queryKey: ["assistant-status"], queryFn: () => api<{ ai: boolean }>("/assistant/status"), enabled: !authOnly, staleTime: 300_000 });
  const [bottom, setBottom] = useState(24);
  useEffect(() => {
    const footer = document.querySelector(authOnly ? ".auth-foot" : ".app-foot");
    const update = () => {
      const rect = footer?.getBoundingClientRect();
      setBottom(rect && rect.top < window.innerHeight && rect.bottom > 0
        ? Math.max(24, window.innerHeight - rect.top + 16) : 24);
    };
    update();
    const observer = new ResizeObserver(update);
    if (footer) observer.observe(footer);
    window.addEventListener("resize", update);
    document.addEventListener("scroll", update, true);
    return () => { observer.disconnect(); window.removeEventListener("resize", update); document.removeEventListener("scroll", update, true); };
  }, [authOnly]);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => { try { if (!authOnly) sessionStorage.setItem(storageKey, JSON.stringify(msgs.slice(-40))); } catch { /* Chat still works without storage. */ } }, [msgs, storageKey, authOnly]);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, busy, open]);

  const send = async (q: string) => {
    const content = q.trim();
    if (!content || busy) return;
    if (!authOnly && mode === "find") return find(content);
    if (authOnly) {
      // Local guidance only: no account lookup, ERP tools, provider call or saved transcript.
      setMsgs([...msgs, { role: "user", content, at: Date.now() }, { role: "assistant", content: authHelp(content), at: Date.now() }]);
      setText("");
      return;
    }
    const next = [...msgs, { role: "user" as const, content, at: Date.now() }];
    setMsgs(next); setText(""); setBusy(true);
    try {
      const where = [entity?.code, project && `${project.code} ${project.name}`, site?.name].filter(Boolean).join(" / ");
      const r = await api<{ reply: string }>("/assistant/chat", { method: "POST", body: { messages: next.slice(-20).filter(m => !m.options?.length || m.role === "user").map(({ role, content }) => ({ role, content })), where } });
      setMsgs([...next, { role: "assistant", content: r.reply, at: Date.now() }]);
    } catch (e) {
      setMsgs([...next, { role: "assistant", content: `Sorry — ${errorText(e)}`, at: Date.now() }]);
    } finally { setBusy(false); }
  };
  const go = (href: string) => { nav(href); if (window.innerWidth < 768) setOpen(false); };

  return (
    <div className="assistant-host" style={{ "--assistant-bottom": `${bottom}px` } as CSSProperties}>
      {open && (
        <section className={`bot ${wide ? "bot-wide" : ""} ${msgs.length === 0 ? "bot-idle" : "bot-active"}`} role="dialog" aria-label="Ask Span">
          <header>
            <span className="av"><RobotOutlined /></span>
            <div className="t"><b>Ask Span</b>
              <small><i className={status.data?.ai ? "on" : ""} />{authOnly ? "Sign-in & account help" : `${status.data?.ai ? "AI assistant" : "Help guide"}${project ? ` · ${project.code}` : ""}`}</small>
            </div>
            {!authOnly && <Tooltip title={wide ? "Smaller" : "Expand"}><button aria-label={wide ? "Smaller" : "Expand"} className="bot-hide-m" onClick={() => setWide(w => { localStorage.setItem("bs.botWide", w ? "0" : "1"); return !w; })}>{wide ? <ShrinkOutlined /> : <ExpandAltOutlined />}</button></Tooltip>}
            {msgs.length > 0 && <Tooltip title="New chat"><button aria-label="Clear chat" disabled={busy} onClick={() => setMsgs([])}><DeleteOutlined /></button></Tooltip>}
            <Tooltip title="Close"><button aria-label="Close assistant" onClick={() => setOpen(false)}><CloseOutlined /></button></Tooltip>
          </header>
          <div className="bot-body">
            {msgs.length === 0 && (
              <div className="bot-hello">
                <span className="bot-orb"><RobotOutlined /></span>
                <b>Namaste {me?.name?.split(" ")[0] ?? ""} 👋</b>
                <p>{authOnly ? "Need help signing in? I can guide you through OTP and password reset." : "Ask in English, Hindi or Hinglish."}</p>
                {authOnly ? <div className="sugg">{AUTH_SUGGESTIONS.map(s => <button key={s} onClick={() => send(s)}>{s}</button>)}</div>
                  : <div className="bot-cards">{starters.map(x => <button key={x.title} onClick={() => send(x.q)}><span>{x.icon}</span><b>{x.title}</b></button>)}</div>}
                {!authOnly && <button className="bot-menu-btn" onClick={() => flow("menu")}>Show menu</button>}
                {!authOnly && <small className="bot-note">Read-only · limited to your role’s data</small>}
              </div>
            )}
            {msgs.map((m, i) => (
              <Fragment key={i}>
                <div className={`bot-row ${m.role}`}>
                  {m.role === "assistant" && <span className="bot-mini"><RobotOutlined /></span>}
                  <div className={`bubble ${m.role}`}>{m.role === "assistant" ? <Md text={m.content} onLink={go} /> : m.content}
                    {m.options && m.options.length > 0 && <div className="bot-opts">{m.options.map(o => <button key={o.label} className={o.next === "menu" ? "ghost" : ""} disabled={busy || i !== msgs.length - 1 && !o.go} onClick={() => pick(o)}>{o.label}</button>)}</div>}
                    <div className="bubble-meta">{time(m.at)}{m.role === "assistant" && <button aria-label="Copy answer" onClick={() => copy(m.content, i)}>{copied === i ? <CheckOutlined /> : <CopyOutlined />}</button>}</div>
                  </div>
                </div>
              </Fragment>
            ))}
            {busy && <div className="bot-row assistant"><span className="bot-mini"><RobotOutlined /></span><div className="bubble assistant typing"><span /><span /><span /></div></div>}
            {!busy && !authOnly && msgs.length > 0 && msgs[msgs.length - 1].role === "assistant" && <div className="bot-follow">{(msgs[msgs.length - 1].options?.length ? [] : FOLLOW).map(f => <button key={f} onClick={() => send(f)}>{f}</button>)}<button onClick={() => flow("menu")}>Main menu</button></div>}
            <div ref={end} />
          </div>
          <form className="bot-input" onSubmit={(e) => { e.preventDefault(); send(text); }}>
            <Input.TextArea value={text} onChange={(e) => setText(e.target.value)} autoSize={{ minRows: 1, maxRows: 5 }} maxLength={2000}
              placeholder={authOnly ? "Ask about sign-in or OTP…" : mode === "find" ? "Document number, name or code…" : "Ask about a record, a process or a screen…"} onPressEnter={(e) => { if (!e.shiftKey) { e.preventDefault(); send(text); } }} autoFocus />
            <button type="submit" disabled={!text.trim() || busy} aria-label="Send"><SendOutlined /></button>
          </form>
          <div className="bot-hint">Enter to send · Shift + Enter for a new line</div>
        </section>
      )}
      <Tooltip title={open ? "" : "Ask Span"} placement="left">
        <button className={`bot-fab ${open ? "open" : ""}`} onClick={() => setOpen((o) => !o)} aria-label="Open assistant">
          {open ? <CloseOutlined /> : <><MessageOutlined /><span className="bot-fab-ring" /></>}
        </button>
      </Tooltip>
    </div>
  );
}
