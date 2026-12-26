import { Avatar, Button, Card, Col, Descriptions, Empty, Row as GridRow, Space, Tag, Typography } from "antd";
import { ApartmentOutlined, ArrowLeftOutlined, ArrowRightOutlined, CalendarOutlined, CheckCircleOutlined, DeleteOutlined, EditOutlined, MailOutlined, PhoneOutlined, PlusOutlined, SafetyCertificateOutlined, UserAddOutlined, UserOutlined } from "@ant-design/icons";
import { useNavigate, useSearchParams } from "react-router-dom";
import TempPasswordButton from "../../components/TempPassword";
import dayjs from "dayjs";
import UserAvatar from "../../components/UserAvatar";
import ProfilePhotoActions from "../../components/ProfilePhotoActions";
import { useCtx } from "../../lib/context";
import PageHeader from "../../components/PageHeader";
import { initials } from "../../lib/nav";
import type { Row } from "./settingsConfig";
import { useState } from "react";
import { App, Checkbox } from "antd";
import { useQueryClient } from "@tanstack/react-query";
import { api, errorText } from "../../lib/api";

const EXTRA = [["projects", "Projects"], ["procurement", "Stores & purchase"], ["vendors", "Vendors"], ["contracts", "Work & contractors"], ["quality", "Quality"],
  ["sales", "Sales & billing"], ["accounts", "Accounts"], ["labour", "Labour"], ["assets", "Assets"], ["plant", "Plant & machinery"], ["security", "Security & reception"],
  ["policies", "Insurance & policies"], ["hr", "HR"], ["settings", "Settings"]];

/** Modules come from the designation; anything more is given here, on request, by an organisation admin. */
function ExtraModules({ user }: { user: Row }) {
  const { me } = useCtx(); const { message } = App.useApp(); const qc = useQueryClient();
  const admin = (me?.roles ?? []).some((r: string) => ["SUPER_ADMIN", "ORG_ADMIN"].includes(r));
  const [v, setV] = useState<string[]>(user.extra_modules ?? []), [busy, setBusy] = useState(false);
  const dirty = [...v].sort().join() !== [...(user.extra_modules ?? [])].sort().join();
  const save = async () => { setBusy(true); try { await api(`/settings/users/${user.id}`, { method: "PATCH", body: { extra_modules: v, expectedVersion: user.version } }); message.success("Access updated — applies at next page load"); qc.invalidateQueries(); } catch (e) { message.error(errorText(e)); } finally { setBusy(false); } };
  return <Card className="card" title={<Space><SafetyCertificateOutlined />Extra modules</Space>} style={{ marginTop: 20 }}
    extra={admin && dirty && <Button type="primary" size="small" loading={busy} onClick={save}>Save</Button>}>
    <Typography.Text type="secondary" style={{ fontSize: 12, display: "block", marginBottom: 8 }}>Beyond the designation. The person also needs a role for the module.</Typography.Text>
    <Checkbox.Group disabled={!admin} value={v} onChange={(x) => setV(x as string[])} style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 }}
      options={EXTRA.map(([value, label]) => ({ value, label }))} />
  </Card>;
}
import AccessScope from "../../components/AccessScope";

