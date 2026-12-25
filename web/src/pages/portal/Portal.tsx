import { useMemo, useState } from "react";
import { Alert, App, Button, Card, Empty, Form, Input, InputNumber, Modal, Space, Tag } from "antd";
import { Table } from "../../components/DataTable";
import { CheckCircleFilled, FileSearchOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import PoDocument from "../po/PoDocument";
import Countdown from "../../components/Countdown";

const inr = (v: number) => `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

/** VN-04 vendor portal: invitations only for this vendor; own quotations only. */
export function PortalHome() {
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["portal"], queryFn: () => api<any>("/portal/rfqs") });
  const items: any[] = q.data?.items ?? [];
  const open = items.filter((r) => r.status === "published" && dayjs(r.bidDeadline).isAfter(dayjs()));
  return (
    <>
      <PageHeader title={`Welcome, ${q.data?.vendor?.name ?? "vendor"}`} sub="Your RFQ invitations from Apicon Real Infra. Bids are sealed — only you can see your quotation." crumbs={[{ label: "Vendor portal" }]} />
      <div className="vd-tiles" style={{ gridTemplateColumns: "repeat(3, minmax(0,1fr))" }}>
        <div className="vd-tile t-in_review"><b>{open.length}</b><span>Open for bidding</span><small>Submit before the deadline</small></div>
        <div className="vd-tile t-active"><b>{items.filter((r) => r.inviteStatus === "quoted").length}</b><span>Quoted</span><small>You can revise until the deadline</small></div>
        <div className="vd-tile t-draft"><b>{items.length}</b><span>All invitations</span><small>Including closed RFQs</small></div>
      </div>
      <Card className="card">
        <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={q.isLoading} dataSource={items} scroll={{ x: 800 }} locale={{ emptyText: <Empty image={<FileSearchOutlined style={{ fontSize: 40, color: "#C3C8D4" }} />} description="No invitations yet" /> }}
          onRow={(r: any) => ({ onClick: () => nav(`/portal/rfqs/${r.id}`), className: "clickable-row" })}
          columns={[
            { title: "RFQ", render: (_, r: any) => <div className="vd-name"><b>{r.title}</b><small>{r.documentNo}{r.revision ? ` · Rev ${r.revision}` : ""} · {r.project}</small></div> },
            { title: "Deadline", width: 200, render: (_, r: any) => r.status === "published" ? <Countdown to={r.bidDeadline} compact /> : dayjs(r.bidDeadline).format("DD MMM YYYY") },
            { title: "Your status", width: 170, render: (_, r: any) => r.inviteStatus === "quoted" ? <Tag color="green" icon={<CheckCircleFilled />}>Quoted · rev {r.myRevisions}</Tag> : r.inviteStatus === "declined" ? <Tag>Declined</Tag> : <Tag color="blue">Awaiting your bid</Tag> },
          ]} />
      </Card>
    </>
  );
}

export function PortalRfq() {
  const { id } = useParams();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [decline, setDecline] = useState(false);
  const [reason, setReason] = useState("");
  const q = useQuery({ queryKey: ["portal", id], queryFn: () => api<any>(`/portal/rfqs/${id}`) });
  const vals = Form.useWatch([], form) ?? {};
  const d = q.data;
  const total = useMemo(() => (d?.lines ?? []).reduce((s: number, l: any) => {
    const base = Number(vals[`rate_${l.id}`] || 0) * Number(l.qty);
    return s + base + base * Number(vals[`tax_${l.id}`] ?? 18) / 100 + Number(vals[`fr_${l.id}`] || 0);
  }, 0), [vals, d]);
  if (q.isError) return <Alert type="error" showIcon message={errorText(q.error)} />;
  if (!d) return <Card loading />;
  const open = d.status === "published" || d.status === "opened";
  const late = dayjs(d.bidDeadline).isBefore(dayjs());
  const last = d.myQuotes[0];

  const submit = async (v: any) => {
    try {
      await api(`/portal/rfqs/${id}/quote`, { method: "POST", body: { validityDays: v.validityDays, deliveryTerms: v.deliveryTerms || "", paymentTerms: v.paymentTerms || "", notes: v.notes || "",
        lines: d.lines.map((l: any) => ({ rfqLineId: l.id, rate: v[`rate_${l.id}`], taxPct: v[`tax_${l.id}`] ?? 18, freight: v[`fr_${l.id}`] ?? 0, leadTimeDays: v[`lt_${l.id}`] ?? 7, offeredItem: v[`sub_${l.id}`] || "" })) } });
      message.success(late ? "Submitted after the deadline — sent to Apicon's late-bid review" : "Quotation submitted and sealed");
      qc.invalidateQueries({ queryKey: ["portal"] });
    } catch (e) { message.error(errorText(e)); }
  };

  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <PageHeader title={d.title} sub={`${d.documentNo}${d.revision ? ` · Revision ${d.revision}` : ""} · ${d.project}`} crumbs={[{ label: "Vendor portal", to: "/portal" }, { label: d.documentNo }]}
        actions={d.inviteStatus !== "declined" && d.status === "published" && !late && <Button onClick={() => setDecline(true)}>Decline to bid</Button>} />
      <Card className="card doc-top">
        <div className="doc-stats" style={{ marginTop: 0, paddingTop: 0, borderTop: 0 }}>
          <div><span>Bid deadline</span><b style={{ fontSize: 14 }}><Countdown to={d.bidDeadline} /></b></div>
          <div><span>Delivery</span><b style={{ fontSize: 13 }}>{d.deliveryTerms || "—"}</b></div>
          <div><span>Payment</span><b style={{ fontSize: 13 }}>{d.paymentTerms || "—"}</b></div>
          <div><span>Your submissions</span><b>{d.myRevisions}</b></div>
        </div>
        {d.notes && <Alert type="info" showIcon style={{ marginTop: 16 }} message="Instructions from Apicon" description={d.notes} />}
      </Card>
      {late && open && <Alert type="warning" showIcon message="The deadline has passed. A quotation submitted now is treated as a late bid and reviewed by Apicon before it is considered." />}
      {open ? (
        <Card className="card" title={last ? `Revise your quotation (current: revision ${last.revision})` : "Your quotation"}>
          <Form form={form} layout="vertical" onFinish={submit} initialValues={{ validityDays: last?.validityDays ?? 30, deliveryTerms: last?.deliveryTerms, paymentTerms: last?.paymentTerms,
            ...Object.fromEntries((last?.lines ?? []).flatMap((x: any) => [[`rate_${x.rfqLineId}`, Number(x.rate)], [`tax_${x.rfqLineId}`, Number(x.taxPct)], [`fr_${x.rfqLineId}`, Number(x.freight)], [`lt_${x.rfqLineId}`, x.leadTimeDays], [`sub_${x.rfqLineId}`, x.offeredItem]])) }}>
            {d.lines.map((l: any) => (
              <div key={l.id} className="quote-row">
                <div className="qh"><b>{l.lineNo}. {l.item.name}</b><span>{Number(l.qty)} {l.uom}</span>{l.spec && <small>Spec: {l.spec}</small>}</div>
                <Space wrap>
                  <Form.Item name={`rate_${l.id}`} label={`Rate per ${l.uom} (excl. GST)`} rules={[{ required: true, message: "Enter rate" }]}><InputNumber min={0.01} prefix="₹" style={{ width: 170 }} /></Form.Item>
                  <Form.Item name={`tax_${l.id}`} label="GST %"><InputNumber min={0} max={40} placeholder="18" style={{ width: 90 }} /></Form.Item>
                  <Form.Item name={`fr_${l.id}`} label="Freight (₹, total)"><InputNumber min={0} placeholder="0" style={{ width: 140 }} /></Form.Item>
                  <Form.Item name={`lt_${l.id}`} label="Delivery in (days)"><InputNumber min={0} max={365} placeholder="7" style={{ width: 130 }} /></Form.Item>
                  <Form.Item name={`sub_${l.id}`} label="Offering a substitute? (optional)"><Input placeholder="Brand / grade if different" style={{ width: 240 }} /></Form.Item>
                </Space>
              </div>))}
            <Space wrap>
              <Form.Item name="validityDays" label="Offer valid for (days)"><InputNumber min={1} max={365} /></Form.Item>
              <Form.Item name="deliveryTerms" label="Your delivery terms"><Input style={{ width: 260 }} /></Form.Item>
              <Form.Item name="paymentTerms" label="Your payment terms"><Input style={{ width: 260 }} /></Form.Item>
            </Space>
            <div className="form-actions quote-total"><span>Total landed (incl. GST & freight): <b>{inr(total)}</b></span>
              <Button type="primary" htmlType="submit">{last ? "Submit revision" : "Submit sealed quotation"}</Button></div>
          </Form>
        </Card>
      ) : <Alert type="info" showIcon message="This RFQ is closed for bidding." />}
      {d.myQuotes.length > 0 && (
        <Card className="card" title="Your submission history">
          <Table rowKey="id" pagination={false} dataSource={d.myQuotes} columns={[
            { title: "Revision", dataIndex: "revision" },
            { title: "Submitted", dataIndex: "submittedAt", render: (v) => dayjs(v).format("DD MMM YYYY, h:mm A") },
            { title: "Total landed", dataIndex: "total", render: (v) => inr(Number(v)) },
            { title: "Status", render: (_, x: any) => x.isLate ? <Tag color="orange">Late · {x.lateStatus || "pending"}</Tag> : x.isCurrent ? <Tag color="green">Current</Tag> : <Tag>Superseded</Tag> },
          ]} />
        </Card>
      )}
      <Modal open={decline} title="Decline to bid" okText="Decline" okButtonProps={{ danger: true }} onCancel={() => setDecline(false)}
        onOk={async () => { try { await api(`/portal/rfqs/${id}/decline`, { method: "POST", body: { reason } }); setDecline(false); qc.invalidateQueries({ queryKey: ["portal"] }); } catch (e) { message.error(errorText(e)); } }}>
        <Input.TextArea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Optional reason (e.g. item not in our range)" />
      </Modal>
    </Space>
  );
}

/** VN-04: the vendor's released purchase orders (signed revision only) with acknowledgement. */
export function PortalPoList() {
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["portal-pos"], queryFn: () => api<any>("/portal/purchase-orders") });
  const items: any[] = q.data?.items ?? [];
  return (
    <>
      <PageHeader title="My purchase orders" sub="Signed purchase orders from Apicon Real Infra. Acknowledge each new revision." crumbs={[{ label: "Vendor portal" }, { label: "Purchase orders" }]} />
      <div className="vd-tiles" style={{ gridTemplateColumns: "repeat(3, minmax(0,1fr))" }}>
        <div className="vd-tile t-in_review"><b>{items.filter((p) => !p.acknowledgedAt && p.status === "released").length}</b><span>To acknowledge</span><small>New orders and revisions</small></div>
        <div className="vd-tile t-active"><b>{items.filter((p) => p.status === "released").length}</b><span>Open orders</span><small>Deliver as per schedule</small></div>
        <div className="vd-tile t-draft"><b>{inr(items.filter((p) => p.status === "released").reduce((s, p) => s + Number(p.total), 0))}</b><span>Open order value</span><small>Incl. GST & freight</small></div>
      </div>
      <Card className="card">
        <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" loading={q.isLoading} dataSource={items} scroll={{ x: 800 }} locale={{ emptyText: <Empty description="No purchase orders yet" /> }}
          onRow={(r: any) => ({ onClick: () => nav(`/portal-orders/${r.id}`), className: "clickable-row" })}
          columns={[
            { title: "PO", render: (_, r: any) => <div className="vd-name"><b>{r.documentNo}</b><small>Rev {r.revision} · {r.project.name}</small></div> },
            { title: "Items", dataIndex: "items", render: (l: string[]) => l.join(", ") },
            { title: "Next delivery", dataIndex: "nextDelivery", width: 140, render: (v) => (v ? dayjs(v).format("DD MMM YYYY") : "—") },
            { title: "Value", dataIndex: "total", width: 150, align: "right", render: (v) => <b>{inr(Number(v))}</b> },
            { title: "Status", width: 170, render: (_, r: any) => r.status !== "released" ? <Tag>{r.status}</Tag> : r.acknowledgedAt ? <Tag color="green" icon={<CheckCircleFilled />}>Acknowledged</Tag> : <Tag color="blue">Please acknowledge</Tag> },
          ]} />
      </Card>
    </>
  );
}

export function PortalPo() {
  const { id } = useParams();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const q = useQuery({ queryKey: ["portal-po", id], queryFn: () => api<any>(`/portal/purchase-orders/${id}`) });
  const d = q.data;
  if (q.isError) return <Alert type="error" showIcon message={errorText(q.error)} />;
  if (!d) return <Card loading />;
  const ack = async () => {
    try { await api(`/portal/purchase-orders/${id}/acknowledge`, { method: "POST" }); message.success("Purchase order acknowledged"); qc.invalidateQueries({ queryKey: ["portal-po"] }); qc.invalidateQueries({ queryKey: ["portal-pos"] }); }
    catch (e) { message.error(errorText(e)); }
  };
  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <PageHeader title={`${d.documentNo} · Rev ${d.revision}`} sub={`${d.project.name} · ${inr(Number(d.total))}`} crumbs={[{ label: "Vendor portal" }, { label: "Purchase orders", to: "/portal-orders" }, { label: d.documentNo }]}
        actions={<Space>
          <Button onClick={() => window.open(`/print/po/${id}?portal=1`, "_blank")}>Print / PDF</Button>
          {d.status === "released" && !d.acknowledgedAt && <Button type="primary" icon={<CheckCircleFilled />} onClick={() => Modal.confirm({ title: "Acknowledge this purchase order?", content: "You confirm receipt and acceptance of the quantities, delivery schedule and terms of this revision.", okText: "Acknowledge", onOk: ack })}>Acknowledge PO</Button>}
        </Space>} />
      {d.amendmentPending && <Alert type="info" showIcon message="Apicon is preparing an amendment to this order. Continue as per the revision below until a new revision is issued." />}
      {d.status === "cancelled" && <Alert type="error" showIcon message="This purchase order has been cancelled." />}
      <Card className="card" title="Receipt status"><Table rowKey="id" dataSource={(d.receipts??[]).filter((r:any)=>r.status==='posted')} pagination={false} columns={[{title:'GRN',dataIndex:'documentNo'},{title:'Delivery challan',dataIndex:'challanNo'},{title:'Status',dataIndex:'status'}]}/></Card>
      <Card className="card po-preview" bodyStyle={{ padding: 0 }}><PoDocument po={d} /></Card>
    </Space>
  );
}
