import { Button, Card, Segmented, Table, Tag, Tooltip } from "antd";
import { CheckCircleFilled, PlusOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import { api } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { statusColor } from "../../lib/theme";
import PageHeader from "../../components/PageHeader";
import { inr } from "./PoDocument";

const STATUSES = ["all", "draft", "in_review", "returned", "released", "amending", "cancelled"];
export const poColor = (s: string) => statusColor[s] ?? (s === "released" ? "success" : s === "amending" ? "gold" : "default");

export default function PoList() {
  const nav = useNavigate();
  const { project, me } = useCtx();
  const [sp, setSp] = useSearchParams();
  const status = sp.get("status") || "all";
  const q = useQuery({ queryKey: ["pos", project?.id, status], enabled: !!project,
    queryFn: () => api<any>(`/purchase-orders?project=${project!.id}${status !== "all" ? `&status=${status}` : ""}`) });
  const canCreate = !!me?.roles.some((r) => r === "PROCUREMENT_BUYER" || r === "SUPER_ADMIN");
  return (
    <>
      <PageHeader title="Purchase Orders" sub={`Orders drawn from approved awards · ${project?.code ?? ""} ${project?.name ?? ""}`}
        crumbs={[{ label: "Procurement" }, { label: "Purchase Orders" }]}
        actions={canCreate && <Button type="primary" icon={<PlusOutlined />} onClick={() => nav("new")}>New PO</Button>} />
      <Card className="card">
        <div style={{ marginBottom: 12, overflowX: "auto" }}>
          <Segmented options={STATUSES.map((s) => ({ label: s.replace("_", " "), value: s }))} value={status} onChange={(v) => setSp({ status: String(v) })} />
        </div>
        <Table rowKey="id" loading={q.isLoading} dataSource={q.data?.items ?? []} scroll={{ x: 1000 }}
          locale={{ emptyText: `No purchase orders for ${project?.code ?? ""} · ${project?.name ?? ""} — switch project in the header to see others` }}
          onRow={(r: any) => ({ onClick: () => nav(r.id), className: "clickable-row" })}
          columns={[
            { title: "PO", width: 210, render: (_, r: any) => <div className="vd-name"><b>{r.documentNo || "Draft"}</b><small>{r.revision ? `Rev ${r.revision} · ` : ""}{dayjs(r.releasedAt || r.createdAt).format("DD MMM YYYY")}</small></div> },
            { title: "Status", dataIndex: "status", width: 130, render: (v, r: any) => <span style={{ whiteSpace: "nowrap" }}><Tag color={poColor(v)}>{v.replace("_", " ")}</Tag>{r.acknowledgedAt && <Tooltip title="Acknowledged by vendor"><CheckCircleFilled style={{ color: "#22A559" }} /></Tooltip>}</span> },
            { title: "Vendor", render: (_, r: any) => <b>{r.vendor.name}</b> },
            { title: "Items", dataIndex: "items", render: (l: string[]) => l.join(", ") },
            { title: "Next delivery", dataIndex: "nextDelivery", width: 130, render: (v) => (v ? dayjs(v).format("DD MMM YYYY") : "—") },
            { title: "Order value", dataIndex: "total", width: 150, align: "right", render: (v) => <b>{inr(v, 0)}</b> },
          ]} />
      </Card>
    </>
  );
}