function state(row: Row) {
  if (row.is_revoked) return "Revoked";
  if (dayjs(row.valid_from).isAfter(dayjs(), "day")) return "Upcoming";
  if (row.valid_to && dayjs(row.valid_to).isBefore(dayjs(), "day")) return "Expired";
  return "Active";
}
export default function UserProfileView({ user, assignments, projects, sites, loading }: { user: Row; assignments: Row[]; projects: Row[]; sites: Row[]; loading: boolean }) {
  const nav = useNavigate();
  const { me } = useCtx();
  const access = assignments.filter(a => a.user === user.id);
  const active = access.filter(a => state(a) === "Active");
  const name = user.name || `${user.first_name} ${user.last_name || ""}`.trim();
  const base = `/settings/users/${user.id}`;
  const [scope, setScope] = useState(false);
  const [sp, setSp] = useSearchParams(); const autoIssue = sp.get("issue") === "1" && user.permissions.edit && me?.id !== user.id;
  return <>
    <PageHeader title="User profile" sub="Account details and workspace access." actions={<Space wrap><Button icon={<ArrowLeftOutlined />} onClick={() => nav("/settings/users")}>Back to users</Button>{user.permissions.edit && me?.id !== user.id && user.is_active && <TempPasswordButton path={`/settings/users/${user.id}/temporary-password`} name={name} auto={autoIssue} onDone={() => sp.get("issue") && setSp({}, { replace: true })} />}<Button icon={<UserAddOutlined />} onClick={() => nav("/settings/users/new")}>Create user</Button></Space>} />
    <Card className="profile-hero-card">
      <div className="profile-hero-content"><div className="profile-hero-person"><div className="profile-avatar-wrap"><UserAvatar id={user.id} name={name} hasAvatar={user.has_avatar} version={user.version} size={80}/><span className={user.is_active ? "profile-status-dot active" : "profile-status-dot"} /></div><div><Space wrap><h2>{name}</h2><Tag bordered={false} color={user.is_active ? "green" : "default"}>{user.is_active ? "Active account" : "Inactive account"}</Tag></Space><div className="profile-username">@{user.username}</div><div className="profile-contact-inline"><span><MailOutlined />{user.email}</span>{user.mobile && <span><PhoneOutlined />{user.mobile}</span>}</div></div></div><Space wrap>{me?.id===user.id && <ProfilePhotoActions user={user}/>} {user.permissions.edit && <Button type="primary" icon={<EditOutlined />} onClick={() => nav(`${base}/edit`)}>Edit profile</Button>}{user.permissions.delete && <Button danger icon={<DeleteOutlined />} onClick={() => nav(`${base}/delete`)}>Delete user</Button>}</Space></div>
    </Card>
    <div className="profile-summary-grid">{[{ label: "Active roles", value: new Set(active.map(a => a.role)).size, icon: <SafetyCertificateOutlined /> }, { label: "Legal entities", value: new Set(active.map(a => a.entity)).size, icon: <ApartmentOutlined /> }, { label: "Role assignments", value: access.length, icon: <CheckCircleOutlined /> }].map(item => <Card key={item.label} loading={loading} className="profile-summary"><span className="admin-tile">{item.icon}</span><div><span>{item.label}</span><b>{item.value}</b></div></Card>)}</div>
    <GridRow gutter={[20,20]}>
      <Col xs={24} xl={8}>
        <Card className="card profile-info-card" title={<Space><UserOutlined />Account information</Space>} extra={user.permissions.edit && <Button type="text" icon={<EditOutlined />} aria-label="Edit account information" onClick={() => nav(`${base}/edit`)} />}>
          <Descriptions layout="vertical" column={1} colon={false}><Descriptions.Item label="Full name">{name}</Descriptions.Item><Descriptions.Item label="Username">{user.username}</Descriptions.Item><Descriptions.Item label="Work email">{user.email}</Descriptions.Item><Descriptions.Item label="Mobile">{user.mobile || <Typography.Text type="secondary">Not added</Typography.Text>}</Descriptions.Item><Descriptions.Item label="Job title">{user.job_title || "Not added"}</Descriptions.Item><Descriptions.Item label="Language">{user.preferred_language === "hi" ? "Hindi" : "English"}</Descriptions.Item></Descriptions>
        </Card>
        {!user.is_superuser && <ExtraModules key={user.version} user={user} />}
        {user.bio && <Card className="card" title="About" style={{marginTop:20}}><Typography.Paragraph style={{whiteSpace:"pre-wrap"}}>{user.bio}</Typography.Paragraph></Card>}
        <Card className="card profile-info-card" title={<Space><CalendarOutlined />Account activity</Space>} style={{marginTop:20}}><Descriptions layout="vertical" column={1} colon={false}><Descriptions.Item label="Joined">{dayjs(user.date_joined).format("DD MMM YYYY")}</Descriptions.Item><Descriptions.Item label="Last sign-in">{user.last_login ? dayjs(user.last_login).format("DD MMM YYYY · hh:mm A") : "Not signed in yet"}</Descriptions.Item></Descriptions></Card>
      </Col>
      <Col xs={24} xl={16}>
        <Card className="card profile-access-panel" loading={loading} title={<Space><SafetyCertificateOutlined />Roles & access</Space>} extra={<Space>{user.permissions.edit && me?.id !== user.id && <Button icon={<ApartmentOutlined />} onClick={() => setScope(true)}>Companies, projects & sites</Button>}<Button type="primary" ghost icon={<PlusOutlined />} onClick={() => nav(`/settings/assignments/new?user=${user.id}`)}>Assign role</Button></Space>}>
          <div className="profile-access-grid">{access.map(assignment => {
            const status=state(assignment);
            const projectNames=assignment.projects.map((id:string)=>projects.find(p=>p.id===id)?.name).filter(Boolean);
            const siteNames=assignment.sites.map((id:string)=>sites.find(s=>s.id===id)?.name).filter(Boolean);
            return <div className="profile-access-item" key={assignment.id}><div className="profile-access-top"><span className="admin-tile"><SafetyCertificateOutlined /></span><Tag bordered={false} color={{Active:"green",Upcoming:"blue",Expired:"orange",Revoked:"default"}[status]}>{status}</Tag></div><h3>{assignment.roleName}</h3><div className="profile-access-entity"><ApartmentOutlined />{assignment.entityName}</div><dl><div><dt>Projects</dt><dd>{assignment.all_projects ? "All projects" : projectNames.join(", ") || "Selected projects"}</dd></div><div><dt>Sites</dt><dd>{assignment.sites.length ? siteNames.join(", ") || "Selected sites" : "All sites within assigned projects"}</dd></div><div><dt>Valid until</dt><dd>{assignment.valid_to ? dayjs(assignment.valid_to).format("DD MMM YYYY") : "No expiry"}</dd></div><div><dt>Amount ceiling</dt><dd>{assignment.amount_ceiling === null ? "No ceiling" : Number(assignment.amount_ceiling).toLocaleString("en-IN",{maximumFractionDigits:2})}</dd></div></dl><div className="profile-access-actions"><Button type="link" onClick={()=>nav(`/settings/assignments/${assignment.id}`)}>View assignment <ArrowRightOutlined /></Button><Space size={0}>{assignment.permissions.edit && <Button type="text" icon={<EditOutlined />} aria-label={`Edit ${assignment.roleName} for ${assignment.entityName}`} onClick={()=>nav(`/settings/assignments/${assignment.id}/edit`)} />}{assignment.permissions.delete && <Button danger type="text" icon={<DeleteOutlined />} aria-label={`Revoke ${assignment.roleName} for ${assignment.entityName}`} onClick={()=>nav(`/settings/assignments/${assignment.id}/delete`)} />}</Space></div></div>;
          })}</div>
          {!access.length && <Empty description="No role assignments yet"><Button type="primary" onClick={()=>nav(`/settings/assignments/new?user=${user.id}`)}>Assign first role</Button></Empty>}
          {!!access.length && <Button block className="profile-manage-access" onClick={()=>nav(`/settings/assignments?user=${user.id}`)}>Manage all assignments <ArrowRightOutlined /></Button>}
        </Card>
      </Col>
    </GridRow>
    <AccessScope userId={user.id} open={scope} onClose={() => setScope(false)} />
  </>;
}
