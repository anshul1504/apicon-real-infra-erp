import { useState } from "react";
import { Alert, Button, Card, Empty, Input, Result, Select, Space, Switch, Tag, Tooltip, Typography } from "antd";
import { Table } from "../../components/DataTable";
import { CheckOutlined, MinusOutlined, SafetyCertificateOutlined, InfoCircleOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import PageHeader from "../../components/PageHeader";
import { api, errorText } from "../../lib/api";
import { useCtx } from "../../lib/context";

type Grant = { resource: string; action: string; scope: string; masked_fields: string[] };
type Role = { id: string; code: string; name: string; description: string; is_privileged: boolean; is_external: boolean; grants: Grant[] };
const ACTIONS = ["list", "view", "create_draft", "edit_draft", "submit", "review", "approve", "release", "post", "reverse", "export", "administer", "reserve"];
const pretty = (text: string) => text.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
export default function PermissionMatrix(){return <div className="settings-workspace"><PermissionMatrixWorkspace/></div>;}
function PermissionMatrixWorkspace() {
  const { me } = useCtx();
  const allowed = !!me?.roles.some(r => ["SUPER_ADMIN", "ORG_ADMIN"].includes(r));
  const q = useQuery({ queryKey: ["settings-ref", "roles"], queryFn: () => api<{ items: Role[] }>("/settings/roles"), enabled: allowed });
  const [sp, setSp] = useSearchParams();
  const [filter, setFilter] = useState("");
  const [allActions, setAllActions] = useState(false);
  const nav = useNavigate();
  if (!allowed) return <Result status="403" title="Settings access required" />;
  const roles = q.data?.items ?? [];
  const selected = roles.find(r => r.code === sp.get("role")) ?? roles[0];
  const resources = [...new Set(selected?.grants.map(g => g.resource))].filter(r => r.toLowerCase().includes(filter.toLowerCase())).sort();
  const actions = allActions ? [...new Set([...ACTIONS, ...roles.flatMap(r => r.grants.map(g => g.action))])] : [...new Set(selected?.grants.map(g => g.action) ?? [])].sort((a, b) => ACTIONS.indexOf(a) - ACTIONS.indexOf(b));
  return <>
    <PageHeader title="Permission matrix" sub="Review exactly what each role template allows, including record scope and field restrictions." crumbs={[{ label: "Settings" }, { label: "Permission matrix" }]} actions={<Button onClick={() => nav("/settings/roles")}>Back to role cards</Button>} />
    {q.isError && <Alert type="error" message={errorText(q.error)} style={{ marginBottom: 16 }} />}
    <Card className="card matrix-role-picker"><div><Typography.Text strong>Role template</Typography.Text><p>Choose a role to inspect its configured permissions.</p></div><Select aria-label="Choose role for permission matrix" showSearch optionFilterProp="label" value={selected?.code} onChange={role => setSp({ role })} options={roles.map(r => ({ value: r.code, label: r.name }))} style={{ width: 320, maxWidth: "100%" }} /></Card>
    {selected && <Card className="card matrix-summary"><Space align="start"><span className="admin-tile"><SafetyCertificateOutlined /></span><div><h3>{selected.name}</h3><Space wrap><Tag color="blue">{selected.code}</Tag>{selected.is_privileged && <Tag color="purple">Privileged</Tag>}{selected.is_external && <Tag color="cyan">External</Tag>}<Typography.Text type="secondary">{new Set(selected.grants.map(g => g.resource)).size} resources · {selected.grants.length} permissions</Typography.Text></Space><p>{selected.description}</p></div></Space></Card>}
    <Card className="card matrix-panel">
      <div className="matrix-panel-heading"><div><h3>Resource permissions</h3><span>{resources.length} resources · {selected?.grants.length ?? 0} allowed permissions</span></div><Space><Typography.Text type="secondary">All actions</Typography.Text><Switch size="small" checked={allActions} onChange={setAllActions} aria-label="Show all permission actions" /><Tooltip title="Permissions apply within each user's assigned scope, dates and authority. Manage access through role assignments."><Button type="text" icon={<InfoCircleOutlined />} aria-label="About role permissions" /></Tooltip></Space></div>
      <div className="settings-toolbar"><Space><span className="matrix-allowed"><CheckOutlined /></span><Typography.Text>Allowed by template</Typography.Text><span className="matrix-denied"><MinusOutlined /></span><Typography.Text type="secondary">No grant</Typography.Text></Space><Input.Search aria-label="Search permission resources" placeholder="Find a resource…" value={filter} onChange={e => setFilter(e.target.value)} style={{ maxWidth: 280 }} allowClear /></div>
      <Table rowKey="resource" size="middle" loading={q.isLoading} pagination={false} scroll={{ x: allActions ? 2100 : "max-content" }} locale={{ emptyText: <Empty description={selected?.grants.length ? "No resources match your search" : "No permissions assigned to this role"} /> }} dataSource={resources.map(resource => ({ resource }))} columns={[
        { title: "Resource", dataIndex: "resource", fixed: "left", width: 220, render: pretty },
        ...actions.map(action => ({ title: pretty(action), key: action, width: 105, align: "center" as const, render: (_: unknown, row: { resource: string }) => {
          const grant = selected?.grants.find(g => g.resource === row.resource && g.action === action);
          return grant ? <Tooltip title={`Scope: ${grant.scope}${grant.masked_fields.length ? ` · Masked: ${grant.masked_fields.join(", ")}` : ""}`}><span className="matrix-allowed" aria-label={`${row.resource} ${action} allowed, ${grant.scope} scope`}><CheckOutlined /></span></Tooltip> : <span className="matrix-denied" aria-label={`${row.resource} ${action} not granted`}><MinusOutlined /></span>;
        } })),
        { title: "Scope / masked fields", key: "scope", width: 240, render: (_: unknown, row) => {
          const grants = selected?.grants.filter(g => g.resource === row.resource) ?? [];
          const scopes = [...new Set(grants.map(g => g.scope))];
          const masks = [...new Set(grants.flatMap(g => g.masked_fields))];
          return <><Space wrap>{scopes.map(scope => <Tag key={scope}>{pretty(scope)}</Tag>)}</Space><div className="matrix-mask">{masks.length ? `Masked: ${masks.join(", ")}` : "Standard field access"}</div></>;
        } },
      ]} />
    </Card>
  </>;
}
