import { Button, Card, Col, Descriptions, Empty, Progress, Row, Segmented, Space, Tag, Typography } from "antd";
import { ApartmentOutlined, ArrowRightOutlined, BankOutlined, CheckCircleFilled, DownloadOutlined, EditOutlined, GlobalOutlined, MailOutlined, PhoneOutlined, SafetyCertificateOutlined, TeamOutlined } from "@ant-design/icons";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import dayjs from "dayjs";

type Item = Record<string, any>;
export const APICON_PROFILE = "https://apicon.in/media/company_profiles/apicon-final.pdf";

export function RoleCards({ roles, assignments, manage }: { roles: Item[]; assignments: Item[]; manage: (code: string) => void }) {
  const nav = useNavigate();
  const [filter, setFilter] = useState("All roles");
  const filtered = roles.filter(r => filter === "All roles" || (filter === "Privileged" ? r.is_privileged : filter === "External" ? r.is_external : !r.is_privileged && !r.is_external));
  return <>
    <Segmented className="admin-role-filter" value={filter} onChange={v => setFilter(String(v))} options={["All roles", "Operational", "Privileged", "External"]} />
    <div className="admin-role-grid">{filtered.map(role => {
      const members = new Set(assignments.filter(a => a.role === role.code && !a.is_revoked && !dayjs(a.valid_from).isAfter(dayjs(), "day") && (!a.valid_to || !dayjs(a.valid_to).isBefore(dayjs(), "day"))).map(a => a.user)).size;
      return <Card key={role.code} className="admin-role-card">
        <div className="admin-card-top"><span className={`admin-tile ${role.is_privileged ? "purple" : role.is_external ? "teal" : ""}`}>{role.is_external ? <GlobalOutlined /> : role.is_privileged ? <SafetyCertificateOutlined /> : <TeamOutlined />}</span><Tag bordered={false} color={role.is_privileged ? "purple" : role.is_external ? "cyan" : "blue"}>{role.is_privileged ? "Privileged" : role.is_external ? "External" : "Operational"}</Tag></div>
        <h3>{role.name}</h3><span className="admin-role-code">{role.code}</span>
        <p>{role.description}</p>
        <div className="admin-role-stats"><span><b>{new Set(role.grants.map((g: Item) => g.resource)).size}</b> resources</span><span><b>{role.grants.length}</b> permissions</span><span><b>{members}</b> users in scope</span></div>
        <div className="admin-card-actions"><Button type="primary" ghost onClick={() => nav(`/settings/permissions?role=${encodeURIComponent(role.code)}`)}>Permission matrix <ArrowRightOutlined /></Button><Button type="text" onClick={() => manage(role.code)}>Assignments</Button></div>
      </Card>;
    })}</div>
    {!filtered.length && <Empty description="No roles match your search" />}
  </>;
}

