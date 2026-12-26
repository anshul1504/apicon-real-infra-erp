import { useEffect, useMemo, useState } from "react";
import { Alert, App, Button, Checkbox, Drawer, Empty, Select, Skeleton, Switch, Tag } from "antd";
import { ApartmentOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorText } from "../lib/api";

type Scope = { entityId: string; allProjects: boolean; projectIds: string[]; siteIds: string[] };
type Data = { user: { id: string; name: string }; roles: string[]; entities: { id: string; code: string; name: string }[];
  projects: { id: string; code: string; name: string; entityId: string }[]; sites: { id: string; name: string; projectId: string }[];
  companies: (Scope & { code: string; name: string; roles: string[] })[] };
const nice = (r: string) => r.replace(/_/g, " ").toLowerCase().replace(/^\w/, c => c.toUpperCase());

/** ORG-09: give a person the same roles in several companies, each with all projects or picked projects / sites. */
export default function AccessScope({ userId, open, onClose }: { userId: string; open: boolean; onClose: () => void }) {
  const { message } = App.useApp(); const qc = useQueryClient();
  const q = useQuery({ queryKey: ["access-scope", userId], enabled: open, queryFn: () => api<Data>(`/access/users/${userId}/scope`) });
  const roleList = useQuery({ queryKey: ["roles-catalogue"], enabled: open, queryFn: () => api<any>("/settings/roles") });
  const [roles, setRoles] = useState<string[]>([]); const [scopes, setScopes] = useState<Record<string, Scope>>({}); const [busy, setBusy] = useState(false);
  const d = q.data;
  useEffect(() => { if (d) { setRoles(d.roles); setScopes(Object.fromEntries(d.companies.map(c => [c.entityId, { entityId: c.entityId, allProjects: c.allProjects, projectIds: c.projectIds, siteIds: c.siteIds }]))); } }, [d]);
  const roleOptions = useMemo(() => ((roleList.data?.items ?? roleList.data?.results ?? []) as any[]).filter(r => !r.is_external && !r.isExternal)
    .map(r => ({ value: r.code ?? r.id, label: r.name ?? nice(r.code ?? r.id) })), [roleList.data]);
  const set = (id: string, patch: Partial<Scope>) => setScopes(s => ({ ...s, [id]: { ...(s[id] ?? { entityId: id, allProjects: true, projectIds: [], siteIds: [] }), ...patch } }));
  const toggle = (id: string, on: boolean) => setScopes(s => { const n = { ...s }; if (on) n[id] = { entityId: id, allProjects: true, projectIds: [], siteIds: [] }; else delete n[id]; return n; });
  const save = async () => {
    const list = Object.values(scopes);
    if (!roles.length || !list.length) { message.warning("Choose roles and at least one company"); return; }
    setBusy(true);
    try {
      const r = await api<Data & { saved: string[] }>(`/access/users/${userId}/scope`, { method: "POST", body: { roles, scopes: list } });
      message.success(`Access saved — ${r.saved.length} role${r.saved.length > 1 ? "s" : ""} across ${list.length} compan${list.length > 1 ? "ies" : "y"}`);
      qc.invalidateQueries(); onClose();
    } catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  return <Drawer open={open} onClose={onClose} width={620} title={`Companies, projects & sites${d ? ` · ${d.user.name}` : ""}`} destroyOnHidden
    extra={<Button type="primary" loading={busy} onClick={save}>Save access</Button>}>
    {q.isError ? <Alert type="error" message={errorText(q.error)} /> : !d ? <Skeleton active /> : <div className="wt-form">
      <label>Roles (given in every ticked company)</label>
      <Select mode="multiple" value={roles} onChange={setRoles} options={roleOptions.length ? roleOptions : d.roles.map(r => ({ value: r, label: nice(r) }))} showSearch optionFilterProp="label" placeholder="Choose roles" />
      <small className="muted">Roles already in a company that are not chosen here stay as they are — remove them from Manage access.</small>
      <label>Companies</label>
      {!d.entities.length && <Empty description="No companies" />}
      {d.entities.map(e => { const s = scopes[e.id]; const projects = d.projects.filter(p => p.entityId === e.id); const sites = d.sites.filter(x => s?.projectIds.includes(x.projectId));
        return <div key={e.id} className={`acc-co ${s ? "on" : ""}`}>
          <div className="acc-co-head"><Checkbox checked={!!s} onChange={ev => toggle(e.id, ev.target.checked)}><ApartmentOutlined /> <b>{e.code}</b> {e.name}</Checkbox>
            {s && <span className="acc-all"><Switch size="small" checked={s.allProjects} onChange={v => set(e.id, { allProjects: v, projectIds: [], siteIds: [] })} /> All projects</span>}</div>
          {s && !s.allProjects && <div className="acc-co-body">
            <Select mode="multiple" value={s.projectIds} onChange={v => set(e.id, { projectIds: v, siteIds: s.siteIds.filter(x => d.sites.find(y => y.id === x && v.includes(y.projectId))) })}
              options={projects.map(p => ({ value: p.id, label: `${p.code} · ${p.name}` }))} placeholder={projects.length ? "Pick projects" : "No open projects in this company"} showSearch optionFilterProp="label" style={{ width: "100%" }} />
            {s.projectIds.length > 0 && <Select mode="multiple" value={s.siteIds} onChange={v => set(e.id, { siteIds: v })} allowClear options={sites.map(x => ({ value: x.id, label: x.name }))}
              placeholder="Sites (empty = all sites of these projects)" showSearch optionFilterProp="label" style={{ width: "100%" }} />}
          </div>}
          {d.companies.find(c => c.entityId === e.id)?.roles.map(r => <Tag key={r} bordered={false} color="blue" style={{ marginTop: 6 }}>{nice(r)}</Tag>)}
        </div>; })}
    </div>}
  </Drawer>;
}
