import { useEffect, useMemo, useRef, useState } from "react";
import { Input, Modal, Spin, type InputRef } from "antd";
import { AppstoreOutlined, ClockCircleOutlined, EnterOutlined, FileTextOutlined, GlobalOutlined, HistoryOutlined, PlusOutlined, PushpinOutlined, SearchOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { createActions, destinations } from "../lib/nav";
import { pins, recentScreens } from "../lib/pins";
import { useCtx } from "../lib/context";
import { api } from "../lib/api";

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
    const dests = destinations(me?.modules, me?.roles);
    // "po" finds Purchase Orders, "new mr" finds New material request: match words in any order + word initials
    const hay = (d: any) => { const l = `${d.label} ${d.parent} ${d.section}`.toLowerCase(); return `${l} ${d.label.toLowerCase().replace(/^new /, "").split(/[^a-z0-9]+/).filter(Boolean).map((w: string) => w[0]).join("")}`; };
    const words = t.split(/\s+/).filter(Boolean);
    const hit = (d: any) => words.every((w) => hay(d).includes(w));
    const creates = t ? createActions(me?.modules).filter(hit).slice(0, 4).map(d => ({ ...d, kind: "create", icon: <PlusOutlined /> })) : [];
    const screens = (t ? dests.filter(hit).slice(0, 8) : []).map(d => ({ ...d, kind: "screen" }));
    const byKey = (k: string) => dests.find((d) => d.key === k);
    const pinned = !t ? pins().map(byKey).filter(Boolean).map((d: any) => ({ ...d, kind: "pinned", icon: <PushpinOutlined /> })) : [];
    const visited = !t ? recentScreens().filter((k) => !pins().includes(k)).map(byKey).filter(Boolean).map((d: any) => ({ ...d, kind: "visited", icon: <ClockCircleOutlined /> })) : [];
    const browse = !t ? dests.filter((d) => d.ready).slice(0, 30).map(d => ({ ...d, kind: "screen" })) : [];
    const records = t.length >= 2 ? (rec.data?.items ?? []).map((r: any) => ({ key: r.link, label: r.documentNo, parent: [r.register, r.title, r.sub].filter(Boolean).join(" · "), status: r.status, kind: "record", ready: true, icon: <FileTextOutlined /> })) : [];
    const past = !t ? recent().map(r => ({ ...r, kind: "recent", icon: <HistoryOutlined />, ready: true })) : [];
    const webRow = t.length >= 2 && me?.modules?.includes("search") ? [{ key: `/search?q=${encodeURIComponent(q.trim())}`, label: `Search the web for “${q.trim()}”`, parent: "Internet + BridgeLink", kind: "web", ready: true, icon: <GlobalOutlined /> }] : [];
    return [...pinned, ...visited, ...past, ...creates, ...screens, ...records, ...browse, ...webRow];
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
  const heading = (kind: string) => ({ web: "Web", record: "Records", recent: "Recently opened records", pinned: "Pinned", visited: "Recently visited", create: "Create new" } as Record<string, string>)[kind] ?? "Screens";

  return (
    <Modal open={open} onCancel={onClose} footer={null} closable={false} width={640} className="cmdk" styles={{ content: { padding: 0 } }} destroyOnHidden>
      <div className="cmdk-input">
        <SearchOutlined />
        <Input ref={input} variant="borderless" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={onKey} placeholder="Go to a screen, create (e.g. “new po”), or find a record (PO no., vendor, employee)…" />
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
