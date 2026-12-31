import { useState } from 'react';
import RegisterOverview, { RegisterToolbar, searchRows, titleStatus } from '../../components/RegisterOverview';
import { Alert, Button, Card, Segmented, Tag, Tooltip } from "antd";
import { Table } from "../../components/DataTable";
import { CheckCircleFilled, PlusOutlined, ThunderboltOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { statusColor } from "../../lib/theme";
import PageHeader from "../../components/PageHeader";
import { inr } from "./PoDocument";
import PayRequest from "./PayRequest";

const STATUSES = ["all", "draft", "in_review", "returned", "released", "amending", "closed", "cancelled"];
export const poColor = (s: string) => statusColor[s] ?? (s === "released" ? "success" : s === "amending" ? "gold" : "default");

export default function PoList() {
  const nav = useNavigate();
  const { project, me } = useCtx();
  const [sp, setSp] = useSearchParams();
  const status = sp.get("status") || "all";
  const q = useQuery({ queryKey: ["pos", project?.id], enabled: !!project,
    queryFn: () => api<any>(`/purchase-orders?project=${project!.id}`) });
  const direct = useQuery({ queryKey: ["direct-po-ok", project?.id], enabled: !!project, retry: false, queryFn: () => api<any>(`/projects/${project!.id}/direct-po`) });
  const canCreate = !!me?.roles.some((r) => r === "PROCUREMENT_BUYER" || r === "SUPER_ADMIN");
  const [text,setText]=useState('');
  const [payPo,setPayPo]=useState<any>(null);
  const rows=q.data?.items??[];
  const visible=searchRows(status==='all'?rows:rows.filter((r:any)=>r.status===status),text);
  return (
    <>
      <PageHeader title="Purchase Orders" sub={`Orders drawn from approved awards · ${project?.code ?? ""} ${project?.name ?? ""}`}
        crumbs={[{ label: "Procurement" }, { label: "Purchase Orders" }]}
        actions={<>{direct.data?.allowed && <Button icon={<ThunderboltOutlined />} onClick={() => nav("direct")}>Direct PO</Button>}{canCreate && <Button type="primary" icon={<PlusOutlined />} onClick={() => nav("new")} style={{ marginLeft: 8 }}>New PO</Button>}</>} />
      {q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
      <RegisterOverview loading={q.isLoading} metrics={[{label:'Purchase orders',value:rows.length,hint:'In the selected project',tone:'blue'},{label:'Released value',value:inr(rows.filter((r:any)=>['released','closed'].includes(r.status)).reduce((s:number,r:any)=>s+Number(r.total),0),0),hint:'Signed and completed orders',tone:'green'},{label:'Awaiting release',value:rows.filter((r:any)=>r.status==='in_review').length,hint:'Pending signatory approval',tone:'amber',onClick:()=>setSp({status:'in_review'})},{label:'Awaiting acknowledgement',value:rows.filter((r:any)=>r.status==='released'&&!r.acknowledgedAt).length,hint:'Vendor confirmation pending',tone:'slate'}]}/>
      <Card className="card register-card">
      <RegisterToolbar exportRows={visible} title="Purchase order register" count={visible.length} text={text} onSearch={setText} onRefresh={()=>q.refetch()} loading={q.isFetching}>
        <Segmented options={STATUSES.map(s=>({label:`${titleStatus(s)} (${s==='all'?rows.length:rows.filter((r:any)=>r.status===s).length})`,value:s}))} value={status} onChange={v=>setSp({status:String(v)})}/>
      </RegisterToolbar>
        <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={q.isLoading} dataSource={visible} scroll={{ x: 1000 }}
          locale={{ emptyText: text || status !== "all" ? "No purchase orders match these filters" : `No purchase orders for ${project?.code ?? ""} · ${project?.name ?? ""} — switch project in the header to see others` }}
          onRow={(r: any) => ({ onClick: () => nav(r.id), className: "clickable-row" })}
          columns={[
            { title: "PO", width: 210, render: (_, r: any) => <div className="vd-name"><b>{r.documentNo || "Draft"}</b><small>{r.revision ? `Rev ${r.revision} · ` : ""}{dayjs(r.releasedAt || r.createdAt).format("DD MMM YYYY")}</small></div> },
            { title: "Status", dataIndex: "status", width: 130, render: (v, r: any) => <span style={{ whiteSpace: "nowrap" }}><Tag color={poColor(v)}>{v.replace("_", " ")}</Tag>{r.acknowledgedAt && <Tooltip title={`Accepted by ${r.acknowledgedName || "vendor"}`}><CheckCircleFilled style={{ color: "#22A559" }} /></Tooltip>}</span> },
            { title: "Vendor", render: (_, r: any) => <b>{r.vendor.name}</b> },
            { title: "Items", dataIndex: "items", render: (l: string[]) => l.join(", ") },
            { title: "Next delivery", dataIndex: "nextDelivery", width: 130, render: (v) => (v ? dayjs(v).format("DD MMM YYYY") : "—") },
            { title: "Order value", dataIndex: "total", width: 150, align: "right", render: (v) => <b>{inr(v, 0)}</b> },
            { title: "Payment", width: 190, render: (_, r: any) => r.status !== "closed" ? null : r.paymentRequestedAt
                ? <span style={{ display: "inline-flex", gap: 6, alignItems: "center" }}><Tooltip title={r.payment ? `Received ${inr(r.payment.receivedValue, 2)} − advance ${inr(r.payment.advance, 2)}` : ""}><Tag color="green">Sent · pay {inr(r.payment?.balance, 0)}</Tag></Tooltip>
                  {r.finalPayment && <Tag color={r.finalPayment.paid ? "green" : "gold"} style={{ cursor: "pointer" }} onClick={(e) => { e.stopPropagation(); nav(`/accounts/vendor-payments/${r.finalPayment.id}`); }}>{r.finalPayment.paid ? "Paid" : r.finalPayment.inProgress ? "In process" : "Part paid"} · {inr(r.finalPayment.paidAmount, 0)}</Tag>}
                  {q.data?.canPay && (!r.finalPayment || (!r.finalPayment.inProgress && Number(r.finalPayment.remaining) > 0)) && <Button size="small" type="primary" onClick={(e) => { e.stopPropagation(); nav(`/accounts/vendor-payments/new?vendor=${r.vendor.id}&amount=${r.finalPayment?.remaining ?? r.payment?.balance ?? ""}&po=${encodeURIComponent(r.documentNo)}&poId=${r.id}`); }}>Make payment</Button>}</span>
                : <Button size="small" type="primary" onClick={(e) => { e.stopPropagation(); setPayPo(r); }}>Send for vendor payment</Button> },
          ]} />
        {payPo && <PayRequest po={payPo} open onClose={() => setPayPo(null)} />}
      </Card>
    </>
  );
}
