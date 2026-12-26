import { Breadcrumb, type BreadcrumbProps } from "antd";
import { HomeOutlined } from "@ant-design/icons";
import { Link, useLocation } from "react-router-dom";
import { moduleOfPath, isActive } from "../lib/nav";
import { useCtx } from "../lib/context";

export default function ModuleNavigation() {
  const { pathname, search } = useLocation();
  const { me } = useCtx();
  if (pathname === "/" || pathname === "/dashboard") return null; // launcher: a lone home icon adds a wasted row
  const mod = moduleOfPath(pathname, me?.modules);
  const allowed = !mod?.module || !me?.modules || me.modules.includes(mod.module);
  const leaves = allowed && mod?.children?.length ? mod.children : [];
  let leaf = [...leaves].sort((a, b) => b.key.length - a.key.length).find(item => isActive(item.key, pathname));
  if (!leaf && pathname.startsWith("/settings/")) {
    const aliases: Record<string, string> = { entities: "Legal entities", sites: "Sites", assignments: "Role assignments" };
    const section = pathname.split("/")[2];
    if (aliases[section]) leaf = { key: `/settings/${section}`, label: aliases[section] };
  }
  const tab = new URLSearchParams(search).get("tab");
  const groupLabels: Record<string, string> = { organisation: "Company profile", entities: "Legal entities", projects: "Projects", sites: "Sites", roles: "Role templates", assignments: "Role assignments", overview:"Overview", company:"Company details", access:"People & access", preferences:"Preferences", documents:"Documents", history:"Setup history", items:"Items", categories:"Categories", uoms:"Units of measure", conversions:"Unit conversions", bins:"Bins" };
  const parts=pathname.split('/').filter(Boolean);
  const nested=parts[0]==='settings'&&['items','warehouses'].includes(parts[1])&&['categories','uoms','conversions','bins'].includes(parts[2])?parts[2]:undefined;
  const leafPath=nested?`/settings/${parts[1]}/${nested}`:leaf?.key;
  const crumbs: NonNullable<BreadcrumbProps["items"]> = [{ title: <Link to="/" aria-label="All modules"><HomeOutlined /></Link> }];
  if (pathname.startsWith("/profile")) crumbs.push({ title: <Link to="/profile">My profile</Link> });
  if (pathname === "/profile/edit") crumbs.push({ title: <span aria-current="page">Edit</span> });
  const WORKSPACE: Record<string, string> = { "/dashboard": "Dashboard", "/inbox": "Approvals", "/notifications": "Notifications", "/me/notifications": "Notification settings" };
  if (WORKSPACE[pathname]) { if (pathname === "/me/notifications") crumbs.push({ title: <Link to="/profile">My profile</Link> }); crumbs.push({ title: <span aria-current="page">{WORKSPACE[pathname]}</span> }); }
  if (mod) crumbs.push({ title: <Link to={mod.key === "/settings" ? "/settings/company" : mod.children?.find(l => l.ready)?.key || mod.key}>{mod.label}</Link> });
  if (leaf) crumbs.push({ title: <Link to={leaf.key} aria-current={!tab && pathname === leaf.key ? "page" : undefined}>{leaf.label}</Link> });
  if (pathname.startsWith("/settings/company/documents")) crumbs.push({title:<Link to="/settings/company?tab=documents">Documents</Link>});
  if(nested)crumbs.push({title:<Link to={leafPath!}>{groupLabels[nested]}</Link>});
  if (tab && groupLabels[tab]) crumbs.push({ title: <span aria-current="page">{groupLabels[tab]}</span> });
  else if (leaf && pathname !== leafPath) crumbs.push({ title: <span aria-current="page">{pathname.endsWith("/new") ? "Create" : pathname.endsWith("/edit") ? "Edit" : pathname.endsWith("/delete") ? "Delete" : pathname.endsWith("/replace") ? "New revision" : "Details"}</span> });
  return <div className="module-navigation">
    <div className="module-crumbs"><Breadcrumb items={crumbs} /></div>

  </div>;
}
