import { useState } from "react";
import { Avatar, Button, Descriptions, Drawer, Empty, Segmented, Select, Space, Tag, Tooltip, Typography } from "antd";
import { Table } from "../../components/DataTable";
import { ApartmentOutlined, CalendarOutlined, CheckCircleOutlined, EditOutlined, EyeOutlined, DeleteOutlined, SafetyCertificateOutlined, StopOutlined, TeamOutlined, UserAddOutlined, UserOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import TableActions, { useCompactTableActions } from "../../components/TableActions";
import { initials } from "../../lib/nav";
type Row = Record<string, any>;
const nice = (s: string) => s.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
function Summary({ cards }: { cards: { label: string; value: number; icon: React.ReactNode; tone?: string }[] }) {
  return <div className="directory-summary">{cards.map(card => <div key={card.label} className="directory-kpi"><span className={`admin-tile ${card.tone || ""}`}>{card.icon}</span><div><span>{card.label}</span><b>{card.value}</b></div></div>)}</div>;
}
export function UsersDirectory({ users, assignments, entities, edit }: { users: Row[]; assignments: Row[]; entities: Row[]; edit: (row: Row) => void }) {
  const [filter, setFilter] = useState("All users");
  const nav = useNavigate();
  const compact = useCompactTableActions();
  const rows = users.filter(u => filter === "All users" || (filter === "Active" ? u.is_active : filter === "Inactive" ? !u.is_active : !u.assignments.length));
  return <>
    <Summary cards={[{ label: "Total users", value: users.length, icon: <TeamOutlined /> }, { label: "Active accounts", value: users.filter(u => u.is_active).length, icon: <CheckCircleOutlined />, tone: "teal" }, { label: "Without a role", value: users.filter(u => !u.assignments.length).length, icon: <UserAddOutlined />, tone: "purple" }, { label: "Inactive accounts", value: users.filter(u => !u.is_active).length, icon: <StopOutlined /> }]} />
    <div className="directory-filter"><Segmented value={filter} onChange={v => setFilter(String(v))} options={["All users", "Active", "Inactive", "Without a role"]} /><Typography.Text type="secondary">{rows.length} accounts</Typography.Text></div>
    <Table<Row> className="directory-table" rowKey="id" dataSource={rows} scroll={{ x: 860 }} pagination={{ defaultPageSize: 20, showSizeChanger: true, position: ["bottomCenter"] }} locale={{ emptyText: <Empty description="No users match these filters" /> }} columns={[
      { title: "User", key: "user", width: 270, render: (_, row) => <button className="directory-person" onClick={() => nav(`/settings/users/${row.id}`)}><Avatar size={40} className="directory-avatar">{initials(row.name)}</Avatar><span><b>{row.name}</b><small>{row.email}</small></span></button> },
      { title: "Roles", dataIndex: "assignments", width: 280, render: roles => <Space size={[4,4]} wrap>{roles.length ? [...new Set(roles as string[])].map(role => <Tag key={role} bordered={false} color="blue">{nice(role)}</Tag>) : <Tag bordered={false}>Not assigned</Tag>}</Space> },
      { title: "Status", dataIndex: "is_active", width: 110, render: active => <Tag bordered={false} color={active ? "green" : "default"}>{active ? "Active" : "Inactive"}</Tag> },
      { title: "Last sign-in", dataIndex: "last_login", width: 160, render: value => value ? <span className="directory-date">{dayjs(value).format("DD MMM YYYY")}<small>{dayjs(value).format("hh:mm A")}</small></span> : <Typography.Text type="secondary">Not signed in</Typography.Text> },
      { title: "Actions", key: "actions", fixed: "right", width: compact ? 72 : 160, render: (_, row) => <TableActions record={row.name} actions={[
        {key:"view",label:"View profile",aria:`View ${row.name}`,icon:<EyeOutlined />,onClick:()=>nav(`/settings/users/${row.id}`)},
        ...(row.permissions?.edit ? [{key:"edit",label:"Edit user",aria:`Edit ${row.name}`,icon:<EditOutlined />,onClick:()=>edit(row)}] : []),
        {key:"access",label:"Manage access",aria:`Manage access for ${row.name}`,icon:<SafetyCertificateOutlined />,onClick:()=>nav(`/settings/assignments?user=${row.id}`)},
        ...(row.permissions?.delete ? [{key:"delete",label:"Delete user",aria:`Delete ${row.name}`,icon:<DeleteOutlined />,danger:true,onClick:()=>nav(`/settings/users/${row.id}/delete`)}] : []),
      ]} /> },
    ]} />

  </>;
}
function accessStatus(row: Row) {
  if (row.is_revoked) return "Revoked";
  if (dayjs(row.valid_from).isAfter(dayjs(), "day")) return "Upcoming";
  if (row.valid_to && dayjs(row.valid_to).isBefore(dayjs(), "day")) return "Expired";
  return "Active";
}
export function AssignmentDirectory({ assignments, projects, sites, userId, edit, revoke }: { assignments: Row[]; projects: Row[]; sites: Row[]; userId?: string | null; edit: (row: Row) => void; revoke: (row: Row) => void }) {
  const [filter, setFilter] = useState("All assignments");
  const [entity, setEntity] = useState<string>();
  const [role, setRole] = useState<string>();
  const nav = useNavigate();
  const compact = useCompactTableActions();
  const scoped = assignments.filter(a => !userId || a.user === userId);
  const rows = scoped.filter(a => (filter === "All assignments" || accessStatus(a) === filter) && (!entity || a.entity === entity) && (!role || a.role === role));
  const entities = [...new Map(scoped.map(a => [a.entity, { value: a.entity, label: a.entityName }])).values()];
  const roles = [...new Map(scoped.map(a => [a.role, { value: a.role, label: a.roleName }])).values()];
  return <>
    <Summary cards={[{ label: "Total assignments", value: scoped.length, icon: <SafetyCertificateOutlined /> }, { label: "Active access", value: scoped.filter(a => accessStatus(a) === "Active").length, icon: <CheckCircleOutlined />, tone: "teal" }, { label: "Upcoming", value: scoped.filter(a => accessStatus(a) === "Upcoming").length, icon: <CalendarOutlined />, tone: "purple" }, { label: "Expired or revoked", value: scoped.filter(a => ["Revoked", "Expired"].includes(accessStatus(a))).length, icon: <StopOutlined /> }]} />
    <div className="directory-filter"><div className="directory-segments"><Segmented value={filter} onChange={v => setFilter(String(v))} options={["All assignments", "Active", "Upcoming", "Expired", "Revoked"]} /></div><Space wrap><Select aria-label="Filter assignments by entity" allowClear placeholder="All entities" options={entities} value={entity} onChange={setEntity} style={{ width: 180 }} /><Select aria-label="Filter assignments by role" allowClear showSearch optionFilterProp="label" placeholder="All roles" options={roles} value={role} onChange={setRole} style={{ width: 180 }} /></Space></div>
    <Table<Row> className="directory-table" rowKey="id" dataSource={rows} scroll={{ x: 1080 }} pagination={{ defaultPageSize: 20, showSizeChanger: true, position: ["bottomCenter"] }} locale={{ emptyText: <Empty description="No assignments match these filters" /> }} columns={[
      { title: "User & role", key: "user", width: 280, render: (_, row) => <button className="directory-person" onClick={() => nav(`/settings/assignments/${row.id}`)}><Avatar size={38} className="directory-avatar">{initials(row.userName)}</Avatar><span><b>{row.userName}</b><small>{row.roleName}</small></span></button> },
      { title: "Access scope", key: "scope", width: 250, render: (_, row) => <div className="directory-scope"><b><ApartmentOutlined /> {row.entityName}</b><span>{row.all_projects ? "All projects & sites" : row.projects.map((id: string) => projects.find(p => p.id === id)?.code).filter(Boolean).join(", ") || "Selected projects"}</span>{!row.all_projects && <small>{row.sites.length ? `${row.sites.length} selected sites` : "All sites within these projects"}</small>}</div> },
      { title: "Validity", key: "validity", width: 180, render: (_, row) => <span className="directory-date">{dayjs(row.valid_from).format("DD MMM YYYY")}<small>to {row.valid_to ? dayjs(row.valid_to).format("DD MMM YYYY") : "No expiry"}</small></span> },
      { title: "Amount ceiling", dataIndex: "amount_ceiling", width: 145, render: value => value === null ? <Typography.Text type="secondary">No ceiling</Typography.Text> : Number(value).toLocaleString("en-IN", { maximumFractionDigits: 2, minimumFractionDigits: 2 }) },
      { title: "Status", key: "status", width: 110, render: (_, row) => { const status = accessStatus(row); return <Tag bordered={false} color={{ Active: "green", Upcoming: "blue", Expired: "orange", Revoked: "default" }[status]}>{status}</Tag>; } },
      { title: "Actions", key: "actions", fixed: "right", width: compact ? 72 : 135, render: (_, row) => <TableActions record={row.userName} actions={[
        {key:"view",label:"View assignment",aria:`View assignment for ${row.userName}`,icon:<EyeOutlined />,onClick:()=>nav(`/settings/assignments/${row.id}`)},
        ...(row.permissions?.edit ? [{key:"edit",label:"Edit assignment",aria:`Edit assignment for ${row.userName}`,icon:<EditOutlined />,onClick:()=>edit(row)}] : []),
        ...(row.permissions?.revoke ? [{key:"revoke",label:"Revoke access",aria:`Revoke assignment for ${row.userName}`,icon:<StopOutlined />,danger:true,onClick:()=>revoke(row)}] : []),
      ]} /> },
    ]} />

  </>;
}
