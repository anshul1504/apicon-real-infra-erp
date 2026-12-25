import { useMemo, useState } from "react";
import { Alert, Button, Card, Input, Segmented, Select, Space, Tag, Tooltip, Typography } from "antd";
import { Table } from "../components/DataTable";
import { ArrowRightOutlined, AuditOutlined, CheckCircleOutlined, ClockCircleOutlined, FieldTimeOutlined, ReloadOutlined, SearchOutlined, SendOutlined, SettingOutlined, WarningOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import { api, errorText } from "../lib/api";
import PageHeader from "../components/PageHeader";
import RegisterOverview from "../components/RegisterOverview";
import { money } from "../components/Charts";
import { State } from "./purchaseReturns/shared";
dayjs.extend(relativeTime);

const human = (s: string) => (s || "").replace(/_/g, " ").replace(/^\w/, c => c.toUpperCase());
const dueTag = (v: string) => {
  if (!v) return <Tag>No deadline</Tag>;
  const h = dayjs(v).diff(dayjs(), "hour", true);
  return <Tooltip title={dayjs(v).format("DD MMM YYYY, HH:mm")}><Tag color={h < 0 ? "red" : h < 24 ? "gold" : "blue"} icon={h < 0 ? <WarningOutlined /> : <ClockCircleOutlined />}>{h < 0 ? `Overdue ${dayjs(v).fromNow(true)}` : `Due ${dayjs(v).fromNow()}`}</Tag></Tooltip>;
};

/** /inbox — approvals waiting on me (with filters), plus what I submitted and what I decided. */
export default function Inbox() {
  const nav = useNavigate();
  const [tab, setTab] = useState("waiting"), [text, setText] = useState(""), [reg, setReg] = useState<string>(), [due, setDue] = useState("all");
  const q = useQuery({ queryKey: ["inbox"], queryFn: () => api<any>("/me/approvals"), refetchInterval: 60_000 });
  const h = useQuery({ queryKey: ["approval-history", tab], queryFn: () => api<any>(`/me/approvals/history?kind=${tab}`), enabled: tab !== "waiting" });
  const items: any[] = q.data?.items ?? [];
  const now = dayjs();
  const overdue = items.filter(t => t.dueAt && dayjs(t.dueAt).isBefore(now)).length, today = items.filter(t => t.dueAt && !dayjs(t.dueAt).isBefore(now) && dayjs(t.dueAt).diff(now, "hour") < 24).length;
  const registers = useMemo(() => [...new Set(items.map(t => t.register || human(t.resource)))].sort(), [items]);
  const rows = items.filter(t => (!reg || (t.register || human(t.resource)) === reg)
    && (due === "all" || (due === "overdue" ? t.dueAt && dayjs(t.dueAt).isBefore(now) : t.dueAt && !dayjs(t.dueAt).isBefore(now) && dayjs(t.dueAt).diff(now, "hour") < 24))
    && (!text.trim() || JSON.stringify(t).toLowerCase().includes(text.trim().toLowerCase())));
  const hist: any[] = (h.data?.items ?? []).filter((t: any) => !text.trim() || JSON.stringify(t).toLowerCase().includes(text.trim().toLowerCase()));
  return <Space direction="vertical" size="middle" className="full-width inbox-page">
    <PageHeader title="Approvals" sub="Pending decisions, your submissions and history" crumbs={[{ label: "Workspace" }, { label: "Approvals" }]}
      actions={<Space wrap><Button icon={<ReloadOutlined spin={q.isFetching || h.isFetching} />} onClick={() => { q.refetch(); h.refetch(); }}>Refresh</Button><Link to="/me/notifications"><Button icon={<SettingOutlined />}>Reminders</Button></Link></Space>} />
    <RegisterOverview loading={q.isLoading} metrics={[
      { label: "Waiting on me", value: items.length, hint: "Pending decisions", tone: "blue", icon: <AuditOutlined />, onClick: () => { setTab("waiting"); setDue("all"); } },
      { label: "Overdue", value: overdue, hint: "Past deadline", tone: "amber", icon: <WarningOutlined />, onClick: () => { setTab("waiting"); setDue("overdue"); } },
      { label: "Due in 24 hours", value: today, hint: "Next 24 hours", tone: "slate", icon: <FieldTimeOutlined />, onClick: () => { setTab("waiting"); setDue("today"); } },
      { label: "Registers", value: registers.length, hint: "Document types", tone: "green", icon: <CheckCircleOutlined /> },
    ]} />
    {(q.isError || h.isError) && <Alert type="error" showIcon message={errorText(q.error || h.error)} />}
    <Card className="card">
      <div className="inbox-toolbar">
        <Segmented value={tab} onChange={v => setTab(String(v))} options={[{ label: <span><AuditOutlined /> Waiting on me {items.length ? `(${items.length})` : ""}</span>, value: "waiting" }, { label: <span><SendOutlined /> Submitted by me</span>, value: "submitted" }, { label: <span><CheckCircleOutlined /> Decided by me</span>, value: "decided" }]} />
        <Space wrap>
          <Input allowClear prefix={<SearchOutlined />} placeholder="Search document, person, stage…" value={text} onChange={e => setText(e.target.value)} style={{ width: 260 }} />
          {tab === "waiting" && <><Select allowClear placeholder="All registers" value={reg} onChange={setReg} style={{ width: 200 }} options={registers.map(r => ({ value: r, label: r }))} />
            <Select value={due} onChange={setDue} style={{ width: 150 }} options={[{ value: "all", label: "Any due date" }, { value: "overdue", label: "Overdue" }, { value: "today", label: "Due in 24 h" }]} /></>}
        </Space>
      </div>
      {tab === "waiting" ? <Table rowKey="taskId" loading={q.isLoading} dataSource={rows} scroll={{ x: 900 }} pagination={{ pageSize: 20, hideOnSinglePage: true }}
        locale={{ emptyText: items.length ? "No approvals match these filters" : <span className="workspace-caught-up"><CheckCircleOutlined /> No pending approvals</span> }}
        onRow={(r: any) => ({ onClick: () => nav(r.link), className: "clickable-row" })}
        columns={[
          { title: "Document", dataIndex: "documentNo", render: (v, r: any) => <div className="vd-name"><Typography.Link>{v}</Typography.Link>{r.title && <small>{r.title}</small>}</div> },
          { title: "Register", render: (_, r: any) => <Tag>{r.register || human(r.resource)}</Tag> },
          { title: "Project", dataIndex: "project", render: v => v || "—" },
          { title: "Your stage", dataIndex: "stage" },
          { title: "Submitted", render: (_, r: any) => <div className="vd-name"><span>{r.submittedBy}</span><small>{r.submittedAt ? dayjs(r.submittedAt).fromNow() : ""}</small></div> },
          { title: "Amount", dataIndex: "amount", align: "right" as const, render: v => v ? money(Number(v)) : "—" },
          { title: "Due", dataIndex: "dueAt", render: dueTag, sorter: (a: any, b: any) => dayjs(a.dueAt).valueOf() - dayjs(b.dueAt).valueOf(), defaultSortOrder: "ascend" as const },
          { title: "", width: 110, render: (_, r: any) => <Button type="primary" size="small" onClick={e => { e.stopPropagation(); nav(r.link); }}>Review <ArrowRightOutlined /></Button> },
        ]} />
        : <Table rowKey="id" loading={h.isLoading} dataSource={hist} scroll={{ x: 900 }} pagination={{ pageSize: 20, hideOnSinglePage: true }}
          locale={{ emptyText: tab === "submitted" ? "You haven’t sent anything for approval yet" : "You haven’t decided any approvals yet" }}
          onRow={(r: any) => ({ onClick: () => nav(r.link), className: "clickable-row" })}
          columns={[
            { title: "Document", dataIndex: "documentNo", render: v => <Typography.Link>{v}</Typography.Link> },
            { title: "Register", dataIndex: "register", render: v => <Tag>{v}</Tag> },
            ...(tab === "submitted"
              ? [{ title: "Now", render: (_: any, r: any) => r.workflow === "in_review" ? <div className="vd-name"><span>{r.stage || "In review"}</span>{r.waitingFor && <small>Waiting for {r.waitingFor}</small>}</div> : <State value={r.status} /> },
                 { title: "Sent", dataIndex: "at", render: (v: string) => v ? dayjs(v).format("DD MMM YYYY, HH:mm") : "—" }]
              : [{ title: "Stage", dataIndex: "stage" }, { title: "Your decision", render: (_: any, r: any) => <div className="vd-name"><Tag color={/approve|accept|release|post/.test(r.decision) ? "green" : /reject|return/.test(r.decision) ? "red" : "blue"}>{human(r.decision)}</Tag>{r.note && <small>{r.note}</small>}</div> },
                 { title: "Decided", dataIndex: "at", render: (v: string) => v ? dayjs(v).format("DD MMM YYYY, HH:mm") : "—" }]),
            { title: "Status", dataIndex: "status", render: (v: string) => <State value={v} /> },
            { title: "Amount", dataIndex: "amount", align: "right" as const, render: (v: any) => v ? money(Number(v)) : "—" },
          ]} />}
    </Card>
  </Space>;
}
