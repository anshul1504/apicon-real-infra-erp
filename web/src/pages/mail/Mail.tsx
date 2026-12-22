import { useEffect, useMemo, useRef, useState } from "react";
import { App, Button, Checkbox, Dropdown, Empty, Form, Input, InputNumber, Modal, Segmented, Spin, Tooltip, Upload } from "antd";
import {
  ArrowLeftOutlined, DeleteOutlined, EditOutlined, ExclamationCircleOutlined, FolderOutlined, InboxOutlined, LeftOutlined, MailOutlined,
  MoreOutlined, PaperClipOutlined, ReloadOutlined, RightOutlined, RollbackOutlined, SearchOutlined, SendOutlined, SettingOutlined,
  StarFilled, StarOutlined, StopOutlined, ShareAltOutlined, FileTextOutlined, ContainerOutlined, CloseOutlined, PlusOutlined, PictureOutlined,
} from "@ant-design/icons";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { useDocumentTitle } from "../../lib/title";

type Addr = { name: string; email: string };
type Account = { id: string; provider: "apicon" | "gmail" | "other"; email: string; displayName: string; username: string; imapHost: string; imapPort: number;
  smtpHost: string; smtpPort: number; signature: string; isDefault: boolean; status: string; lastError: string; version: number };
type Folder = { path: string; name: string; role: string; unread: number | null; depth: number };
type Row = { uid: number; subject: string; from: Addr[]; to: Addr[]; date: string; seen: boolean; starred: boolean; answered: boolean; size: number; hasAttachments: boolean };
type Page = { items: Row[]; total: number; page: number; pages: number };
type Full = { uid: number; folder: string; subject: string; from: Addr[]; to: Addr[]; cc: Addr[]; replyTo: Addr[]; date: string; messageId: string; references: string;
  html: string; text: string; blockedImages: number; starred: boolean; attachments: { part: number; name: string; type: string; size: number }[] };
type Draft = { to: string; cc: string; bcc: string; subject: string; body: string; inReplyTo?: string; references?: string; replyUid?: number; replyFolder?: string;
  forwardUid?: number; forwardFolder?: string; forwardFiles?: string[] };

const ICON: Record<string, React.ReactNode> = { inbox: <InboxOutlined />, starred: <StarOutlined />, sent: <SendOutlined />, drafts: <FileTextOutlined />,
  archive: <ContainerOutlined />, all: <MailOutlined />, junk: <StopOutlined />, trash: <DeleteOutlined /> };
const who = (a?: Addr[]) => (a && a[0] ? a[0].name || a[0].email : "");
const full = (a?: Addr[]) => (a || []).map(x => (x.name ? `${x.name} <${x.email}>` : x.email)).join(", ");
const when = (t?: string) => { if (!t) return ""; const d = dayjs(t); return d.isSame(dayjs(), "day") ? d.format("h:mm A") : d.isSame(dayjs(), "year") ? d.format("DD MMM") : d.format("DD/MM/YY"); };
const size = (n: number) => n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
const initial = (s: string) => (s.trim()[0] || "?").toUpperCase();
const hue = (s: string) => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);

function Face({ a, s = 36 }: { a?: Addr; s?: number }) {
  const label = a?.name || a?.email || "?";
  return <span className="ml-face" style={{ width: s, height: s, background: `hsl(${hue(a?.email || label)} 45% 46%)` }}>{initial(label)}</span>;
}

