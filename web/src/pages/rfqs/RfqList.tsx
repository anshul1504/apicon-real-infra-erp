import { useState } from 'react';
import RegisterOverview, { RegisterToolbar, searchRows, titleStatus } from '../../components/RegisterOverview';
import { Alert, Badge, Button, Card, Segmented, Tag } from "antd";
import { Table } from "../../components/DataTable";
import { PlusOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, errorText } from "../../lib/api";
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
  const q = useQuery({ queryKey: ["rfqs", project?.id], enabled: !!project,
    queryFn: () => api<any>(`/rfqs?project=${project!.id}`) });
  const canCreate = !!me?.roles.some((r) => r === "PROCUREMENT_BUYER" || r === "SUPER_ADMIN");
  const [text,setText]=useState('');
  const rows=q.data?.items??[];
  const visible=searchRows(status==='all'?rows:rows.filter((r:any)=>r.status===status),text);
  return (
    <>
      <PageHeader title="Requests for Quotation" sub={`Sealed bids from award-eligible vendors · ${project?.code ?? ""} ${project?.name ?? ""}`}
        crumbs={[{ label: "Procurement" }, { label: "RFQ & Comparison" }]}
        actions={canCreate && <Button type="primary" icon={<PlusOutlined />} onClick={() => nav("new")}>New RFQ</Button>} />
      {q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
      <RegisterOverview loading={q.isLoading} metrics={[{label:'RFQs',value:rows.length,hint:'In the selected project',tone:'blue'},{label:'Awarded',value:rows.filter((r:any)=>r.status==='awarded').length,hint:'Commercial selection complete',tone:'green',onClick:()=>setSp({status:'awarded'})},{label:'Live bidding',value:rows.filter((r:any)=>r.status==='published').length,hint:'Vendor quotations remain sealed',tone:'amber',onClick:()=>setSp({status:'published'})},{label:'Ready to award',value:rows.filter((r:any)=>r.status==='opened').length,hint:'Opened bids for comparison',tone:'slate',onClick:()=>setSp({status:'opened'})}]}/>
      <Card className="card register-card">
      <RegisterToolbar exportRows={visible} title="RFQ register" count={visible.length} text={text} onSearch={setText} onRefresh={()=>q.refetch()} loading={q.isFetching}>
        <Segmented options={STATUSES.map(s=>({label:`${titleStatus(s)} (${s==='all'?rows.length:rows.filter((r:any)=>r.status===s).length})`,value:s}))} value={status} onChange={v=>setSp({status:String(v)})}/>
      </RegisterToolbar>
        <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={q.isLoading} dataSource={visible} scroll={{ x: 1000 }} locale={{ emptyText: `No RFQs for ${project?.code ?? ""} · ${project?.name ?? ""} — switch project in the header to see others` }}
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
