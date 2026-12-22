import { useEffect, useMemo, useRef, useState } from "react";
import { Input, Modal, Spin, type InputRef } from "antd";
import { AppstoreOutlined, EnterOutlined, FileTextOutlined, GlobalOutlined, HistoryOutlined, PlusOutlined, SearchOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { destinations } from "../lib/nav";
import { useCtx } from "../lib/context";
import { api } from "../lib/api";

const ACTIONS = [{ key: "/procurement/material-requests/new", label: "New material request", parent: "Create", icon: <PlusOutlined />, ready: true, section: "Actions" }];
const RECENT_KEY = "bs.recentSearch";
const recent = (): any[] => { try { return JSON.parse(localStorage.getItem(RECENT_KEY) || "[]"); } catch { return []; } };
const human = (s: string) => (s || "").replace(/_/g, " ").replace(/^\w/, c => c.toUpperCase());

/** ⌘K / Ctrl+K: jump to any screen, or find any record (document no., name, code, summary) your role can open. */
export default function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const nav = useNavigate();
  const [q, setQ] = useState(""), [deb, setDeb] = useState(""), [idx, setIdx] = useState(0);
  const input = useRef<InputRef>(null);
  const { me, entity } = useCtx();
  useEffect(() => { const t = setTimeout(() => setDeb(q.trim()), 250); return () => clearTimeout(t); }, [q]);
  const rec = useQuery({ queryKey: ["search", deb, entity?.id], enabled: open && deb.length >= 2, staleTime: 30_000,
    queryFn: () => api<any>(`/search?${new URLSearchParams({ q: deb, ...(entity ? { entity: entity.id } : {}) })}`) });

  const results = useMemo(() => {
    const t = q.trim().toLowerCase();
    const all = [...ACTIONS, ...destinations(me?.modules)];
    const screens = (t ? all.filter((d) => `${d.label} ${d.parent} ${d.section}`.toLowerCase().includes(t)) : all).slice(0, t ? 6 : 40)
      .map(d => ({ ...d, kind: "screen" }));
    const records = t.length >= 2 ? (rec.data?.items ?? []).map((r: any) => ({ key: r.link, label: r.documentNo, parent: [r.register, r.title, r.sub].filter(Boolean).join(" · "), status: r.status, kind: "record", ready: true, icon: <FileTextOutlined /> })) : [];
    const past = !t ? recent().map(r => ({ ...r, kind: "recent", icon: <HistoryOutlined />, ready: true })) : [];
    const webRow = t.length >= 2 && me?.modules?.includes("search") ? [{ key: `/search?q=${encodeURIComponent(q.trim())}`, label: `Search the web for “${q.trim()}”`, parent: "Internet + BridgeLink", kind: "web", ready: true, icon: <GlobalOutlined /> }] : [];
    return [...past, ...records, ...screens, ...webRow];
  }, [q, me?.modules, rec.data]);

  useEffect(() => { if (open) { setQ(""); setIdx(0); setTimeout(() => input.current?.focus(), 50); } }, [open]);
  useEffect(() => setIdx(0), [q, rec.data]);

  const go = (r: any) => {
    if (r.kind === "record") localStorage.setItem(RECENT_KEY, JSON.stringify([{ key: r.key, label: r.label, parent: r.parent }, ...recent().filter(x => x.key !== r.key)].slice(0, 5)));
    onClose(); nav(r.key);
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setIdx((i) => Math.min(i + 1, results.length - 1)); }
    if (e.key === "ArrowUp") { e.preventDefault(); setIdx((i) => Math.max(i - 1, 0)); }
    if (e.key === "Enter" && results[idx]) go(results[idx]);
  };
  const heading = (kind: string) => kind === "web" ? "Web" : kind === "record" ? "Records" : kind === "recent" ? "Recently opened" : "Screens & actions";

  return (
    <Modal open={open} onCancel={onClose} footer={null} closable={false} width={640} className="cmdk" styles={{ content: { padding: 0 } }} destroyOnHidden>
      <div className="cmdk-input">
        <SearchOutlined />
        <Input ref={input} variant="borderless" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={onKey} placeholder="Search records (MR/…, PO no., vendor, employee) or screens…" />
        {rec.isFetching && <Spin size="small" />}
        <kbd>Esc</kbd>
      </div>
      <div className="cmdk-list">
        {results.length === 0 && !rec.isFetching && <div className="cmdk-empty">No matches for “{q}”{q.trim().length < 2 ? "" : " in records you can open"}</div>}
        {results.map((r: any, i) => <div key={r.kind + r.key + i}>
          {(i === 0 || results[i - 1].kind !== r.kind) && <div className="cmdk-section">{heading(r.kind)}{r.kind === "record" && rec.data?.total > 40 ? ` · first 40 of ${rec.data.total}` : ""}</div>}
          <button className={`cmdk-item ${i === idx ? "on" : ""}`} onMouseEnter={() => setIdx(i)} onClick={() => go(r)}>
            <span className="ic">{r.icon ?? <AppstoreOutlined />}</span>
            <span className="lbl">{r.label}{r.parent && <small>{r.parent}</small>}</span>
            {r.status && <span className="cmdk-status">{human(r.status)}</span>}
            {!r.ready && <span className="soon">Soon</span>}
            {i === idx && <EnterOutlined className="enter" />}
          </button></div>)}
      </div>
      <div className="cmdk-foot"><span><kbd>↑</kbd><kbd>↓</kbd> navigate</span><span><kbd>↵</kbd> open</span><span className="cmdk-hint">Only records your role can open are searched</span></div>
    </Modal>
  );
}
