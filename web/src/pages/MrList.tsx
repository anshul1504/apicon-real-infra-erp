import { useState } from 'react';
import RegisterOverview, { RegisterToolbar, searchRows, titleStatus } from '../components/RegisterOverview';
import { Alert, App, Button, Card, Dropdown, Input, Modal, Segmented, Space, Tag } from "antd";
import { Table } from "../components/DataTable";
import { MoreOutlined, PlusOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../lib/api";
import { useCtx } from "../lib/context";
import { statusColor } from "../lib/theme";
import PageHeader from "../components/PageHeader";

const ACT: Record<string, string> = { submit: "Submit", approve: "Approve", return: "Return", reject: "Reject", cancel: "Cancel request" };
const NEEDS_NOTE = (a: string, r: any) => a === "return" || a === "reject" || (a === "cancel" && r.status !== "draft");
const STATUSES = ["all", "draft", "in_review", "returned", "approved", "rejected", "cancelled"];

export default function MrList() {
  const nav = useNavigate();
  const { project } = useCtx();
  const [sp, setSp] = useSearchParams();
  const status = sp.get("status") || "all";
  const q = useQuery({ queryKey: ["mr", project?.id], enabled: !!project,
    queryFn: () => api(`/material-requests?project=${project!.id}`) });
  const [text,setText]=useState('');
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [sel, setSel] = useState<React.Key[]>([]);
  const [ask, setAsk] = useState<{ action: string; rows: any[] } | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (action: string, list: any[], n = "") => {
    setBusy(true); let ok = 0; const errs: string[] = [];
    for (const r of list) {
      try { await api(`/material-requests/${r.id}/transitions`, { method: "POST", body: { action, expectedVersion: r.version, note: n } }); ok++; }
      catch (e) { errs.push(`${r.documentNo || "Draft"}: ${errorText(e)}`); }
    }
    setBusy(false); setAsk(null); setNote(""); setSel([]);
    if (ok) message.success(`${ACT[action]}: ${ok} done`);
    if (errs.length) Modal.error({ title: `${errs.length} not done`, content: <div>{errs.map((e) => <div key={e}>{e}</div>)}</div> });
    qc.invalidateQueries({ queryKey: ["mr"] });
  };
  const go = (action: string, list: any[]) => (list.some((r) => NEEDS_NOTE(action, r)) ? setAsk({ action, rows: list }) : run(action, list));
  const rows=q.data?.items??[];
  const visible=searchRows(status==='all'?rows:rows.filter((r:any)=>r.status===status),text);
  const picked = rows.filter((r: any) => sel.includes(r.id));
  const bulk = ["approve", "submit", "return", "reject", "cancel"].map((a) => ({ a, list: picked.filter((r: any) => (r.permittedTransitions ?? []).includes(a)) })).filter((x) => x.list.length);
  const menu = (r: any) => ({ items: [
    { key: "open", label: "Open" },
    ...(r.permissions?.edit ? [{ key: "edit", label: "Edit" }] : []),
    { key: "copy", label: "Copy as new" },
    { key: "pdf", label: "PDF / print" },
    ...(r.permissions?.reserve ? [{ key: "reserve", label: "Issue from stock / indent" }] : []),
    ...((r.permittedTransitions ?? []).length ? [{ type: "divider" as const }] : []),
    ...(r.permittedTransitions ?? []).map((a: string) => ({ key: "t:" + a, label: ACT[a] ?? a, danger: a === "reject" || a === "cancel" })),
  ], onClick: ({ key, domEvent }: any) => { domEvent.stopPropagation();
    if (key === "open" || key === "reserve") nav(r.id); else if (key === "edit") nav(`${r.id}/edit`);
    else if (key === "copy") nav(`new?copy=${r.id}`); else if (key === "pdf") window.open(`/print/material-request/${r.id}`, "_blank");
    else go(key.slice(2), [r]); } });
  return (
    <>
    <PageHeader title="Material Requests" sub="Site demand raised against WBS — approve, reserve from stock or route to indent"
      crumbs={[{ label: "Procurement" }, { label: "Material Requests" }]}
      actions={<Button type="primary" icon={<PlusOutlined />} onClick={() => nav("new")}>New request</Button>} />
    {q.isError&&<Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>}
      <RegisterOverview loading={q.isLoading} metrics={[{label:'Material requests',value:rows.length,hint:'WBS-linked demand',tone:'blue'},{label:'Approved demand',value:rows.filter((r:any)=>r.status==='approved').length,hint:'Available to fulfil or procure',tone:'green',onClick:()=>setSp({status:'approved'})},{label:'Awaiting review',value:rows.filter((r:any)=>r.status==='in_review').length,hint:'Project manager approval',tone:'amber',onClick:()=>setSp({status:'in_review'})},{label:'Needs attention',value:rows.filter((r:any)=>['draft','returned'].includes(r.status)).length,hint:'Drafts and returned requests',tone:'slate'}]}/>
      <Card className="card register-card">
      <RegisterToolbar exportRows={visible} title="Material request register" count={visible.length} text={text} onSearch={setText} onRefresh={()=>q.refetch()} loading={q.isFetching}>
        {bulk.length > 0 && <Space wrap>{bulk.map(({ a, list }) => <Button key={a} size="small" danger={a === "reject" || a === "cancel"} type={a === "approve" ? "primary" : "default"} loading={busy} onClick={() => go(a, list)}>{ACT[a]} ({list.length})</Button>)}<Button size="small" type="text" onClick={() => setSel([])}>Clear</Button></Space>}
        <Segmented options={STATUSES.map(s=>({label:`${titleStatus(s)} (${s==='all'?rows.length:rows.filter((r:any)=>r.status===s).length})`,value:s}))} value={status} onChange={v=>setSp({status:String(v)})}/>
      </RegisterToolbar>
      <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={q.isLoading} dataSource={visible} scroll={{ x: 760 }}
        rowSelection={{ selectedRowKeys: sel, onChange: setSel }}
        onRow={(r: any) => ({ onClick: () => nav(r.id), className: "clickable-row" })}
        columns={[
          { title: "No.", dataIndex: "documentNo", render: (v) => v || <i>Draft</i> },
          { title: "Status", dataIndex: "status", render: (v) => <Tag color={statusColor[v]}>{v.replace("_", " ")}</Tag> },
          { title: "Need by", dataIndex: "needBy", render: (v) => dayjs(v).format("DD MMM YYYY") },
          { title: "Items", dataIndex: "lines", render: (l: any[]) => l.map((x) => `${x.item.name} × ${Number(x.qty)} ${x.uom}`).join(", ") },
          { title: "Site", dataIndex: ["site", "code"] },
          { title: "Created by", dataIndex: "createdBy" },
          { title: "", key: "act", width: 44, fixed: "right" as const, render: (_: any, r: any) => <span onClick={(e) => e.stopPropagation()}><Dropdown trigger={["click"]} menu={menu(r)}><Button type="text" size="small" icon={<MoreOutlined />} aria-label="Actions" /></Dropdown></span> },
        ]} />
      <Modal open={!!ask} title={ask ? `${ACT[ask.action]} — ${ask.rows.length} request${ask.rows.length > 1 ? "s" : ""}` : ""} okText={ask ? ACT[ask.action] : ""} okButtonProps={{ danger: ask?.action !== "return", loading: busy, disabled: !note.trim() }}
        onOk={() => ask && run(ask.action, ask.rows, note.trim())} onCancel={() => { setAsk(null); setNote(""); }}>
        <Input.TextArea autoFocus rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Reason (required)" />
      </Modal>
    </Card>
    </>
  );
}
