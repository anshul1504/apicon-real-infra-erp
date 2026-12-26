import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Input } from "antd";
import {
  EnvironmentOutlined, FieldTimeOutlined, CheckSquareOutlined, InboxOutlined, PlusOutlined, SafetyCertificateOutlined, SearchOutlined,
} from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Navigate, useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import { api, auth } from "../lib/api";
import { useCtx } from "../lib/context";
import { useWorkspace } from "../lib/workspace";
import { isPortalOnly, navFor, roleLabel, type NavItem } from "../lib/nav";

/** Post-login home: slim welcome strip + full-width, role-wise module grid that fills the screen. */
export default function Launcher() {
  const nav = useNavigate();
  const { me, project, site } = useCtx();
  const [q, setQ] = useState("");
  const inbox = useQuery({ queryKey: ["inbox"], queryFn: () => api<any>("/me/approvals") });
  const pending = inbox.data?.items.length ?? 0;
  const hour = new Date().getHours();
  const greet = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const end = auth.sessionEnd;

  const mine = useMemo(() => navFor(me?.modules, me?.roles).flatMap((s) => s.items).filter((i) => i.module), [me?.modules]);
  const shown = useMemo(() => {
    const t = q.trim().toLowerCase();
    return mine.filter((m) => !t || `${m.label} ${m.desc} ${m.children?.map((c) => c.label).join(" ")}`.toLowerCase().includes(t));
  }, [mine, q]);
  const first = (m: NavItem) => m.children?.find((c) => c.ready)?.key ?? m.children?.[0].key ?? m.key;
  const workspace = useWorkspace();
  const canRequest = workspace.data?.quickActions.some((a:any) => a.resource === 'material_request');

  // Balanced columns: fewest rows that fit, then spread tiles evenly (13 → 7+6 or 5+5+3 centred; tiles never narrower than 168px)
  const gridRef = useRef<HTMLDivElement>(null);
  const [gridW, setGridW] = useState(1100);
  useLayoutEffect(() => {
    const el = gridRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setGridW(e.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const fit = (minW: number) => Math.max(2, Math.floor((gridW + 14) / (minW + 14)));
  // prefer roomy 168px tiles; allow 140px only to avoid a 4th row
  const maxCols = Math.ceil(shown.length / fit(168)) > 3 ? fit(140) : fit(168);
  const rows = Math.max(1, Math.ceil(shown.length / maxCols));
  const cols = Math.max(1, Math.ceil(shown.length / rows));

  if (isPortalOnly(me?.modules)) return <Navigate to="/portal" replace />;

  return (
    <div className="ln">
      <section className="ln-hello">
        <div className="who">
          <span className="date">{dayjs().format("dddd, DD MMM YYYY")}</span>
          <h1>{greet}, {me?.name?.split(" ")[0] ?? ""}</h1>
          <div className="meta">
            <span><SafetyCertificateOutlined /> {me?.roles.map(roleLabel).join(", ")}</span>
            {project && <span><EnvironmentOutlined /> {project.code} · {site?.name ?? project.name}</span>}
            {end && <span><FieldTimeOutlined /> Session until {dayjs(end).format(dayjs(end).isSame(dayjs(), "day") ? "h:mm A" : "DD MMM, h:mm A")}</span>}
          </div>
        </div>
        <div className="acts">
          <Input className="ln-search" allowClear prefix={<SearchOutlined />} placeholder="Find a module…" value={q} onChange={(e) => setQ(e.target.value)} />
          <button onClick={() => nav("/inbox")}><InboxOutlined /> Approvals{pending > 0 && <span className="n">{pending}</span>}</button>
          <button onClick={() => nav("/tasks")}><CheckSquareOutlined /> My tasks</button>
          {canRequest && <button className="pri" onClick={() => nav("/procurement/material-requests/new")}><PlusOutlined /> New request</button>}
        </div>
      </section>

      <section className="ln-apps">
        <div className={`ln-grid ${rows >= 3 ? "dense" : ""}`} ref={gridRef} style={{ ["--n" as any]: cols }}>
          {shown.map((m) => (
            <button key={m.key} className="ln-tile" style={{ ["--c" as any]: m.color }} onClick={() => nav(m.children?.length ? m.key : first(m))}>
              <span className="ic">{m.icon}</span>
              <b>{m.label}</b>
              <small>{m.desc}</small>
              <span className={`st ${m.ready || m.children?.some(c=>c.ready) ? "live" : ""}`}>{m.children ? (m.children.some(c=>c.ready) ? `${m.children.filter(c=>c.ready).length} screens` : 'Coming soon') : (m.ready ? 'Open' : 'Coming soon')}</span>
            </button>
          ))}
          {shown.length === 0 && <div className="ln-none">No module matches “{q}”.</div>}
        </div>
      </section>
    </div>
  );
}
