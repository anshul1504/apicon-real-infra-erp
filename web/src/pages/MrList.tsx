import { Button, Card, Segmented, Space, Table, Tag } from "antd";
import { PlusOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import { api } from "../lib/api";
import { useCtx } from "../lib/context";
import { statusColor } from "../lib/theme";
import PageHeader from "../components/PageHeader";

const STATUSES = ["all", "draft", "in_review", "returned", "approved", "rejected", "cancelled"];

export default function MrList() {
  const nav = useNavigate();
  const { project } = useCtx();
  const [sp, setSp] = useSearchParams();
  const status = sp.get("status") || "all";
  const q = useQuery({ queryKey: ["mr", project?.id, status], enabled: !!project,
    queryFn: () => api(`/material-requests?project=${project!.id}${status !== "all" ? `&status=${status}` : ""}`) });
  return (
    <>
    <PageHeader title="Material Requests" sub="Site demand raised against WBS — approve, reserve from stock or route to indent"
      crumbs={[{ label: "Procurement" }, { label: "Material Requests" }]}
      actions={<Button type="primary" icon={<PlusOutlined />} onClick={() => nav("new")}>New request</Button>} />
    <Card className="card">
      <Space style={{ marginBottom: 12, overflowX: "auto", maxWidth: "100%" }}>
        <Segmented options={STATUSES.map((s) => ({ label: s.replace("_", " "), value: s }))} value={status} onChange={(v) => setSp({ status: String(v) })} />
      </Space>
      <Table rowKey="id" loading={q.isLoading} dataSource={q.data?.items ?? []} scroll={{ x: 700 }}
        onRow={(r: any) => ({ onClick: () => nav(r.id), className: "clickable-row" })}
        columns={[
          { title: "No.", dataIndex: "documentNo", render: (v) => v || <i>Draft</i> },
          { title: "Status", dataIndex: "status", render: (v) => <Tag color={statusColor[v]}>{v.replace("_", " ")}</Tag> },
          { title: "Need by", dataIndex: "needBy", render: (v) => dayjs(v).format("DD MMM YYYY") },
          { title: "Items", dataIndex: "lines", render: (l: any[]) => l.map((x) => `${x.item.name} × ${Number(x.qty)} ${x.uom}`).join(", ") },
          { title: "Site", dataIndex: ["site", "code"] },
          { title: "Created by", dataIndex: "createdBy" },
        ]} />
    </Card>
    </>
  );
}
