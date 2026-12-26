/** ORG-05: company progression (who gives which data, how far each step is) + "who does what" by job profile, with one-click access. */
import { useState } from "react";
import { Alert, App, Button, Card, Col, Empty, Modal, Progress, Row, Select, Space, Tabs, Tag, Typography } from "antd";
import { Table } from "../../components/DataTable";
import { ArrowRightOutlined, CheckCircleFilled, KeyOutlined, TeamOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api, errorText } from "../../lib/api";
import PageHeader from "../../components/PageHeader";

type Step = { key: string; title: string; owner: string; ownerKey: string; data: string; link: string; done: number; total: number; percent: number; status: string };
type Person = { id: string; code: string; name: string; designation: string; userId: string | null; hasAccess: boolean; missing: string[] };
type Profile = { key: string; label: string; who: string; summary: string; roles: string[]; privileged: string[]; canDo: { module: string; view: boolean; create: boolean; approve: boolean }[]; people: Person[] };
const tone = (p: number) => (p >= 100 ? "#367A3F" : p > 0 ? "#465AA3" : "#FFB539");

function Roadmap() {
  const q = useQuery({ queryKey: ["access-roadmap"], queryFn: () => api<{ steps: Step[]; next: string | null; percent: number }>("/access/roadmap") });
  const d = q.data;
  return <Card className="card" loading={q.isLoading} title={<Space><Progress type="circle" size={44} percent={d?.percent ?? 0} strokeColor="#465AA3" /><span>Company setup — step by step</span></Space>}>
    <Typography.Paragraph type="secondary" style={{ marginTop: -4 }}>Each step needs data from one person. Finish them in order; the next pending step is highlighted.</Typography.Paragraph>
    <div style={{ display: "grid", gap: 10 }}>
      {(d?.steps ?? []).map((s, i) => <div key={s.key} style={{ display: "grid", gridTemplateColumns: "36px minmax(0, 1fr) auto", gap: 12, alignItems: "center", padding: "10px 12px", border: `1px solid ${d?.next === s.key ? "#465AA3" : "#E9EDF5"}`, borderRadius: 10, background: d?.next === s.key ? "#F3F5FB" : "#fff" }}>
        <span style={{ width: 32, height: 32, borderRadius: 16, display: "grid", placeItems: "center", background: s.percent >= 100 ? "#E8F3EA" : "#F3F4F6", color: s.percent >= 100 ? "#367A3F" : "#4D5765", fontWeight: 600 }}>{s.percent >= 100 ? <CheckCircleFilled /> : i + 1}</span>
        <div><b>{s.title}</b> <Tag bordered={false} color="blue" style={{ marginLeft: 6 }}>{s.owner}</Tag>{d?.next === s.key && <Tag color="gold">Next</Tag>}
          <div className="muted" style={{ fontSize: 13 }}>Data: {s.data}</div>
          <div style={{ display: "flex", gap: 10, alignItems: "center" }}><Progress percent={s.percent} size="small" strokeColor={tone(s.percent)} style={{ width: 160, margin: 0 }} /><small className="muted">{s.status}</small></div></div>
        <Link to={s.link}><Button size="small" type={d?.next === s.key ? "primary" : "default"}>Open <ArrowRightOutlined /></Button></Link>
      </div>)}
    </div></Card>;
}