export function OrganisationOverview({ organisation: org, entities, projects, sites, assignments, edit, entitiesTab }: {
  organisation?: Item; entities: Item[]; projects: Item[]; sites: Item[]; assignments: Item[]; edit: () => void; entitiesTab: () => void;
}) {
  const nav = useNavigate();
  if (!org) return <Card loading />;
  const completeProfile = !!(org.name && org.email && org.phone && org.address);
  const steps = [
    { title: "Company profile", sub: "Contact, address and regional preferences", done: completeProfile, action: edit },
    { title: "Legal entities", sub: "Companies, GST and base currency", done: entities.some(e => e.is_active), action: entitiesTab },
    { title: "Projects & sites", sub: "Operating projects and site locations", done: projects.length > 0 && sites.length > 0, action: () => nav("/settings/projects") },
    { title: "People & access", sub: "Users and dated role assignments", done: assignments.some(a => !a.is_revoked && a.role !== "SUPER_ADMIN"), action: () => nav("/settings/roles") },
  ];
  const percent = Math.round(steps.filter(s => s.done).length / steps.length * 100);
  const profile = org.company_profile_url || (org.code === "APICON" ? APICON_PROFILE : "");
  return <>
    <div className="org-hero"><div className="org-hero-brand"><span className="org-logo"><img src="/logo.png" alt="Apicon" /></span><div><span className="admin-eyebrow">YOUR ORGANISATION</span><h2>{org.name}</h2><Space wrap><Tag bordered={false}>{org.code}</Tag><span>{org.city || "Company workspace"}{org.state ? `, ${org.state}` : ""}</span></Space></div></div>
      <Space wrap>{profile && <Button icon={<DownloadOutlined />} href={profile === APICON_PROFILE ? "/documents/apicon-company-profile.pdf" : profile} download={profile === APICON_PROFILE ? "Apicon-Company-Profile.pdf" : undefined} target={profile === APICON_PROFILE ? undefined : "_blank"} rel="noreferrer">Download company profile</Button>}{org.permissions?.edit && <Button type="primary" icon={<EditOutlined />} onClick={edit}>Edit company profile</Button>}</Space>
    </div>
    <Row gutter={[20, 20]}>
      <Col xs={24} lg={16}>
        <Card className="card org-details" title={<Space><BankOutlined />Company details</Space>}>
          <Descriptions column={{ xs: 1, md: 2 }} layout="vertical" colon={false}>
            <Descriptions.Item label="Registered / display name">{org.name}</Descriptions.Item><Descriptions.Item label="Registration number">{org.registration_number || <span className="admin-missing">Not added</span>}</Descriptions.Item>
            <Descriptions.Item label="Work email">{org.email || <span className="admin-missing">Not added</span>}</Descriptions.Item><Descriptions.Item label="Phone">{org.phone || <span className="admin-missing">Not added</span>}</Descriptions.Item>
            <Descriptions.Item label="Website">{org.website ? <a href={org.website} target="_blank" rel="noreferrer">{org.website}</a> : "Not added"}</Descriptions.Item><Descriptions.Item label="PAN">{org.pan || "Not added"}</Descriptions.Item>
            <Descriptions.Item label="Registered address" span={2}>{[org.address, org.city, org.state, org.pincode, org.country].filter(Boolean).join(", ") || "Not added"}</Descriptions.Item>
          </Descriptions>
        </Card>
        <Card className="card" title="Regional preferences" style={{ marginTop: 20 }}><Descriptions column={{ xs: 1, md: 2 }} layout="vertical" colon={false}><Descriptions.Item label="Organisation timezone">{org.timezone}</Descriptions.Item><Descriptions.Item label="Financial year starts">{dayjs().month((org.financial_year_start_month || 4) - 1).format("MMMM")}</Descriptions.Item></Descriptions><Typography.Text type="secondary">Financial-year preferences apply to new document numbering; existing issued numbers are preserved.</Typography.Text></Card>
      </Col>
      <Col xs={24} lg={8}>
        <Card className="card setup-guide" title="Setup checklist"><div className="setup-progress"><Typography.Text strong>{steps.filter(s => s.done).length} of 4 steps ready</Typography.Text><Progress percent={percent} strokeColor="#465AA3" size="small" /></div><div className="setup-steps">{steps.map((step, i) => <button key={step.title} onClick={step.action}><span className={`setup-step-icon ${step.done ? "done" : ""}`}>{step.done ? <CheckCircleFilled /> : i + 1}</span><span><b>{step.title}</b><small>{step.sub}</small></span><ArrowRightOutlined /></button>)}</div></Card>
      </Col>
    </Row>
    <div className="admin-summary-row">{[{ label: "Legal entities", value: entities.length, icon: <BankOutlined />, action: entitiesTab }, { label: "Projects", value: projects.length, icon: <ApartmentOutlined />, action: () => nav("/settings/projects") }, { label: "Sites", value: sites.length, icon: <GlobalOutlined />, action: () => nav("/settings/projects?tab=sites") }, { label: "Role assignments", value: assignments.filter(a => !a.is_revoked).length, icon: <SafetyCertificateOutlined />, action: () => nav("/settings/roles?tab=assignments") }].map(item => <button key={item.label} onClick={item.action}><span className="admin-tile">{item.icon}</span><span><b>{item.value}</b><small>{item.label}</small></span><ArrowRightOutlined /></button>)}</div>
  </>;
}

export function EntityCards({ entities, edit }: { entities: Item[]; edit: (row: Item) => void }) {
  return <div className="admin-entity-grid">{entities.map(entity => <Card key={entity.id} className="admin-role-card"><div className="admin-card-top"><span className="admin-tile"><BankOutlined /></span><Tag color={entity.is_active ? "green" : "default"}>{entity.is_active ? "Active" : "Inactive"}</Tag></div><h3>{entity.name?.trim() || <span className="admin-missing">{entity.code} · name not added</span>}</h3><Typography.Text type="secondary">{entity.code} · {entity.base_currency}</Typography.Text><Descriptions size="small" column={1} style={{ marginTop: 20 }}><Descriptions.Item label="GSTIN">{entity.gstin || "Not added"}</Descriptions.Item><Descriptions.Item label="PAN">{entity.pan || "Not added"}</Descriptions.Item><Descriptions.Item label="Email">{entity.email || "Not added"}</Descriptions.Item></Descriptions>{entity.permissions?.edit && <Button icon={<EditOutlined />} onClick={() => edit(entity)}>Manage entity</Button>}</Card>)}{!entities.length && <Empty description="Add your first legal entity" />}</div>;
}
