import {useState} from 'react';
import RegisterOverview, {RegisterToolbar,searchRows,titleStatus} from '../../components/RegisterOverview';
import { useEffect } from "react";
import { Alert, Card, Segmented, Tag } from "antd";
import { Table } from "../../components/DataTable";
import { TrophyOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { statusColor } from "../../lib/theme";
import PageHeader from "../../components/PageHeader";

const inr = (v: string | number) => `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
const VIEWS = ["to award", "all", "draft", "in_review", "returned", "approved", "rejected", "cancelled"];

/** PR-04 landing: opened RFQs waiting for an award + every award with its approval status. */
export default function AwardList() {
  const nav = useNavigate();
  const { project } = useCtx();
  const [sp, setSp] = useSearchParams();
  const view = sp.get("view") || "to award";
  const pend = useQuery({ queryKey: ["rfqs", project?.id, "opened"], enabled: !!project, queryFn: () => api<any>(`/rfqs?project=${project!.id}&status=opened`) });
  const aw = useQuery({ queryKey: ["awards", project?.id], enabled: !!project,
    queryFn: () => api<any>(`/awards?project=${project!.id}`) });
  const empty = `${project?.code ?? ""} · ${project?.name ?? ""} — switch project in the header to see others`;
  const [text,setText]=useState('');
  const awards=aw.data?.items??[];
  const visible=searchRows(view==='to award'?(pend.data?.items??[]):view==='all'?awards:awards.filter((a:any)=>a.status===view),text);
  return (
    <>
      <PageHeader title="Quotation Comparison & Award" sub="Landed-cost comparison of opened bids, split awards with justification and award approval"
        crumbs={[{ label: "Procurement" }, { label: "Quotation Comparison" }]} />
      <RegisterOverview loading={aw.isLoading||pend.isLoading} metrics={[
        {label:'Ready to award',value:pend.data?.items.length??0,hint:'Opened RFQs awaiting selection',tone:'blue',onClick:()=>setSp({view:'to award'})},
        {label:'Approved award value',value:inr(awards.filter((a:any)=>a.status==='approved').reduce((s:number,a:any)=>s+Number(a.total),0)),hint:'Approved commercial commitments',tone:'green'},
        {label:'Awaiting approval',value:awards.filter((a:any)=>a.status==='in_review').length,hint:'Independent award review',tone:'amber',onClick:()=>setSp({view:'in_review'})},
        {label:'Awards',value:awards.length,hint:'In the selected project',tone:'slate',onClick:()=>setSp({view:'all'})},
      ]}/>
      <Card className="card register-card">
        <RegisterToolbar exportRows={visible} title="Comparison & award register" count={visible.length} text={text} onSearch={setText} onRefresh={()=>{aw.refetch();pend.refetch();}} loading={aw.isFetching||pend.isFetching}>
          <Segmented value={view} onChange={v=>setSp({view:String(v)})} options={VIEWS.map(s=>({value:s,label:titleStatus(s)}))}/>
        </RegisterToolbar>
        {view === "to award" ? (
          <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={pend.isLoading} dataSource={visible} scroll={{ x: 800 }} locale={{ emptyText: `No opened RFQs waiting for an award in ${empty}` }}
            onRow={(r: any) => ({ onClick: () => nav(`/procurement/rfqs/${r.id}/award`), className: "clickable-row" })}
            columns={[
              { title: "RFQ", width: 280, render: (_, r: any) => <div className="vd-name"><b>{r.title}</b><small>{r.documentNo}</small></div> },
              { title: "Items", dataIndex: "items", render: (l: string[]) => l.join(", ") },
              { title: "Bids", width: 120, render: (_, r: any) => <span><b>{r.received}</b> / {r.invited}</span> },
              { title: "", width: 150, align: "right", render: () => <Tag color="purple" icon={<TrophyOutlined />}>Compare & award</Tag> },
            ]} />
        ) : (
          <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={aw.isLoading} dataSource={visible} scroll={{ x: 900 }} locale={{ emptyText: `No awards in ${empty}` }}
            onRow={(r: any) => ({ onClick: () => nav(`/procurement/rfqs/${r.rfq.id}/award`), className: "clickable-row" })}
            columns={[
              { title: "Award", width: 200, render: (_, a: any) => <div className="vd-name"><b>{a.documentNo || "Draft"}</b><small>{dayjs(a.createdAt).format("DD MMM YYYY")} · {a.createdBy}</small></div> },
              { title: "Status", dataIndex: "status", width: 120, render: (v) => <Tag color={statusColor[v]}>{v.replace("_", " ")}</Tag> },
              { title: "RFQ", render: (_, a: any) => <div className="vd-name"><b>{a.rfq.title}</b><small>{a.rfq.documentNo}</small></div> },
              { title: "Vendors", render: (_, a: any) => a.vendors.map((v: any) => <Tag key={v.id}>{v.name}</Tag>) },
              { title: "Landed value", dataIndex: "total", width: 150, align: "right", render: (v) => <b>{inr(v)}</b> },
            ]} />
        )}
      </Card>
    </>
  );
}

/** /procurement/comparison/:awardId (inbox & notification links) → the RFQ's award workspace. */
export function AwardRedirect() {
  const { awardId } = useParams();
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["award", awardId], queryFn: () => api<any>(`/awards/${awardId}`) });
  useEffect(() => { if (q.data) nav(`/procurement/rfqs/${q.data.rfq.id}/award${q.data.vendorPick ? `?award=${awardId}` : ""}`, { replace: true }); }, [q.data, nav]);
  return q.isError ? <Alert type="error" showIcon message={errorText(q.error)} /> : <Card loading />;
}
