import { Badge, Button, Card, Segmented, Table, Tag } from "antd";
import { PlusOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { statusColor } from "../../lib/theme";
import PageHeader from "../../components/PageHeader";
import Countdown from "../../components/Countdown";

const STATUSES = ["all", "draft", "published", "opened", "awarded", "cancelled"];

export default function RfqList() {
  const nav = useNavigate();
  const { project, me } = useCtx();
  const [sp, setSp] = useSearchParams();
  const status = sp.get("status") || "all";
  const q = useQuery({ queryKey: ["rfqs", project?.id, status], enabled: !!project,
    queryFn: () => api<any>(`/rfqs?project=${project!.id}${status !== "all" ? `&status=${status}` : ""}`) });
  const canCreate = !!me?.roles.some((r) => r === "PROCUREMENT_BUYER" || r === "SUPER_ADMIN");
  return (
    <>
      <PageHeader title="Requests for Quotation" sub={`Sealed bids from award-eligible vendors · ${project?.code ?? ""} ${project?.name ?? ""}`}
        crumbs={[{ label: "Procurement" }, { label: "RFQ & Comparison" }]}
        actions={canCreate && <Button type="primary" icon={<PlusOutlined />} onClick={() => nav("new")}>New RFQ</Button>} />
      <Card className="card">
        <div style={{ marginBottom: 12, overflowX: "auto" }}>
          <Segmented options={STATUSES.map((s) => ({ label: s, value: s }))} value={status} onChange={(v) => setSp({ status: String(v) })} />
        </div>
        <Table rowKey="id" loading={q.isLoading} dataSource={q.data?.items ?? []} scroll={{ x: 1000 }} locale={{ emptyText: `No RFQs for ${project?.code ?? ""} · ${project?.name ?? ""} — switch project in the header to see others` }}
          onRow={(r: any) => ({ onClick: () => nav(r.id), className: "clickable-row" })}
          columns={[
            { title: "RFQ", width: 260, render: (_, r: any) => <div className="vd-name"><b>{r.title}</b><small>{r.documentNo || "Draft"}{r.revision ? ` · Rev ${r.revision}` : ""}</small></div> },
            { title: "Status", dataIndex: "status", width: 120, render: (v) => <Tag color={statusColor[v] ?? (v === "published" ? "processing" : v === "opened" ? "purple" : "default")}>{v}</Tag> },
            { title: "Items", dataIndex: "items", render: (l: string[]) => l.join(", ") },
            { title: "Deadline", dataIndex: "bidDeadline", width: 150, render: (v, r: any) => r.status === "published" ? <Countdown to={v} compact /> : new Date(v).toLocaleDateString("en-IN", { day: "2-digit", month: "short" }) },
            { title: "Bids", width: 120, render: (_, r: any) => <span><b>{r.received}</b> / {r.invited} vendors {r.latePending > 0 && <Badge count={`${r.latePending} late`} style={{ background: "#E39B12" }} />}</span> },
          ]} />
      </Card>
    </>
  );
}
