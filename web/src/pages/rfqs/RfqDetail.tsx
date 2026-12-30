import RecordAttachments from "../../components/RecordAttachments";
import DocChain from "../../components/DocChain";
import {useRecordContext} from '../../lib/context';
import { useState } from "react";
import { Alert, App, Button, Card, Checkbox, DatePicker, Descriptions, Empty, Form, Input, InputNumber, Modal, Select, Space, Tag, Timeline, Tooltip, Typography } from "antd";
import { Table } from "../../components/DataTable";
import { CheckCircleFilled, ClockCircleOutlined, CloseOutlined, CopyOutlined, EditOutlined, WhatsAppOutlined, EyeOutlined, LockOutlined, MailOutlined, PlusOutlined, ShoppingCartOutlined, StopOutlined, TrophyFilled, WarningOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import DocSteps from "../../components/DocSteps";
import Countdown from "../../components/Countdown";
import QuickVendor, { type QuickVen } from "../../components/QuickVendor";
import VendorPoModal from "./VendorPoModal";
import { PrintButton } from '../../components/PrintDoc';

const STEPS = [{ key: "draft", label: "Draft" }, { key: "published", label: "Bidding (sealed)" }, { key: "opened", label: "Bids opened" }, { key: "awarded", label: "Awarded" }];
const inr = (v: string | number) => `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
type Modal_ = null | "amend" | "invite" | "record" | "cancel" | "open" | "edit" | "close";

const offerText = (d?: Record<string, string>) => d ? [d.make, d.model, d.phase, d.capacity, d.warranty && `warranty ${d.warranty}`].filter(Boolean).join(" · ") : "";

export default function RfqDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [modal, setModal] = useState<Modal_>(null);
  const [addV, setAddV] = useState(false);
  const [addedV, setAddedV] = useState<QuickVen[]>([]);
  const [late, setLate] = useState<{ id: string; accept: boolean } | null>(null);
  const [poV, setPoV] = useState<{ id: string; name: string } | null>(null);
  const [itemsV, setItemsV] = useState<{ vendor: any; ids: string[] } | null>(null);
  const [form] = Form.useForm();
  const q = useQuery({ queryKey: ["rfq", id], queryFn: () => api<any>(`/rfqs/${id}`) });
  const h = useQuery({ queryKey: ["rfq-h", id], queryFn: () => api<any>(`/rfqs/${id}/history`) });
  const vend = useQuery({ queryKey: ["rfq-vendors", q.data?.project?.id], enabled: modal === "invite" || modal === "record", queryFn: () => api<any>(`/projects/${q.data.project.id}/rfq-sources`) });
  const d = q.data;
  useRecordContext(d?.id,d?.project?.id,d?.site?.id);

  const refresh = () => { qc.invalidateQueries({ queryKey: ["rfq", id] }); qc.invalidateQueries({ queryKey: ["rfq-h", id] }); qc.invalidateQueries({ queryKey: ["rfqs"] }); };
  const act = async (action: string, extra: any = {}) => {
    try {
      await api(`/rfqs/${id}/actions`, { method: "POST", body: { action, expectedVersion: d.version, ...extra } });
      message.success({ publish: "RFQ published — invited vendors can now bid", amend: "Amendment issued", invite: d.status === "draft" ? "Vendors added — they are mailed when you publish" : "Vendors invited", set_items: d.status === "draft" ? "Items updated" : "Items updated — vendor link now shows them (link re-sent)", open: "Bids opened", close: "Bidding closed — bids opened for comparison", cancel: "RFQ cancelled" }[action] ?? "Done");
      setModal(null); form.resetFields(); refresh();
    } catch (e) { message.error(errorText(e)); }
  };
  const patch = async (body: any, ok: string) => {
    try {
      await api(`/rfqs/${id}`, { method: "PATCH", body: { expectedVersion: d.version, ...body } });
      message.success(ok); setModal(null); form.resetFields(); refresh();
    } catch (e) { message.error(errorText(e)); }
  };
  const record = async (v: any) => {
    try {
      await api(`/rfqs/${id}/quotes`, { method: "POST", body: { vendorId: v.vendorId, validityDays: v.validityDays, currency: v.currency, fxRate: v.currency === "INR" ? 1 : v.fxRate, lines: d.lines.map((l: any) => ({
        rfqLineId: l.id, rate: v[`rate_${l.id}`], taxPct: v[`tax_${l.id}`] ?? 18, freight: v[`fr_${l.id}`] ?? 0, leadTimeDays: v[`lt_${l.id}`] ?? 7,
        uomFactor: v[`uf_${l.id}`] || 1, offeredItem: v[`sub_${l.id}`] || "" })) } });
      message.success("Offline quotation recorded and sealed"); setModal(null); form.resetFields(); refresh();
    } catch (e) { message.error(errorText(e)); }
  };
  const sendLinks = async (vendorIds?: string[], rotate = false) => {
    try {
      const out = await api<any>(`/rfqs/${id}/send-links`, { method: "POST", body: { vendorIds, rotate } });
      const sent = out.items.filter((x: any) => x.sent), skipped = out.items.filter((x: any) => !x.sent);
      if (sent.length) message.success(`Quote link emailed to ${sent.map((x: any) => x.vendor).join(", ")}`);
      skipped.forEach((x: any) => message.warning(`${x.vendor}: ${x.reason}`));
      refresh();
    } catch (e) { message.error(errorText(e)); }
  };
  const copyLink = async (vendorId: string) => {
    try {
      const out = await api<any>(`/rfqs/${id}/quote-link`, { method: "POST", body: { vendorId } });
      await navigator.clipboard.writeText(out.url); message.success(`Link for ${out.vendor} copied — share it on WhatsApp or email`);
    } catch (e) { message.error(errorText(e)); }
  };
  const whatsappLink = async (vendorId: string) => {
    const w = window.open("about:blank", "_blank");  // open on the click, popup blockers allow only that
    try {
      const out = await api<any>(`/rfqs/${id}/quote-link`, { method: "POST", body: { vendorId } });
      const digits = (out.phone || "").replace(/\D/g, "").replace(/^0+/, "");
      const to = digits.length === 10 ? `91${digits}` : digits;
      const text = `Request for quotation ${out.documentNo} · ${out.title} from Apicon Real Infra. Quote online before ${dayjs(out.deadline).format("DD MMM, h:mm A")}: ${out.url}`;
      const url = `https://wa.me/${to}?text=${encodeURIComponent(text)}`;
      if (w) w.location.href = url; else window.open(url, "_blank");
    } catch (e) { w?.close(); message.error(errorText(e)); }
  };
  const decideLate = async (note: string) => {
    try { await api(`/rfqs/${id}/late/${late!.id}`, { method: "POST", body: { accept: late!.accept, note } }); message.success("Late bid decided"); setLate(null); form.resetFields(); refresh(); }
    catch (e) { message.error(errorText(e)); }
  };

  if (q.isError) return <Alert type="error" showIcon message={errorText(q.error)} />;
  if (!d) return <Card loading />;
  const sealed = ["draft", "published"].includes(d.status);
  const can = (a: string) => d.permittedActions.includes(a);
  const deadlinePassed = dayjs(d.bidDeadline).isBefore(dayjs());
  const counted = d.bids.filter((b: any) => b.countsInOpening);
  const ranked = sealed ? [] : [...counted].sort((a: any, b: any) => Number(a.total) - Number(b.total));
  const lateQueue = d.bids.filter((b: any) => b.lateStatus === "pending");

  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <PageHeader title={<Space wrap>{d.title}<Tag color={{ draft: "default", published: "processing", opened: "purple", awarded: "success", cancelled: "default" }[d.status as string]}>{d.status}</Tag>
        <Typography.Text type="secondary" style={{ fontSize: 13, fontWeight: 400 }}>{d.documentNo || "Draft"}{d.revision ? ` · Rev ${d.revision}` : ""}</Typography.Text></Space>}
        sub={`${d.project.code} · ${d.project.name} · buyer ${d.createdBy}`}
        crumbs={[{ label: "Procurement" }, { label: "RFQ & Comparison", to: "/procurement/rfqs" }, { label: d.documentNo || "Draft" }]}
        actions={<Space wrap><PrintButton to={`/print/rfq/${id}`} label="RFQ PDF"/>
          {can("publish") && <Button type="primary" onClick={() => Modal.confirm({ title: "Publish this RFQ?", content: `${d.invites.length} vendor(s) will be invited to submit sealed bids until ${dayjs(d.bidDeadline).format("DD MMM, h:mm A")}.`, okText: "Publish", onOk: () => act("publish") })}>Publish RFQ</Button>}
          {(d.status === "opened" || d.award) && <Button type={d.status === "opened" && !d.award ? "primary" : "default"} icon={<TrophyFilled />} onClick={() => nav(`/procurement/rfqs/${id}/award`)}>{d.award ? `Award · ${d.award.status.replace("_", " ")}` : "Compare & award"}</Button>}
          {can("open") && <Button type="primary" icon={<LockOutlined />} onClick={() => setModal("open")}>Open bids</Button>}
          {can("close") && !can("open") && <Button type="primary" danger icon={<StopOutlined />} onClick={() => setModal("close")}>Close bidding</Button>}
          {can("close") && can("open") && <Button icon={<StopOutlined />} onClick={() => setModal("close")}>Close bidding</Button>}
          {can("record_quote") && <Button onClick={() => setModal("record")}>Record offline quote</Button>}
          {d.status === "published" && can("record_quote") && <Button icon={<MailOutlined />} onClick={() => sendLinks()}>Email quote links</Button>}
          {can("edit") && <Button icon={<EditOutlined />} onClick={() => { form.setFieldsValue({ title: d.title, bidDeadline: dayjs(d.bidDeadline), deliveryTerms: d.deliveryTerms, paymentTerms: d.paymentTerms, notes: d.notes }); setModal("edit"); }}>Edit</Button>}
          {can("invite") && <Button icon={<PlusOutlined />} onClick={() => setModal("invite")}>{d.status === "draft" ? "Add vendors" : "Invite vendors"}</Button>}
          {can("amend") && <Button onClick={() => setModal("amend")}>Amend / extend</Button>}
          {can("cancel") && <Button danger onClick={() => (d.status === "draft" ? act("cancel") : setModal("cancel"))}>Cancel</Button>}
        </Space>} />
      <DocChain type="rfq" id={id} />
      {(d.vendorPicks ?? []).length > 0 && <Card className="card" size="small" title="Vendor POs from this RFQ">
        <div className="vpo-list">{d.vendorPicks.map((a: any) => <div key={a.id} className="vpo-item">
          <div className="vd-name"><b>{a.vendor?.name}</b><small>{a.documentNo || "Award"} · {a.items} item(s) · {inr(a.total)}</small></div>
          <Tag color={a.status === "approved" ? "green" : a.status === "in_review" ? "gold" : "default"}>{a.status === "in_review" ? "Awaiting approval" : a.status.replace("_", " ")}</Tag>
          {a.poNo ? <Tag color="blue">{a.poNo}</Tag> : a.status === "approved" && <Button size="small" type="primary" onClick={() => nav(`/procurement/purchase-orders/new?award=${a.id}&vendor=${a.vendor?.id}`)}>Raise PO</Button>}
          {a.status === "in_review" && <Button size="small" onClick={() => nav(`/inbox`)}>Open approvals</Button>}
        </div>)}</div>
      </Card>}

      <Card className="card doc-top">
        <DocSteps steps={STEPS} status={d.status} at={d.status === "cancelled" ? "published" : undefined} />
        <div className="doc-stats">
          <div><span>Bid deadline</span><b style={{ fontSize: 14 }}>{d.status === "published" ? <Countdown to={d.bidDeadline} /> : dayjs(d.bidDeadline).format("DD MMM YYYY, h:mm A")}</b></div>
          <div><span>Vendors invited</span><b>{d.invites.length}</b></div>
          <div><span>Bids received</span><b>{d.invites.filter((i: any) => i.status === "quoted").length}</b></div>
          <div><span>{sealed ? "Bid contents" : "Lowest landed (L1)"}</span><b>{sealed ? <span className="sealed-tag"><LockOutlined /> Sealed</span> : ranked[0] ? inr(ranked[0].total) : "—"}</b></div>
        </div>
      </Card>

      {d.status === "draft" && <Alert type="warning" showIcon message={`Draft — no vendor has been mailed yet. Press “Publish RFQ” to email the quote link to ${d.invites.length} vendor(s).`} />}
      {d.status === "published" && can("close") && !can("open") && <Alert type="info" showIcon message={`${d.invites.filter((i: any) => i.status === "quoted").length} of ${d.invites.length} vendor(s) have quoted. Have enough rates? Press “Close bidding” — pending vendors' links stop working and the comparison opens.`} />}
      {d.status === "published" && can("open") && <Alert type="info" showIcon message={deadlinePassed ? "Deadline has passed — bids can now be opened. Opening locks the bid set." : "Every invited vendor has answered — you can open the bids now, no need to wait for the deadline."} />}
      {lateQueue.length > 0 && (
        <Card className="card late-card" title={<><WarningOutlined /> Late bid exception queue</>}>
          <Table rowKey="id" pagination={false} dataSource={lateQueue} columns={[
            { title: "Vendor", render: (_, b: any) => b.vendor.name },
            { title: "Received", render: (_, b: any) => dayjs(b.submittedAt).format("DD MMM, h:mm A") },
            { title: "After deadline by", render: (_, b: any) => dayjs(b.submittedAt).diff(dayjs(d.bidDeadline), "hour") + " h" },
            { title: "", align: "right", render: (_, b: any) => can("decide_late") ? <Space><Button size="small" type="primary" onClick={() => setLate({ id: b.id, accept: true })}>Accept</Button><Button size="small" danger onClick={() => setLate({ id: b.id, accept: false })}>Reject</Button></Space> : <Tag>Waiting for procurement approver</Tag> },
          ]} />
        </Card>
      )}

      <Card className="card" title="Lines & specifications">
        <Table rowKey="id" pagination={false} dataSource={d.lines} scroll={{ x: 700 }} columns={[
          { title: "#", dataIndex: "lineNo", width: 50 },
          { title: "Item", render: (_, l: any) => <div className="vd-name"><b>{l.item.name}</b><small>{l.item.code}</small></div> },
          { title: "Qty", align: "right", render: (_, l: any) => <b>{Number(l.qty)} {l.uom}</b> },
          { title: "Specification", dataIndex: "spec", render: (v) => v || <span className="muted">—</span> },
          { title: "Sent to", render: (_, l: any) => { const vs = d.invites.filter((i: any) => !i.lineIds?.length || i.lineIds.includes(l.id)); return vs.length ? <span style={{ fontSize: 12 }}>{vs.map((i: any) => i.vendor.name).join(", ")}</span> : <Tag color="orange">No vendor yet</Tag>; } },
          { title: "Indent", dataIndex: "indentNo", width: 200, render: (v) => <span style={{ whiteSpace: "nowrap" }}>{v}</span> },
        ]} />
      </Card>

      <Card className="card" title={sealed ? "Vendors & sealed bids" : "Bid comparison (landed cost incl. tax & freight)"}>
        {sealed ? (
          <div className="bid-grid">
            {d.invites.map((i: any) => {
              const bid = d.bids.find((b: any) => b.vendor.id === i.vendor.id);
              return (
                <div key={i.vendor.id} className={`bid-card ${i.status}`}>
                  <div className="top"><b>{i.vendor.name}</b>{d.status === "draft" && can("edit") && d.invites.length > 1 &&
                    <Tooltip title="Remove from this RFQ"><Button size="small" type="text" style={{ marginLeft: "auto" }} icon={<CloseOutlined />} aria-label="Remove vendor" onClick={() => Modal.confirm({ title: `Remove ${i.vendor.name}?`, okText: "Remove", okButtonProps: { danger: true },
                      onOk: () => patch({ vendorIds: d.invites.filter((x: any) => x.vendor.id !== i.vendor.id).map((x: any) => x.vendor.id) }, "Vendor removed") })} /></Tooltip>}{i.status === "quoted" ? <CheckCircleFilled className="ok" /> : i.status === "declined" ? <StopOutlined className="bad" /> : <ClockCircleOutlined className="wait" />}</div>
                  <small>{i.vendor.city}</small>
                  <small className="muted">Quotes: {i.items?.length ? i.items.join(", ") : `all ${d.lines.length} item(s)`}{can("invite") && d.lines.length > 1 && <Button size="small" type="link" style={{ padding: "0 4px", height: "auto" }} onClick={() => setItemsV({ vendor: i.vendor, ids: i.lineIds?.length ? i.lineIds : d.lines.map((l: any) => l.id) })}>Change items</Button>}</small>
                  <div className="st">{i.status === "quoted" ? <><LockOutlined /> Sealed bid · rev {bid?.revision} · {dayjs(bid?.submittedAt).format("DD MMM, h:mm A")}{bid?.via === "buyer" && " · offline"}{bid?.via === "link" && " · via link"}</> : i.status === "declined" ? `Declined${i.declineReason ? ` — ${i.declineReason}` : ""}` : "Awaiting bid"}</div>
                  {i.status === "quoted" && (can("close") || can("record_quote")) && <Button size="small" type="primary" className="vpo-btn" icon={<ShoppingCartOutlined />} onClick={() => setPoV(i.vendor)}>Create PO</Button>}
                  {d.status === "published" && <div className="link-st">
                    {i.link?.sentAt ? <Tooltip title={i.link.sentTo}><span><MailOutlined /> Sent {dayjs(i.link.sentAt).format("DD MMM, h:mm A")}</span></Tooltip> : <span className="muted"><MailOutlined /> Link not emailed</span>}
                    {i.link?.openedAt && <span><EyeOutlined /> Opened</span>}
                    {can("record_quote") && <span className="acts"><Button size="small" type="link" onClick={() => sendLinks([i.vendor.id])}>{i.link?.sentAt ? "Resend" : "Email"}</Button><Button size="small" type="link" icon={<CopyOutlined />} onClick={() => copyLink(i.vendor.id)}>Copy link</Button><Button size="small" type="link" icon={<WhatsAppOutlined />} style={{ color: "#1F8F4E" }} onClick={() => whatsappLink(i.vendor.id)}>WhatsApp</Button></span>}
                  </div>}
                </div>
              );
            })}
          </div>
        ) : counted.length === 0 ? <Empty description="No bids in the opening set" /> : (
          <Table rowKey="id" pagination={false} scroll={{ x: 300 + ranked.length * 220 }} dataSource={[...d.lines, { id: "__total" }]} columns={[
            { title: "Line", fixed: "left", width: 230, render: (_, l: any) => l.id === "__total" ? <b>Total landed</b> : <div className="vd-name"><b>{l.item.name}</b><small>{Number(l.qty)} {l.uom}</small></div> },
            ...ranked.map((b: any, rank: number) => ({
              title: <div className="cmp-head">{rank === 0 && <TrophyFilled className="l1" />} <b>{b.vendor.name}</b><small>L{rank + 1}{b.isLate ? " · late (accepted)" : ""}</small>{d.status === "opened" && <Button size="small" type="link" icon={<ShoppingCartOutlined />} style={{ padding: 0 }} onClick={() => setPoV(b.vendor)}>Create PO</Button>}</div>,
              width: 220, render: (_: any, l: any) => {
                if (l.id === "__total") return <b className={rank === 0 ? "best" : ""}>{inr(b.total)}</b>;
                const x = b.lines.find((y: any) => y.rfqLineId === l.id);
                const best = Math.min(...ranked.map((r: any) => Number(r.lines.find((y: any) => y.rfqLineId === l.id)?.landed ?? Infinity)));
                return x ? <div className={`cmp-cell ${Number(x.landed) === best ? "best" : ""}`}><span className="rate"><b>{inr(x.rate)}</b> / {l.uom}</span><small>Tax {Number(x.taxPct)}% · freight {inr(x.freight)} · {x.leadTimeDays} days</small><small>Landed {inr(x.landed)}</small>{x.instead ? <div className="cmp-instead"><Tag color="volcano">Offered instead</Tag><small><span>Asked:</span> {l.item.name}{l.spec ? ` · ${l.spec}` : ""}</small><small><span>Offers:</span> <b>{[x.offeredItem, x.offeredDetails?.make, x.offeredDetails?.model, x.offeredSpec].filter(Boolean).join(" · ")}</b></small></div> : x.offeredItem && <Tooltip title={x.offeredItem}><Tag color="orange">Substitute</Tag></Tooltip>}{(x.offeredSpec || x.offeredGrade) && <small className="cmp-alt">Offers {[x.offeredGrade && `Grade ${x.offeredGrade}`, x.offeredSpec].filter(Boolean).join(" · ")}</small>}{offerText(x.offeredDetails) && <small className="cmp-offer">{offerText(x.offeredDetails)}</small>}{(x.alternatives ?? []).slice(x.instead ? 1 : 0).map((a: any, i: number) => <small key={i} className="cmp-altoffer">Alt: {[a.description, a.make, a.model, a.spec].filter(Boolean).join(" · ")} — {inr(a.rate)} / {l.uom}{a.leadTimeDays != null ? ` · ${a.leadTimeDays} days` : ""}</small>)}</div> : "—";
              },
            })),
          ]} />
        )}
      </Card>

      <Card className="card" title="Terms">
        <Descriptions size="small" column={{ xs: 1, sm:1, md: 2, lg:2, xl:2, xxl:2 }}>
          <Descriptions.Item label="Delivery">{d.deliveryTerms || "—"}</Descriptions.Item>
          <Descriptions.Item label="Payment">{d.paymentTerms || "—"}</Descriptions.Item>
          <Descriptions.Item label="Instructions" span={2}>{d.notes || "—"}</Descriptions.Item>
          {d.openedAt && <Descriptions.Item label="Opened at">{dayjs(d.openedAt).format("DD MMM YYYY, h:mm A")}</Descriptions.Item>}
        </Descriptions>
      </Card>

      <Card className="card" title="Audit trail">
        <Timeline items={(h.data?.audit ?? []).map((e: any) => ({ color: /open|publish/.test(e.action) ? "green" : /cancel|late_rejected/.test(e.action) ? "red" : /late|amend/.test(e.action) ? "orange" : "blue",
          children: <><b>{e.action.replace("rfq.", "").replace(/_/g, " ")}</b> by {e.actor} · {dayjs(e.at).format("DD MMM YYYY HH:mm")}{e.reason && <div><i>“{e.reason}”</i></div>}</> }))} />
      </Card>

      <Modal open={modal === "amend"} title="Amend RFQ / extend deadline" okText="Issue amendment" onCancel={() => setModal(null)} onOk={() => form.submit()} destroyOnHidden>
        <Form form={form} layout="vertical" onFinish={(v) => act("amend", { note: v.note, bidDeadline: v.bidDeadline?.toISOString() })}>
          <Alert type="info" showIcon style={{ marginBottom: 16 }} message="Amendments are versioned and audited; invited vendors see the new revision." />
          <Form.Item name="bidDeadline" label="New deadline (optional — can only be extended)"><DatePicker showTime={{ format: "HH:mm" }} format="DD MMM YYYY, HH:mm" style={{ width: "100%" }} disabledDate={(x) => x.isBefore(dayjs(d.bidDeadline), "day")} /></Form.Item>
          <Form.Item name="note" label="What changed" rules={[{ required: true, message: "Describe the amendment" }]}><Input.TextArea rows={3} placeholder="e.g. Spec clarified — mill test certificate required per lot; deadline extended by 2 days" /></Form.Item>
        </Form>
      </Modal>
      <QuickVendor open={addV} projectId={d.project.id} onClose={() => setAddV(false)}
        onAdded={(v) => { setAddedV((x) => [v, ...x]); form.setFieldValue("vendorIds", [...(form.getFieldValue("vendorIds") ?? []), v.id]); }} />
      <Modal open={modal === "edit"} title="Edit draft RFQ" okText="Save" onCancel={() => setModal(null)} onOk={() => form.submit()} destroyOnHidden>
        <Form form={form} layout="vertical" onFinish={(v) => patch({ title: v.title, bidDeadline: v.bidDeadline?.toISOString(), deliveryTerms: v.deliveryTerms ?? "", paymentTerms: v.paymentTerms ?? "", notes: v.notes ?? "" }, "RFQ updated")}>
          <Form.Item name="title" label="Title" rules={[{ required: true }]}><Input maxLength={200} /></Form.Item>
          <Form.Item name="bidDeadline" label="Bid deadline" rules={[{ required: true }]}><DatePicker showTime={{ format: "HH:mm" }} format="DD MMM YYYY, HH:mm" style={{ width: "100%" }} disabledDate={(x) => x.isBefore(dayjs(), "day")} /></Form.Item>
          <Form.Item name="deliveryTerms" label="Delivery terms"><Input maxLength={300} /></Form.Item>
          <Form.Item name="paymentTerms" label="Payment terms"><Input maxLength={300} /></Form.Item>
          <Form.Item name="notes" label="Instructions to vendors"><Input.TextArea rows={2} /></Form.Item>
        </Form>
      </Modal>
      <Modal open={modal === "invite"} title={d.status === "draft" ? "Add vendors" : "Invite more vendors"} okText="Invite" onCancel={() => setModal(null)} onOk={() => form.submit()} destroyOnHidden>
        <Form form={form} layout="vertical" initialValues={{ lineIds: d.lines.map((l: any) => l.id) }} onFinish={(v) => act("invite", { vendorIds: v.vendorIds, ...(v.lineIds?.length && v.lineIds.length < d.lines.length ? { lineIds: v.lineIds } : {}) })}>
          <Form.Item name="vendorIds" label="Active vendors" rules={[{ required: true }]}><Select mode="multiple" showSearch optionFilterProp="label" placeholder="Search vendor" loading={vend.isLoading}
            options={[...addedV, ...(vend.data?.vendors ?? []).filter((v: any) => !addedV.some((x) => x.id === v.id))].filter((v: any) => !d.invites.some((i: any) => i.vendor.id === v.id)).map((v: any) => ({ value: v.id, label: v.city ? `${v.name} · ${v.city}` : v.name }))}
            popupRender={(menu) => <>{menu}<Button type="link" icon={<PlusOutlined />} onClick={() => setAddV(true)}>Add new vendor</Button></>} /></Form.Item>
          {d.lines.length > 1 && <Form.Item name="lineIds" label="Items for these vendor(s)" rules={[{ required: true, type: "array", min: 1, message: "Pick at least one item" }]}>
            <Checkbox.Group style={{ display: "flex", flexDirection: "column", gap: 6 }} options={d.lines.map((l: any, n: number) => {
              const vs = d.invites.filter((i: any) => !i.lineIds?.length || i.lineIds.includes(l.id)).length;
              return { value: l.id, label: <span>{n + 1}. <b>{l.item.name}</b> · {Number(l.qty)} {l.uom}{l.spec ? ` · ${l.spec}` : ""} <span className="muted" style={{ fontSize: 12 }}>{vs ? `(${vs} vendor${vs > 1 ? "s" : ""})` : "(no vendor yet)"}</span></span> };
            })} /></Form.Item>}
        </Form>
      </Modal>
      <Modal open={modal === "record"} title="Record offline quotation" okText="Record sealed quote" width={760} onCancel={() => setModal(null)} onOk={() => form.submit()} destroyOnHidden>
        <Form form={form} layout="vertical" onFinish={record} initialValues={{ validityDays: 30, currency: "INR", fxRate: 1 }}>
          <Alert type="info" showIcon style={{ marginBottom: 16 }} message="For quotes received by email or hard copy. It stays sealed until the bids are opened — attach the original to the RFQ." />
          <Space wrap><Form.Item name="vendorId" label="Vendor" rules={[{ required: true }]} style={{ minWidth: 320 }}><Select options={d.invites.map((i: any) => ({ value: i.vendor.id, label: i.vendor.name }))} /></Form.Item>
            <Form.Item name="validityDays" label="Validity (days)"><InputNumber min={1} max={365} /></Form.Item>
            <Form.Item name="currency" label="Currency"><Select style={{ width: 100 }} options={["INR", "USD", "EUR", "GBP", "JPY", "CNY", "AED"].map((c) => ({ value: c, label: c }))} /></Form.Item>
            <Form.Item noStyle shouldUpdate={(a, b) => a.currency !== b.currency}>{({ getFieldValue }) => getFieldValue("currency") !== "INR" &&
              <Form.Item name="fxRate" label="₹ per 1 unit" rules={[{ required: true }]}><InputNumber min={0.0001} style={{ width: 120 }} /></Form.Item>}</Form.Item></Space>
          {d.lines.map((l: any) => (
            <div key={l.id} className="quote-row"><b>{l.item.name} · {Number(l.qty)} {l.uom}</b>
              <Space wrap><Form.Item name={`rate_${l.id}`} label={`Rate / ${l.uom}`} rules={[{ required: true }]}><InputNumber min={0.01} prefix="₹" /></Form.Item>
                <Form.Item name={`tax_${l.id}`} label="GST %"><InputNumber min={0} max={40} placeholder="18" /></Form.Item>
                <Form.Item name={`fr_${l.id}`} label="Freight ₹"><InputNumber min={0} placeholder="0" /></Form.Item>
                <Form.Item name={`lt_${l.id}`} label="Lead time (days)"><InputNumber min={0} max={365} placeholder="7" /></Form.Item>
                <Form.Item name={`uf_${l.id}`} label={`${l.uom} per quoted unit`} tooltip={`If the vendor quoted per a different unit (e.g. per tonne while the RFQ is in ${l.uom}), enter how many ${l.uom} make one quoted unit — rates are normalised before ranking.`}><InputNumber min={0.000001} placeholder="1" /></Form.Item>
                <Form.Item name={`sub_${l.id}`} label="Substitute offered"><Input placeholder="Brand / grade if different" /></Form.Item></Space>
            </div>))}
        </Form>
      </Modal>
      <RecordAttachments inline record={d.id} entity={d.entityId} ownerType="procurement.rfq" basePath={`/procurement/rfqs/${d.id}`} editable={!['cancelled','void','voided'].includes(d.status)} title="Supporting documents"/>
      <Modal open={modal === "cancel"} title="Cancel RFQ" okText="Cancel RFQ" okButtonProps={{ danger: true }} onCancel={() => setModal(null)} onOk={() => form.submit()} destroyOnHidden>
        <Form form={form} layout="vertical" onFinish={(v) => act("cancel", { note: v.note })}><p>The indent balance will be released for sourcing again.</p>
          <Form.Item name="note" label="Reason" rules={[{ required: true }]}><Input.TextArea rows={3} /></Form.Item></Form>
      </Modal>
      <Modal open={!!itemsV} title={`Items for ${itemsV?.vendor.name ?? ""}`} okText="Save items" onCancel={() => setItemsV(null)} okButtonProps={{ disabled: !itemsV?.ids.length }}
        onOk={async () => { await act("set_items", { vendorIds: [itemsV!.vendor.id], lineIds: itemsV!.ids }); setItemsV(null); }} destroyOnHidden>
        <Checkbox.Group value={itemsV?.ids} onChange={(v) => setItemsV((x) => x && { ...x, ids: v as string[] })} style={{ display: "flex", flexDirection: "column", gap: 6 }}
          options={d.lines.map((l: any, n: number) => ({ value: l.id, label: <span>{n + 1}. <b>{l.item.name}</b> · {Number(l.qty)} {l.uom}{l.spec ? ` · ${l.spec}` : ""}</span> }))} />
      </Modal>
      <VendorPoModal rfq={d} vendor={poV} onClose={() => setPoV(null)} onDone={refresh} />
      <Modal open={modal === "close"} title="Close bidding now?" okText="Close bidding & open bids" okButtonProps={{ danger: true }} onCancel={() => setModal(null)} onOk={() => form.submit()} destroyOnHidden>
        <Form form={form} layout="vertical" onFinish={(v) => act("close", { note: v.note })}>
          <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={`${d.invites.filter((i: any) => i.status === "quoted").length} of ${d.invites.length} vendor(s) quoted. Vendors who have not quoted can no longer submit — their links expire. Bids open for comparison.`} />
          <Form.Item name="note" label="Reason (audited)" rules={[{ required: true, message: "Reason required" }]} initialValue="Sufficient quotations received; site requirement urgent"><Input.TextArea rows={2} /></Form.Item>
        </Form>
      </Modal>
      <Modal open={modal === "open"} title="Open sealed bids?" okText="Open bids" onCancel={() => setModal(null)} onOk={() => act("open")}>
        <p>Opening locks the bid set. Late bids not accepted by the procurement approver stay out of the comparison. This is recorded in the audit trail.</p>
      </Modal>
      <Modal open={!!late} title={late?.accept ? "Accept late bid" : "Reject late bid"} okText={late?.accept ? "Accept" : "Reject"} okButtonProps={{ danger: !late?.accept }} onCancel={() => setLate(null)} onOk={() => form.submit()} destroyOnHidden>
        <Form form={form} layout="vertical" onFinish={(v) => decideLate(v.note)}><Form.Item name="note" label="Justification (audited)" rules={[{ required: true }]}><Input.TextArea rows={3} /></Form.Item></Form>
      </Modal>
    </Space>
  );
}
