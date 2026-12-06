import { Button, Card, Segmented, Table, Tag } from "antd";
import { PlusOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import { api } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { statusColor } from "../../lib/theme";
import PageHeader from "../../components/PageHeader";

const STATUSES = ["all", "draft", "in_review", "returned", "approved", "rejected", "cancelled"];

export default function IndentList() {
  const nav = useNavigate();
  const { project, me } = useCtx();
  const [sp, setSp] = useSearchParams();
  const status = sp.get("status") || "all";
  const q = useQuery({ queryKey: ["indents", project?.id, status], enabled: !!project,
    queryFn: () => api<any>(`/indents?project=${project!.id}${status !== "all" ? `&status=${status}` : ""}`) });
  const canCreate = !!me?.roles.some((r) => r === "PROCUREMENT_BUYER" || r === "SUPER_ADMIN");
  return (
    <>
      <PageHeader title="Indents" sub="Approved site demand grouped by item for sourcing — each request keeps its own balance"
        crumbs={[{ label: "Procurement" }, { label: "Indents" }]}
        actions={canCreate && <Button type="primary" icon={<PlusOutlined />} onClick={() => nav("new")}>New indent</Button>} />
      <Card className="card">
        <div style={{ marginBottom: 12, overflowX: "auto" }}>
          <Segmented options={STATUSES.map((s) => ({ label: s.replace("_", " "), value: s }))} value={status} onChange={(v) => setSp({ status: String(v) })} />
        </div>
        <Table rowKey="id" loading={q.isLoading} dataSource={q.data?.items ?? []} scroll={{ x: 900 }}
          onRow={(r: any) => ({ onClick: () => nav(r.id), className: "clickable-row" })}
          locale={{ emptyText: `No indents for ${project?.code ?? ""} · ${project?.name ?? ""} — switch project in the header to see others` }}
          columns={[
            { title: "Indent", dataIndex: "documentNo", width: 200, render: (v) => v || <i>Draft</i> },
            { title: "Status", dataIndex: "status", width: 120, render: (v) => <Tag color={statusColor[v]}>{v.replace("_", " ")}</Tag> },
            { title: "Items", dataIndex: "items", render: (l: string[]) => l.join(", ") },
            { title: "From requests", dataIndex: "requests", render: (l: string[]) => l.map((x) => <Tag key={x}>{x}</Tag>) },
            { title: "Deliver to", dataIndex: "site", width: 170 },
            { title: "Required by", dataIndex: "requiredBy", width: 130, render: (v) => dayjs(v).format("DD MMM YYYY") },
            { title: "Buyer", dataIndex: "createdBy", width: 140 },
          ]} />
      </Card>
    </>
  );
}
