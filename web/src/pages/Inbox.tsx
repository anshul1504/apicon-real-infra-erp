import { Card, Table, Tag, Typography } from "antd";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import { api } from "../lib/api";
import PageHeader from "../components/PageHeader";

export default function Inbox() {
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["inbox"], queryFn: () => api("/me/approvals") });
  return (
    <>
    <PageHeader title="Approvals" sub="Documents waiting for your decision" crumbs={[{ label: "Approvals" }]} />
    <Card className="card">
      <Table rowKey="taskId" loading={q.isLoading} dataSource={q.data?.items ?? []} scroll={{ x: 600 }}
        onRow={(r: any) => ({ onClick: () => nav(r.link), className: "clickable-row" })}
        columns={[
          { title: "Document", dataIndex: "documentNo", render: (v, r: any) => <div className="vd-name"><Typography.Link>{v}</Typography.Link>{r.title && <small>{r.title}</small>}</div> },
          { title: "Type", dataIndex: "resource", render: (v) => <Tag>{v.replace("_", " ")}</Tag> },
          { title: "Stage", dataIndex: "stage" },
          { title: "Submitted by", dataIndex: "submittedBy" },
          { title: "Due", dataIndex: "dueAt", render: (v) => <span style={{ color: dayjs(v).isBefore(dayjs()) ? "#DC3545" : undefined }}>{dayjs(v).format("DD MMM HH:mm")}</span> },
        ]} />
    </Card>
    </>
  );
}
