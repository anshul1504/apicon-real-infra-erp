import { useState } from "react";
import { Alert, App, Button, Card, Col, Descriptions, Form, Input, Modal, Row, Select, Space, Table, Tag, Timeline, Typography } from "antd";
import { CheckCircleFilled, CheckOutlined, EditOutlined, PrinterOutlined, SendOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import DocSteps from "../../components/DocSteps";
import PoDocument, { inr, qn } from "./PoDocument";
import { poColor } from "./PoList";

const STEPS = [{ key: "draft", label: "Draft" }, { key: "in_review", label: "Signatory approval" }, { key: "released", label: "Released" }, { key: "closed", label: "Delivered" }];
type Dlg = null | "approve" | "return" | "reject" | "cancel" | "amend" | "dispatch" | "discard_amendment";
const TITLES: Record<string, string> = { approve: "Sign & release PO", return: "Return to buyer", reject: "Reject", cancel: "Cancel PO", amend: "Start amendment", dispatch: "Record dispatch to vendor", discard_amendment: "Discard amendment" };

export default function PoDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [dlg, setDlg] = useState<Dlg>(null);
  const q = useQuery({ queryKey: ["po", id], queryFn: () => api<any>(`/purchase-orders/${id}`) });
  const h = useQuery({ queryKey: ["po-h", id], queryFn: () => api<any>(`/purchase-orders/${id}/history`) });
  const d = q.data;
  const refresh = () => { ["po", "po-h", "pos", "po-sources"].forEach((k) => qc.invalidateQueries({ queryKey: [k] })); };
  const can = (a: string) => !!d?.permittedActions.includes(a);
  const run = async (action: string, note = "") => {
    try {
      await api(`/purchase-orders/${id}/transitions`, { method: "POST", body: { action, expectedVersion: d.version, note } });
      message.success({ submit: "Sent to the authorised signatory", approve: "PO signed and released — commitment reserved", return: "Returned to buyer", reject: "Rejected", cancel: "PO cancelled — awarded quantity released", amend: "Amendment started — edit and resubmit", discard_amendment: "Amendment discarded" }[action] ?? "Done");
      setDlg(null); form.resetFields(); refresh();
      if (action === "amend") nav(`/procurement/purchase-orders/${id}/edit`);
    } catch (e) { message.error(errorText(e)); }
  };
  const onOk = async (v: any) => {
    if (dlg === "dispatch") {
      try { await api(`/purchase-orders/${id}/dispatch`, { method: "POST", body: { via: v.via, to: v.to || "", note: v.note || "" } }); message.success("Dispatch recorded"); setDlg(null); form.resetFields(); refresh(); }
      catch (e) { message.error(errorText(e)); }
    } else run(dlg!, v.note || "");
  };

  if (q.isError) return <Alert type="error" showIcon message={errorText(q.error)} />;
  if (!d) return <Card loading />;
  const received = d.lines.reduce((s: number, l: any) => s + Number(l.receivedQty), 0);
  const ordered = d.lines.reduce((s: number, l: any) => s + Number(l.releasedQty), 0);
  const noteReq = dlg && ["return", "reject", "dispatch"].includes(dlg) ? dlg !== "dispatch" : dlg === "cancel" && d.status === "released";

  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <PageHeader title={<Space wrap>{d.documentNo || "PO draft"}<Tag color={poColor(d.status)}>{d.status.replace("_", " ")}</Tag>
        {d.revision > 0 && <Tag>Rev {d.revision}</Tag>}{d.acknowledgedAt && <Tag color="green" icon={<CheckCircleFilled />}>Vendor acknowledged</Tag>}
        <Typography.Text type="secondary" style={{ fontSize: 13, fontWeight: 400 }}>{d.vendor.name}</Typography.Text></Space>}
        sub={`${d.project.code} · ${d.project.name} · from ${d.award.documentNo} · buyer ${d.createdBy}`}
        crumbs={[{ label: "Procurement" }, { label: "Purchase Orders", to: "/procurement/purchase-orders" }, { label: d.documentNo || "Draft" }]}
        actions={<Space wrap>
          {can("edit") && <Button icon={<EditOutlined />} onClick={() => nav("edit")}>{d.status === "amending" ? "Edit amendment" : "Edit"}</Button>}
          {can("submit") && <Button type="primary" onClick={() => Modal.confirm({ title: d.status === "amending" ? "Submit amendment for signature?" : "Submit PO for signature?", content: `${inr(d.total)} to ${d.vendor.name}.`, okText: "Submit", onOk: () => run("submit") })}>Submit for signature</Button>}
          {can("approve") && <Button type="primary" icon={<CheckOutlined />} onClick={() => setDlg("approve")}>Sign & release</Button>}
          {can("return") && <Button onClick={() => setDlg("return")}>Return</Button>}
          {can("reject") && <Button danger onClick={() => setDlg("reject")}>Reject</Button>}
          {can("dispatch") && <Button icon={<SendOutlined />} onClick={() => setDlg("dispatch")}>Record dispatch</Button>}
          {can("amend") && <Button onClick={() => setDlg("amend")}>Amend</Button>}
          {can("discard_amendment") && <Button onClick={() => setDlg("discard_amendment")}>Discard amendment</Button>}
          <Button icon={<PrinterOutlined />} onClick={() => window.open(`/print/po/${id}`, "_blank")}>Print / PDF</Button>
          {can("cancel") && <Button danger type="text" onClick={() => setDlg("cancel")}>Cancel</Button>}
        </Space>} />

      <Card className="card doc-top">
        <DocSteps steps={STEPS} status={d.status === "amending" ? "released" : d.status} at={d.status === "cancelled" ? (d.revisions.length ? "released" : "draft") : undefined} />
        <div className="doc-stats">
          <div><span>Order value</span><b>{inr(d.total, 0)}</b></div>
          <div><span>Ordered / received</span><b>{qn(ordered)} / {qn(received)}</b></div>
          <div><span>Next delivery</span><b style={{ fontSize: 14 }}>{d.nextDelivery ? dayjs(d.nextDelivery).format("DD MMM YYYY") : "—"}</b></div>
          <div><span>Project committed (all POs)</span><b>{inr(d.committed, 0)}</b></div>
        </div>
      </Card>

      {d.status === "amending" && <Alert type="warning" showIcon message="Amendment in progress" description={`Revision ${d.revision} stays in force for the vendor and stores until the amendment is signed.${d.amendmentReason ? ` Reason: ${d.amendmentReason}` : ""}`} />}
      {d.status === "in_review" && d.inAmendment && <Alert type="info" showIcon message={`Amendment awaiting signature — becomes revision ${d.revision + 1}`} description={d.amendmentReason} />}
      {d.status === "returned" && <Alert type="warning" showIcon message="Returned by the signatory" description={h.data?.approvals?.at(-1)?.tasks?.find((t: any) => t.status === "returned")?.note} />}
      {d.status === "released" && !d.dispatches.length && can("dispatch") && <Alert type="info" showIcon message="Released — the vendor can see and acknowledge it on the vendor portal. Record how the signed copy was sent (email / courier / by hand)." />}

      <Row gutter={16}>
        <Col xs={24} xl={16}><Card className="card po-preview" bodyStyle={{ padding: 0 }}><PoDocument po={d} draft={d.status !== "released"} /></Card></Col>
        <Col xs={24} xl={8}>
          <Space direction="vertical" style={{ width: "100%" }} size="middle">
            <Card className="card" title="Delivery status">
              <Table rowKey="id" size="small" pagination={false} dataSource={d.lines} columns={[
                { title: "Item", render: (_, l: any) => <b>{l.item.name}</b> },
                { title: "Ordered", align: "right", render: (_, l: any) => `${qn(l.releasedQty)} ${l.uom}` },
                { title: "Outstanding", align: "right", render: (_, l: any) => <b>{qn(l.outstanding)}</b> },
              ]} />
              <small className="muted">Receipts arrive with GRN (PR-06).</small>
            </Card>
            <Card className="card" title="Revisions">
              {d.revisions.length === 0 ? <span className="muted">Not released yet</span> : (
                <Timeline items={d.revisions.map((r: any) => ({ color: "green", children: <><b>Rev {r.revision}</b> · {inr(r.total, 0)}<div className="muted">{dayjs(r.releasedAt).format("DD MMM YYYY, h:mm A")} · {r.releasedBy}</div>{r.reason && <i>“{r.reason}”</i>}</> }))} />)}
            </Card>
            <Card className="card" title="Dispatch record">
              {d.dispatches.length === 0 ? <span className="muted">Not dispatched yet</span> : (
                <Descriptions size="small" column={1}>{d.dispatches.map((x: any, i: number) => <Descriptions.Item key={i} label={`Rev ${x.revision} · ${x.via}`}>{x.to || "—"} · {dayjs(x.at).format("DD MMM, h:mm A")} · {x.by}{x.note && <div><i>{x.note}</i></div>}</Descriptions.Item>)}</Descriptions>)}
              {d.acknowledgedAt && <Alert style={{ marginTop: 12 }} type="success" showIcon message={`Acknowledged by ${d.acknowledgedBy} on ${dayjs(d.acknowledgedAt).format("DD MMM YYYY, h:mm A")}`} />}
            </Card>
            <Card className="card" title="Audit trail">
              <Timeline items={(h.data?.audit ?? []).map((e: any) => ({ color: /approve|acknowledged/.test(e.action) ? "green" : /reject|cancel/.test(e.action) ? "red" : /return|amend/.test(e.action) ? "orange" : "blue",
                children: <><b>{e.action.replace(/^(purchase_order|workflow)\./, "").replace(/_/g, " ")}</b>{e.actor && ` by ${e.actor}`} · {dayjs(e.at).format("DD MMM HH:mm")}{e.reason && <div><i>“{e.reason}”</i></div>}</> }))} />
            </Card>
          </Space>
        </Col>
      </Row>

      <Modal open={!!dlg} title={dlg ? TITLES[dlg] : ""} okText={dlg ? TITLES[dlg] : ""} okButtonProps={{ danger: dlg === "reject" || dlg === "cancel" }} onCancel={() => setDlg(null)} onOk={() => form.submit()} destroyOnHidden>
        <Form form={form} layout="vertical" onFinish={onOk} initialValues={{ via: "email" }}>
          {dlg === "approve" && <Alert type="info" showIcon style={{ marginBottom: 12 }} message={`Releasing ${d.inAmendment ? `revision ${d.revision + 1}` : "this PO"} reserves ${inr(d.total, 0)} against ${d.project.code} and draws the quantity from ${d.award.documentNo}. If another PO took that quantity first, release is refused.`} />}
          {dlg === "amend" && <p>The released revision stays in force until the amendment is signed. Increases must fit the open award quantity.</p>}
          {dlg === "cancel" && d.status === "released" && <p>The awarded quantity becomes available for another PO and the commitment is reversed.</p>}
          {dlg === "dispatch" && <><Form.Item name="via" label="Sent by"><Select options={[{ value: "email", label: "Email" }, { value: "courier", label: "Courier" }, { value: "hand", label: "By hand" }, { value: "portal", label: "Vendor portal only" }]} /></Form.Item>
            <Form.Item name="to" label="To (email / person / docket no.)"><Input /></Form.Item></>}
          {dlg !== "discard_amendment" && <Form.Item name="note" label={noteReq ? "Reason (audited)" : "Note (optional)"} rules={noteReq ? [{ required: true, message: "Required" }] : []}><Input.TextArea rows={3} /></Form.Item>}
          {dlg === "discard_amendment" && <p>All amendment changes are dropped and the PO returns to revision {d.revision}.</p>}
        </Form>
      </Modal>
    </Space>
  );
}
