import { useEffect, useMemo, useRef, useState } from "react";
import { Input, Modal, type InputRef } from "antd";
import { EnterOutlined, PlusOutlined, SearchOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router-dom";
import { destinations } from "../lib/nav";
import { useCtx } from "../lib/context";

const ACTIONS = [{ key: "/procurement/material-requests/new", label: "New material request", parent: "Create", icon: <PlusOutlined />, ready: true, section: "Actions" }];

/** ⌘K / Ctrl+K quick navigation across every module. */
export default function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const [idx, setIdx] = useState(0);
  const input = useRef<InputRef>(null);

  const { me } = useCtx();
  const results = useMemo(() => {
    const t = q.trim().toLowerCase();
    const all = [...ACTIONS, ...destinations(me?.modules)];
    return t ? all.filter((d) => `${d.label} ${d.parent} ${d.section}`.toLowerCase().includes(t)) : all;
  }, [q, me?.modules]);

  useEffect(() => { if (open) { setQ(""); setIdx(0); setTimeout(() => input.current?.focus(), 50); } }, [open]);
  useEffect(() => setIdx(0), [q]);

  const go = (key: string) => { onClose(); nav(key); };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setIdx((i) => Math.min(i + 1, results.length - 1)); }
    if (e.key === "ArrowUp") { e.preventDefault(); setIdx((i) => Math.max(i - 1, 0)); }
    if (e.key === "Enter" && results[idx]) go(results[idx].key);
  };

  return (
    <Modal open={open} onCancel={onClose} footer={null} closable={false} width={600} className="cmdk" styles={{ content: { padding: 0 } }} destroyOnHidden>
      <div className="cmdk-input">
        <SearchOutlined />
        <Input ref={input} variant="borderless" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={onKey} placeholder="Search modules and actions…" />
        <kbd>Esc</kbd>
      </div>
      <div className="cmdk-list">
        {results.length === 0 && <div className="cmdk-empty">No matches for “{q}”</div>}
        {results.map((r, i) => (
          <button key={r.key} className={`cmdk-item ${i === idx ? "on" : ""}`} onMouseEnter={() => setIdx(i)} onClick={() => go(r.key)}>
            <span className="ic">{r.icon}</span>
            <span className="lbl">{r.label}{r.parent && <small>{r.parent}</small>}</span>
            {!r.ready && <span className="soon">Soon</span>}
            {i === idx && <EnterOutlined className="enter" />}
          </button>
        ))}
      </div>
      <div className="cmdk-foot"><span><kbd>↑</kbd><kbd>↓</kbd> navigate</span><span><kbd>↵</kbd> open</span></div>
    </Modal>
  );
}
