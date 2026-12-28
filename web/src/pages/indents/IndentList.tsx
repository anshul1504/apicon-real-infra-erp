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

const STATUSES = ["all", "draft", "in_review", "returned", "approved", "rejected", "cancelled"];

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
  const visible=searchRows(status==='all'?rows:rows.filter((r:any)=>r.status===status),text);
  return (
    <>
      <PageHeader title="Indents" sub="Approved site demand grouped by item for sourcing — each request keeps its own balance"
        crumbs={[{ label: "Procurement" }, { label: "Indents" }]}
        actions={canCreate && <Button type="primary" icon={<PlusOutlined />} onClick={() => nav("new")}>New indent</Button>} />
      {q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
      <RegisterOverview loading={q.isLoading} metrics={[{label:'Indents',value:rows.length,hint:'Consolidated site demand',tone:'blue'},{label:'Approved',value:rows.filter((r:any)=>r.status==='approved').length,hint:'Ready for vendor sourcing',tone:'green',onClick:()=>setSp({status:'approved'})},{label:'Awaiting approval',value:rows.filter((r:any)=>r.status==='in_review').length,hint:'Procurement checker queue',tone:'amber',onClick:()=>setSp({status:'in_review'})},{label:'Needs attention',value:rows.filter((r:any)=>['draft','returned'].includes(r.status)).length,hint:'Drafts and returned documents',tone:'slate'}]}/>
      <Card className="card register-card">
      <RegisterToolbar exportRows={visible} title="Indent register" count={visible.length} text={text} onSearch={setText} onRefresh={()=>q.refetch()} loading={q.isFetching}>
        <Segmented options={STATUSES.map(s=>({label:`${titleStatus(s)} (${s==='all'?rows.length:rows.filter((r:any)=>r.status===s).length})`,value:s}))} value={status} onChange={v=>setSp({status:String(v)})}/>
      </RegisterToolbar>
        <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={q.isLoading} dataSource={visible} scroll={{ x: 900 }}
          onRow={(r: any) => ({ onClick: () => nav(r.id), className: "clickable-row" })}
          locale={{ emptyText: `No indents for ${project?.code ?? ""} · ${project?.name ?? ""} — switch project in the header to see others` }}
          columns={[
            { title: "Indent", dataIndex: "documentNo", width: 200, render: (v) => v || <i>Draft</i> },
            { title: "Status", dataIndex: "status", width: 190, render: (v, r: any) => <><Tag color={statusColor[v]}>{v.replace("_", " ")}</Tag>{r.decision && <div><small className="text-muted">{r.decision.action} by {r.decision.by}{r.decision.auto ? " (request)" : ""}</small></div>}</> },
            { title: "Items", dataIndex: "items", render: (l: string[]) => l.join(", ") },
            { title: "From requests", dataIndex: "requests", render: (l: string[]) => l.map((x) => <Tag key={x}>{x}</Tag>) },
            { title: "Deliver to", dataIndex: "site", width: 170 },
            { title: "Required by", dataIndex: "requiredBy", width: 130, render: (v) => dayjs(v).format("DD MMM YYYY") },
            { title: "Raised by", dataIndex: "raisedBy", width: 150, render: (l: string[]) => l?.join(", ") || "—" },
            { title: "Buyer", dataIndex: "createdBy", width: 140 },
          ]} />
      </Card>
    </>
  );
}
