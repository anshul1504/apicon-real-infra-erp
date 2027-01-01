import RecordAttachments from "../../components/RecordAttachments";
import DocChain from "../../components/DocChain";
import {useRecordContext} from '../../lib/context';
import { useState } from "react";
import { Alert, App, Button, Card, Descriptions, Input, Modal, Space, Tag, Timeline } from "antd";
import { FileSearchOutlined } from "@ant-design/icons";
import { Table } from "../../components/DataTable";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import { statusColor } from "../../lib/theme";
import PageHeader from "../../components/PageHeader";
import DocSteps, { INDENT_STEPS } from "../../components/DocSteps";
import { PrintButton } from '../../components/PrintDoc';

const LABEL: Record<string, string> = { submit: "Submit for approval", approve: "Approve", return: "Send back", reject: "Reject", cancel: "Cancel indent" };
const ST: Record<string, string> = { draft: "Draft", in_review: "Awaiting approval", returned: "Sent back", approved: "Approved", rejected: "Rejected", cancelled: "Cancelled", closed: "Sourced" };
const EVENT: Record<string, string> = { "indent.create": "Created", "indent.update": "Edited", "indent.submit": "Sent for approval", "indent.cancel": "Cancelled",
  "indent.auto_from_request": "Made from the approved request", "workflow.approve": "Approved", "workflow.return": "Sent back", "workflow.reject": "Rejected" };

