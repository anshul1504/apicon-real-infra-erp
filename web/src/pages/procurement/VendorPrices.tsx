/** ⭐ Vendor price list — each vendor's rate for an item with validity; cheapest running rate flagged; compare vendors per item.
 *  Buyer / vendor admin add & edit; procurement approver deactivates or deletes; stores, PM, finance, management read. */
import { useState } from "react";
import dayjs from "dayjs";
import { Alert, App, Button, Card, DatePicker, Descriptions, Drawer, Empty, Form, Input, InputNumber, Modal, Popconfirm, Radio, Select, Space, Tag, Timeline } from "antd";
import { Table, type BulkAction } from "../../components/DataTable";
import { CrownOutlined, DeleteOutlined, DownloadOutlined, EditOutlined, PlusOutlined, StopOutlined, UndoOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorText, newKey } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import RegisterOverview, { RegisterToolbar } from "../../components/RegisterOverview";
import { ImportButton } from "../../components/Autofill";
import { downloadCsv } from "../contracts/WorkOrders";

const A = "/vendor-prices";
const inr = (v: any) => v == null ? "—" : `₹ ${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const day = (v: any) => v ? dayjs(v).format("DD MMM YYYY") : "—";
const STATE: Record<string, [string, string]> = { current: ["green", "Current"], upcoming: ["blue", "Upcoming"], expired: ["default", "Expired"], inactive: ["default", "Inactive"] };
const FIELD: Record<string, string> = { rate: "Rate", gst_pct: "GST %", brand: "Brand", min_qty: "Min qty", lead_days: "Lead days", valid_from: "Valid from", valid_to: "Valid to",
  remarks: "Remarks", vendor: "Vendor", item: "Item", uom: "Unit" };

function setErrors(e: any, form: any) {
  const fe = e?.fieldErrors;
  if (fe) form.setFields(Object.entries(fe).map(([name, errors]: any) => ({ name, errors: Array.isArray(errors) ? errors : [String(errors)] })));
}

function PriceForm({ open, price, onClose, onSaved }: { open: boolean; price?: any; onClose: () => void; onSaved: (x: any) => void }) {
  const [form] = Form.useForm(), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const opts = useQuery({ queryKey: ["vendor-price-options"], enabled: open, queryFn: () => api<any>(`${A}/options`), staleTime: 60_000 });
  const o = opts.data;
  const save = async (v: any) => {
    setBusy(true); setErr("");
    const body = { ...v, validFrom: v.validFrom?.format("YYYY-MM-DD"), validTo: v.validTo ? v.validTo.format("YYYY-MM-DD") : null, brand: v.brand ?? "", remarks: v.remarks ?? "" };
    try {
      const r = price ? await api<any>(`${A}/${price.id}`, { method: "PATCH", body: { ...body, expectedVersion: price.version } })
        : await api<any>(A, { method: "POST", body, idempotencyKey: newKey() });
      onSaved(r);
    } catch (e) { setErr(errorText(e)); setErrors(e, form); } finally { setBusy(false); }
  };
  return <Modal open={open} title={price ? `Edit rate · ${price.itemCode}` : "Add vendor rate"} onCancel={onClose} onOk={() => form.submit()} okText={price ? "Save changes" : "Add rate"}
    confirmLoading={busy} destroyOnHidden width={620}>
    {err && <Alert type="error" showIcon message={err} className="mb-12" />}
    <Form form={form} layout="vertical" onFinish={save} initialValues={price ? {
      vendorId: price.vendorId, itemId: price.itemId, uomId: price.uomId, rate: Number(price.rate), gstPct: price.gstPct != null ? Number(price.gstPct) : undefined, brand: price.brand,
      minQty: price.minQty != null ? Number(price.minQty) : undefined, leadDays: price.leadDays ?? undefined, validFrom: dayjs(price.validFrom), validTo: price.validTo ? dayjs(price.validTo) : undefined, remarks: price.remarks,
    } : { validFrom: dayjs(), gstPct: 18 }}>
      <Form.Item name="vendorId" label="Vendor" rules={[{ required: true, message: "Choose the vendor" }]}>
        <Select showSearch optionFilterProp="label" loading={opts.isLoading} placeholder="Type to search vendor" options={(o?.vendors ?? []).map((v: any) => ({ value: v.value, label: v.label + (v.status !== "active" ? ` (${v.status.replace("_", " ")})` : "") }))} />
      </Form.Item>
      <Form.Item name="itemId" label="Item" rules={[{ required: true, message: "Choose the item" }]}>
        <Select showSearch optionFilterProp="label" loading={opts.isLoading} placeholder="Type item code or name" options={o?.items ?? []}
          onChange={(id) => { const it = (o?.items ?? []).find((x: any) => x.value === id); if (it) form.setFieldValue("uomId", it.uomId); }} />
      </Form.Item>
      <Space wrap align="start">
        <Form.Item name="rate" label="Rate (₹, before GST)" rules={[{ required: true, message: "Enter the rate" }]}><InputNumber min={0.01} step={1} style={{ width: 170 }} autoFocus={!!price} /></Form.Item>
        <Form.Item name="uomId" label="Per unit"><Select showSearch optionFilterProp="label" style={{ width: 120 }} options={o?.uoms ?? []} placeholder="Item unit" /></Form.Item>
        <Form.Item name="gstPct" label="GST %"><Select style={{ width: 100 }} allowClear options={[0, 5, 12, 18, 28].map((g) => ({ value: g, label: `${g}%` }))} /></Form.Item>
      </Space>
      <Space wrap align="start">
        <Form.Item name="validFrom" label="Valid from" rules={[{ required: true, message: "Choose" }]}><DatePicker format="DD-MM-YYYY" style={{ width: 160 }} /></Form.Item>
        <Form.Item name="validTo" label="Valid to" extra="Blank = till changed"><DatePicker format="DD-MM-YYYY" style={{ width: 160 }} /></Form.Item>
        <Form.Item name="brand" label="Brand / make"><Input style={{ width: 200 }} maxLength={120} placeholder="e.g. ADOR" /></Form.Item>
      </Space>
      <Space wrap align="start">
        <Form.Item name="minQty" label="Min order qty"><InputNumber min={0} style={{ width: 150 }} /></Form.Item>
        <Form.Item name="leadDays" label="Delivery (days)"><InputNumber min={0} max={365} style={{ width: 150 }} /></Form.Item>
      </Space>
      <Form.Item name="remarks" label="Remarks"><Input maxLength={300} placeholder="e.g. ex-works, freight extra" /></Form.Item>
      {!price && <p className="muted">A new rate for the same vendor and item closes the running one the day before it starts.</p>}
    </Form>
  </Modal>;
}

function PriceDetail({ id, perms, onClose, onChanged }: { id?: string; perms: any; onClose: () => void; onChanged: () => void }) {
  const { message } = App.useApp();
  const d = useQuery({ queryKey: ["vendor-price", id], enabled: !!id, queryFn: () => api<any>(`${A}/${id}`) });
  const [edit, setEdit] = useState(false), [off, setOff] = useState(false), [reason, setReason] = useState("");
  const x = d.data;
  const act = async (path: string, body: any) => {
    try { await api(`${A}/${id}/${path}`, { method: "POST", body: { ...body, expectedVersion: x.version } }); message.success(path === "deactivate" ? "Rate deactivated" : "Rate active again"); setOff(false); setReason(""); d.refetch(); onChanged(); }
    catch (e) { message.error(errorText(e)); }
  };
  const del = async () => { try { await api(`${A}/${id}`, { method: "DELETE" }); message.success("Rate deleted"); onChanged(); onClose(); } catch (e) { message.error(errorText(e)); } };
  return <Drawer open={!!id} onClose={onClose} width={640} title={x ? `${x.itemCode} · ${x.item}` : "Vendor rate"}
    extra={x && <Space wrap>
      {perms.edit && <Button icon={<EditOutlined />} onClick={() => setEdit(true)}>Edit</Button>}
      {perms.deactivate && x.active && <Button danger icon={<StopOutlined />} onClick={() => setOff(true)}>Deactivate</Button>}
      {perms.deactivate && !x.active && <Button icon={<UndoOutlined />} onClick={() => act("reactivate", {})}>Reactivate</Button>}
      {perms.delete && <Popconfirm title="Delete this rate for good?" okText="Delete" okButtonProps={{ danger: true }} onConfirm={del}>
        <Button danger type="text" icon={<DeleteOutlined />} aria-label="Delete rate" /></Popconfirm>}
    </Space>}>
    {d.isError && <Alert type="error" showIcon message={errorText(d.error)} />}
    {x && <Space direction="vertical" className="full-width" size={16}>
      <Descriptions column={2} size="small" bordered items={[
        { key: "v", label: "Vendor", span: 2, children: <span>{x.vendor} {x.vendorStatus !== "active" && <Tag color="orange">{x.vendorStatus.replace("_", " ")}</Tag>}</span> },
        { key: "r", label: "Rate", children: <b>{inr(x.rate)} / {x.uom}</b> },
        { key: "g", label: "With GST", children: x.gstPct != null ? `${inr(x.rateWithGst)} (${Number(x.gstPct)}%)` : "—" },
        { key: "f", label: "Valid", children: `${day(x.validFrom)} – ${x.validTo ? day(x.validTo) : "open"}` },
        { key: "s", label: "State", children: <Tag color={STATE[x.state][0]}>{STATE[x.state][1]}</Tag> },
        { key: "b", label: "Brand", children: x.brand || "—" },
        { key: "m", label: "Min qty / delivery", children: `${x.minQty ? Number(x.minQty) : "—"} · ${x.leadDays != null ? `${x.leadDays} days` : "—"}` },
        ...(x.remarks ? [{ key: "x", label: "Remarks", span: 2, children: x.remarks }] : [])]} />
      <Card size="small" title={`All vendors for ${x.itemCode} — running rates`}>
        <Table size="small" rowKey="id" pagination={false} dataSource={x.compare.prices} locale={{ emptyText: "No running rate" }}
          columns={[{ title: "Vendor", dataIndex: "vendor", render: (v: string, p: any) => <span>{p.best && <CrownOutlined style={{ color: "#FFB539" }} />} {v}</span> },
            { title: "Rate", dataIndex: "rate", align: "right", render: (v: any, p: any) => <b>{inr(v)}/{p.uom}</b> },
            { title: "vs best", dataIndex: "aboveBestPct", align: "right", render: (v: any, p: any) => p.best ? <Tag color="green">Best</Tag> : `+${v}%` },
            { title: "Brand", dataIndex: "brand", render: (v: string) => v || "—" }]} />
        {x.compare.lastOrdered && <p className="muted mt-8">Last ordered: {inr(x.compare.lastOrdered.rate)} from {x.compare.lastOrdered.vendor} · {x.compare.lastOrdered.documentNo} · {day(x.compare.lastOrdered.date)}</p>}
      </Card>
      <Card size="small" title="Change history">
        {x.history.length ? <Timeline items={x.history.map((h: any, i: number) => ({ key: i, children: <div>
          <b style={{ textTransform: "capitalize" }}>{h.action}</b> · {h.by || "—"} · <span className="muted">{dayjs(h.at).format("DD MMM YYYY, h:mm A")}</span>
          {h.reason && <div className="muted">Reason: {h.reason}</div>}
          {["edit", "superseded"].includes(h.action) && Object.entries(h.data ?? {}).map(([f, v]: any) => <div key={f} className="muted">{FIELD[f] ?? (f === "validTo" ? "Valid to" : f)}: {v?.[0] || "—"} → {v?.[1] || "—"}</div>)}
        </div> }))} /> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No changes yet" />}
      </Card>
    </Space>}
    <PriceForm open={edit} price={x} onClose={() => setEdit(false)} onSaved={() => { setEdit(false); message.success("Saved"); d.refetch(); onChanged(); }} />
    <Modal open={off} title="Deactivate this rate" onCancel={() => setOff(false)} okText="Deactivate" okButtonProps={{ danger: true, disabled: !reason.trim() }} onOk={() => act("deactivate", { reason })}>
      <Input.TextArea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason, e.g. vendor withdrew the offer" maxLength={300} />
    </Modal>
  </Drawer>;
}

export default function VendorPrices() {
  const { message } = App.useApp(), qc = useQueryClient();
  const [status, setStatus] = useState("current"), [cat, setCat] = useState<string>(), [vendor, setVendor] = useState<string>(), [text, setText] = useState(""), [best, setBest] = useState(false);
  const [adding, setAdding] = useState(false), [open, setOpen] = useState<string>();
  const qs = new URLSearchParams({ status, ...(cat ? { category: cat } : {}), ...(vendor ? { vendor } : {}), ...(text.trim() ? { search: text.trim() } : {}) }).toString();
  const r = useQuery({ queryKey: ["vendor-prices", qs], queryFn: () => api<any>(`${A}?${qs}`), placeholderData: (p) => p });
  const opts = useQuery({ queryKey: ["vendor-price-options"], queryFn: () => api<any>(`${A}/options`), staleTime: 60_000 });
  const meta = r.data, perms = meta?.permissions ?? {};
  const rows = (meta?.items ?? []).filter((x: any) => !best || x.best);
  const vendorName = opts.data?.vendors?.find((v: any) => v.value === vendor)?.label, catName = meta?.categories?.find((c: any) => c.value === cat)?.label;
  const active = [
    ...(status !== "current" ? [{ key: "s", label: `Status: ${STATE[status]?.[1] ?? "All"}`, clear: () => setStatus("current") }] : []),
    ...(cat ? [{ key: "c", label: `Category: ${catName ?? "…"}`, clear: () => setCat(undefined) }] : []),
    ...(vendor ? [{ key: "v", label: `Vendor: ${vendorName ?? "…"}`, clear: () => setVendor(undefined) }] : []),
    ...(best ? [{ key: "b", label: "Cheapest only", clear: () => setBest(false) }] : []),
    ...(text.trim() ? [{ key: "t", label: `Search: ${text.trim()}`, clear: () => setText("") }] : []),
  ];
  const clearAll = () => { setStatus("current"); setCat(undefined); setVendor(undefined); setBest(false); setText(""); };
  const refresh = () => qc.invalidateQueries({ queryKey: ["vendor-prices"] });
  const patch = (x: any, body: any) => api(`${A}/${x.id}`, { method: "PATCH", body: { ...body, expectedVersion: x.version } });
  const bulk: BulkAction<any>[] = [
    ...(perms.edit ? [
      { key: "till", label: "Set valid till", icon: <EditOutlined />, run: (x: any, v: any) => patch(x, { validTo: v.validTo ? v.validTo.format("YYYY-MM-DD") : null }),
        form: <Form.Item name="validTo" label="Valid till" extra="Leave blank = open-ended"><DatePicker format="DD-MM-YYYY" className="full-width" /></Form.Item> },
      { key: "gst", label: "Set GST %", run: (x: any, v: any) => patch(x, { gstPct: v.gstPct }),
        form: <Form.Item name="gstPct" label="GST %" rules={[{ required: true, message: "Choose" }]}><Radio.Group optionType="button" buttonStyle="solid" options={[0, 5, 12, 18, 28].map((g) => ({ value: g, label: `${g}%` }))} /></Form.Item> },
    ] : []),
    ...(perms.deactivate ? [
      { key: "off", label: "Deactivate", icon: <StopOutlined />, danger: true, when: (x: any) => x.active,
        run: (x: any, v: any) => api(`${A}/${x.id}/deactivate`, { method: "POST", body: { reason: v.reason, expectedVersion: x.version } }),
        form: <Form.Item name="reason" label="Reason" rules={[{ required: true, message: "Write why" }]}><Input.TextArea rows={2} maxLength={300} placeholder="e.g. vendor withdrew the offer" /></Form.Item> },
      { key: "on", label: "Reactivate", icon: <UndoOutlined />, when: (x: any) => !x.active,
        run: (x: any) => api(`${A}/${x.id}/reactivate`, { method: "POST", body: { expectedVersion: x.version } }) },
    ] : []),
    ...(perms.delete ? [{ key: "del", label: "Delete", icon: <DeleteOutlined />, danger: true, confirm: "Delete the selected rates for good?",
      run: (x: any) => api(`${A}/${x.id}`, { method: "DELETE" }) }] : []),
  ];
  return <Space direction="vertical" className="full-width">
    <PageHeader title="Vendor price list" sub="Each vendor's rate per item with validity — cheapest running rate marked, compare before RFQ or PO"
      crumbs={[{ label: "Procurement & Stores", to: "/procurement" }, { label: "Vendor price list" }]}
      actions={<Space wrap>
        {perms.create && <ImportButton kind="vendor_prices" label="Import" onDone={refresh} />}
        <Button icon={<DownloadOutlined />} onClick={() => downloadCsv(`${A}?${qs}&export=csv`, "vendor-price-list.csv").catch((e) => message.error(errorText(e)))}>Export</Button>
        {perms.create && <Button type="primary" icon={<PlusOutlined />} onClick={() => setAdding(true)}>Add rate</Button>}
      </Space>} />
    <RegisterOverview loading={!meta} metrics={[
      { label: "Running rates", value: meta?.counts.current ?? 0, hint: "valid today", tone: "blue", onClick: () => setStatus("current") },
      { label: "Items priced", value: meta?.counts.items ?? 0, hint: "with a running rate", tone: "green" },
      { label: "Vendors", value: meta?.counts.vendors ?? 0, hint: "with a running rate", tone: "green" },
      { label: "Upcoming", value: meta?.counts.upcoming ?? 0, hint: "start later", tone: "slate", onClick: () => setStatus("upcoming") },
      { label: "Expired", value: meta?.counts.expired ?? 0, hint: "ask for fresh rates", tone: meta?.counts.expired ? "amber" as const : "slate" as const, onClick: () => setStatus("expired") },
    ]} />
    <Card className="card register-card">
      <RegisterToolbar title="Rates" count={rows.length} text={text} onSearch={setText} onRefresh={() => r.refetch()} loading={r.isFetching}>
        <div className="filter-bar">
          <div className="filter-field"><label>Status</label>
            <Radio.Group size="small" value={status} onChange={(e) => setStatus(e.target.value)} optionType="button" buttonStyle="solid"
              options={[{ value: "current", label: "Current" }, { value: "upcoming", label: "Upcoming" }, { value: "expired", label: "Expired" }, { value: "inactive", label: "Inactive" }, { value: "all", label: "All" }]} /></div>
          <div className="filter-field"><label>Category</label>
            <Select size="small" allowClear placeholder="All categories" style={{ width: 160 }} value={cat} onChange={setCat} options={meta?.categories ?? []} /></div>
          <div className="filter-field"><label>Vendor</label>
            <Select size="small" allowClear showSearch optionFilterProp="label" placeholder="All vendors" style={{ width: 240 }} value={vendor} onChange={setVendor} options={opts.data?.vendors ?? []} /></div>
          <div className="filter-field"><label>Show</label>
            <Radio.Group size="small" value={best ? "best" : "all"} onChange={(e) => setBest(e.target.value === "best")} optionType="button"
              options={[{ value: "all", label: "All rates" }, { value: "best", label: "Cheapest only" }]} /></div>
          {active.length > 0 && <div className="filter-chips">
            {active.map((f) => <Tag key={f.key} closable onClose={(e) => { e.preventDefault(); f.clear(); }}>{f.label}</Tag>)}
            <Button size="small" type="link" onClick={clearAll}>Clear all</Button></div>}
        </div>
      </RegisterToolbar>
      <Table rowKey="id" size="middle" bulk={bulk} onBulkDone={refresh} loading={r.isLoading} dataSource={rows} pagination={{ defaultPageSize: 50, hideOnSinglePage: true }} noExport
        onRow={(x) => ({ onClick: () => setOpen(x.id), style: { cursor: "pointer" } })} scroll={{ x: 980 }}
        locale={{ emptyText: <Empty description={perms.create ? "No rates — add one or import the Excel" : "No rates match"} /> }}
        columns={[
          { title: "Item", dataIndex: "item", sorter: (a: any, b: any) => a.item.localeCompare(b.item), render: (v: string, x: any) => <div><b>{v}</b><div className="muted">{x.itemCode}{x.category ? ` · ${x.category}` : ""}</div></div> },
          { title: "Vendor", dataIndex: "vendor", sorter: (a: any, b: any) => a.vendor.localeCompare(b.vendor), render: (v: string, x: any) => <span>{v}{x.vendorStatus !== "active" && <Tag className="ml-8" color="orange">{x.vendorStatus.replace("_", " ")}</Tag>}</span> },
          { title: "Rate", dataIndex: "rate", align: "right" as const, width: 150, sorter: (a: any, b: any) => Number(a.rate) - Number(b.rate),
            render: (v: any, x: any) => <span>{x.best && <CrownOutlined title="Cheapest running rate" style={{ color: "#FFB539", marginRight: 6 }} />}<b>{inr(v)}</b><span className="muted">/{x.uom}</span></span> },
          { title: "GST", dataIndex: "gstPct", width: 70, render: (v: any) => v != null ? `${Number(v)}%` : "—" },
          { title: "Brand", dataIndex: "brand", width: 130, render: (v: string) => v || "—" },
          { title: "Valid", width: 200, render: (_: any, x: any) => `${day(x.validFrom)} – ${x.validTo ? day(x.validTo) : "open"}` },
          { title: "State", dataIndex: "state", width: 100, render: (v: string) => <Tag color={STATE[v][0]}>{STATE[v][1]}</Tag> },
          ...(perms.edit ? [{ title: "", width: 56, render: (_: any, x: any) => <Button type="text" size="small" icon={<EditOutlined />} aria-label="Edit rate" onClick={(e) => { e.stopPropagation(); setOpen(x.id); }} /> }] : []),
        ]} />
    </Card>
    <PriceForm open={adding} onClose={() => setAdding(false)} onSaved={() => { setAdding(false); message.success("Rate added"); refresh(); }} />
    <PriceDetail id={open} perms={perms} onClose={() => setOpen(undefined)} onChanged={refresh} />
  </Space>;
}
