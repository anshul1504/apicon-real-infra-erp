import { Button, Card, Col, Row, Space, Tag, Typography } from "antd";
import { ApartmentOutlined, AppstoreOutlined, AuditOutlined, BranchesOutlined, CloudUploadOutlined, DatabaseOutlined, FieldNumberOutlined, KeyOutlined,
  LockOutlined, MobileOutlined, QrcodeOutlined, SafetyCertificateOutlined, ShopOutlined, SwapOutlined, TeamOutlined, UserAddOutlined, BarChartOutlined, BookOutlined, PartitionOutlined, RightOutlined } from "@ant-design/icons";
import { useQueries } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import type { ReactNode } from "react";
import PageHeader from "../../components/PageHeader";
import RegisterOverview from "../../components/RegisterOverview";
import { api } from "../../lib/api";
import { usePins, togglePin } from "../../lib/pins";

type Tile = { to: string; label: string; hint: string; icon: ReactNode };
const SECTIONS: { title: string; tiles: Tile[] }[] = [
  { title: "People & access", tiles: [
    { to: "/settings/access", label: "Roadmap & access", hint: "Company setup step by step; job profiles — who does what", icon: <PartitionOutlined /> },
    { to: "/settings/users", label: "Users", hint: "Add people, temporary password, activate / deactivate", icon: <TeamOutlined /> },
    { to: "/settings/assignments", label: "Role assignments", hint: "Who can do what, in which company / project / site", icon: <SafetyCertificateOutlined /> },
    { to: "/settings/roles", label: "Roles", hint: "Role templates and what each can see", icon: <KeyOutlined /> },
    { to: "/settings/permissions", label: "Permission matrix", hint: "Role × module grid, masked fields", icon: <LockOutlined /> },
    { to: "/settings/delegations", label: "Delegations", hint: "Hand over approvals during leave", icon: <SwapOutlined /> } ] },
  { title: "Company & projects", tiles: [
    { to: "/settings/company", label: "Companies & entities", hint: "GSTIN, PAN, address, logo, company documents", icon: <ApartmentOutlined /> },
    { to: "/settings/projects", label: "Projects & sites", hint: "Projects, sites and site GPS location", icon: <PartitionOutlined /> },
    { to: "/settings/approvals", label: "Approval workflows", hint: "Stages, approvers and amount limits", icon: <BranchesOutlined /> },
    { to: "/settings/numbering", label: "Document numbering", hint: "PO / bill / voucher number series", icon: <FieldNumberOutlined /> } ] },
  { title: "Masters", tiles: [
    { to: "/settings/items", label: "Items & UOM", hint: "Material master, units, HSN", icon: <AppstoreOutlined /> },
    { to: "/settings/warehouses", label: "Warehouses & bins", hint: "Site stores and bin locations", icon: <ShopOutlined /> },
    { to: "/settings/wbs", label: "Work breakdown", hint: "WBS codes for cost & progress", icon: <DatabaseOutlined /> },
    { to: "/settings/accounts", label: "Chart of accounts", hint: "Ledgers and groups (Tally mapping)", icon: <BookOutlined /> },
    { to: "/settings/qr", label: "QR codes", hint: "Site, gate and asset QR routes", icon: <QrcodeOutlined /> } ] },
  { title: "Data & apps", tiles: [
    { to: "/settings/go-live-data", label: "Go-live data", hint: "Import employees, vendors, items, openings from Excel", icon: <CloudUploadOutlined /> },
    { to: "/settings/data-entry", label: "Data-entry metrics", hint: "Who is entering data, where it lags", icon: <BarChartOutlined /> },
    { to: "/settings/mobile-app", label: "Mobile app", hint: "Android app access, version and maintenance", icon: <MobileOutlined /> },
    { to: "/reports/audit", label: "Audit trail", hint: "Every change with who, when and why", icon: <AuditOutlined /> } ] },
];

export default function SettingsHome() {
  const nav = useNavigate(); const { pinned } = usePins();
  const [u, a, e, p] = useQueries({ queries: ["users", "assignments", "entities", "projects"].map(k => ({ queryKey: ["settings", k], queryFn: () => api<{ items: any[] }>(`/settings/${k}`) })) });
  const users = u.data?.items ?? [], asg = a.data?.items ?? [];
  const active = users.filter(x => x.is_active);
  const noRole = active.filter(x => !x.assignments?.length).length;
  const pending = active.filter(x => x.must_change_password).length;
  return <Space direction="vertical" size={16} className="full-width">
    <PageHeader title="Settings" sub="People, access, company setup and masters" crumbs={[{ label: "Settings" }]}
      actions={<Space wrap><Button icon={<SafetyCertificateOutlined />} onClick={() => nav("/settings/assignments/new")}>Assign role</Button><Button type="primary" icon={<UserAddOutlined />} onClick={() => nav("/settings/users/new")}>New user</Button></Space>} />
    <RegisterOverview loading={u.isLoading} metrics={[
      { label: "Active users", value: String(active.length), hint: `${users.length - active.length} inactive`, tone: "blue" },
      { label: "Without a role", value: String(noRole), hint: noRole ? "Assign a role so they can work" : "Everyone has access", tone: noRole ? "amber" : "green" },
      { label: "Yet to set password", value: String(pending), hint: "Signed in with a temporary password", tone: pending ? "amber" : "green" },
      { label: "Companies · projects", value: `${(e.data?.items ?? []).filter((x: any) => x.is_active !== false).length} · ${(p.data?.items ?? []).length}`, hint: `${asg.filter((x: any) => !x.is_revoked).length} role assignments` }]} />
    {SECTIONS.map(s => <Card key={s.title} className="card" title={s.title} size="small">
      <Row gutter={[12, 12]}>{s.tiles.map(t => <Col key={t.to} xs={24} sm={12} lg={8} xl={6}>
        <div className="settings-tile" role="button" tabIndex={0} onClick={() => nav(t.to)} onKeyDown={ev => ev.key === "Enter" && nav(t.to)}>
          <span className="settings-tile-icon">{t.icon}</span>
          <span className="settings-tile-text"><b>{t.label}{t.to === "/settings/users" && noRole > 0 && <Tag color="orange" style={{ marginLeft: 6 }}>{noRole}</Tag>}</b><small>{t.hint}</small></span>
          <button className="pin settings-tile-pin" aria-label={pinned.includes(t.to) ? "Unpin" : "Pin"} onClick={ev => { ev.stopPropagation(); togglePin(t.to); }}>{pinned.includes(t.to) ? "★" : "☆"}</button>
          <RightOutlined className="settings-tile-go" />
        </div></Col>)}</Row>
    </Card>)}
    <Typography.Text type="secondary" style={{ fontSize: 12 }}>Tip: press Ctrl K anywhere and type a settings name.</Typography.Text>
  </Space>;
}
