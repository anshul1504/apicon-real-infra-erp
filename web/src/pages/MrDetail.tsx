import {useRecordContext} from '../lib/context';
import RecordAttachments from "../components/RecordAttachments";
import { useState } from "react";
import { Alert, App, Button, Card, Descriptions, Input, Modal, Space, Tag, Timeline, Typography } from "antd";
import { Table } from "../components/DataTable";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../lib/api";
import { statusColor } from "../lib/theme";
import PageHeader from "../components/PageHeader";
import DocSteps, { MR_STEPS } from "../components/DocSteps";
import { PrintButton } from '../components/PrintDoc';

const LABEL: Record<string, string> = { submit: "Submit", approve: "Approve", return: "Return", reject: "Reject", cancel: "Cancel" };

export default function MrDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [noteFor, setNoteFor] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const q = useQuery({ queryKey: ["mr", id], queryFn: () => api(`/material-requests/${id}`) });
  const h = useQuery({ queryKey: ["mr-h", id], queryFn: () => api(`/material-requests/${id}/history`) });
  const d = q.data;
  useRecordContext(d?.id,d?.project?.id,d?.site?.id);

  const run = async (action: string, n = "") => {
    try {
      await api(`/material-requests/${id}/transitions`, { method: "POST", body: { action, expectedVersion: d.version, note: n } });
      message.success(`${LABEL[action]} done`);
    } catch (e: any) {
      message.error(errorText(e));
    }
    setNoteFor(null); setNote("");
    qc.invalidateQueries();
  };
  if(q.isError)return <Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={()=>q.refetch()}>Retry</Button>}/>;
  if (!d) return <Card loading />;
  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <PageHeader title={<Space>{d.documentNo || "Draft request"}<Tag color={statusColor[d.status]}>{d.status.replace("_", " ")}</Tag><Typography.Text type="secondary" style={{ fontSize: 13, fontWeight: 400 }}>v{d.version}</Typography.Text></Space>}
        crumbs={[{ label: "Procurement" }, { label: "Material Requests", to: "/procurement/material-requests" }, { label: d.documentNo || "Draft" }]}
        actions={<Space wrap><PrintButton to={`/print/material-request/${id}`} label="PDF"/>
          {d.permissions.reserve && <Button type="primary" onClick={() => nav("/procurement/issues/new")}>Reserve / issue stock</Button>}
          {d.permissions.edit && <Button onClick={() => nav("edit")}>Edit</Button>}
          {d.permittedTransitions.map((t: string) => (
            <Button key={t} type={t === "approve" || t === "submit" ? "primary" : "default"} danger={t === "reject"}
              onClick={() => (["return", "reject", "cancel"].includes(t) && d.status !== "draft" ? setNoteFor(t) : run(t))}>{LABEL[t]}</Button>))}
        </Space>} />
      <Card className="card doc-top"><DocSteps steps={MR_STEPS} status={d.status} /><div className="doc-stats"><div><span>Material lines</span><b>{d.lines.length}</b></div><div><span>Required by</span><b>{dayjs(d.needBy).format('DD MMM YYYY')}</b></div><div><span>Lines to procure</span><b>{d.lines.filter((l:any)=>Number(l.toProcure)>0).length}</b></div><div><span>Lines with issues</span><b>{d.lines.filter((l:any)=>Number(l.issuedQty)>0).length}</b></div></div></Card>
      <Card className="card" title="Request details">
        <Descriptions size="small" column={{ xs: 1, md: 3 }}>
          <Descriptions.Item label="Project">{d.project.code} · {d.project.name}</Descriptions.Item>
          <Descriptions.Item label="Site">{d.site?.code}</Descriptions.Item>
          <Descriptions.Item label="Need by">{dayjs(d.needBy).format("DD MMM YYYY")}</Descriptions.Item>
          <Descriptions.Item label="Purpose">{d.purpose}</Descriptions.Item>
          <Descriptions.Item label="Created by">{d.createdBy}</Descriptions.Item>
          <Descriptions.Item label="Notes">{d.notes}</Descriptions.Item>
        </Descriptions>
      </Card>
      <Card className="card" title="Lines">
        <Table rowKey="id" pagination={false} dataSource={d.lines} scroll={{ x: 700 }} columns={[
          { title: "#", dataIndex: "lineNo", width: 40 },
          { title: "Item", render: (_, l: any) => <>{l.item.code} — {l.item.name}{l.item.approval === "pending" && <Tag color="gold" style={{ marginLeft: 6, cursor: "pointer" }} onClick={(e) => { e.stopPropagation(); nav(`/procurement/items?tab=requests&id=${l.item.id}`); }}>New item · awaiting stores — review</Tag>}{l.item.approval === "rejected" && <Tag color="red" style={{ marginLeft: 6 }}>Item rejected — change it</Tag>}</> },
          { title: "Type", dataIndex: "usage", render: (v: string) => v === "consumable" ? "Consumable" : v === "non_consumable" ? "Non-consumable" : "" },
          { title: "WBS", render: (_, l: any) => `${l.wbs.code} ${l.wbs.name}` },
          { title: "Requested", render: (_, l: any) => `${Number(l.qty)} ${l.uom}` },
          { title: "Size", width: 230, render: (_, l: any) => l.spec || ([l.length, l.width, l.thickness].some((x) => x != null) ? `${[l.length, l.width, l.thickness].map((x) => x != null ? Number(x) : "–").join(" × ")} mm` : "") },
          { title: "Grade", dataIndex: "grade" },
          { title: "Approved", dataIndex: "approvedQty", render: Number },
          { title: "Reserved", dataIndex: "reservedQty", render: Number },
          { title: "Issued", dataIndex: "issuedQty", render: Number },
          { title: "To procure", dataIndex: "toProcure", render: (v) => <b>{Number(v)}</b> },
          { title: "Indented", dataIndex: "indentedQty", render: Number },
          { title: "Open to indent", dataIndex: "openToIndent", render: (v) => <b>{Number(v)}</b> },
        ]} />
      </Card>
      <RecordAttachments record={id!} entity={d.entityId} editable={d.permissions.edit} />
      <Card className="card" title="Approval & audit history">
        <Timeline items={(h.data?.audit ?? []).map((e: any) => ({
          color: e.action.includes("approve") ? "green" : e.action.includes("return") || e.action.includes("reject") ? "red" : "blue",
          children: <><b>{e.action.replace("workflow.", "")}</b> by {e.actor} {e.role && <Tag>{e.role}</Tag>} · {dayjs(e.at).format("DD MMM YYYY HH:mm")} {e.reason && <div><i>“{e.reason}”</i></div>}</>,
        }))} />
      </Card>
      <Modal open={!!noteFor} title={`${LABEL[noteFor ?? ""]} — note required`} onCancel={() => setNoteFor(null)}
        okButtonProps={{ disabled: !note.trim() }} onOk={() => run(noteFor!, note)}>
        <Input.TextArea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Reason" />
      </Modal>
    </Space>
  );
}
