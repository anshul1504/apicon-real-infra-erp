import { useState } from 'react';
import RegisterOverview, { RegisterToolbar, searchRows, titleStatus } from '../components/RegisterOverview';
import { Alert, Button, Card, Segmented, Space, Tag } from "antd";
import { Table } from "../components/DataTable";
import { PlusOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../lib/api";
import { useCtx } from "../lib/context";
import { statusColor } from "../lib/theme";
import PageHeader from "../components/PageHeader";

const STATUSES = ["all", "draft", "in_review", "returned", "approved", "rejected", "cancelled"];

export default function MrList() {
  const nav = useNavigate();
  const { project } = useCtx();
  const [sp, setSp] = useSearchParams();
  const status = sp.get("status") || "all";
  const q = useQuery({ queryKey: ["mr", project?.id], enabled: !!project,
    queryFn: () => api(`/material-requests?project=${project!.id}`) });
  const [text,setText]=useState('');
  const rows=q.data?.items??[];
  const visible=searchRows(status==='all'?rows:rows.filter((r:any)=>r.status===status),text);
  return (
    <>
    <PageHeader title="Material Requests" sub="Site demand raised against WBS — approve, reserve from stock or route to indent"
      crumbs={[{ label: "Procurement" }, { label: "Material Requests" }]}
      actions={<Button type="primary" icon={<PlusOutlined />} onClick={() => nav("new")}>New request</Button>} />
    {q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
      <RegisterOverview loading={q.isLoading} metrics={[{label:'Material requests',value:rows.length,hint:'WBS-linked demand',tone:'blue'},{label:'Approved demand',value:rows.filter((r:any)=>r.status==='approved').length,hint:'Available to fulfil or procure',tone:'green',onClick:()=>setSp({status:'approved'})},{label:'Awaiting review',value:rows.filter((r:any)=>r.status==='in_review').length,hint:'Project manager approval',tone:'amber',onClick:()=>setSp({status:'in_review'})},{label:'Needs attention',value:rows.filter((r:any)=>['draft','returned'].includes(r.status)).length,hint:'Drafts and returned requests',tone:'slate'}]}/>
      <Card className="card register-card">
      <RegisterToolbar exportRows={visible} title="Material request register" count={visible.length} text={text} onSearch={setText} onRefresh={()=>q.refetch()} loading={q.isFetching}>
        <Segmented options={STATUSES.map(s=>({label:`${titleStatus(s)} (${s==='all'?rows.length:rows.filter((r:any)=>r.status===s).length})`,value:s}))} value={status} onChange={v=>setSp({status:String(v)})}/>
      </RegisterToolbar>
      <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={q.isLoading} dataSource={visible} scroll={{ x: 700 }}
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
