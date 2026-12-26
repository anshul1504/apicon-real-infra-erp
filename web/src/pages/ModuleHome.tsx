import { useMemo, useState } from "react";
import { Button, Card, Empty, Input } from "antd";
import { ArrowRightOutlined, DownOutlined, InboxOutlined, SearchOutlined, StarFilled, UpOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { useCtx } from "../lib/context";
import { moduleOfPath, navFor, leafAllowed, type NavLeaf } from "../lib/nav";
import { focusPaths, PROFILE_LABEL } from "../lib/focus";
import PageHeader from "../components/PageHeader";
import RegisterOverview from "../components/RegisterOverview";

/** Landing page of a module (/procurement, /accounts, /hr …). ORG-06: "Your work" first — the screens this login's job profile
 *  uses daily (lib/focus.ts) — then the rest of the module (collapsed when there is a focus), and approvals waiting here. */
export default function ModuleHome() {
  const { pathname } = useLocation();
  const nav = useNavigate();
  const { me, project } = useCtx();
  const [q, setQ] = useState("");
  const [all, setAll] = useState(false);
  const mod = moduleOfPath(pathname);
  const allowed = useMemo(() => navFor(me?.modules).flatMap((s) => s.items).some((i) => i.key === mod?.key), [me?.modules, mod?.key]);
  const inbox = useQuery({ queryKey: ["inbox"], queryFn: () => api<any>("/me/approvals") });
  if (!mod) return <Navigate to="/" replace />;
  if (me && !allowed) return <Navigate to="/" replace />;

  const ready: NavLeaf[] = (mod.children ?? []).filter((l) => l.ready && leafAllowed(l.key, me?.roles));
  const byKey = new Map(ready.map((l) => [l.key, l]));
  const mine = focusPaths(me?.profiles).map((k) => byKey.get(k)).filter((l): l is NavLeaf => !!l);
  const mineKeys = new Set(mine.map((l) => l.key));
  const roleNames = (me?.profiles ?? []).filter((p) => p !== "admin").map((p) => PROFILE_LABEL[p] ?? p).join(" · ");
  const t = q.trim().toLowerCase();
  const open = !mine.length || all || !!t;
  const shown = ready.filter((l) => (t ? `${l.label} ${l.group ?? ""}`.toLowerCase().includes(t) : !mineKeys.has(l.key)));
  const groups = shown.reduce<Record<string, NavLeaf[]>>((a, l) => ((a[l.group ?? "Screens"] ??= []).push(l), a), {});
  const waiting = (inbox.data?.items ?? []).filter((i: any) => typeof i.link === "string" && (i.link === mod.key || i.link.startsWith(mod.key + "/")));
  const sections = new Set(ready.map((l) => l.group ?? "Screens")).size;
  const firstLeaf = mine[0] ?? ready[0];
  const first = firstLeaf?.key;

  return (
    <div className="module-home">
      <PageHeader title={mod.label} sub={mod.desc} crumbs={[{ label: mod.label }]}
        actions={<>{waiting.length > 0 && <Button icon={<InboxOutlined />} onClick={() => nav("/inbox")}>Approvals · {waiting.length}</Button>}
          {first && <Button type="primary" icon={<ArrowRightOutlined />} onClick={() => nav(first)}>Open {firstLeaf.label}</Button>}</>} />
      <RegisterOverview loading={inbox.isLoading} metrics={[
        mine.length ? { label: "Your work", value: mine.length, hint: roleNames || "screens for your job", tone: "green" }
          : { label: "Screens", value: ready.length, hint: "available in this module", tone: "green" },
        { label: "Sections", value: sections, hint: "grouped by work stage", tone: "blue" },
        { label: "Waiting for you", value: waiting.length, hint: "approvals in this module", tone: waiting.length ? "amber" : "slate", onClick: waiting.length ? () => nav("/inbox") : undefined },
        { label: "Working on", value: project?.code ?? "—", hint: project?.name ?? "choose a project in the header", tone: "slate" },
      ]} />
      {mine.length > 0 && !t && (
        <Card className="card module-home-card module-focus" title={<span><StarFilled style={{ color: "#FFB539" }} /> Your work <span className="muted">· {roleNames}</span></span>}>
          <div className="module-tiles">
            {mine.map((l) => (
              <button key={l.key} type="button" className="module-tile" onClick={() => nav(l.key)} style={{ ["--mod" as any]: mod.color ?? "#465AA3" }}>
                <span className="module-tile-label">{l.label}</span>
                <span className="module-tile-meta"><ArrowRightOutlined /></span>
              </button>
            ))}
          </div>
        </Card>
      )}
      {(!mine.length || !!t || ready.length > mine.length) && <Card className="card module-home-card" title={<span>{mine.length && !t ? "Other screens" : "Screens"} <span className="muted">· {shown.length}</span></span>}
        extra={<span style={{ display: "flex", gap: 8 }}>
          {mine.length > 0 && !t && <Button size="small" type="text" icon={all ? <UpOutlined /> : <DownOutlined />} onClick={() => setAll(!all)}>{all ? "Hide" : "Show"}</Button>}
          <Input allowClear prefix={<SearchOutlined />} placeholder="Find a screen" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 260 }} /></span>}>
        {!open ? null : !shown.length ? <Empty description={ready.length ? "No screen matches" : "Screens for this module are coming soon"} /> : Object.entries(groups).map(([group, items]) => (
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
      </Card>}
    </div>
  );
}
