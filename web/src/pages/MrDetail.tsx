import {useRecordContext} from '../lib/context';
import DocChain from "../components/DocChain";
import RecordAttachments from "../components/RecordAttachments";
import { useState } from "react";
import { Alert, App, Button, Card, Checkbox, Descriptions, Input, InputNumber, Modal, Segmented, Space, Tag, Timeline } from "antd";
import { Table } from "../components/DataTable";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../lib/api";
import { statusColor } from "../lib/theme";
import PageHeader from "../components/PageHeader";
import DocSteps, { MR_STEPS } from "../components/DocSteps";
import { PrintButton } from '../components/PrintDoc';

const LABEL: Record<string, string> = { submit: "Submit for approval", approve: "Approve", return: "Send back", reject: "Reject", cancel: "Cancel" };
/** Plain words for the history list. */
const EVENT: Record<string, string> = { create: "Created", update: "Edited", submit: "Sent for approval", cancel: "Cancelled",
  "workflow.approve": "Approved", "workflow.return": "Sent back", "workflow.reject": "Rejected", "material_request.review_edit": "Edited in review",
  lines_decided: "Lines decided", change_proposed: "Purchase asked a change" };
const STATUS: Record<string, string> = { draft: "Draft", in_review: "Awaiting approval", returned: "Sent back", approved: "Approved", rejected: "Rejected", cancelled: "Cancelled", closed: "Fulfilled" };

