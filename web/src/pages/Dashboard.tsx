import { Button, Skeleton, Tag } from "antd";
import {
  ArrowRightOutlined, CheckCircleOutlined, ClockCircleOutlined, EnvironmentOutlined, FileAddOutlined, InboxOutlined,
  PlusOutlined, RollbackOutlined,
} from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import { api } from "../lib/api";
import { useCtx } from "../lib/context";
import { statusColor } from "../lib/theme";

function Kpi({ icon, label, value, hint, tone, onClick }: { icon: JSX.Element; label: string; value?: number; hint: string; tone: string; onClick: () => void }) {
  return (
    <button className={`dk-kpi ${tone}`} onClick={onClick}>
      <div className="top"><span className="lbl">{label}</span><span className="ic">{icon}</span></div>
      <div className="v">{value ?? <Skeleton.Button active size="small" />}</div>
      <div className="hint">{hint} <ArrowRightOutlined /></div>
    </button>
  );
}

function Empty({ icon, title, sub, action }: { icon: JSX.Element; title: string; sub: string; action?: JSX.Element }) {
  return <div className="dk-empty"><span className="ic">{icon}</span><b>{title}</b><span className="sub">{sub}</span>{action}</div>;
}

export default function Dashboard() {
  const { me, entity, project, site } = useCtx();
  const nav = useNavigate();
  const inbox = useQuery({ queryKey: ["inbox"], queryFn: () => api<any>("/me/approvals") });
  const mrs = useQuery({ queryKey: ["mr", project?.id, "all"], enabled: !!project, queryFn: () => api<any>(`/material-requests?project=${project!.id}&limit=200`) });
  const items: any[] = mrs.data?.items ?? [];
  const tasks: any[] = inbox.data?.items ?? [];
  const count = (s: string) => (mrs.isLoading ? undefined : items.filter((i) => i.status === s).length);
  const hour = new Date().getHours();
  const greet = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const mrUrl = "/procurement/material-requests";

  return (
    <div className="dk">
      <section className="dk-hero">
        <div className="txt">
          <span className="date">{dayjs().format("dddd, DD MMMM YYYY")}</span>
          <h1>{greet}, {me?.name?.split(" ")[0] ?? ""}</h1>
          <div className="chips">
            <span><EnvironmentOutlined /> {project ? `${project.code} · ${project.name}` : "No project selected"}</span>
            {site && <span>{site.name}</span>}
            {entity && <span>{entity.name}</span>}
          </div>
        </div>
        <div className="acts">
          <Button size="large" icon={<InboxOutlined />} onClick={() => nav("/inbox")}>Approvals{tasks.length ? ` (${tasks.length})` : ""}</Button>
          <Button size="large" type="primary" icon={<PlusOutlined />} onClick={() => nav(`${mrUrl}/new`)}>New material request</Button>
        </div>
      </section>

      <div className="dk-kpis">
        <Kpi tone="blue" icon={<InboxOutlined />} label="Pending my approval" value={inbox.isLoading ? undefined : tasks.length} hint="Open inbox" onClick={() => nav("/inbox")} />
        <Kpi tone="amber" icon={<ClockCircleOutlined />} label="Requests in review" value={count("in_review")} hint="View requests" onClick={() => nav(`${mrUrl}?status=in_review`)} />
        <Kpi tone="green" icon={<CheckCircleOutlined />} label="Approved" value={count("approved")} hint="View approved" onClick={() => nav(`${mrUrl}?status=approved`)} />
        <Kpi tone="red" icon={<RollbackOutlined />} label="Returned for correction" value={count("returned")} hint="Fix & resubmit" onClick={() => nav(`${mrUrl}?status=returned`)} />
      </div>

      <div className="dk-grid">
        <section className="dk-panel">
          <header><div><h3>Recent material requests</h3><span className="sub">{project?.name}</span></div><a onClick={() => nav(mrUrl)}>View all <ArrowRightOutlined /></a></header>
          {mrs.isLoading ? <div className="pad"><Skeleton active /></div> : items.length === 0 ? (
            <Empty icon={<FileAddOutlined />} title="No material requests yet" sub="Raise the first request for this project and site."
              action={<Button type="primary" ghost icon={<PlusOutlined />} onClick={() => nav(`${mrUrl}/new`)}>Create request</Button>} />
          ) : (
            <div className="dk-rows">
              {items.slice(0, 6).map((r) => (
                <button key={r.id} className="dk-row" onClick={() => nav(`${mrUrl}/${r.id}`)}>
                  <span className="doc">{r.documentNo || "Draft"}<small>{r.lines.map((l: any) => l.item.name).join(", ")}</small></span>
                  <span className="meta">Need by {dayjs(r.needBy).format("DD MMM")}</span>
                  <Tag color={statusColor[r.status]}>{r.status.replace("_", " ")}</Tag>
                </button>
              ))}
            </div>
          )}
        </section>

        <section className="dk-panel">
          <header><div><h3>Waiting for you</h3><span className="sub">Approval tasks assigned to you</span></div><a onClick={() => nav("/inbox")}>Inbox <ArrowRightOutlined /></a></header>
          {inbox.isLoading ? <div className="pad"><Skeleton active /></div> : tasks.length === 0 ? (
            <Empty icon={<CheckCircleOutlined />} title="You’re all caught up" sub="New approval tasks will appear here." />
          ) : (
            <div className="dk-rows">
              {tasks.slice(0, 6).map((t) => (
                <button key={t.id ?? t.recordId} className="dk-row" onClick={() => nav(t.link)}>
                  <span className="doc">{t.documentNo}<small>{t.stage} · from {t.submittedBy}</small></span>
                  <span className={`meta ${dayjs(t.dueAt).isBefore(dayjs()) ? "late" : ""}`}>Due {dayjs(t.dueAt).format("DD MMM, h:mm A")}</span>
                </button>
              ))}
            </div>
          )}
        </section>
      </div>

    </div>
  );
}
