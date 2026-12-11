import { useMemo, useState } from "react";
import { Button, Card, Empty, Input } from "antd";
import { ArrowRightOutlined, InboxOutlined, SearchOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { useCtx } from "../lib/context";
import { moduleOfPath, navFor, type NavLeaf } from "../lib/nav";
import PageHeader from "../components/PageHeader";
import RegisterOverview from "../components/RegisterOverview";

/** Landing page of a module (/procurement, /accounts, /hr …): what the module covers, its screens grouped by workflow stage,
 *  and the approvals waiting in this module (only working screens; no build-tracking labels) — same shell, header and overview cards as every register. */
export default function ModuleHome() {
  const { pathname } = useLocation();
  const nav = useNavigate();
  const { me, project } = useCtx();
  const [q, setQ] = useState("");
  const mod = moduleOfPath(pathname);
  const allowed = useMemo(() => navFor(me?.modules).flatMap((s) => s.items).some((i) => i.key === mod?.key), [me?.modules, mod?.key]);
  const inbox = useQuery({ queryKey: ["inbox"], queryFn: () => api<any>("/me/approvals") });
  if (!mod) return <Navigate to="/" replace />;
  if (me && !allowed) return <Navigate to="/" replace />;

  const ready: NavLeaf[] = (mod.children ?? []).filter((l) => l.ready);
  const t = q.trim().toLowerCase();
  const shown = ready.filter((l) => !t || `${l.label} ${l.group ?? ""}`.toLowerCase().includes(t));
  const groups = shown.reduce<Record<string, NavLeaf[]>>((a, l) => ((a[l.group ?? "Screens"] ??= []).push(l), a), {});
  const waiting = (inbox.data?.items ?? []).filter((i: any) => typeof i.link === "string" && (i.link === mod.key || i.link.startsWith(mod.key + "/")));
  const sections = new Set(ready.map((l) => l.group ?? "Screens")).size;
  const first = ready[0]?.key;

  return (
    <div className="module-home">
      <PageHeader title={mod.label} sub={mod.desc} crumbs={[{ label: mod.label }]}
        actions={<>{waiting.length > 0 && <Button icon={<InboxOutlined />} onClick={() => nav("/inbox")}>Approvals · {waiting.length}</Button>}
          {first && <Button type="primary" icon={<ArrowRightOutlined />} onClick={() => nav(first)}>Open {ready[0].label}</Button>}</>} />
      <RegisterOverview loading={inbox.isLoading} metrics={[
        { label: "Screens", value: ready.length, hint: "available in this module", tone: "green" },
        { label: "Sections", value: sections, hint: "grouped by work stage", tone: "blue" },
        { label: "Waiting for you", value: waiting.length, hint: "approvals in this module", tone: waiting.length ? "amber" : "slate", onClick: waiting.length ? () => nav("/inbox") : undefined },
        { label: "Working on", value: project?.code ?? "—", hint: project?.name ?? "choose a project in the header", tone: "slate" },
      ]} />
      <Card className="card module-home-card" title={<span>Screens <span className="muted">· {shown.length}</span></span>}
        extra={<Input allowClear prefix={<SearchOutlined />} placeholder="Find a screen" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 260 }} />}>
        {!shown.length ? <Empty description={ready.length ? "No screen matches" : "Screens for this module are coming soon"} /> : Object.entries(groups).map(([group, items]) => (
          <section key={group} className="module-group">
            <h3 className="module-group-title">{group}<span>{items.length}</span></h3>
            <div className="module-tiles">
              {items.map((l) => (
                <button key={l.key} type="button" className="module-tile" onClick={() => nav(l.key)} style={{ ["--mod" as any]: mod.color ?? "#465AA3" }}>
                  <span className="module-tile-label">{l.label}</span>
                  <span className="module-tile-meta"><ArrowRightOutlined /></span>
                </button>
              ))}
            </div>
          </section>
        ))}
      </Card>
    </div>
  );
}