export default function MrDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [noteFor, setNoteFor] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const q = useQuery({ queryKey: ["mr", id], queryFn: () => api(`/material-requests/${id}`) });
  const h = useQuery({ queryKey: ["mr-h", id], queryFn: () => api(`/material-requests/${id}/history`) });
  const ins = useQuery({ queryKey: ["mr-ins", id], staleTime: 60000, queryFn: () => api<any>(`/material-requests/${id}/insights`) });
  const d = q.data;
  useRecordContext(d?.id,d?.project?.id,d?.site?.id);

  const [appr, setAppr] = useState<Record<string, { on: boolean; qty: number; spec: string; act: "hold" | "reject"; note: string }> | null>(null);
  const [apprNote, setApprNote] = useState("");
  const [chg, setChg] = useState<{ l: any; qty?: number; spec: string; note: string } | null>(null);
  const [lineAct, setLineAct] = useState<{ l: any; action: "approve" | "reject"; qty?: number; note: string } | null>(null);
  const openApprove = () => setAppr(Object.fromEntries(d.lines.map((l: any) => [l.id, { on: l.item.approval === "approved", qty: Number(l.qty), spec: l.spec || "", act: "hold" as const, note: "" }])));
  const approveLines = async () => {
    if (d.lines.some((l: any) => !appr?.[l.id]?.on && appr?.[l.id]?.act === "reject" && !appr[l.id].note.trim())) { message.error("Write a remark for each rejected line"); return; }
    if (d.lines.some((l: any) => appr?.[l.id]?.on && appr[l.id].qty < Number(l.qty) && !appr[l.id].note.trim())) { message.error("Give the reason where you approve less than asked"); return; }
    await run("approve", apprNote.trim(), d.lines.map((l: any) => appr![l.id].on ? { id: l.id, approvedQty: appr![l.id].qty, spec: appr![l.id].spec, note: appr![l.id].note.trim() } : { id: l.id, action: appr![l.id].act, note: appr![l.id].note.trim() }));
    setAppr(null);
  };
  const decideLine = async () => {
    if (!lineAct) return;
    try {
      await api(`/material-requests/${id}/decide-lines`, { method: "POST", body: { expectedVersion: d.version, lines: [{ id: lineAct.l.id, action: lineAct.action, approvedQty: lineAct.qty, note: lineAct.note }] } });
      message.success(lineAct.action === "approve" ? `Line ${lineAct.l.lineNo} approved` : `Line ${lineAct.l.lineNo} rejected`);
      setLineAct(null); qc.invalidateQueries();
    } catch (e: any) { message.error(errorText(e)); }
  };
  const proposeChange = async () => {
    if (!chg) return;
    try {
      await api(`/material-requests/${id}/propose-change`, { method: "POST", body: { expectedVersion: d.version, lineId: chg.l.id, qty: chg.qty, spec: chg.spec, note: chg.note } });
      message.success("Sent back to the approver"); setChg(null); qc.invalidateQueries();
    } catch (e: any) { message.error(errorText(e)); }
  };
  const run = async (action: string, n = "", lines?: any[]) => {
    try {
      await api(`/material-requests/${id}/transitions`, { method: "POST", body: { action, expectedVersion: d.version, note: n, ...(lines ? { lines } : {}) } });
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
      <PageHeader title={<Space>{d.documentNo || "Draft request"}<Tag color={statusColor[d.status]}>{STATUS[d.status] ?? d.status}</Tag></Space>}
        crumbs={[{ label: "Procurement" }, { label: "Material Requests", to: "/procurement/material-requests" }, { label: d.documentNo || "Draft" }]}
        actions={<Space wrap><PrintButton to={`/print/material-request/${id}`} label="PDF"/>
          {d.permissions.reserve && <Button type="primary" onClick={() => nav(`/procurement/issues/new?mr=${id}`)}>Reserve / issue stock</Button>}
          {d.permissions.edit && <Button onClick={() => nav("edit")}>Edit</Button>}
          {d.permittedTransitions.map((t: string) => (
            <Button key={t} type={t === "approve" || t === "submit" ? "primary" : "default"} danger={t === "reject"}
              onClick={() => (t === "approve" ? openApprove() : ["return", "reject", "cancel"].includes(t) && d.status !== "draft" ? setNoteFor(t) : run(t))}>{LABEL[t]}</Button>))}
        </Space>} />
      <DocChain type="material_request" id={id} />
      <MrPurchaseStatus id={id!} />
      <Card className="card doc-top"><DocSteps steps={MR_STEPS} status={d.status} /><div className="doc-stats"><div><span>Material lines</span><b>{d.lines.length}</b></div><div><span>Required by</span><b>{dayjs(d.needBy).format('DD MMM YYYY')}</b></div><div><span>Lines to buy</span><b>{d.lines.filter((l:any)=>Number(l.toProcure)>0).length}</b></div><div><span>Issued from stock</span><b>{d.lines.filter((l:any)=>Number(l.issuedQty)>0).length}</b></div></div></Card>
      <Card className="card" title="Request details">
        <Descriptions size="small" column={{ xs: 1, md: 3 }}>
          <Descriptions.Item label="Project">{d.project.code} · {d.project.name}</Descriptions.Item>
          <Descriptions.Item label="Site">{d.site?.code}</Descriptions.Item>
          <Descriptions.Item label="Need by">{dayjs(d.needBy).format("DD MMM YYYY")}</Descriptions.Item>
          {d.purpose && <Descriptions.Item label="Purpose">{d.purpose}</Descriptions.Item>}
          <Descriptions.Item label="Raised by">{d.createdBy}</Descriptions.Item>
          {d.notes && <Descriptions.Item label="Note for approver">{d.notes}</Descriptions.Item>}
        </Descriptions>
      </Card>
      <Card className="card" title="Materials">
        <Table rowKey="id" noSelect pagination={false} dataSource={d.lines} scroll={{ x: 700 }} columns={[
          { title: "#", dataIndex: "lineNo", width: 40 },
          { title: "Item", render: (_, l: any) => <>{l.item.code} — {l.item.name}{l.item.approval === "pending" && <Tag color="gold" style={{ marginLeft: 6, cursor: "pointer" }} onClick={(e) => { e.stopPropagation(); nav(`/procurement/items?tab=requests&id=${l.item.id}`); }}>New item · awaiting stores — review</Tag>}{l.item.approval === "rejected" && <Tag color="red" style={{ marginLeft: 6 }}>Item rejected — change it</Tag>}</> },
          { title: "Type", dataIndex: "usage", render: (v: string) => v === "consumable" ? "Consumable" : v === "non_consumable" ? "Non-consumable" : "" },
          ...(d.lines.some((l: any) => l.wbs && l.wbs.code !== "GEN") ? [{ title: "WBS", render: (_: any, l: any) => l.wbs && l.wbs.code !== "GEN" ? `${l.wbs.code} ${l.wbs.name}` : "—" }] : []),
          { title: "Requested", render: (_, l: any) => `${Number(l.qty)} ${l.uom}` },
          { title: "Size", width: 230, render: (_, l: any) => l.spec || ([l.length, l.width, l.thickness].some((x) => x != null) ? `${[l.length, l.width, l.thickness].map((x) => x != null ? Number(x) : "–").join(" × ")} mm` : "") },
          { title: "Grade", dataIndex: "grade" },
          { title: "Decision", width: 170, render: (_, l: any) => {
            const dec = l.decision || (d.status === "approved" && Number(l.approvedQty) > 0 ? "approved" : "");
            if (!dec) return d.status === "in_review" ? <Tag color="blue">Awaiting approval</Tag> : <span className="text-muted">—</span>;
            return <Space direction="vertical" size={2}>
              <Tag color={dec === "approved" ? "green" : dec === "waiting" ? "gold" : "red"}>{dec === "approved" ? "Approved" : dec === "waiting" ? "Waiting approval" : "Rejected"}</Tag>
              {l.decidedBy && dec !== "waiting" && <small className="text-muted">{dec === "approved" ? "Approved" : "Rejected"} by {l.decidedBy}</small>}
              {l.approvedSpec && dec === "approved" && <small>Approved spec: {l.approvedSpec}</small>}
              {l.decisionNote && <small className="text-muted">Remark: {l.decisionNote}</small>}
              {l.proposal && <small style={{ color: "#B7791F" }}>Purchase{l.proposal.by ? ` (${l.proposal.by})` : ""} asks: {l.proposal.qty ? `${l.proposal.qty} ${l.uom}` : ""}{l.proposal.spec ? ` · ${l.proposal.spec}` : ""}</small>}
              {dec === "approved" && d.permissions.proposeChange && Number(l.reservedQty) === 0 && Number(l.issuedQty) === 0 &&
                <Button size="small" onClick={() => setChg({ l, qty: Number(l.approvedQty), spec: l.approvedSpec || l.spec || "", note: "" })}>Not available — ask change</Button>}
              {dec === "waiting" && d.permissions.decideLines && <Space size={4}>
                <Button size="small" type="primary" disabled={l.item.approval !== "approved"} title={l.item.approval !== "approved" ? "Approve the new item first" : ""} onClick={() => setLineAct({ l, action: "approve", qty: Number(l.proposal?.qty ?? l.qty), note: "" })}>Approve</Button>
                <Button size="small" danger onClick={() => setLineAct({ l, action: "reject", note: "" })}>Reject</Button></Space>}
            </Space>; } },
          ...(["approved", "closed"].includes(d.status) ? [{ title: "Approved", dataIndex: "approvedQty", render: Number }] : []),
          ...qtyCols(d.lines, [["reservedQty", "Reserved"], ["issuedQty", "Issued from stock"], ["toProcure", "To buy", true], ["openToIndent", "Not yet with purchase"]]),
        ]} />
      </Card>
      <RecordAttachments record={id!} entity={d.entityId} editable={d.permissions.edit} />
      <Card className="card" title="Approval & audit history">
        <Timeline items={(h.data?.audit ?? []).map((e: any) => ({
          color: e.action.includes("approve") ? "green" : e.action.includes("return") || e.action.includes("reject") ? "red" : "blue",
          children: <><b>{EVENT[e.action] ?? e.action.replace("workflow.", "").replace(/[._]/g, " ")}</b> by {e.actor} {e.role && <Tag>{e.role}</Tag>} · {dayjs(e.at).format("DD MMM YYYY HH:mm")} {e.reason && <div><i>“{e.reason}”</i></div>}</>,
        }))} />
      </Card>
      <Modal open={!!appr} width={960} title="Review lines — edit quantity / specification, then approve" okText={`Approve ${d.lines.filter((l: any) => appr?.[l.id]?.on).length} line(s)`}
        okButtonProps={{ disabled: !d.lines.some((l: any) => appr?.[l.id]?.on) }} onCancel={() => setAppr(null)} onOk={approveLines}>
        <Alert type="info" showIcon style={{ marginBottom: 10 }} message="Tick what you approve. For the rest choose Later (stays waiting — decide next time) or Reject, with a remark the requester sees." />
        <Table rowKey="id" size="small" pagination={false} dataSource={d.lines} columns={[
          { title: "", width: 40, render: (_, l: any) => <Checkbox disabled={l.item.approval !== "approved"} checked={!!appr?.[l.id]?.on} onChange={(e) => setAppr({ ...appr!, [l.id]: { ...appr![l.id], on: e.target.checked } })} /> },
          { title: "Item", render: (_, l: any) => <>{l.lineNo}. {l.item.name}{l.item.approval !== "approved" && <div><small className="text-muted">New item — waits for stores</small></div>}<LineInsight x={ins.data?.[l.id]} loading={ins.isLoading} /></> },
          { title: "Asked", render: (_, l: any) => `${Number(l.qty)} ${l.uom}` },
          { title: "Approve qty / not approved", width: 300, render: (_, l: any) => appr?.[l.id]?.on
            ? <Space direction="vertical" size={4} style={{ width: "100%" }}>
                <InputNumber size="small" min={0.001} value={appr?.[l.id]?.qty} onChange={(v) => setAppr({ ...appr!, [l.id]: { ...appr![l.id], qty: Number(v) || 0 } })} addonAfter={l.uom} />
                <Input size="small" maxLength={300} placeholder="Specification / size" value={appr?.[l.id]?.spec} onChange={(e) => setAppr({ ...appr!, [l.id]: { ...appr![l.id], spec: e.target.value } })} />
                <Input size="small" maxLength={200} status={appr?.[l.id]?.qty < Number(l.qty) && !appr?.[l.id]?.note.trim() ? "error" : undefined}
                  placeholder={appr?.[l.id]?.qty < Number(l.qty) ? `Why only ${appr?.[l.id]?.qty} of ${Number(l.qty)}? (required)` : "Remark (optional)"} value={appr?.[l.id]?.note} onChange={(e) => setAppr({ ...appr!, [l.id]: { ...appr![l.id], note: e.target.value } })} /></Space>
            : <Space direction="vertical" size={4} style={{ width: "100%" }}>
                <Segmented size="small" value={appr?.[l.id]?.act} onChange={(v) => setAppr({ ...appr!, [l.id]: { ...appr![l.id], act: v as any } })}
                  options={[{ value: "hold", label: "Later" }, ...(l.item.approval === "approved" ? [{ value: "reject", label: "Reject" }] : [{ value: "reject", label: "Reject" }])]} />
                <Input size="small" maxLength={200} placeholder={appr?.[l.id]?.act === "reject" ? "Remark (required)" : "Remark (optional)"} value={appr?.[l.id]?.note}
                  onChange={(e) => setAppr({ ...appr!, [l.id]: { ...appr![l.id], note: e.target.value } })} /></Space> },
        ]} />
        <Input.TextArea rows={2} maxLength={400} style={{ marginTop: 10 }} placeholder="Remark for the whole request (optional) — requester and purchase see it" value={apprNote} onChange={(e) => setApprNote(e.target.value)} />
      </Modal>
      <Modal open={!!lineAct} title={lineAct ? `${lineAct.action === "approve" ? "Approve" : "Reject"} line ${lineAct.l.lineNo} — ${lineAct.l.item.name}` : ""} onCancel={() => setLineAct(null)} onOk={decideLine}
        okText={lineAct?.action === "approve" ? "Approve" : "Reject"} okButtonProps={{ danger: lineAct?.action === "reject", disabled: !!lineAct && !lineAct.note.trim() && (lineAct.action === "reject" || (lineAct.qty ?? 0) < Number(lineAct.l.proposal?.qty ?? lineAct.l.qty)) }}>
        {lineAct?.action === "approve"
          ? <Space direction="vertical" style={{ width: "100%" }}>
              <LineInsight x={ins.data?.[lineAct.l.id]} loading={ins.isLoading} />
              {lineAct.l.proposal && <Alert type="warning" showIcon message={`Purchase asks: ${lineAct.l.proposal.qty ?? ""} ${lineAct.l.uom}${lineAct.l.proposal.spec ? " · " + lineAct.l.proposal.spec : ""}`} description={lineAct.l.proposal.note} />}
              <InputNumber style={{ width: "100%" }} min={0.001} value={lineAct.qty} onChange={(v) => setLineAct({ ...lineAct, qty: Number(v) || 0 })} addonAfter={lineAct.l.uom} />
              <Input maxLength={200} status={(lineAct.qty ?? 0) < Number(lineAct.l.proposal?.qty ?? lineAct.l.qty) && !lineAct.note.trim() ? "error" : undefined}
                placeholder={(lineAct.qty ?? 0) < Number(lineAct.l.proposal?.qty ?? lineAct.l.qty) ? "Why less than asked? (required)" : "Remark (optional)"} value={lineAct.note} onChange={(e) => setLineAct({ ...lineAct, note: e.target.value })} /></Space>
          : <Input.TextArea rows={3} placeholder="Reason (requester sees it)" value={lineAct?.note} onChange={(e) => lineAct && setLineAct({ ...lineAct, note: e.target.value })} />}
      </Modal>
      <Modal open={!!chg} title={chg ? `Ask change — line ${chg.l.lineNo} ${chg.l.item.name}` : ""} okText="Send to approver" onCancel={() => setChg(null)} onOk={proposeChange}
        okButtonProps={{ disabled: !chg?.note.trim() }}>
        {chg && <Space direction="vertical" style={{ width: "100%" }}>
          <small className="text-muted">Approved: {Number(chg.l.approvedQty)} {chg.l.uom}{(chg.l.approvedSpec || chg.l.spec) ? ` · ${chg.l.approvedSpec || chg.l.spec}` : ""}</small>
          <InputNumber style={{ width: "100%" }} min={0.001} value={chg.qty} onChange={(v) => setChg({ ...chg, qty: Number(v) || 0 })} addonBefore="Available qty" addonAfter={chg.l.uom} />
          <Input maxLength={300} addonBefore="Available spec" value={chg.spec} onChange={(e) => setChg({ ...chg, spec: e.target.value })} />
          <Input.TextArea rows={2} maxLength={200} placeholder="What is not available (required)" value={chg.note} onChange={(e) => setChg({ ...chg, note: e.target.value })} />
        </Space>}
      </Modal>
      <Modal open={!!noteFor} title={`${LABEL[noteFor ?? ""]} — note required`} onCancel={() => setNoteFor(null)}
        okButtonProps={{ disabled: !note.trim() }} onOk={() => run(noteFor!, note)}>
        <Input.TextArea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Reason" />
      </Modal>
    </Space>
  );
}

