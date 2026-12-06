import { Fragment, useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Input, Tooltip } from "antd";
import { CloseOutlined, DeleteOutlined, MessageOutlined, RobotOutlined, SendOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, errorText } from "../lib/api";
import { useCtx } from "../lib/context";

type Msg = { role: "user" | "assistant"; content: string };
const KEY = "bs.chat";
function readHistory(key: string): Msg[] {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(key) || "[]");
    return Array.isArray(value) ? value.filter((m): m is Msg =>
      m && (m.role === "user" || m.role === "assistant") && typeof m.content === "string"
    ).slice(-40) : [];
  } catch { return []; }
}
const SUGGESTIONS = ["What is waiting for my approval?", "Material request kaise banate hain?", "Show my latest material requests",
  "Which modules are live?"];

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
  const [open, setOpen] = useState(false);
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
    if (authOnly) {
      // Local guidance only: no account lookup, ERP tools, provider call or saved transcript.
      setMsgs([...msgs, { role: "user", content }, { role: "assistant", content: authHelp(content) }]);
      setText("");
      return;
    }
    const next = [...msgs, { role: "user" as const, content }];
    setMsgs(next); setText(""); setBusy(true);
    try {
      const where = [entity?.code, project && `${project.code} ${project.name}`, site?.name].filter(Boolean).join(" / ");
      const r = await api<{ reply: string }>("/assistant/chat", { method: "POST", body: { messages: next.slice(-20), where } });
      setMsgs([...next, { role: "assistant", content: r.reply }]);
    } catch (e) {
      setMsgs([...next, { role: "assistant", content: `Sorry — ${errorText(e)}` }]);
    } finally { setBusy(false); }
  };
  const go = (href: string) => { nav(href); if (window.innerWidth < 768) setOpen(false); };

  return (
    <div className="assistant-host" style={{ "--assistant-bottom": `${bottom}px` } as CSSProperties}>
      {open && (
        <section className={`bot ${msgs.length === 0 ? "bot-idle" : "bot-active"}`} role="dialog" aria-label="Ask Span">
          <header>
            <span className="av"><RobotOutlined /></span>
            <div className="t"><b>Ask Span</b>
              <small><i className={status.data?.ai ? "on" : ""} />{authOnly ? "Sign-in & account help" : status.data?.ai ? "AI · Your ERP assistant" : "BridgeLink help guide"}</small>
            </div>
            {msgs.length > 0 && <Tooltip title="Clear chat"><button aria-label="Clear chat" disabled={busy} onClick={() => setMsgs([])}><DeleteOutlined /></button></Tooltip>}
            <Tooltip title="Close"><button aria-label="Close assistant" onClick={() => setOpen(false)}><CloseOutlined /></button></Tooltip>
          </header>
          <div className="bot-body">
            {msgs.length === 0 && (
              <div className="bot-hello">
                
                <b>Namaste {me?.name?.split(" ")[0] ?? ""} 👋</b>
                <p>{authOnly ? "Need help signing in? I can guide you through OTP and password reset." : "How can I help? Ask in English, Hindi or Hinglish."}</p>
                <div className="sugg">{(authOnly ? AUTH_SUGGESTIONS : SUGGESTIONS).map((s) => <button key={s} onClick={() => send(s)}>{authOnly ? s : ["Pending approvals", "Create a request", "My requests", "Live modules"][SUGGESTIONS.indexOf(s)]}</button>)}</div>
              </div>
            )}
            {msgs.map((m, i) => (
              <Fragment key={i}>
                <div className={`bubble ${m.role}`}>{m.role === "assistant" ? <Md text={m.content} onLink={go} /> : m.content}</div>
              </Fragment>
            ))}
            {busy && <div className="bubble assistant typing"><span /><span /><span /></div>}
            <div ref={end} />
          </div>
          <form className="bot-input" onSubmit={(e) => { e.preventDefault(); send(text); }}>
            <Input.TextArea value={text} onChange={(e) => setText(e.target.value)} autoSize={{ minRows: 1, maxRows: 4 }} maxLength={2000}
              placeholder={authOnly ? "Ask about sign-in or OTP…" : "Ask anything…"} onPressEnter={(e) => { if (!e.shiftKey) { e.preventDefault(); send(text); } }} autoFocus />
            <button type="submit" disabled={!text.trim() || busy} aria-label="Send"><SendOutlined /></button>
          </form>
        </section>
      )}
      <Tooltip title={open ? "" : "Ask Span"} placement="left">
        <button className={`bot-fab ${open ? "open" : ""}`} onClick={() => setOpen((o) => !o)} aria-label="Open assistant">
          {open ? <CloseOutlined /> : <MessageOutlined />}
        </button>
      </Tooltip>
    </div>
  );
}
