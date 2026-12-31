import {useRecordContext} from '../../lib/context';
import { useState } from "react";
import { Alert, App, Button, Card, Col, Descriptions, Empty, Input, Modal, Row, Space, Tag, Timeline, Typography } from "antd";
import { Table } from "../../components/DataTable";
import { BankOutlined, CheckCircleFilled, StopOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import { statusColor } from "../../lib/theme";
import PageHeader from "../../components/PageHeader";
import RecordAttachments from "../../components/RecordAttachments";
import DocSteps, { VENDOR_STEPS } from "../../components/DocSteps";

const LABEL: Record<string, string> = { submit: "Submit for review", approve: "Approve", return: "Return", reject: "Reject", block: "Block vendor",
  unblock: "Unblock", approve_bank: "Approve bank change", reject_bank: "Reject bank change" };
const NEEDS_NOTE = ["return", "reject", "block", "unblock", "reject_bank"];

export default function VendorDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [noteFor, setNoteFor] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const q = useQuery({ queryKey: ["vendor", id], queryFn: () => api<any>(`/vendors/${id}`) });
  const h = useQuery({ queryKey: ["vendor-h", id], queryFn: () => api<any>(`/vendors/${id}/history`) });
  const d = q.data;
  const pays = useQuery({ queryKey: ["vendor-pays", id], queryFn: () => api<any>(`/vendors/${id}/payments`), retry: false });
  const openProof = async (f: any) => { const w = window.open("", "_blank"); try { const b = await api<Blob>(`/vendors/${id}/payment-proof/${f.id}`, { responseType: "blob" }); const u = URL.createObjectURL(new Blob([b], { type: f.contentType || b.type })); if (w) w.location.href = u; setTimeout(() => URL.revokeObjectURL(u), 60000); } catch (e) { w?.close(); message.error(errorText(e)); } };
  const prices = useQuery({ queryKey: ["vendor-prices", "vendor", id], queryFn: () => api<any>(`/vendor-prices?vendor=${id}&status=current`), retry: false });
  useRecordContext(d?.id,undefined,undefined,d?.entity?.id);

  const run = async (action: string, n = "") => {
    try {
      await api(`/vendors/${id}/transitions`, { method: "POST", body: { action, expectedVersion: d.version, note: n } });
      message.success(`${LABEL[action]} — done`);
      setNoteFor(null); setNote("");
    } catch (e) { message.error(errorText(e)); }
    qc.invalidateQueries({ queryKey: ["vendor", id] }); qc.invalidateQueries({ queryKey: ["vendor-h", id] });
    qc.invalidateQueries({ queryKey: ["vendors"] }); qc.invalidateQueries({ queryKey: ["vendors-summary"] }); qc.invalidateQueries({ queryKey: ["inbox"] });
  };

  if (q.isError) return <Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={() => q.refetch()}>Retry</Button>} />;
  if (!d) return <Card loading />;
  const actions = d.permittedTransitions.filter((t: string) => !t.endsWith("_bank"));
  const bankActions = d.permittedTransitions.filter((t: string) => t.endsWith("_bank"));

  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <PageHeader title={<Space wrap>{d.legalName}<Tag color={statusColor[d.status]}>{d.status.replace("_", " ")}</Tag>
        <Typography.Text type="secondary" style={{ fontSize: 13, fontWeight: 400 }}>{d.documentNo || "Draft"} · v{d.version}</Typography.Text></Space>}
        sub={`${d.vendorTypeLabel}${d.tradeName ? ` · trading as ${d.tradeName}` : ""} · ${d.entity.code}`}
        crumbs={[{ label: "Vendors" }, { label: "Vendor Database", to: "/vendors/list" }, { label: d.legalName }]}
        actions={<Space wrap>
          <Button onClick={()=>nav(`/vendors/history?vendor=${d.id}`)}>Lifecycle history</Button>
          <Button onClick={()=>nav(`/vendors/assessment?vendor=${d.id}`)}>Assessments</Button>
          <Button onClick={()=>nav(`/vendors/documents?vendor=${d.id}`)}>Qualification documents</Button>
          {d.permissions.edit && <Button onClick={() => nav("edit")}>Edit</Button>}
          {actions.map((t: string) => <Button key={t} type={["approve", "submit"].includes(t) ? "primary" : "default"} danger={["reject", "block"].includes(t)}
            onClick={() => (NEEDS_NOTE.includes(t) ? setNoteFor(t) : run(t))}>{LABEL[t]}</Button>)}
        </Space>} />

      <Card className="card doc-top"><DocSteps steps={VENDOR_STEPS} status={d.status} at={d.status === "blocked" ? "active" : undefined} /><div className="doc-stats"><div><span>Eligibility</span><b>{d.awardEligible?'Award eligible':d.status==='blocked'?'Blocked':'Not eligible'}</b></div><div><span>Material / service categories</span><b>{d.categories.length}</b></div><div><span>Contacts</span><b>{d.contacts.length}</b></div><div><span>Bank verification</span><b>{d.pendingBank?'Change pending':d.bank.accountNo?'On record':'Not provided'}</b></div></div></Card>
      {d.awardEligible && <Alert type="success" showIcon icon={<CheckCircleFilled />} message="Award eligible — this vendor can receive RFQs, orders and work orders." />}
      {d.status === "blocked" && <Alert type="error" showIcon icon={<StopOutlined />} message="Blocked — no new awards" description={<>Reason: {d.blockReason}. Existing orders, receipts and payments remain readable.</>} />}
      {d.status === "in_review" && <Alert type="info" showIcon message="Waiting for compliance review by the procurement approver." />}
      {d.pendingBank && (
        <Alert type="warning" showIcon icon={<BankOutlined />} message="Bank change waiting for checker"
          description={<>New account <b>{d.pendingBank.accountNo}</b> · {d.pendingBank.ifsc} · {d.pendingBank.bankName} — requested by {d.pendingBank.requestedBy}. It takes effect only after an independent checker approves.</>}
          action={bankActions.length > 0 && <Space direction="vertical">{bankActions.map((t: string) => <Button key={t} size="small" type={t === "approve_bank" ? "primary" : "default"} danger={t === "reject_bank"}
            onClick={() => (NEEDS_NOTE.includes(t) ? setNoteFor(t) : run(t))}>{LABEL[t]}</Button>)}</Space>} />
      )}

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={16}>
          <Card className="card" title="Identity & scope">
            <Descriptions size="small" column={{ xs: 1, sm:1, md: 2, lg:2, xl:2, xxl:2 }}>
              <Descriptions.Item label="PAN">{d.pan || "—"}</Descriptions.Item>
              <Descriptions.Item label="GSTIN">{d.gstin || "—"}</Descriptions.Item>
              <Descriptions.Item label="MSME / Udyam">{d.msmeNo || "—"}</Descriptions.Item>
              <Descriptions.Item label="Company">{d.entity.name}</Descriptions.Item>
              <Descriptions.Item label="Categories">{d.categories.length ? d.categories.map((c: any) => <Tag key={c.id}>{c.name}</Tag>) : "—"}</Descriptions.Item>
              <Descriptions.Item label="Works / services">{d.services || "—"}</Descriptions.Item>
              <Descriptions.Item label="Address" span={2}>{[d.address, d.city, d.state, d.pincode].filter(Boolean).join(", ") || "—"}</Descriptions.Item>
            </Descriptions>
          </Card>
        </Col>
        <Col xs={24} lg={8}>
          <Card className="card" title="Bank details" extra={d.bank.masked && <Tag>Masked for your role</Tag>}>
            <Descriptions size="small" column={1}>
              <Descriptions.Item label="Account name">{d.bank.accountName || "—"}</Descriptions.Item>
              <Descriptions.Item label="Account no.">{d.bank.accountNo || "—"}</Descriptions.Item>
              <Descriptions.Item label="IFSC">{d.bank.ifsc || "—"}</Descriptions.Item>
              <Descriptions.Item label="Bank">{d.bank.bankName || "—"}</Descriptions.Item>
            </Descriptions>
          </Card>
        </Col>
      </Row>

      <Card className="card" title="Contacts">
        <Table rowKey={(r: any) => r.name + r.phone} pagination={false} dataSource={d.contacts} locale={{ emptyText: <Empty description="No contacts" /> }} scroll={{ x: 600 }}
          columns={[
            { title: "Name", render: (_, c: any) => <>{c.name} {c.isPrimary && <Tag color="blue">Primary</Tag>}</> },
            { title: "Designation", dataIndex: "designation" },
            { title: "Phone", dataIndex: "phone", render: (v) => v ? <a href={`tel:${v}`}>{v}</a> : "—" },
            { title: "Email", dataIndex: "email", render: (v) => v ? <a href={`mailto:${v}`}>{v}</a> : "—" },
          ]} />
      </Card>

      {prices.data && <Card className="card" title={`Price list · ${prices.data.items.length} running rate${prices.data.items.length === 1 ? "" : "s"}`}
        extra={<Button type="link" onClick={() => nav(`/procurement/vendor-prices`)}>Open price list</Button>}>
        <Table size="small" rowKey="id" pagination={{ defaultPageSize: 10, hideOnSinglePage: true }} dataSource={prices.data.items} locale={{ emptyText: "No rates from this vendor yet" }}
          columns={[{ title: "Item", dataIndex: "item", render: (v: string, x: any) => <span>{v} <span className="muted">{x.itemCode}</span></span> },
            { title: "Rate", dataIndex: "rate", align: "right", render: (v: any, x: any) => <span>{x.best && <Tag color="gold">Cheapest</Tag>}<b>₹ {Number(v).toLocaleString("en-IN")}</b>/{x.uom}</span> },
            { title: "Valid to", dataIndex: "validTo", render: (v: any) => v ? dayjs(v).format("DD MMM YYYY") : "open" }]} />
      </Card>}

      {!!pays.data?.items?.length && <Card className="card" title={`Payments · ${pays.data.items.length}`}>
        <Table size="small" rowKey="id" pagination={{ defaultPageSize: 10, hideOnSinglePage: true }} dataSource={pays.data.items}
          columns={[{ title: "Date", render: (_: any, x: any) => dayjs(x.paidOn || x.payDate).format("DD MMM YYYY") },
            { title: "Amount", dataIndex: "amount", align: "right", render: (v: any) => <b>₹ {Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2 })}</b> },
            { title: "Mode", dataIndex: "mode" }, { title: "UTR", dataIndex: "utr", render: (v: string) => v || "—" },
            { title: "Screenshot", render: (_: any, x: any) => x.proofs.length ? <Space size={4} wrap>{x.proofs.map((f: any) => <a key={f.id} onClick={() => openProof(f)}>{f.filename}</a>)}</Space> : "—" },
            { title: "PO", render: (_: any, x: any) => x.po ? <a onClick={() => nav(`/procurement/purchase-orders/${x.po.id}`)}>{x.po.documentNo}</a> : "—" },
            { title: "Status", dataIndex: "status", render: (v: string) => <Tag color={v === "paid" ? "green" : "blue"}>{v === "paid" ? "Paid" : "In process"}</Tag> }]} />
      </Card>}

      <RecordAttachments record={id!} entity={d.entity.id} editable={d.permissions.edit} ownerType="vendors.vendor"
        basePath={`/vendors/list/${id}`} backLabel="Back to vendor" title="Documents (PAN, GST certificate, cancelled cheque, MSME)" />

      <Card className="card" title="Review & audit history">
        <Timeline items={(h.data?.audit ?? []).map((e: any) => ({
          color: /approve|unblock/.test(e.action) ? "green" : /return|reject|block/.test(e.action) ? "red" : "blue",
          children: <><b>{e.action.replace("workflow.", "").replace("vendor.", "").replace(/_/g, " ")}</b> by {e.actor} {e.role && <Tag>{e.role}</Tag>} · {dayjs(e.at).format("DD MMM YYYY HH:mm")}{e.reason && <div><i>“{e.reason}”</i></div>}</>,
        }))} />
      </Card>

      <Modal open={!!noteFor} title={`${LABEL[noteFor ?? ""]} — reason required`} onCancel={() => setNoteFor(null)}
        okText={LABEL[noteFor ?? ""]} okButtonProps={{ disabled: !note.trim(), danger: ["reject", "block", "reject_bank"].includes(noteFor ?? "") }} onOk={() => run(noteFor!, note)}>
        <Input.TextArea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="This note is recorded in the audit trail" />
      </Modal>
    </Space>
  );
}