/** Quantity columns shown only when some line has a value in them. */
function qtyCols(lines: any[], cols: [string, string, boolean?][]) {
  return cols.filter(([k]) => lines.some((l) => Number(l[k]) > 0))
    .map(([k, t, bold]) => ({ title: t, dataIndex: k, align: "right" as const, render: (v: any) => bold ? <b>{Number(v)}</b> : Number(v) }));
}

/** Beside each line for the approver: stock by store / site, same machines in the plant register, last purchases. */
function LineInsight({ x, loading }: { x?: any; loading?: boolean }) {
  if (loading) return <div className="mr-ins"><small className="text-muted">Checking stock…</small></div>;
  if (!x) return null;
  const tot = (x.stock ?? []).reduce((t: number, s: any) => t + Number(s.qty), 0);
  return (
    <div className="mr-ins">
      <div><b>In stock:</b> {x.stock?.length ? <>{tot.toLocaleString("en-IN")} {x.stock[0].uom} — {x.stock.map((s: any) => `${s.store}${s.site ? ` (${s.site})` : s.project ? ` (${s.project})` : ""}: ${Number(s.qty).toLocaleString("en-IN")}`).join(" · ")}</> : <span className="text-muted">none</span>}</div>
      {x.isMachine && <div><b>Same machines:</b> {x.machines?.length ? x.machines.map((m: any) => `${m.code} ${m.name}${m.make ? ` (${m.make})` : ""} @ ${m.site || m.project || "yard"} · ${m.availability}${m.ownership !== "owned" ? " · hired" : ""}`).join(" | ") : <span className="text-muted">none in plant register</span>}</div>}
      <div><b>Last bought:</b> {x.lastPurchases?.length ? x.lastPurchases.map((p: any) => <span key={p.poId} className="mr-ins-po">{dayjs(p.date).format("DD MMM YY")} · {p.vendor} · ₹{Number(p.rate).toLocaleString("en-IN")}/{p.uom} × {Number(p.qty)} ({p.poNo})</span>) : <span className="text-muted">never</span>}</div>
    </div>
  );
}