function GiveAccess({ p, person, onClose }: { p: Profile; person: Person; onClose: () => void }) {
  const qc = useQueryClient(), { message } = App.useApp(), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const go = async () => {
    setBusy(true); setError("");
    try { const r: any = await api(`/access/users/${person.userId}/job-profile`, { method: "POST", body: { profile: p.key } }); message.success(r.granted.length ? `${person.name} now has ${p.label} access` : "Access was already complete"); qc.invalidateQueries({ queryKey: ["access-profiles"] }); onClose(); }
    catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };
  return <Modal open title={`Give ${p.label} access`} okText="Give access" confirmLoading={busy} onOk={go} onCancel={onClose}>
    {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
    <p><b>{person.code} · {person.name}</b> — {person.designation}</p><p className="muted">{p.summary}</p>
    {p.privileged.length > 0 && <Alert type="warning" showIcon message="Includes finance / HR approval rights — this person will verify each sign-in by email." />}</Modal>;
}

function Profiles() {
  const q = useQuery({ queryKey: ["access-profiles"], queryFn: () => api<{ items: Profile[]; canApply: boolean }>("/access/job-profiles") });
  const [give, setGive] = useState<{ p: Profile; person: Person }>(), [filter, setFilter] = useState<string>();
  const items = (q.data?.items ?? []).filter(p => !filter || p.key === filter);
  return <Space direction="vertical" className="full-width">
    <Card className="card" size="small"><Space wrap><Select allowClear placeholder="All job profiles" style={{ minWidth: 240 }} value={filter} onChange={setFilter} options={(q.data?.items ?? []).map(p => ({ value: p.key, label: `${p.label} (${p.people.length})` }))} />
      <Typography.Text type="secondary">Pick a job profile instead of individual roles. People are matched by their designation.</Typography.Text></Space></Card>
    {q.isLoading ? <Card loading /> : <Row gutter={[16, 16]}>{items.map(p => <Col key={p.key} xs={24} xl={12}><Card className="card" title={<Space><TeamOutlined />{p.label}<Tag bordered={false}>{p.people.length} people</Tag></Space>} extra={p.privileged.length > 0 && <Tag color="gold">Approval rights</Tag>}>
      <p style={{ marginTop: 0 }}>{p.summary}</p><p className="muted" style={{ marginTop: -6 }}>For: {p.who}</p>
      <Table size="small" pagination={false} rowKey="module" dataSource={p.canDo} columns={[{ title: "Module", dataIndex: "module" }, ...(["view", "create", "approve"] as const).map(k => ({ title: k === "view" ? "See" : k === "create" ? "Enter" : "Approve", dataIndex: k, width: 80, align: "center" as const, render: (v: boolean) => v ? <CheckCircleFilled style={{ color: "#367A3F" }} /> : <span className="muted">—</span> }))]} />
      <div style={{ marginTop: 12 }}>{p.people.length ? p.people.map(x => <div key={x.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "6px 0", borderTop: "1px solid #F3F4F6" }}>
        <Link to={`/hr/employees/${x.id}`}>{x.code} · {x.name} <small className="muted">{x.designation}</small></Link>
        {!x.userId ? <Link to={`/hr/employees/${x.id}`}><Tag>No login</Tag></Link> : x.hasAccess ? <Tag color="green">Access ready</Tag> : q.data?.canApply ? <Button size="small" icon={<KeyOutlined />} onClick={() => setGive({ p, person: x })}>Give access</Button> : <Tag color="orange">Access pending</Tag>}
      </div>) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No employee with this designation yet" />}</div>
    </Card></Col>)}</Row>}
    {give && <GiveAccess p={give.p} person={give.person} onClose={() => setGive(undefined)} />}
  </Space>;
}

type DRow = { designation: string; key: string; count: number; withLogin: number; needAccess: number; noLogin: number; profile: string; auto: string; overridden: boolean; label: string; roles: string[] };
function ByDesignation() {
  const qc = useQueryClient(), { message, modal } = App.useApp(), [busy, setBusy] = useState<string>();
  const q = useQuery({ queryKey: ["access-designations"], queryFn: () => api<{ items: DRow[]; profiles: { value: string; label: string; roles: string[] }[]; canEdit: boolean }>("/access/designation-roles") });
  const rows = q.data?.items ?? [], edit = !!q.data?.canEdit, need = rows.reduce((a, r) => a + r.needAccess, 0), nolog = rows.reduce((a, r) => a + r.noLogin, 0);
  const refresh = () => { qc.invalidateQueries({ queryKey: ["access-designations"] }); qc.invalidateQueries({ queryKey: ["access-profiles"] }); };
  const setProfile = async (r: DRow, profile: string) => {
    setBusy(r.key); try { await api("/access/designation-roles", { method: "POST", body: { designation: r.designation, profile: profile === r.auto ? "" : profile } }); refresh(); }
    catch (e) { message.error(errorText(e)); } finally { setBusy(undefined); }
  };
  const apply = (r?: DRow) => modal.confirm({ title: r ? `Give ${r.label} roles to every ${r.designation}?` : "Give every employee with a login the roles of their designation?",
    content: "Roles are only added — roles given by hand stay. People with finance/HR approval rights verify sign-in by email.", okText: "Give roles",
    onOk: async () => { try { const x: any = await api("/access/designation-roles/apply", { method: "POST", body: r ? { designation: r.designation } : {} }); message.success(`${x.people} people checked · ${x.rolesGiven} roles given`); refresh(); } catch (e) { message.error(errorText(e)); } } });
  return <Space direction="vertical" className="full-width">
    <Card className="card" size="small"><Space wrap>
      <Tag color={need ? "orange" : "green"}>{need ? `${need} logins missing roles` : "All logins have their roles"}</Tag>
      {nolog > 0 && <Link to="/hr/employees?login=no"><Tag>{nolog} employees without login</Tag></Link>}
      {edit && <Button type="primary" size="small" icon={<KeyOutlined />} disabled={!need} onClick={() => apply()}>Give roles to all</Button>}
      <Typography.Text type="secondary">New logins created from HR get the profile set here.</Typography.Text></Space></Card>
    <Table size="small" loading={q.isLoading} rowKey="key" dataSource={rows} pagination={false} columns={[
      { title: "Designation", dataIndex: "designation", render: (v: string, r: DRow) => <>{v} {r.overridden && <Tag bordered={false} color="blue">set</Tag>}</> },
      { title: "People", dataIndex: "count", width: 80, align: "center" as const },
      { title: "Job profile", dataIndex: "profile", width: 240, render: (v: string, r: DRow) => edit ? <Select size="small" style={{ width: 220 }} value={v} loading={busy === r.key} onChange={x => setProfile(r, x)} options={(q.data?.profiles ?? []).map(p => ({ value: p.value, label: p.value === r.auto ? `${p.label} (suggested)` : p.label }))} /> : r.label },
      { title: "Roles", dataIndex: "roles", render: (v: string[]) => <Space size={[4, 4]} wrap>{v.map(x => <Tag key={x} bordered={false}>{x.replace(/_/g, " ").toLowerCase()}</Tag>)}</Space> },
      { title: "Logins", key: "l", width: 160, render: (_: any, r: DRow) => r.withLogin ? (r.needAccess ? <Tag color="orange">{r.needAccess}/{r.withLogin} missing</Tag> : <Tag color="green">{r.withLogin} ready</Tag>) : <span className="muted">No login</span> },
      ...(edit ? [{ title: "", key: "a", width: 110, render: (_: any, r: DRow) => r.needAccess > 0 && <Button size="small" onClick={() => apply(r)}>Give roles</Button> }] : []),
    ]} />
  </Space>;
}

export default function AccessGuide() {
  const [sp, setSp] = useSearchParams(), tab = sp.get("tab") ?? "progress";
  return <Space direction="vertical" className="full-width"><PageHeader title="Company roadmap & access" sub="Who gives which data, and who can do what." crumbs={[{ label: "Settings", to: "/settings" }, { label: "Roadmap & access" }]} />
    <Tabs activeKey={tab} onChange={t => setSp({ tab: t })} items={[{ key: "progress", label: "Company progress", children: <Roadmap /> }, { key: "designation", label: "Roles by designation", children: <ByDesignation /> }, { key: "who", label: "Who does what", children: <Profiles /> }]} /></Space>;
}