export default function IndentDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [noteFor, setNoteFor] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const q = useQuery({ queryKey: ["indent", id], queryFn: () => api<any>(`/indents/${id}`) });
  const h = useQuery({ queryKey: ["indent-h", id], queryFn: () => api<any>(`/indents/${id}/history`) });
  const d = q.data;
  useRecordContext(d?.id,d?.project?.id,d?.site?.id);

  const run = async (action: string, n = "") => {
    try {
      await api(`/indents/${id}/transitions`, { method: "POST", body: { action, expectedVersion: d.version, note: n } });
      message.success(`${LABEL[action]} — done`); setNoteFor(null); setNote("");
    } catch (e) { message.error(errorText(e)); }
    qc.invalidateQueries();
  };
  if (q.isError) return <Alert type="error" showIcon message={errorText(q.error)} />;
  if (!d) return <Card loading />;
  const toSource = d.lines.filter((l: any) => Number(l.toSource) > 0).length;
  const needsNote = (t: string) => ["return", "reject"].includes(t) || (t === "cancel" && d.status !== "draft");

  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <PageHeader title={<Space wrap>{d.documentNo || "Draft indent"}<Tag color={statusColor[d.status]}>{ST[d.status] ?? d.status}</Tag></Space>}
        sub={`${d.project.code} · ${d.project.name}`}
        crumbs={[{ label: "Procurement" }, { label: "Indents", to: "/procurement/indents" }, { label: d.documentNo || "Draft" }]}
        actions={<Space wrap><PrintButton to={`/print/indent/${id}`} label="PDF"/>
          {d.permissions.edit && <Button onClick={() => nav("edit")}>Edit</Button>}
          {d.permittedTransitions.map((t: string) => <Button key={t} type={["approve", "submit"].includes(t) ? "primary" : "default"} danger={["reject", "cancel"].includes(t)}
            onClick={() => (needsNote(t) ? setNoteFor(t) : run(t))}>{LABEL[t]}</Button>)}
        </Space>} />
      <DocChain type="indent" id={id} />
      <Card className="card doc-top">
        <DocSteps steps={INDENT_STEPS} status={d.status} />
        <div className="doc-stats">
          <div><span>Item lines</span><b>{d.totals.lines}</b></div>
          <div><span>Source requests</span><b>{d.totals.requests}</b></div>
          <div><span>Required by</span><b className={dayjs(d.requiredBy).isBefore(dayjs(), "day") && d.status !== "closed" ? "late" : ""}>{dayjs(d.requiredBy).format("DD MMM YYYY")}</b></div>
          <div><span>Lines to quote</span><b>{toSource}</b></div>
        </div>
      </Card>
      {d.status === "approved" && (toSource
        ? <Alert type="info" showIcon message={`Next: send ${toSource} line${toSource > 1 ? "s" : ""} for quotation`}
            action={<Button type="primary" size="small" icon={<FileSearchOutlined />} onClick={() => nav(`/procurement/rfqs/new?indent=${d.id}`)}>Make RFQ</Button>} />
        : <Alert type="success" showIcon message="All lines sent for quotation — see RFQ / PO above" />)}
      <Card className="card" title="Indent details">
        <Descriptions size="small" column={{ xs: 1, md: 3 }}>
          <Descriptions.Item label="Deliver to">{d.site?.name ?? "Project store"}</Descriptions.Item>
          <Descriptions.Item label="Required by">{dayjs(d.requiredBy).format("DD MMM YYYY")}</Descriptions.Item>
          {d.budgetCode && <Descriptions.Item label="Budget code">{d.budgetCode}</Descriptions.Item>}
          <Descriptions.Item label="Raised by">{d.raisedBy?.join(", ") || "—"}</Descriptions.Item><Descriptions.Item label="Buyer">{d.createdBy}</Descriptions.Item>{d.decision && <Descriptions.Item label={d.decision.action}>{d.decision.by}{d.decision.auto ? " (on request approval)" : ""} · {dayjs(d.decision.at).format("DD MMM, h:mm A")}</Descriptions.Item>}
          {d.notes && <Descriptions.Item label="Notes" span={2}>{d.notes}</Descriptions.Item>}
        </Descriptions>
      </Card>
      <Card className="card" title="Materials">
        <Table rowKey="id" pagination={false} dataSource={d.lines} scroll={{ x: 760 }}
          expandable={{ defaultExpandAllRows: true, expandedRowRender: (ln: any) => (
            <Table rowKey="mrLineId" size="small" pagination={false} dataSource={ln.allocations} className="alloc-table" columns={[
              { title: "Request", width: 190, render: (_, a: any) => <a style={{ whiteSpace: "nowrap" }} onClick={() => nav(`/procurement/material-requests/${a.mrId}`)}>{a.documentNo}</a> },
              { title: "Line", dataIndex: "mrLineNo", width: 60 },
              ...(ln.allocations?.some((a: any) => a.wbs) ? [{ title: "WBS", dataIndex: "wbs" }] : []),
              { title: "Site", dataIndex: "site" },
              { title: "Need by", dataIndex: "needBy", render: (v) => dayjs(v).format("DD MMM") },
              { title: "Qty", dataIndex: "qty", align: "right", render: (v) => <b>{Number(v)}</b> },
            ]} />) }}
          columns={[
            { title: "#", dataIndex: "lineNo", width: 50 },
            { title: "Item", render: (_, l: any) => <div className="vd-name"><b>{l.item.name}</b><small>{l.item.code}{l.spec ? ` · ${l.spec}` : ""}</small></div> },
            { title: "Total qty", align: "right", render: (_, l: any) => <b>{Number(l.qty)} {l.uom}</b> },
            { title: "Sent for quotation", dataIndex: "sourced", align: "right", render: Number },
            { title: "Still to quote", dataIndex: "toSource", align: "right", render: (v) => Number(v) ? <b>{Number(v)}</b> : <Tag color="green">Done</Tag> },
          ]} />
      </Card>
      <Card className="card" title="Approval & audit history">
        <Timeline items={(h.data?.audit ?? []).map((e: any) => ({
          color: /approve/.test(e.action) ? "green" : /return|reject|cancel/.test(e.action) ? "red" : "blue",
          children: <><b>{EVENT[e.action] ?? e.action.replace("workflow.", "").replace("indent.", "").replace(/[._]/g, " ")}</b> by {e.actor} {e.role && <Tag>{e.role}</Tag>} · {dayjs(e.at).format("DD MMM YYYY HH:mm")}{e.reason && <div><i>“{e.reason}”</i></div>}</>,
        }))} />
      </Card>
      <RecordAttachments inline record={d.id} entity={d.entityId} ownerType="procurement.indent" basePath={`/procurement/indents/${d.id}`} editable={!['cancelled','void','voided'].includes(d.status)} title="Supporting documents"/>
      <Modal open={!!noteFor} title={`${LABEL[noteFor ?? ""]} — reason required`} onCancel={() => setNoteFor(null)}
        okText={LABEL[noteFor ?? ""]} okButtonProps={{ disabled: !note.trim() }} onOk={() => run(noteFor!, note)}>
        <Input.TextArea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Recorded in the audit trail" />
      </Modal>
    </Space>
  );
}
