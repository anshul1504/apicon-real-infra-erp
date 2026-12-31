import {useRecordContext} from '../../lib/context';
import DocChain from "../../components/DocChain";
import { useState } from "react";
import { Alert, App, Button, Card, Col, Descriptions, Form, Input, Modal, Row, Select, Space, Tag, Tabs, Timeline, Tooltip, Typography } from "antd";
import { Table } from "../../components/DataTable";
import { CheckCircleFilled, CheckOutlined, EditOutlined, PrinterOutlined, SendOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import RecordAttachments from "../../components/RecordAttachments";
import { ApprovalHistory } from "../purchaseReturns/shared";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import DocSteps from "../../components/DocSteps";
import PoDocument, { inr, qn, inWords } from "./PoDocument";
import SharePo from "./SharePo";
import PayRequest from "./PayRequest";
import PoAdvances from "./PoAdvances";
import { poColor } from "./PoList";

const STEPS = [{ key: "draft", label: "Draft" }, { key: "in_review", label: "Signatory approval" }, { key: "released", label: "Released" }, { key: "closed", label: "Delivered" }];
type Dlg = null | "approve" | "return" | "reject" | "cancel" | "amend" | "dispatch" | "discard_amendment" | "close" | "short_close" | "reactivate" | "pay";
const TITLES: Record<string, string> = { pay: "Send for vendor payment", close: "Close delivered PO", short_close: "Short-close PO", approve: "Sign & release PO", return: "Return to buyer", reject: "Reject", cancel: "Cancel PO", amend: "Start amendment", dispatch: "PO sent manually", discard_amendment: "Discard amendment", reactivate: "Reactivate PO" };

export default function PoDetail() {
  const { id } = useParams();
  const { pathname } = useLocation();
  const [tab, setTab] = useState(pathname.includes("/attachments") ? "documents" : "document");
  const nav = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [dlg, setDlg] = useState<Dlg>(null);
  const [share, setShare] = useState(new URLSearchParams(window.location.search).get("share") === "1");
  const [pay, setPay] = useState(false);
  const q = useQuery({ queryKey: ["po", id], queryFn: () => api<any>(`/purchase-orders/${id}`) });
  const h = useQuery({ queryKey: ["po-h", id], queryFn: () => api<any>(`/purchase-orders/${id}/history`) });
  const d = q.data;
  useRecordContext(d?.id,d?.project?.id,d?.site?.id);
  const refresh = () => { ["po", "po-h", "pos", "po-sources"].forEach((k) => qc.invalidateQueries({ queryKey: [k] })); };
  const can = (a: string) => !!d?.permittedActions.includes(a);
  const run = async (action: string, note = "") => {
    try {
      if (action === 'pay') { await api(`/purchase-orders/${id}/send-for-payment`, { method: 'POST', body: { expectedVersion: d.version, note } }); message.success('Sent to accounts for vendor payment'); setDlg(null); form.resetFields(); refresh(); return; }
      if (action === 'close' || action === 'short_close') await api(`/purchase-orders/${id}/close`, { method:'POST',body:{expectedVersion:d.version,short:action==='short_close',note}});
      else await api(`/purchase-orders/${id}/transitions`, { method: "POST", body: { action, expectedVersion: d.version, note } });
      message.success({ submit: "Sent to the authorised signatory", approve: "PO signed and released — commitment reserved", return: "Returned to buyer", reject: "Rejected", cancel: "PO cancelled — awarded quantity released", reactivate: "PO is a draft again — submit it for signature", amend: "Amendment started — edit and resubmit", discard_amendment: "Amendment discarded" }[action] ?? "Done");
      setDlg(null); form.resetFields(); refresh();
      if (action === "amend") nav(`/procurement/purchase-orders/${id}/edit`);
      if (action === "approve") setShare(true);  // released: send it to the vendor right away
    } catch (e) { message.error(errorText(e)); }
  };
  const onOk = async (v: any) => {
    if (dlg === "dispatch") {
      try { await api(`/purchase-orders/${id}/dispatch`, { method: "POST", body: { via: v.via, to: v.to || "", note: v.note || "" } }); message.success("Recorded"); setDlg(null); form.resetFields(); refresh(); }
      catch (e) { message.error(errorText(e)); }
    } else run(dlg!, v.note || "");
  };

  if (q.isError) return <Alert type="error" showIcon message={errorText(q.error)} />;
  if (!d) return <Card loading />;
  const deliveredLines = ["released", "amending", "closed"].includes(d.status) ? d.lines.filter((l:any)=>Number(l.outstanding)===0 && Number(l.receivedQty)>0).length : 0;
  const noteReq = dlg === "reactivate" || dlg === "short_close" || dlg && ["return", "reject", "dispatch"].includes(dlg) ? dlg !== "dispatch" : dlg === "cancel" && d.status === "released";

  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <PageHeader title={<Space wrap>{d.documentNo || "PO draft"}<Tag color={poColor(d.status)}>{d.status.replace("_", " ")}</Tag>
        {d.revision > 0 && <Tag>Rev {d.revision}</Tag>}{d.acknowledgedAt && <Tag color="green" icon={<CheckCircleFilled />}>Accepted{d.acknowledgedName ? ` by ${d.acknowledgedName}` : " by vendor"}</Tag>}
        <Typography.Text type="secondary" style={{ fontSize: 13, fontWeight: 400 }}>{d.vendor.name}</Typography.Text></Space>}
        sub={`${d.project.code} · ${d.project.name} · from ${d.award.documentNo} · buyer ${d.createdBy}`}
        crumbs={[{ label: "Procurement" }, { label: "Purchase Orders", to: "/procurement/purchase-orders" }, { label: d.documentNo || "Draft" }]}
        actions={<Space wrap>
          {can("edit") && <Button icon={<EditOutlined />} onClick={() => nav("edit")}>{d.status === "amending" ? "Edit amendment" : "Edit"}</Button>}
          {can("submit") && <Button type="primary" onClick={() => Modal.confirm({ title: d.status === "amending" ? "Submit amendment for signature?" : "Submit PO for signature?", content: `${inr(d.total)} to ${d.vendor.name}.`, okText: "Submit", onOk: () => run("submit") })}>Submit for signature</Button>}
          {can("approve") && <Button type="primary" icon={<CheckOutlined />} onClick={() => setDlg("approve")}>Sign & release</Button>}
          {can("return") && <Button onClick={() => setDlg("return")}>Return</Button>}
          {can("reject") && <Button danger onClick={() => setDlg("reject")}>Reject</Button>}
          {(can("dispatch") || can("share")) && <Button type={d.dispatches.length ? "default" : "primary"} icon={<SendOutlined />} onClick={() => setShare(true)}>Send to vendor</Button>}
          {can("dispatch") && <Button onClick={() => setDlg("dispatch")}>PO sent manually</Button>}
          {d.status === "closed" && !d.paymentRequestedAt && d.permissions?.sendForPayment && <Button type="primary" onClick={() => setPay(true)}>Send for vendor payment</Button>}
          {d.finalPayment && <Button icon={<CheckOutlined />} style={d.finalPayment.paid ? { color: "#367A3F", borderColor: "#367A3F" } : undefined} onClick={() => nav(`/accounts/vendor-payments/${d.finalPayment.id}`)}>{d.finalPayment.paid ? "Paid" : d.finalPayment.inProgress ? "Payment in process" : "Part paid"} · ₹{Number(d.finalPayment.paidAmount).toLocaleString("en-IN")}</Button>}
          {d.status === "closed" && d.paymentRequestedAt && d.permissions?.pay && (!d.finalPayment || (!d.finalPayment.inProgress && Number(d.finalPayment.remaining) > 0)) && <Button type="primary" onClick={() => nav(`/accounts/vendor-payments/new?vendor=${d.vendor.id}&amount=${d.finalPayment?.remaining ?? d.payment?.balance ?? ""}&po=${encodeURIComponent(d.documentNo)}&poId=${d.id}`)}>Make payment</Button>}
          {can("close") && <Button onClick={() => setDlg('close')}>Close delivered PO</Button>}
          {can("short_close") && <Button onClick={() => setDlg('short_close')}>Short-close</Button>}
          {can("amend") && <Button onClick={() => setDlg("amend")}>Amend</Button>}
          {can("discard_amendment") && <Button onClick={() => setDlg("discard_amendment")}>Discard amendment</Button>}
          <Button icon={<PrinterOutlined />} onClick={() => window.open(`/print/po/${id}`, "_blank")}>Print / PDF</Button>
          {can("cancel") && <Button danger type="text" onClick={() => setDlg("cancel")}>Cancel</Button>}
          {can("reactivate") && <Button type="primary" onClick={() => setDlg("reactivate")}>Reactivate</Button>}
        </Space>} />
      <DocChain type="purchase_order" id={id} />

      <Card className="card doc-top">
        <DocSteps steps={STEPS} status={d.status === "amending" ? "released" : d.status} at={d.status === "cancelled" ? (d.revisions.length ? "released" : "draft") : undefined} />
        <div className="doc-stats">
          <div><span>Order value</span><b>{inr(d.total, 0)}</b></div>
          <div><span>Delivered lines</span><b>{deliveredLines} / {d.lines.length}</b></div>
          <div><span>Next delivery</span><b style={{ fontSize: 14 }}>{d.nextDelivery ? dayjs(d.nextDelivery).format("DD MMM YYYY") : "—"}</b></div>
          <div><span>Project committed (all POs)</span><b>{inr(d.committed, 0)}</b></div>
        </div>
      </Card>

      {d.status === "amending" && <Alert type="warning" showIcon message="Amendment in progress" description={`Revision ${d.revision} stays in force for the vendor and stores until the amendment is signed.${d.amendmentReason ? ` Reason: ${d.amendmentReason}` : ""}`} />}
      {d.status === "in_review" && d.inAmendment && <Alert type="info" showIcon message={`Amendment awaiting signature — becomes revision ${d.revision + 1}`} description={d.amendmentReason} />}
      {d.status === "returned" && <Alert type="warning" showIcon message="Returned by the signatory" description={h.data?.approvals?.at(-1)?.tasks?.find((t: any) => t.status === "returned")?.note} />}
      {(d.vendorDispatches ?? []).map((x: any) => <Alert key={x.id} type="info" showIcon message={`Vendor dispatched · ${x.vehicleNo} · ${dayjs(x.createdAt).format("DD MMM, h:mm A")}`} description={<>{[x.lines.map((l: any) => `${l.item} ${l.qty} ${l.uom}`).join(", "), (x.driverName || x.driverPhone) && `Driver ${x.driverName} ${x.driverPhone}`, x.challanNo && `Challan ${x.challanNo}`, x.invoiceNo && `Invoice ${x.invoiceNo}`, x.ewayBill && `E-way ${x.ewayBill}`, x.transporter && `${x.transporter}${x.lrNo ? ` LR ${x.lrNo}` : ""}`, x.eta && `Arriving ${dayjs(x.eta).format("DD MMM")}`, `By ${x.senderName}${x.senderPhone ? ` ${x.senderPhone}` : ""}`].filter(Boolean).join(" · ")}{x.files.length > 0 && <div className="muted">{x.files.length} file(s) in PO attachments</div>}{x.remarks && <div>{x.remarks}</div>}</>} />)}
      <PoAdvances po={d} onDone={refresh} />
      {d.paymentRequestedAt && <Alert type="success" showIcon message={`Sent to accounts for vendor payment · ${dayjs(d.paymentRequestedAt).format("DD MMM YYYY, h:mm A")}${d.paymentRequestedBy ? ` · ${d.paymentRequestedBy}` : ""}`} description={<>{d.paymentNote && <div>{d.paymentNote}</div>}{d.payment && <div><b>Received {inr(d.payment.receivedValue, 2)}{d.paymentAdvancePaid ? ` − advance ${inr(d.payment.advance, 2)}` : ""} = balance payable {inr(d.payment.balance, 2)}</b></div>}{d.paymentAdvancePaid && d.paymentAdvanceRef && <div>Advance ref {d.paymentAdvanceRef}</div>}{d.paymentBank?.accountNo && <div>Bank: {[d.paymentBank.accountName, `A/c ${d.paymentBank.accountNo}`, d.paymentBank.ifsc, d.paymentBank.bankName].filter(Boolean).join(" · ")}</div>}{d.finalPayment && <div style={{ marginTop: 6 }}><Tag color={d.finalPayment.paid ? "green" : "gold"}>{d.finalPayment.paid ? "Paid" : d.finalPayment.inProgress ? "Payment in process" : "Part paid"} · {inr(d.finalPayment.paidAmount, 2)}</Tag>{!d.finalPayment.paid && Number(d.finalPayment.remaining) > 0 && <span> · balance {inr(d.finalPayment.remaining, 2)}</span>} <a onClick={() => nav(`/accounts/vendor-payments/${d.finalPayment.id}`)}>{d.finalPayment.documentNo}</a></div>}
        {d.permissions?.pay && (!d.finalPayment || (!d.finalPayment.inProgress && Number(d.finalPayment.remaining) > 0)) && <div style={{ marginTop: 8 }}><Button type="primary" size="small" onClick={() => nav(`/accounts/vendor-payments/new?vendor=${d.vendor.id}&amount=${d.finalPayment?.remaining ?? d.payment?.balance ?? ""}&po=${encodeURIComponent(d.documentNo)}&poId=${d.id}`)}>Make payment</Button></div>}</>} />}
      {d.status === "closed" && <PayRequest po={d} open={pay} onClose={() => setPay(false)} />}
      {d.vendorRemark && d.acknowledgedAt && <Alert type="success" showIcon message={`Vendor accepted${d.acknowledgedName ? ` — ${d.acknowledgedName}` : ""} on ${dayjs(d.acknowledgedAt).format("DD MMM, h:mm A")}`} description={`Remark: ${d.vendorRemark}`} />}
      {d.status === "cancelled" && can("reactivate") && <Alert type="warning" showIcon message="This PO is cancelled. Reactivate it to send it for signature again." />}
      {d.status === "released" && !d.dispatches.length && can("dispatch") && <Alert type="info" showIcon message="Released — the PO link is emailed to the vendor automatically (if the vendor has an email). Use Send to vendor for WhatsApp or to copy the link." />}
      <SharePo poId={id!} open={share} onClose={() => setShare(false)} onDone={refresh} />

      <Tabs className="po-detail-tabs" activeKey={tab} onChange={(k) => { setTab(k); if (k !== "documents" && pathname.includes("/attachments")) nav(`/procurement/purchase-orders/${id}`); }} items={[
        {key:'document',label:'PO print preview',children:<Card className="card po-document-card" title="Purchase order document" extra={<Button icon={<PrinterOutlined/>} onClick={()=>window.open(`/print/po/${id}`,'_blank')}>Print / Save as PDF</Button>}><div className="po-document-stage"><div className="po-document-sheet"><PoDocument po={d} draft={!d.releasedAt}/></div></div></Card>},
        {key:'details',label:'Order details & history',children:<Row gutter={[20, 20]}>
        <Col xs={24} xl={16}><div className="po-detail-stack">
          <Card className="card" title="Vendor & delivery information" extra={<Tag>{d.intraState?'CGST + SGST':'IGST'}</Tag>}>
            <Row gutter={[14,14]}>
              <Col xs={24} md={12}><div className="po-party-box"><h4>Vendor</h4><b>{d.vendorInfo.name}</b><p>{[d.vendorInfo.address,d.vendorInfo.city,d.vendorInfo.state].filter(Boolean).join(', ')}</p><p>GSTIN {d.vendorInfo.gstin||'—'}<br/>PAN {d.vendorInfo.pan||'—'}</p></div></Col>
              <Col xs={24} md={12}><div className="po-party-box"><h4>Deliver to</h4><b>{d.site?.name||d.project.name}</b><p>{d.shipTo}</p><p>Place of supply: {d.placeOfSupply}</p></div></Col>
            </Row>
            <Descriptions size="small" column={{xs:1,sm:1,md:2,lg:2,xl:2,xxl:2}} style={{marginTop:24}}>
              <Descriptions.Item label="Bill to">{d.billTo.name}</Descriptions.Item>
              <Descriptions.Item label="Source award"><a href={`/procurement/comparison/${d.award.id}`}>{d.award.documentNo}</a></Descriptions.Item>
              <Descriptions.Item label="Billing address">{[d.billTo.address,d.billTo.city,d.billTo.state].filter(Boolean).join(', ')}</Descriptions.Item>
              <Descriptions.Item label="GSTIN">{d.billTo.gstin||'—'}</Descriptions.Item>
            </Descriptions>
          </Card>
          <Card className="card" title="Order lines & commercial value" extra={<span className="muted">{d.lines.length} material {d.lines.length===1?'line':'lines'}</span>}>
            <Table rowKey="id" pagination={false} dataSource={d.lines} scroll={{x:620}} columns={[
              {title:'Material',width:200,render:(_,l:any)=><div className="vd-name"><b>{l.item.name}</b><small>{l.spec||l.item.code}{l.item.hsn&&` · HSN ${l.item.hsn}`}</small></div>},
              {title:'Ordered',align:'right',render:(_,l:any)=><span style={{whiteSpace:'nowrap'}}>{qn(l.qty)} {l.uom}</span>},
              {title:'Rate',align:'right',render:(_,l:any)=>inr(l.rate)},
              {title:'GST',align:'right',render:(_,l:any)=>`${l.taxPct}%`},
              {title:'Line amount',align:'right',render:(_,l:any)=><b style={{whiteSpace:'nowrap'}}>{inr(l.amount)}</b>},
            ]}/>
            <div className="po-financials"><div><span>Amount in words</span><p>{inWords(Number(d.total))}</p></div><dl><dt>Material value</dt><dd>{inr(d.subtotal)}</dd>{d.intraState?<><dt>CGST</dt><dd>{inr(d.cgst)}</dd><dt>SGST</dt><dd>{inr(d.sgst)}</dd></>:<><dt>IGST</dt><dd>{inr(d.igst)}</dd></>}<dt>Freight</dt><dd>{inr(d.freight)}</dd><dt className="total">Order value</dt><dd className="total">{inr(d.total)}</dd></dl></div>
          </Card>
          <Card className="card" title="Delivery schedule"><Table rowKey="key" pagination={false} scroll={{x:500}} dataSource={d.lines.flatMap((l:any)=>l.schedule.map((s:any,i:number)=>({...s,key:`${l.id}-${i}`,item:l.item.name,uom:l.uom})))} columns={[{title:'Material',dataIndex:'item'},{title:'Due date',dataIndex:'date',render:v=>dayjs(v).format('DD MMM YYYY')},{title:'Scheduled quantity',align:'right',render:(_,l:any)=><b>{qn(l.qty)} {l.uom}</b>}]}/></Card>
          <Card className="card" title="Terms & quality requirements"><Descriptions size="small" column={{xs:1,sm:1,md:2,lg:2,xl:2,xxl:2}}>
            <Descriptions.Item label="Payment terms">{d.paymentTerms||'As agreed'}</Descriptions.Item><Descriptions.Item label="Delivery terms">{d.deliveryTerms||'Delivered to site'}</Descriptions.Item>
            <Descriptions.Item label="Retention">{d.retentionPct}%</Descriptions.Item><Descriptions.Item label="Inspection">{d.inspectionLabel}</Descriptions.Item>
            <Descriptions.Item label="Third-party lab test">{d.labTestRequired?<Tag color="purple">Mandatory</Tag>:<Tag>Not required</Tag>}</Descriptions.Item><Descriptions.Item label="QC on receipt">{d.qcRequired===false?<Tag>Not required — straight to stock</Tag>:<Tag color="blue">Mandatory</Tag>}</Descriptions.Item><Descriptions.Item label="Test certificates">{d.testCertificate?'Required with every batch / heat':'Not specified'}</Descriptions.Item><Descriptions.Item label="Warranty">{d.warranty||'—'}</Descriptions.Item>
            <Descriptions.Item label="Liquidated damages" span={2}>{d.ldClause||'—'}</Descriptions.Item>{d.notes&&<Descriptions.Item label="Additional notes" span={2}>{d.notes}</Descriptions.Item>}
          </Descriptions></Card>
        </div></Col>
        <Col xs={24} xl={8}>
          <Space direction="vertical" style={{ width: "100%" }} size="middle">
            <Card className="card" title="Delivery status">
              <Table rowKey="id" size="small" pagination={false} dataSource={d.lines} columns={[
                { title: "Item", render: (_, l: any) => <b>{l.item.name}</b> },
                { title: "Ordered", align: "right", render: (_, l: any) => `${qn(l.releasedQty)} ${l.uom}` },
                { title: "Outstanding", align: "right", render: (_, l: any) => <b>{qn(l.outstanding)}</b> },
              ]} />
              <small className="muted">Posted GRNs update delivered quantities; QA controls issue availability.</small>
              {(d.receipts??[]).map((r:any)=><p key={r.id}><a href={`/procurement/grn/${r.id}`}>{r.documentNo}</a> · {r.status} · DC {r.challanNo}</p>)}
            </Card>
            <Card className="card" title="Revisions">
              {d.revisions.length === 0 ? <span className="muted">Not released yet</span> : (
                <Timeline items={d.revisions.map((r: any) => ({ color: "green", children: <><b>Rev {r.revision}</b> · {inr(r.total, 0)}<div className="muted">{dayjs(r.releasedAt).format("DD MMM YYYY, h:mm A")} · {r.releasedBy}</div>{r.reason && <i>“{r.reason}”</i>}</> }))} />)}
            </Card>
            <Card className="card" title="PO sent to vendor">
              {d.dispatches.length === 0 ? <span className="muted">Not sent yet</span> : (
                <Descriptions size="small" column={1}>{d.dispatches.map((x: any, i: number) => <Descriptions.Item key={i} label={`Rev ${x.revision} · ${x.via}`}>{x.to || "—"} · {dayjs(x.at).format("DD MMM, h:mm A")} · {x.by}{x.note && <div><i>{x.note}</i></div>}</Descriptions.Item>)}</Descriptions>)}
              {d.acknowledgedAt && <Alert style={{ marginTop: 12 }} type="success" showIcon message={`Accepted by ${d.acknowledgedName ? `${d.acknowledgedName} (${d.vendor?.name ?? "vendor"}, PO link)` : d.acknowledgedBy || "vendor (PO link)"} on ${dayjs(d.acknowledgedAt).format("DD MMM YYYY, h:mm A")}`} description={d.vendorRemark ? `Vendor remark: ${d.vendorRemark}` : undefined} />}
            </Card>
            <Card className="card" title="Audit trail">
              <Timeline items={(h.data?.audit ?? []).map((e: any) => ({ color: /approve|acknowledged/.test(e.action) ? "green" : /reject|cancel/.test(e.action) ? "red" : /return|amend/.test(e.action) ? "orange" : "blue",
                children: <><b>{e.action.replace(/^(purchase_order|workflow)\./, "").replace(/_/g, " ")}</b>{e.actor && ` by ${e.actor}`} · {dayjs(e.at).format("DD MMM HH:mm")}{e.reason && <div><i>“{e.reason}”</i></div>}</> }))} />
            </Card>
          </Space>
        </Col>
      </Row>},
      {key:'documents',label:'Signed copies & documents',children:<><RecordAttachments record={d.id} entity={d.entityId} editable={!!d.permissions?.attach} ownerType="procurement.purchaseorder" basePath={`/procurement/purchase-orders/${d.id}`} backLabel="Back to documents" title="Signed copies, acknowledgements & PO documents"/>
        <div style={{marginTop:16}}><ApprovalHistory items={h.data?.approvals ?? []}/></div></>},
      ]}/>

      <Modal open={!!dlg} title={dlg ? TITLES[dlg] : ""} okText={dlg ? TITLES[dlg] : ""} okButtonProps={{ danger: dlg === "reject" || dlg === "cancel" }} onCancel={() => setDlg(null)} onOk={() => form.submit()} destroyOnHidden>
        <Form form={form} layout="vertical" onFinish={onOk} initialValues={{ via: "email" }}>
          {dlg === "approve" && <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>Your signature from My profile → My signature is printed on the PO. <a href="/profile" target="_blank" rel="noreferrer">Upload / change</a></Typography.Paragraph>}
          {dlg === "approve" && <Alert type="info" showIcon style={{ marginBottom: 12 }} message={`Releasing ${d.inAmendment ? `revision ${d.revision + 1}` : "this PO"} reserves ${inr(d.total, 0)} against ${d.project.code} and draws the quantity from ${d.award.documentNo}. If another PO took that quantity first, release is refused.`} />}
          {dlg === "amend" && <p>The released revision stays in force until the amendment is signed. Increases must fit the open award quantity.</p>}
          {dlg === "reactivate" && <p>The PO goes back to draft. Submit it for signature again; on release it re-reserves the awarded quantity and budget, and the vendor gets a fresh link.</p>}
          {dlg === "cancel" && d.status === "released" && <p>The awarded quantity becomes available for another PO and the commitment is reversed.</p>}
          {dlg === "dispatch" && <><Form.Item name="via" label="Sent by"><Select options={[{ value: "email", label: "Email" }, { value: "whatsapp", label: "WhatsApp" }, { value: "courier", label: "Courier" }, { value: "hand", label: "By hand" }, { value: "portal", label: "Vendor portal only" }]} /></Form.Item>
            <Form.Item name="to" label="To (email / person / docket no.)"><Input /></Form.Item></>}
          {dlg !== "discard_amendment" && <Form.Item name="note" label={noteReq ? "Reason (audited)" : "Note (optional)"} rules={noteReq ? [{ required: true, message: "Required" }] : []}><Input.TextArea rows={3} /></Form.Item>}
          {dlg === "discard_amendment" && <p>All amendment changes are dropped and the PO returns to revision {d.revision}.</p>}
        </Form>
      </Modal>
    </Space>
  );
}