/** Email inside BridgeLink: each person's own mailbox (Apicon webmail / Gmail / any IMAP server). Mail stays on the mail server. */
export default function Mail() {
  const { me } = useCtx();
  const qc = useQueryClient();
  const { message: toast, modal } = App.useApp();
  const [params, setParams] = useSearchParams();
  const accQ = useQuery({ queryKey: ["mail", "accounts"], queryFn: () => api<{ items: Account[]; presets: any[] }>("/mail/accounts") });
  const accounts = accQ.data?.items ?? [];
  const acc = accounts.find(a => a.id === params.get("a")) || accounts.find(a => a.isDefault) || accounts[0];
  const folder = params.get("f") || "INBOX";
  const uid = Number(params.get("m")) || 0;
  const page = Number(params.get("p")) || 1;
  const q = params.get("q") || "";
  const unreadOnly = params.get("u") === "1";
  const [search, setSearch] = useState(q);
  const [sel, setSel] = useState<number[]>([]);
  const [compose, setCompose] = useState<Draft | null>(null);
  const [settings, setSettings] = useState(false);
  const [adding, setAdding] = useState(false);
  const [images, setImages] = useState(false);

  const set = (ch: Record<string, string | number | null>, replace = false) => {
    const p = new URLSearchParams(params);
    Object.entries(ch).forEach(([k, v]) => (v === null || v === "" || v === 0 ? p.delete(k) : p.set(k, String(v))));
    setParams(p, { replace });
  };
  useEffect(() => { setSel([]); }, [folder, page, q, unreadOnly, acc?.id]);
  useEffect(() => { setImages(false); }, [uid]);
  useEffect(() => { setSearch(q); }, [q]);

  const base = acc ? `/mail/accounts/${acc.id}` : "";
  const foldersQ = useQuery({ queryKey: ["mail", acc?.id, "folders"], enabled: !!acc, queryFn: () => api<{ items: Folder[] }>(`${base}/folders`), staleTime: 30_000, retry: false });
  const listKey = ["mail", acc?.id, "list", folder, page, q, unreadOnly];
  const listQ = useQuery({ queryKey: listKey, enabled: !!acc, placeholderData: keepPreviousData, retry: false, refetchInterval: 120_000,
    queryFn: () => api<Page>(`${base}/messages?${new URLSearchParams({ folder, page: String(page), q, ...(unreadOnly ? { unread: "1" } : {}) })}`) });
  const msgQ = useQuery({ queryKey: ["mail", acc?.id, "msg", folder, uid, images], enabled: !!acc && !!uid, retry: false,
    queryFn: () => api<Full>(`${base}/message?${new URLSearchParams({ folder, uid: String(uid), ...(images ? { images: "1" } : {}) })}`) });
  const folders = foldersQ.data?.items ?? [];
  const cur = folders.find(f => f.path === folder);
  const inboxUnread = folders.find(f => f.role === "inbox")?.unread || 0;
  useDocumentTitle(inboxUnread ? `(${inboxUnread}) Mail` : "Mail");

  // opening a mail marks it read on the server: reflect that in the list and the counts without a reload
  useEffect(() => {
    if (!msgQ.data || !acc) return;
    qc.setQueryData<Page>(listKey, d => d && { ...d, items: d.items.map(r => (r.uid === uid ? { ...r, seen: true } : r)) });
    qc.invalidateQueries({ queryKey: ["mail", acc.id, "folders"] });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [msgQ.data?.uid]);

  const refresh = () => { qc.invalidateQueries({ queryKey: ["mail", acc?.id] }); };
  const act = async (action: string, uids: number[], target?: string) => {
    if (!uids.length || !acc) return;
    try {
      await api(`${base}/actions`, { method: "POST", body: { folder, uids, action, target } });
      if (["delete", "archive", "junk", "move"].includes(action)) {
        qc.setQueryData<Page>(listKey, d => d && { ...d, items: d.items.filter(r => !uids.includes(r.uid)), total: d.total - uids.length });
        if (uids.includes(uid)) set({ m: null });
        toast.success(action === "delete" ? (cur?.role === "trash" ? "Deleted for good" : "Moved to Trash") : action === "archive" ? "Archived" : action === "junk" ? "Marked as spam" : "Moved");
      } else {
        const patch = action === "read" ? { seen: true } : action === "unread" ? { seen: false } : action === "star" ? { starred: true } : { starred: false };
        qc.setQueryData<Page>(listKey, d => d && { ...d, items: d.items.map(r => (uids.includes(r.uid) ? { ...r, ...patch } : r)) });
        if (action === "unread" && uids.includes(uid)) set({ m: null });
      }
      setSel([]);
      qc.invalidateQueries({ queryKey: ["mail", acc.id, "folders"] });
      if (action !== "unread") qc.invalidateQueries({ queryKey: ["mail", acc.id, "list"], refetchType: "none" });
    } catch (e) { toast.error(errorText(e)); }
  };

  const reply = (m: Full, all: boolean) => {
    const mine = acc!.email.toLowerCase();
    const to = (m.replyTo.length ? m.replyTo : m.from);
    const cc = all ? [...m.to, ...m.cc].filter(x => x.email.toLowerCase() !== mine && !to.some(t => t.email === x.email)) : [];
    const quote = `\n\n${m.date ? `On ${dayjs(m.date).format("DD MMM YYYY, h:mm A")}, ` : ""}${full(m.from)} wrote:\n` + m.text.split("\n").map(l => `> ${l}`).join("\n");
    setCompose({ to: full(to), cc: full(cc), bcc: "", subject: /^re:/i.test(m.subject) ? m.subject : `Re: ${m.subject}`, body: quote,
      inReplyTo: m.messageId, references: m.references, replyUid: m.uid, replyFolder: m.folder });
  };
  const forward = (m: Full) => setCompose({ to: "", cc: "", bcc: "", subject: /^fwd?:/i.test(m.subject) ? m.subject : `Fwd: ${m.subject}`,
    body: `\n\n---------- Forwarded message ----------\nFrom: ${full(m.from)}${m.date ? `\nDate: ${dayjs(m.date).format("DD MMM YYYY, h:mm A")}` : ""}\nSubject: ${m.subject}\nTo: ${full(m.to)}\n\n${m.text}`,
    forwardUid: m.uid, forwardFolder: m.folder, forwardFiles: m.attachments.map(a => a.name) });

  if (accQ.isLoading) return <div className="ml-load"><Spin /></div>;
  if (!accounts.length) return <div className="ml-setup-wrap"><Connect presets={accQ.data?.presets ?? []} name={me?.name || ""} first onDone={a => { qc.invalidateQueries({ queryKey: ["mail"] }); set({ a: a.id }, true); }} /></div>;

  const items = listQ.data?.items ?? [];
  const allSel = items.length > 0 && sel.length === items.length;
  const err = (foldersQ.error || listQ.error) as any;
  const reading = !!uid;

  return (
    <div className={`ml ${reading ? "ml--reading" : ""}`}>
      <aside className="ml-side">
        <Button type="primary" size="large" icon={<EditOutlined />} className="ml-compose-btn" onClick={() => setCompose({ to: "", cc: "", bcc: "", subject: "", body: "" })}>Compose</Button>
        <nav className="ml-folders">
          {foldersQ.isLoading && <Spin size="small" style={{ margin: 16 }} />}
          {folders.map(f => (
            <button key={f.path} className={`ml-folder ${f.path === folder ? "on" : ""} ${f.unread ? "bold" : ""}`} style={{ paddingLeft: 14 + Math.min(f.depth, 3) * 12 }}
              onClick={() => set({ f: f.path === "INBOX" ? null : f.path, m: null, p: null, q: null, u: null })}>
              <span className="ic">{ICON[f.role] || <FolderOutlined />}</span><span className="nm">{f.name}</span>
              {!!f.unread && f.role !== "sent" && f.role !== "trash" && <span className="ct">{f.unread}</span>}
            </button>
          ))}
        </nav>
        <div className="ml-acc">
          <Dropdown trigger={["click"]} menu={{ items: [
            ...accounts.map(a => ({ key: a.id, label: <span className="ml-acc-opt">{a.email}{a.status === "error" && <ExclamationCircleOutlined style={{ color: "#DC3545" }} />}</span> })),
            { type: "divider" as const }, { key: "+add", icon: <PlusOutlined />, label: "Add mailbox" }, { key: "+settings", icon: <SettingOutlined />, label: "Mailbox settings" },
          ], onClick: ({ key }) => key === "+add" ? setAdding(true) : key === "+settings" ? setSettings(true) : set({ a: key, f: null, m: null, p: null, q: null, u: null }) }}>
            <button className="ml-acc-btn"><Face a={{ name: acc!.displayName, email: acc!.email }} s={28} /><span>{acc!.email}</span><MoreOutlined /></button>
          </Dropdown>
        </div>
      </aside>

      <section className="ml-list">
        <div className="ml-mob">
          <Dropdown trigger={["click"]} menu={{ items: [...folders.map(f => ({ key: f.path, icon: ICON[f.role] || <FolderOutlined />, label: `${f.name}${f.unread && f.role !== "sent" && f.role !== "trash" ? ` (${f.unread})` : ""}` })),
            { type: "divider" as const }, { key: "+settings", icon: <SettingOutlined />, label: "Mailbox settings" }],
            onClick: ({ key }) => key === "+settings" ? setSettings(true) : set({ f: key === "INBOX" ? null : key, m: null, p: null, q: null, u: null }) }}>
            <Button icon={cur ? ICON[cur.role] || <FolderOutlined /> : <InboxOutlined />}>{cur?.name || "Inbox"}</Button>
          </Dropdown>
          <Button type="primary" icon={<EditOutlined />} onClick={() => setCompose({ to: "", cc: "", bcc: "", subject: "", body: "" })}>Compose</Button>
        </div>
        <div className="ml-bar">
          <Checkbox checked={allSel} indeterminate={sel.length > 0 && !allSel} onChange={e => setSel(e.target.checked ? items.map(r => r.uid) : [])} />
          {sel.length ? <>
            <Tooltip title="Archive"><Button type="text" icon={<ContainerOutlined />} onClick={() => act("archive", sel)} /></Tooltip>
            <Tooltip title="Delete"><Button type="text" icon={<DeleteOutlined />} onClick={() => act("delete", sel)} /></Tooltip>
            <Tooltip title="Mark as read"><Button type="text" icon={<MailOutlined />} onClick={() => act("read", sel)} /></Tooltip>
            <Dropdown trigger={["click"]} menu={{ items: [{ key: "unread", label: "Mark as unread" }, { key: "star", label: "Star" }, { key: "unstar", label: "Remove star" },
              { key: "junk", label: "Report spam" }, ...(folders.length ? [{ key: "move", label: "Move to", children: folders.filter(f => f.path !== folder).map(f => ({ key: `move:${f.path}`, label: f.name })) }] : [])],
              onClick: ({ key }) => key.startsWith("move:") ? act("move", sel, key.slice(5)) : act(key, sel) }}>
              <Button type="text" icon={<MoreOutlined />} />
            </Dropdown>
            <span className="ml-selcount">{sel.length} selected</span>
          </> : <>
            <Tooltip title="Refresh"><Button type="text" icon={<ReloadOutlined spin={listQ.isFetching} />} onClick={refresh} /></Tooltip>
            <Input allowClear prefix={<SearchOutlined />} placeholder={`Search ${cur?.name || "mail"}`} className="ml-search" value={search}
              onChange={e => { setSearch(e.target.value); if (!e.target.value) set({ q: null, p: null, m: null }); }} onPressEnter={() => set({ q: search.trim(), p: null, m: null })} />
            <Segmented size="small" value={unreadOnly ? "u" : "a"} options={[{ label: "All", value: "a" }, { label: "Unread", value: "u" }]} onChange={v => set({ u: v === "u" ? "1" : null, p: null })} />
          </>}
          <span className="ml-pager">
            {listQ.data && listQ.data.total > 0 && <span>{(page - 1) * 30 + 1}–{Math.min(page * 30, listQ.data.total)} of {listQ.data.total}</span>}
            <Button type="text" size="small" icon={<LeftOutlined />} disabled={page <= 1} onClick={() => set({ p: page - 1 })} />
            <Button type="text" size="small" icon={<RightOutlined />} disabled={!listQ.data || page >= listQ.data.pages} onClick={() => set({ p: page + 1 })} />
          </span>
        </div>
        <div className="ml-rows">
          {err ? <Problem e={err} onRetry={refresh} onSettings={() => setSettings(true)} />
            : listQ.isLoading ? <div className="ml-load"><Spin /></div>
            : !items.length ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={q ? "No mail matches" : unreadOnly ? "No unread mail" : "Nothing here"} />
            : items.map(r => {
              const peer = cur?.role === "sent" || cur?.role === "drafts" ? r.to : r.from;
              return (
                <div key={r.uid} className={`ml-row ${r.seen ? "" : "unread"} ${r.uid === uid ? "on" : ""} ${sel.includes(r.uid) ? "sel" : ""}`} onClick={() => set({ m: r.uid })}>
                  <Checkbox checked={sel.includes(r.uid)} onClick={e => e.stopPropagation()} onChange={e => setSel(s => (e.target.checked ? [...s, r.uid] : s.filter(x => x !== r.uid)))} />
                  <button className={`ml-star ${r.starred ? "on" : ""}`} onClick={e => { e.stopPropagation(); act(r.starred ? "unstar" : "star", [r.uid]); }}>{r.starred ? <StarFilled /> : <StarOutlined />}</button>
                  <div className="ml-row-main">
                    <div className="ml-row-top"><span className="ml-from">{(cur?.role === "sent" ? "To: " : "") + (who(peer) || "(unknown)")}</span>
                      {r.hasAttachments && <PaperClipOutlined className="ml-clip" />}<span className="ml-date">{when(r.date)}</span></div>
                    <div className="ml-subj">{r.answered && <RollbackOutlined className="ml-ans" />}{r.subject}</div>
                  </div>
                  <span className="ml-hover" onClick={e => e.stopPropagation()}>
                    <Tooltip title="Archive"><Button size="small" type="text" icon={<ContainerOutlined />} onClick={() => act("archive", [r.uid])} /></Tooltip>
                    <Tooltip title="Delete"><Button size="small" type="text" icon={<DeleteOutlined />} onClick={() => act("delete", [r.uid])} /></Tooltip>
                    <Tooltip title={r.seen ? "Mark as unread" : "Mark as read"}><Button size="small" type="text" icon={<MailOutlined />} onClick={() => act(r.seen ? "unread" : "read", [r.uid])} /></Tooltip>
                  </span>
                </div>
              );
            })}
        </div>
      </section>

      <section className="ml-read">
        {!uid ? <div className="ml-none"><MailOutlined /><span>{listQ.data?.total ? "Select a mail to read" : ""}</span></div>
          : msgQ.isLoading ? <div className="ml-load"><Spin /></div>
          : msgQ.error ? <Problem e={msgQ.error} onRetry={() => msgQ.refetch()} />
          : msgQ.data && <Reader m={msgQ.data} base={base} onBack={() => set({ m: null })} onReply={all => reply(msgQ.data!, all)} onForward={() => forward(msgQ.data!)}
              onAct={a => act(a, [msgQ.data!.uid])} trash={cur?.role === "trash"} showImages={() => setImages(true)}
              onStar={() => { const on = !msgQ.data!.starred; act(on ? "star" : "unstar", [msgQ.data!.uid]); qc.setQueryData(["mail", acc!.id, "msg", folder, uid, images], { ...msgQ.data!, starred: on }); }} />}
      </section>

      {compose && <Compose draft={compose} acc={acc!} onClose={() => setCompose(null)} onSent={() => { setCompose(null); toast.success("Sent"); qc.invalidateQueries({ queryKey: ["mail", acc!.id] }); }} />}
      <Settings open={settings} accounts={accounts} onClose={() => setSettings(false)} onAdd={() => { setSettings(false); setAdding(true); }}
        onChanged={() => qc.invalidateQueries({ queryKey: ["mail"] })} modal={modal} />
      <Modal open={adding} footer={null} onCancel={() => setAdding(false)} title="Add mailbox" destroyOnHidden width={460}>
        <Connect presets={accQ.data?.presets ?? []} name={me?.name || ""} onDone={a => { setAdding(false); qc.invalidateQueries({ queryKey: ["mail"] }); set({ a: a.id, f: null, m: null, p: null }); }} />
      </Modal>
    </div>
  );
}

function Problem({ e, onRetry, onSettings }: { e: any; onRetry: () => void; onSettings?: () => void }) {
  const auth = e?.code === "MAIL_AUTH";
  return <div className="ml-problem"><ExclamationCircleOutlined /><b>{auth ? "Sign-in to the mailbox failed" : "Mail server not reachable"}</b><span>{errorText(e)}</span>
    <div>{auth && onSettings ? <Button type="primary" onClick={onSettings}>Update password</Button> : <Button onClick={onRetry}>Try again</Button>}</div></div>;
}

function Reader({ m, base, onBack, onReply, onForward, onAct, onStar, trash, showImages }: { m: Full; base: string; onBack: () => void; onReply: (all: boolean) => void;
  onForward: () => void; onAct: (a: string) => void; onStar: () => void; trash: boolean; showImages: () => void }) {
  const { message: toast } = App.useApp();
  const doc = useMemo(() => `<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data: https: http:; style-src 'unsafe-inline'; font-src data: https:">
<base target="_blank"><style>html,body{margin:0}body{font:14px/1.6 Poppins,Arial,sans-serif;color:#0E121D;padding:2px 4px 24px;word-break:break-word;overflow-wrap:anywhere}img{max-width:100%;height:auto}table{max-width:100%!important}a{color:#465AA3}blockquote{margin:0 0 0 8px;padding-left:10px;border-left:2px solid #E9EDF5;color:#4D5765}pre{white-space:pre-wrap}</style></head><body>${m.html}</body></html>`, [m.html]);
  const download = async (a: Full["attachments"][number]) => {
    try {
      const b = await api<Blob>(`${base}/attachment?${new URLSearchParams({ folder: m.folder, uid: String(m.uid), part: String(a.part) })}`, { responseType: "blob" });
      const link = document.createElement("a"); link.href = URL.createObjectURL(b); link.download = a.name; link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 2000);
    } catch (e) { toast.error(errorText(e)); }
  };
  const many = m.to.length + m.cc.length > 1;
  return (
    <div className="ml-msg">
      <div className="ml-msg-bar">
        <Button type="text" icon={<ArrowLeftOutlined />} onClick={onBack} className="ml-back" />
        <Tooltip title="Archive"><Button type="text" icon={<ContainerOutlined />} onClick={() => onAct("archive")} /></Tooltip>
        <Tooltip title={trash ? "Delete for good" : "Delete"}><Button type="text" icon={<DeleteOutlined />} onClick={() => onAct("delete")} /></Tooltip>
        <Tooltip title="Mark as unread"><Button type="text" icon={<MailOutlined />} onClick={() => onAct("unread")} /></Tooltip>
        <Tooltip title="Report spam"><Button type="text" icon={<StopOutlined />} onClick={() => onAct("junk")} /></Tooltip>
      </div>
      <div className="ml-msg-head">
        <h2>{m.subject}</h2>
        <button className={`ml-star big ${m.starred ? "on" : ""}`} onClick={onStar}>{m.starred ? <StarFilled /> : <StarOutlined />}</button>
      </div>
      <div className="ml-msg-from">
        <Face a={m.from[0]} s={40} />
        <div className="ml-msg-who">
          <div><b>{m.from[0]?.name || m.from[0]?.email}</b>{m.from[0]?.name && <span className="ml-addr">&lt;{m.from[0]?.email}&gt;</span>}</div>
          <div className="ml-to">to {full(m.to) || "—"}{m.cc.length > 0 && <>, cc {full(m.cc)}</>}</div>
        </div>
        <span className="ml-msg-date">{m.date ? dayjs(m.date).format("DD MMM YYYY, h:mm A") : ""}</span>
        <Tooltip title="Reply"><Button type="text" icon={<RollbackOutlined />} onClick={() => onReply(false)} /></Tooltip>
      </div>
      {m.blockedImages > 0 && <div className="ml-images"><PictureOutlined /> Pictures from the internet are hidden to protect your privacy. <a onClick={showImages}>Show pictures</a></div>}
      <iframe className="ml-frame" title={m.subject} sandbox="allow-popups allow-popups-to-escape-sandbox" srcDoc={doc} referrerPolicy="no-referrer" />
      {m.attachments.length > 0 && <div className="ml-atts">
        {m.attachments.map(a => <button key={a.part} className="ml-att" onClick={() => download(a)}><PaperClipOutlined /><span className="nm">{a.name}</span><span className="sz">{size(a.size)}</span></button>)}
      </div>}
      <div className="ml-msg-actions">
        <Button icon={<RollbackOutlined />} onClick={() => onReply(false)}>Reply</Button>
        {many && <Button icon={<RollbackOutlined />} onClick={() => onReply(true)}>Reply all</Button>}
        <Button icon={<ShareAltOutlined />} onClick={onForward}>Forward</Button>
      </div>
    </div>
  );
}

