import FoundationSettings, {FOUNDATION_GROUPS} from "./FoundationSettings";
import { useState } from "react";
import { Alert, Button, Card, Checkbox, Empty, Input, Result, Space, Tabs, Typography } from "antd";
import { Table } from "../../components/DataTable";
import { DeleteOutlined, EditOutlined, EyeOutlined, PlusOutlined, ReloadOutlined, SafetyCertificateOutlined } from "@ant-design/icons";
import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import TableActions, { useCompactTableActions } from "../../components/TableActions";
import {RegisterToolbar} from "../../components/RegisterOverview";
import PageHeader from "../../components/PageHeader";
import { api, errorText } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { OrganisationOverview, RoleCards, EntityCards } from "./AdminViews";
import { UsersDirectory, AssignmentDirectory } from "./AccessDirectories";
import CompanyDocuments from "./CompanyDocuments";
import OrganisationSetup from "./OrganisationSetup";
import SettingsRecordPage from "./SettingsRecordPage";
import SettingsHome from "./SettingsHome";
import { CONFIG, GROUPS, REFS, LABELS, basePath, type Kind, type Row } from "./settingsConfig";

export default function SettingsPage(){return <div className="settings-workspace"><SettingsRouter/></div>;}
function SettingsRouter() {
  const { me } = useCtx();
  const { pathname, search:routeSearch } = useLocation();
  if (!me?.roles.some(r => ["SUPER_ADMIN", "ORG_ADMIN"].includes(r))) return <Result status="403" title="Settings access required" subTitle="Contact your organisation administrator." />;
  const parts = pathname.split("/").filter(Boolean);
  if (FOUNDATION_GROUPS[parts[1]]) return <FoundationSettings key={pathname + routeSearch} />;
  const group = GROUPS[parts[1]];
  if (!parts[1]) return <SettingsHome />;
  if (!group) return <Result title="Settings" subTitle="Choose a settings page from the sidebar." />;
  if (parts[1] === "company" && parts[2] === "documents") return <CompanyDocuments key={pathname} />;
  if (parts[1] === "company" && parts.length === 2) return <OrganisationSetup />;
  if (parts.length > 2) return <SettingsRecordPage key={pathname} kind={group[0]} />;
  return <Workspace key={pathname} group={group} />;
}
function Workspace({ group }: { group: Kind[] }) {
  const compact = useCompactTableActions();
  const nav = useNavigate();
  const [sp, setSp] = useSearchParams();
  const [kind, setKind] = useState<Kind>(group.includes(sp.get("tab") as Kind) ? sp.get("tab") as Kind : group[0]);
  const [search, setSearch] = useState("");
  const qc = useQueryClient();
  const refs = useQueries({ queries: REFS.map(ref => ({ queryKey: ["settings-ref", ref], queryFn: () => api<{ items: Row[] }>(`/settings/${ref}`) })) });
  const q = useQuery({ queryKey: ["settings", kind], queryFn: () => api<{ items: Row[]; permissions: { create: boolean; edit: boolean } }>(`/settings/${kind}`) });
  const data = (ref: Kind): Row[] => refs[REFS.indexOf(ref)]?.data?.items ?? [];
  const config = CONFIG[kind];
  const edit = (row: Row) => nav(`${basePath(kind)}/${row.id}/edit`);
  const remove = (row: Row) => nav(`${basePath(kind)}/${row.id}/delete`);
  const refresh = () => { qc.invalidateQueries({ queryKey: ["settings"] }); qc.invalidateQueries({ queryKey: ["settings-ref"] }); };
  const [showOff, setShowOff] = useState(false);
  const filtered = (q.data?.items ?? []).filter(r => kind !== "users" || showOff || r.is_active !== false).filter(r => kind !== "assignments" || !sp.get("user") || r.user === sp.get("user")).filter(r => !search || JSON.stringify(r).toLowerCase().includes(search.toLowerCase()));
  const label = { users: "user", entities: "entity", projects: "project", sites: "site", assignments: "assignment", delegations: "delegation", roles: "role", organisation: "organisation" }[kind];
  const render = (key: string, value: any) => {
    if (typeof value === "boolean") return value ? "Yes" : "No";
    if (key === "entity" || key === "project") return data(key === "entity" ? "entities" : "projects").find(r => r.id === value)?.name ?? "—";
    return value ?? "—";
  };
  return <>
    <PageHeader title={config.title} sub={config.sub} crumbs={[{ label: "Settings" }, { label: config.title }]} actions={<Space><Button icon={<ReloadOutlined />} onClick={refresh} aria-label="Refresh settings" />{q.data?.permissions.create && <Button type="primary" icon={<PlusOutlined />} onClick={() => nav(`${basePath(kind)}/new`)}>Add {label}</Button>}</Space>} />
    {group.length > 1 && <Tabs activeKey={kind} onChange={key => { setKind(key as Kind); setSp({ tab: key }); setSearch(""); }} items={group.map(k => ({ key: k, label: CONFIG[k].title }))} />}
    {q.isError && <Alert type="error" showIcon message="Could not load settings" description={errorText(q.error)} action={<Button onClick={() => q.refetch()}>Retry</Button>} style={{ marginBottom: 16 }} />}
    {kind === "organisation" ? <OrganisationOverview organisation={q.data?.items[0]} entities={data("entities")} projects={data("projects")} sites={data("sites")} assignments={data("assignments")} edit={() => q.data?.items[0] && edit(q.data.items[0])} entitiesTab={() => { setKind("entities"); setSp({ tab: "entities" }); }} /> : <Card className="card register-card" loading={q.isLoading}>
      <RegisterToolbar exportRows={filtered} title={config.title} count={filtered.length} text={search} onSearch={setSearch} onRefresh={refresh} loading={q.isFetching}/>
      {kind === "users" && (q.data?.items ?? []).some(r => r.is_active === false) && <Checkbox checked={showOff} onChange={e => setShowOff(e.target.checked)} style={{ margin: "4px 0 8px" }}>Show deactivated users ({(q.data?.items ?? []).filter(r => r.is_active === false).length})</Checkbox>}
      {kind === "roles" ? <RoleCards roles={filtered} assignments={data("assignments")} manage={code => { setKind("assignments"); setSp({ tab: "assignments" }); setSearch(code); }} /> : kind === "entities" ? <EntityCards entities={filtered} edit={edit} /> : kind === "users" ? <UsersDirectory users={filtered} assignments={data("assignments")} entities={data("entities")} edit={edit} /> : kind === "assignments" ? <AssignmentDirectory assignments={filtered} projects={data("projects")} sites={data("sites")} userId={sp.get("user")} edit={edit} revoke={remove} /> : <Table<Row> rowKey="id" loading={q.isLoading} dataSource={filtered} scroll={{ x: 850 }} pagination={{ defaultPageSize: 20, showSizeChanger: true, position: ["bottomCenter"] }} locale={{ emptyText: <Empty description={`No ${config.title.toLowerCase()} found`} /> }} columns={[
        ...config.columns.map(key => ({ title: LABELS[key] ?? key, dataIndex: key, key, render: (value: any) => render(key, value) })),
        { title: "Actions", key: "actions", fixed: "right", width: compact ? 72 : 145, render: (_, row) => <TableActions record={row.name || row.delegateName || "record"} actions={[
          {key:"view",label:"View record",icon:<EyeOutlined />,onClick:()=>nav(`${basePath(kind)}/${row.id}`)},
          ...(row.permissions?.edit ? [{key:"edit",label:"Edit record",icon:<EditOutlined />,onClick:()=>edit(row)}] : []),
          ...(row.permissions?.delete ? [{key:"delete",label:"Delete record",icon:<DeleteOutlined />,danger:true,onClick:()=>remove(row)}] : []),
        ]} /> },
      ]} />}
    </Card>}
  </>;
}