/** Requester sees: PO placed, vendor accepted, expected delivery, received so far. */
function MrPurchaseStatus({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["mr-purchase", id], queryFn: () => api<{ items: any[] }>(`/material-requests/${id}/purchase-status`) });
  if (!q.data?.items.length) return null;
  return <Card className="card" title="Purchase status">{q.data.items.map((p) => {
    const done = p.lines.every((l: any) => Number(l.received) >= Number(l.ordered));
    return <div key={p.id} className="mr-po">
      <div><Link to={`/procurement/purchase-orders/${p.id}`}><b>{p.documentNo || "PO (draft)"}</b></Link> · {p.vendor}{" "}
        {done ? <Tag color="green">Material received</Tag> : p.acceptedAt ? <Tag color="green">Vendor accepted {dayjs(p.acceptedAt).format("DD MMM")}</Tag> : ["released", "amending"].includes(p.status) ? <Tag color="blue">PO sent to vendor</Tag> : <Tag>PO {p.status.replace("_", " ")}</Tag>}
        {!done && p.expected && <Tag color={dayjs(p.expected).isBefore(dayjs(), "day") ? "red" : "gold"}>Expected by {dayjs(p.expected).format("DD MMM YYYY")}</Tag>}</div>
      <div className="muted" style={{ fontSize: 12 }}>{p.lines.map((l: any) => `${l.item}: ${l.received}/${l.ordered} ${l.uom} received`).join(" · ")}</div>
    </div>;
  })}</Card>;
}