function Compose({ draft, acc, onClose, onSent }: { draft: Draft; acc: Account; onClose: () => void; onSent: () => void }) {
  const { message: toast } = App.useApp();
  const [d, setD] = useState(draft);
  const [files, setFiles] = useState<File[]>([]);
  const [showCc, setShowCc] = useState(!!(draft.cc || draft.bcc));
  const [busy, setBusy] = useState(false);
  const [errs, setErrs] = useState<Record<string, string[]>>({});
  const [big, setBig] = useState(false);
  const body = useRef<any>(null);
  useEffect(() => { if (draft.to) requestAnimationFrame(() => { const el = body.current?.resizableTextArea?.textArea as HTMLTextAreaElement | undefined; el?.focus(); el?.setSelectionRange(0, 0); el && (el.scrollTop = 0); }); }, [draft.to]);
  const total = files.reduce((n, f) => n + f.size, 0);
  const send = async () => {
    setBusy(true); setErrs({});
    const f = new FormData();
    (["to", "cc", "bcc", "subject", "body"] as const).forEach(k => f.append(k, d[k] || ""));
    (["inReplyTo", "references", "replyUid", "replyFolder", "forwardUid", "forwardFolder"] as const).forEach(k => { if (d[k] !== undefined && d[k] !== "") f.append(k, String(d[k])); });
    files.forEach(x => f.append("files", x));
    try { await api(`/mail/accounts/${acc.id}/send`, { method: "POST", body: f }); onSent(); }
    catch (e: any) { setErrs(e?.fieldErrors || {}); toast.error(errorText(e)); }
    finally { setBusy(false); }
  };
  const fe = (k: string) => errs[k]?.[0];
  return (
    <div className={`ml-compose ${big ? "big" : ""}`} onKeyDown={e => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") send(); }}>
      <div className="ml-compose-head"><span>{d.subject || "New message"}</span>
        <span><Button type="text" size="small" onClick={() => setBig(b => !b)}>{big ? "↙" : "↗"}</Button><Button type="text" size="small" icon={<CloseOutlined />} onClick={onClose} /></span></div>
      <div className="ml-compose-f"><label>From</label><span className="ml-compose-from">{acc.displayName ? `${acc.displayName} <${acc.email}>` : acc.email}</span></div>
      <div className={`ml-compose-f ${fe("to") ? "bad" : ""}`}><label>To</label><Input variant="borderless" value={d.to} autoFocus={!draft.to} onChange={e => setD({ ...d, to: e.target.value })} placeholder="name@company.com, …" />
        {!showCc && <a onClick={() => setShowCc(true)}>Cc Bcc</a>}</div>
      {showCc && <>
        <div className={`ml-compose-f ${fe("cc") ? "bad" : ""}`}><label>Cc</label><Input variant="borderless" value={d.cc} onChange={e => setD({ ...d, cc: e.target.value })} /></div>
        <div className={`ml-compose-f ${fe("bcc") ? "bad" : ""}`}><label>Bcc</label><Input variant="borderless" value={d.bcc} onChange={e => setD({ ...d, bcc: e.target.value })} /></div>
      </>}
      <div className="ml-compose-f"><Input variant="borderless" value={d.subject} placeholder="Subject" onChange={e => setD({ ...d, subject: e.target.value })} /></div>
      <Input.TextArea ref={body} variant="borderless" className="ml-compose-body" value={d.body} onChange={e => setD({ ...d, body: e.target.value })} />
      {acc.signature && <div className="ml-sig">-- <br />{acc.signature}</div>}
      {(files.length > 0 || (d.forwardFiles?.length ?? 0) > 0) && <div className="ml-compose-files">
        {d.forwardFiles?.map(n => <span key={n} className="ml-att small"><PaperClipOutlined />{n}</span>)}
        {files.map((x, i) => <span key={i} className="ml-att small"><PaperClipOutlined />{x.name}<span className="sz">{size(x.size)}</span><CloseOutlined onClick={() => setFiles(fs => fs.filter((_, j) => j !== i))} /></span>)}
      </div>}
      <div className="ml-compose-foot">
        <Button type="primary" icon={<SendOutlined />} loading={busy} onClick={send}>Send</Button>
        <Upload multiple showUploadList={false} beforeUpload={(f) => { if (total + f.size > 25 * 1048576) { toast.error("Attachments can be up to 25 MB in total."); return Upload.LIST_IGNORE; } setFiles(fs => [...fs, f]); return false; }}>
          <Tooltip title="Attach files"><Button type="text" icon={<PaperClipOutlined />} /></Tooltip>
        </Upload>
        <span className="ml-hint">Ctrl + Enter to send</span>
        <Tooltip title="Discard"><Button type="text" icon={<DeleteOutlined />} onClick={onClose} style={{ marginLeft: "auto" }} /></Tooltip>
      </div>
    </div>
  );
}

function Connect({ presets, name, first, onDone }: { presets: any[]; name: string; first?: boolean; onDone: (a: Account) => void }) {
  const [provider, setProvider] = useState<"apicon" | "gmail" | "other">("apicon");
  const [busy, setBusy] = useState(false);
  const [form] = Form.useForm();
  const { message: toast } = App.useApp();
  const submit = async (v: any) => {
    setBusy(true);
    try { const a = await api<Account>("/mail/accounts", { method: "POST", body: { ...v, provider, displayName: name } }); toast.success("Mailbox connected"); onDone(a); }
    catch (e: any) { form.setFields(Object.entries(e?.fieldErrors || {}).map(([k, m]) => ({ name: k, errors: m as string[] }))); toast.error(errorText(e)); }
    finally { setBusy(false); }
  };
  return (
    <div className={first ? "ml-setup" : ""}>
      {first && <><div className="ml-setup-ic"><MailOutlined /></div><h2>Connect your mailbox</h2><p>Read and send your email here. Mail stays on your mail server.</p></>}
      <Segmented block value={provider} onChange={v => setProvider(v as any)} options={[...presets.map(p => ({ label: p.label, value: p.provider })), { label: "Other", value: "other" }]} />
      <Form form={form} layout="vertical" onFinish={submit} requiredMark={false} style={{ marginTop: 16 }} initialValues={{ imapPort: 993, smtpPort: 465 }}>
        <Form.Item name="email" label="Email address" rules={[{ required: true, type: "email", message: "Enter your email" }]}>
          <Input placeholder={provider === "gmail" ? "name@gmail.com" : "name@apicon.in"} autoComplete="off" />
        </Form.Item>
        <Form.Item name="password" label={provider === "gmail" ? "App password" : "Password"} rules={[{ required: true, message: "Enter the password" }]}
          extra={provider === "gmail" ? <span>Google account → Security → 2-Step Verification → App passwords.</span> : undefined}>
          <Input.Password autoComplete="new-password" />
        </Form.Item>
        {provider === "other" && <div className="ml-servers">
          <Form.Item name="imapHost" label="Incoming (IMAP) server" rules={[{ required: true }]}><Input placeholder="imap.example.com" /></Form.Item>
          <Form.Item name="imapPort" label="Port"><InputNumber min={1} max={65535} style={{ width: "100%" }} /></Form.Item>
          <Form.Item name="smtpHost" label="Outgoing (SMTP) server" rules={[{ required: true }]}><Input placeholder="smtp.example.com" /></Form.Item>
          <Form.Item name="smtpPort" label="Port"><InputNumber min={1} max={65535} style={{ width: "100%" }} /></Form.Item>
        </div>}
        <Button type="primary" htmlType="submit" block size="large" loading={busy}>Connect</Button>
      </Form>
    </div>
  );
}

function Settings({ open, accounts, onClose, onAdd, onChanged, modal }: { open: boolean; accounts: Account[]; onClose: () => void; onAdd: () => void; onChanged: () => void; modal: any }) {
  const { message: toast } = App.useApp();
  const [edit, setEdit] = useState<Account | null>(null);
  const [form] = Form.useForm();
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (edit) form.setFieldsValue({ displayName: edit.displayName, signature: edit.signature, password: "" }); }, [edit, form]);
  const save = async (v: any) => {
    setBusy(true);
    try { await api(`/mail/accounts/${edit!.id}`, { method: "PATCH", body: { displayName: v.displayName, signature: v.signature, ...(v.password ? { password: v.password } : {}) } }); toast.success("Saved"); setEdit(null); onChanged(); }
    catch (e: any) { form.setFields(Object.entries(e?.fieldErrors || {}).map(([k, m]) => ({ name: k, errors: m as string[] }))); toast.error(errorText(e)); }
    finally { setBusy(false); }
  };
  const remove = (a: Account) => modal.confirm({ title: `Disconnect ${a.email}?`, content: "Your mail stays on the mail server. You can connect it again later.", okText: "Disconnect", okButtonProps: { danger: true },
    onOk: async () => { await api(`/mail/accounts/${a.id}`, { method: "DELETE" }); onChanged(); } });
  const makeDefault = async (a: Account) => { try { await api(`/mail/accounts/${a.id}`, { method: "PATCH", body: { isDefault: true } }); onChanged(); } catch (e) { toast.error(errorText(e)); } };
  return (
    <Modal open={open} onCancel={() => { setEdit(null); onClose(); }} footer={null} title={edit ? edit.email : "Mailboxes"} width={520} destroyOnHidden>
      {edit ? <Form form={form} layout="vertical" onFinish={save} requiredMark={false}>
        <Form.Item name="displayName" label="Name shown to people"><Input maxLength={120} /></Form.Item>
        <Form.Item name="signature" label="Signature"><Input.TextArea rows={4} maxLength={2000} placeholder={"Rahul Sharma\nProject Manager, Apicon"} /></Form.Item>
        <Form.Item name="password" label="New password" extra="Only if the mailbox password was changed."><Input.Password autoComplete="new-password" /></Form.Item>
        <div style={{ display: "flex", gap: 8 }}><Button onClick={() => setEdit(null)}>Back</Button><Button type="primary" htmlType="submit" loading={busy}>Save</Button></div>
      </Form> : <div className="ml-accs">
        {accounts.map(a => (
          <div key={a.id} className="ml-accrow">
            <Face a={{ name: a.displayName, email: a.email }} s={34} />
            <div className="ml-accrow-main"><b>{a.email}</b><span>{a.provider === "apicon" ? "Apicon webmail" : a.provider === "gmail" ? "Gmail" : a.imapHost}{a.isDefault && " · Default"}
              {a.status === "error" && <span className="bad"> · {a.lastError || "Sign-in failed"}</span>}</span></div>
            <Button size="small" onClick={() => setEdit(a)}>Edit</Button>
            <Dropdown trigger={["click"]} menu={{ items: [...(!a.isDefault ? [{ key: "def", label: "Make default" }] : []), { key: "del", danger: true, label: "Disconnect" }],
              onClick: ({ key }) => (key === "def" ? makeDefault(a) : remove(a)) }}><Button size="small" type="text" icon={<MoreOutlined />} /></Dropdown>
          </div>
        ))}
        <Button icon={<PlusOutlined />} block onClick={onAdd}>Add mailbox</Button>
      </div>}
    </Modal>
  );
}
