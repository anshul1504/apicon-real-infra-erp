import { useState } from 'react';
import RegisterOverview, { RegisterToolbar, searchRows, titleStatus } from '../../components/RegisterOverview';
import { Alert, Button, Card, Segmented, Tag } from "antd";
import { Table } from "../../components/DataTable";
import { PlusOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { statusColor } from "../../lib/theme";
import PageHeader from "../../components/PageHeader";

const STATUSES = ["all", "to_source", "draft", "in_review", "returned", "approved", "rejected", "cancelled"];
const ST: Record<string, string> = { all: "All", to_source: "To quote", draft: "Draft", in_review: "Awaiting approval", returned: "Sent back", approved: "Approved", rejected: "Rejected", cancelled: "Cancelled", closed: "Sourced" };
const toSource = (r: any) => r.status === "approved" && r.sourcing?.toSource > 0;
/** Where purchase stands on an approved indent. */
function Sourcing({ r }: { r: any }) {
  if (!["approved", "closed"].includes(r.status) || !r.sourcing) return <span className="text-muted">—</span>;
  const { lines, toSource: open, sourced } = r.sourcing;
  if (!open) return <Tag color="green">Sent for quotation</Tag>;
  if (sourced) return <Tag color="gold">{lines - open} of {lines} lines quoted</Tag>;
  return <Tag color="blue">RFQ pending</Tag>;
}

export default function IndentList() {
  const nav = useNavigate();
  const { project, me } = useCtx();
  const [sp, setSp] = useSearchParams();
  const status = sp.get("status") || "all";
  const q = useQuery({ queryKey: ["indents", project?.id], enabled: !!project,
    queryFn: () => api<any>(`/indents?project=${project!.id}`) });
  const canCreate = !!me?.roles.some((r) => r === "PROCUREMENT_BUYER" || r === "SUPER_ADMIN");
  const [text,setText]=useState('');
  const rows=q.data?.items??[];
  const pick=(s:string)=>s==='all'?rows:s==='to_source'?rows.filter(toSource):rows.filter((r:any)=>r.status===s);
  const visible=searchRows(pick(status),text);
  return (
    <>
      <PageHeader title="Indents" sub="Approved material requests, ready for quotation (RFQ)"
        crumbs={[{ label: "Procurement" }, { label: "Indents" }]}
        actions={canCreate && <Button type="primary" icon={<PlusOutlined />} onClick={() => nav("new")}>New indent</Button>} />
      {q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
      <RegisterOverview loading={q.isLoading} metrics={[{label:'Indents',value:rows.length,tone:'blue',onClick:()=>setSp({status:'all'})},{label:'RFQ pending',value:rows.filter(toSource).length,tone:'amber',onClick:()=>setSp({status:'to_source'})},{label:'Sent for quotation',value:rows.filter((r:any)=>['approved','closed'].includes(r.status)&&!toSource(r)).length,tone:'green'},{label:'Awaiting approval',value:rows.filter((r:any)=>r.status==='in_review').length,tone:'slate',onClick:()=>setSp({status:'in_review'})}]}/>
      <Card className="card register-card">
      <RegisterToolbar exportRows={visible} title="Indent register" count={visible.length} text={text} onSearch={setText} onRefresh={()=>q.refetch()} loading={q.isFetching}>
        <Segmented options={STATUSES.map(s=>({label:`${ST[s] ?? titleStatus(s)} (${pick(s).length})`,value:s}))} value={status} onChange={v=>setSp({status:String(v)})}/>
      </RegisterToolbar>
        <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={q.isLoading} dataSource={visible} scroll={{ x: 900 }}
          onRow={(r: any) => ({ onClick: () => nav(r.id), className: "clickable-row" })}
          locale={{ emptyText: `No indents for ${project?.code ?? ""} · ${project?.name ?? ""} — switch project in the header to see others` }}
          columns={[
            { title: "Indent", dataIndex: "documentNo", width: 200, render: (v) => v || <i>Draft</i> },
            { title: "Status", dataIndex: "status", width: 190, render: (v, r: any) => <><Tag color={statusColor[v]}>{ST[v] ?? v}</Tag>{r.decision && <div><small className="text-muted">{r.decision.action} by {r.decision.by}{r.decision.auto ? " (request)" : ""}</small></div>}</> },
            { title: "Quotation", key: "src", width: 170, render: (_: any, r: any) => <Sourcing r={r} /> },
            { title: "Items", dataIndex: "items", render: (l: string[]) => l.join(", ") },
            { title: "From requests", dataIndex: "requests", render: (l: string[]) => l.map((x) => <Tag key={x}>{x}</Tag>) },
            { title: "Deliver to", dataIndex: "site", width: 170 },
            { title: "Required by", dataIndex: "requiredBy", width: 130, render: (v, r: any) => <span className={toSource(r) && dayjs(v).isBefore(dayjs(), "day") ? "late" : ""}>{dayjs(v).format("DD MMM YYYY")}</span> },
            { title: "Raised by", dataIndex: "raisedBy", width: 150, render: (l: string[]) => l?.join(", ") || "—" },
            { title: "Buyer", dataIndex: "createdBy", width: 140 },
          ]} />
      </Card>
    </>
  );
}
