import { useRef, useState } from "react";
import { Alert, App, Button, Card, DatePicker, Form, Input, InputNumber, Result, Select, Space } from "antd";
import { DeleteOutlined, PlusOutlined, ThunderboltOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText, newKey } from "../../lib/api";
import { useCtx } from "../../lib/context";
import PageHeader from "../../components/PageHeader";
import { inr } from "./PoDocument";
import QuickVendor, { type QuickVen } from "../../components/QuickVendor";

/** Direct PO: purchase manager orders straight from a vendor — request / indent / quotation / comparison skipped, reason kept. */
export default function DirectPo() {
  const { project } = useCtx();
  const nav = useNavigate();
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const key = useRef(newKey());
  const [busy, setBusy] = useState(false);
  const [addV, setAddV] = useState(false);
  const [addedV, setAddedV] = useState<QuickVen[]>([]);
  const src = useQuery({ queryKey: ["direct-po", project?.id], enabled: !!project, queryFn: () => api<any>(`/projects/${project!.id}/direct-po`) });
  const items = useQuery({ queryKey: ["items"], queryFn: () => api<any[]>("/items") });
  const lines = Form.useWatch("lines", form) || [];
  const itemOf = (id: string) => (items.data ?? []).find((i: any) => i.id === id);
  const total = lines.reduce((t: number, l: any) => { const b = (Number(l?.qty) || 0) * (Number(l?.rate) || 0); return t + b + b * (l?.taxPct ?? 18) / 100; }, 0);

  if (src.data && !src.data.allowed) return <Result status="403" title="Direct PO" subTitle="Only purchase (buyer / manager), management or super admin can order directly." />;

  const submit = async (v: any) => {
    setBusy(true);
    try {
      const po = await api<any>(`/projects/${project!.id}/direct-po`, { method: "POST", idempotencyKey: key.current, body: {
        ...(v.issuingEntityId ? { issuingEntityId: v.issuingEntityId } : {}), vendorId: v.vendorId, reason: v.reason, siteId: v.siteId || null, deliveryDate: v.deliveryDate ? v.deliveryDate.format("YYYY-MM-DD") : null,
        paymentTerms: v.paymentTerms || "", deliveryTerms: v.deliveryTerms || "",
        lines: v.lines.map((l: any) => ({ itemId: l.itemId, qty: l.qty, rate: l.rate, taxPct: l.taxPct ?? 18, spec: l.spec || "" })) } });
      message.success(`${po.documentNo || "PO"} draft made — check and release`);
      nav(`/procurement/purchase-orders/${po.id}?share=1`);
    } catch (e) { message.error(errorText(e)); key.current = newKey(); } finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader title="Direct PO" sub={`${project?.code ?? ""} · no request / quotation / comparison — reason is recorded`} />
      <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="Use only when buying directly is justified (urgent, single source, rate contract). Everything is audited." />
      <Form form={form} layout="vertical" onFinish={submit} requiredMark={false}
        initialValues={{ deliveryDate: dayjs().add(7, "day"), lines: [{ taxPct: 18 }] }}>
        <Card size="small" style={{ marginBottom: 12 }}>
          <Space wrap size={12} align="start">
            {(src.data?.entities ?? []).length > 1 && <Form.Item name="issuingEntityId" label="PO from company" initialValue={src.data.issuingEntityId} style={{ width: 280 }}>
              <Select options={src.data.entities.map((e: any) => ({ value: e.id, label: e.name }))} />
            </Form.Item>}
            <Form.Item name="vendorId" label="Vendor" rules={[{ required: true, message: "Pick vendor" }]} style={{ width: 320 }}>
              <Select showSearch optionFilterProp="label" loading={src.isLoading} placeholder="Search vendor"
                options={[...addedV, ...(src.data?.vendors ?? []).filter((x: any) => !addedV.some((y) => y.id === x.id))].map((x: any) => ({ value: x.id, label: x.city ? `${x.name} · ${x.city}` : x.name }))}
                popupRender={(menu) => <>{menu}<Button type="link" icon={<PlusOutlined />} onClick={() => setAddV(true)}>Add new vendor</Button></>} />
            </Form.Item>
            <Form.Item name="deliveryDate" label="Delivery by" rules={[{ required: true }]}><DatePicker format="DD MMM YYYY" disabledDate={(d) => d.isBefore(dayjs(), "day")} /></Form.Item>
            {(src.data?.sites ?? []).length > 0 && <Form.Item name="siteId" label="Deliver to site" style={{ width: 220 }}>
              <Select allowClear options={src.data.sites.map((s: any) => ({ value: s.id, label: s.name }))} />
            </Form.Item>}
            <Form.Item name="paymentTerms" label="Payment terms" style={{ width: 240 }}><Input maxLength={300} placeholder="e.g. 30 days credit" /></Form.Item>
          </Space>
          <Form.Item name="reason" label="Why direct?" rules={[{ required: true, message: "Reason is required" }]} style={{ marginBottom: 0 }}>
            <Input maxLength={400} placeholder="e.g. Urgent — site work stopped; rate as per last PO" />
          </Form.Item>
        </Card>
        <Card size="small" title="Items">
          <Form.List name="lines">{(fields, { add, remove }) => (<>
            {fields.map((f) => {
              const it = itemOf(lines[f.name]?.itemId);
              return (
                <Space key={f.key} wrap size={8} align="start" style={{ display: "flex" }}>
                  <Form.Item name={[f.name, "itemId"]} rules={[{ required: true, message: "Pick item" }]} style={{ width: 300 }}>
                    <Select showSearch optionFilterProp="label" placeholder="Search item" loading={items.isLoading}
                      options={(items.data ?? []).filter((i: any) => i.isActive !== false).map((i: any) => ({ value: i.id, label: `${i.name} · ${i.code}` }))} />
                  </Form.Item>
                  <Form.Item name={[f.name, "qty"]} rules={[{ required: true, message: "Qty" }]}><InputNumber min={0.001} placeholder="Qty" addonAfter={it?.uom || "unit"} style={{ width: 160 }} /></Form.Item>
                  <Form.Item name={[f.name, "rate"]} rules={[{ required: true, message: "Rate" }]}><InputNumber min={0.01} precision={2} placeholder="Rate ₹" style={{ width: 130 }} /></Form.Item>
                  <Form.Item name={[f.name, "taxPct"]}><InputNumber min={0} max={40} addonAfter="% GST" style={{ width: 120 }} /></Form.Item>
                  <Form.Item name={[f.name, "spec"]} style={{ width: 220 }}><Input maxLength={500} placeholder="Size / grade (optional)" /></Form.Item>
                  {fields.length > 1 && <Button type="text" danger icon={<DeleteOutlined />} onClick={() => remove(f.name)} />}
                </Space>
              );
            })}
            <Button icon={<PlusOutlined />} onClick={() => add({ taxPct: 18 })}>Add item</Button>
          </>)}</Form.List>
        </Card>
        <div style={{ display: "flex", justifyContent: "flex-end", alignItems: "center", gap: 16, marginTop: 12 }}>
          <span>Total with GST <b>{inr(total)}</b></span>
          <Button onClick={() => nav(-1)}>Cancel</Button>
          <Button type="primary" htmlType="submit" icon={<ThunderboltOutlined />} loading={busy}>Make PO</Button>
        </div>
      </Form>
      {project && <QuickVendor open={addV} projectId={project.id} onClose={() => setAddV(false)} onAdded={(v) => { setAddedV((x) => [v, ...x]); form.setFieldValue("vendorId", v.id); }} />}
    </>
  );
}
