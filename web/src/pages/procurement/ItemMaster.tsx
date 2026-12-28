/** ⭐ ITM-01 Item master — add, edit, deactivate / reactivate, delete (unused only), import, export, usage and change history.
 *  Buttons follow the role: store keeper / buyer add & edit; store checker / procurement approver deactivate; org admin deletes. */
import { useEffect, useState } from "react";
import dayjs from "dayjs";
import { Alert, App, Button, Card, Descriptions, Drawer, Empty, Form, Input, Modal, Popconfirm, Radio, Segmented, Select, Space, Switch, Tag, Timeline } from "antd";
import { Table, type BulkAction } from "../../components/DataTable";
import { CheckOutlined, CloseOutlined, DeleteOutlined, DownloadOutlined, EditOutlined, PlusOutlined, StopOutlined, UndoOutlined } from "@ant-design/icons";
import { useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorText, newKey } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import RegisterOverview, { RegisterToolbar } from "../../components/RegisterOverview";
import { ImportButton } from "../../components/Autofill";
import { downloadCsv } from "../contracts/WorkOrders";

const A = "/item-master";
const CAT_COLOR: Record<string, string> = { Civil: "orange", Mechanical: "blue" };
const FIELD: Record<string, string> = { name: "Name", code: "Code", base_uom: "Unit", category: "Category", hsn_code: "HSN", lot_tracked: "Lot tracked" };

function fieldErrors(e: any, form: any) {
  const fe = e?.body?.fieldErrors ?? e?.fieldErrors ?? e?.data?.fieldErrors;
  if (fe) form.setFields(Object.entries(fe).map(([name, errors]: any) => ({ name, errors: Array.isArray(errors) ? errors : [String(errors)] })));
}

function ItemForm({ open, item, meta, onClose, onSaved }: { open: boolean; item?: any; meta: any; onClose: () => void; onSaved: (x: any) => void }) {
  const [form] = Form.useForm(), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const save = async (v: any) => {
    setBusy(true); setErr("");
    try {
      const body = { ...v, hsn: v.hsn ?? "", code: v.code ?? "" };
      const r = item ? await api<any>(`${A}/${item.id}`, { method: "PATCH", body: { ...body, expectedVersion: item.version } })
        : await api<any>(A, { method: "POST", body, idempotencyKey: newKey() });
      onSaved(r);
    } catch (e) { setErr(errorText(e)); fieldErrors(e, form); } finally { setBusy(false); }
  };
  return <Modal open={open} title={item ? `Edit ${item.code}` : "Add item"} onCancel={onClose} onOk={() => form.submit()} okText={item ? "Save changes" : "Add item"} confirmLoading={busy} destroyOnHidden width={560}>
    {err && <Alert type="error" showIcon message={err} className="mb-12" />}
    <Form form={form} layout="vertical" onFinish={save} initialValues={item ? { name: item.name, code: item.code, categoryId: item.categoryId, baseUomId: item.baseUomId, hsn: item.hsn, lotTracked: item.lotTracked }
      : { categoryId: meta?.categories?.find((c: any) => c.label === "Mechanical")?.value, baseUomId: meta?.uoms?.find((u: any) => u.code === "NOS")?.value, lotTracked: false }}>
      <Form.Item name="name" label="Item name" rules={[{ required: true, message: "Enter the item name" }]}><Input autoFocus maxLength={200} placeholder="e.g. SHS pipe 40x40x3.2" /></Form.Item>
      <Space.Compact className="full-width">
        <Form.Item name="categoryId" label="Category" style={{ width: "50%" }} rules={[{ required: true, message: "Choose" }]}>
          {(meta?.categories ?? []).length <= 3 ? <Radio.Group optionType="button" buttonStyle="solid" options={(meta?.categories ?? []).map((c: any) => ({ value: c.value, label: c.label }))} />
            : <Select showSearch optionFilterProp="label" options={(meta?.categories ?? []).map((c: any) => ({ value: c.value, label: c.label }))} />}
        </Form.Item>
        <Form.Item name="baseUomId" label="Unit" style={{ width: "50%" }} rules={[{ required: true, message: "Choose the unit" }]}
          extra={item?.used ? "Locked — the item is already used" : undefined}>
          <Select showSearch optionFilterProp="label" disabled={!!item?.used} options={meta?.uoms ?? []} />
        </Form.Item>
      </Space.Compact>
      <Space wrap>
        <Form.Item name="hsn" label="HSN" rules={[{ pattern: /^\s*(\d\s*){4,8}$/, message: "4–8 digits" }]}><Input style={{ width: 140 }} inputMode="numeric" maxLength={10} /></Form.Item>
        <Form.Item name="code" label="Item code" extra={item ? undefined : "Blank = next number (MEC-… / CIV-…)"}><Input style={{ width: 170 }} maxLength={30} /></Form.Item>
        <Form.Item name="lotTracked" label="Batch / heat tracked" valuePropName="checked"><Switch /></Form.Item>
      </Space>
    </Form>
  </Modal>;
}

function ItemDetail({ id, perms, meta, onClose, onChanged }: { id?: string; perms: any; meta: any; onClose: () => void; onChanged: () => void }) {
  const { message } = App.useApp();
  const d = useQuery({ queryKey: ["item-master", id], enabled: !!id, queryFn: () => api<any>(`${A}/${id}`) });
  const [edit, setEdit] = useState(false), [off, setOff] = useState(false), [reason, setReason] = useState("");
  const x = d.data;
  const rates = useQuery({ queryKey: ["vendor-prices", "compare", id], enabled: !!id, retry: false, queryFn: () => api<any>(`/vendor-prices/compare?item=${id}`) });
  const act = async (path: string, body: any) => {
    try { await api(`${A}/${id}/${path}`, { method: "POST", body: { ...body, expectedVersion: x.version } }); message.success(path === "deactivate" ? "Item deactivated" : "Item active again"); setOff(false); setReason(""); d.refetch(); onChanged(); }
    catch (e) { message.error(errorText(e)); }
  };
  const del = async () => { try { await api(`${A}/${id}`, { method: "DELETE" }); message.success("Item deleted"); onChanged(); onClose(); } catch (e) { message.error(errorText(e)); } };
  return <Drawer open={!!id} onClose={onClose} width={560} title={x ? <span>{x.code} · {x.name}</span> : "Item"}
    extra={x && <Space wrap>
      {perms.edit && <Button icon={<EditOutlined />} onClick={() => setEdit(true)}>Edit</Button>}
      {perms.deactivate && x.active && <Button danger icon={<StopOutlined />} onClick={() => setOff(true)}>Deactivate</Button>}
      {perms.deactivate && !x.active && <Button icon={<UndoOutlined />} onClick={() => act("reactivate", {})}>Reactivate</Button>}
      {perms.delete && !x.used && <Popconfirm title="Delete this item for good?" description="Allowed only because nothing uses it yet." okText="Delete" okButtonProps={{ danger: true }} onConfirm={del}>
        <Button danger type="text" icon={<DeleteOutlined />} aria-label="Delete item" /></Popconfirm>}
    </Space>}>
    {d.isError && <Alert type="error" showIcon message={errorText(d.error)} />}
    {x && <Space direction="vertical" className="full-width" size={16}>
      {!x.active && <Alert type="warning" showIcon message="Inactive — not offered in new requests, indents or POs" />}
      <Descriptions column={2} size="small" bordered items={[
        { key: "c", label: "Category", children: x.category ? <Tag color={CAT_COLOR[x.category]}>{x.category}</Tag> : "—" },
        { key: "u", label: "Unit", children: `${x.uom} · ${x.uomName}` },
        { key: "h", label: "HSN", children: x.hsn || <Tag color="red">Missing</Tag> },
        { key: "l", label: "Batch / heat", children: x.lotTracked ? "Tracked" : "No" },
        { key: "s", label: "Stock on hand", children: `${Number(x.onHand).toLocaleString("en-IN")} ${x.uom}` },
        { key: "v", label: "Status", children: x.active ? <Tag color="green">Active</Tag> : <Tag>Inactive</Tag> }]} />
      <Card size="small" title="Used in">
        {x.usage.length ? <Space wrap>{x.usage.map((u: any) => <Tag key={u.what}>{u.what} · {u.count}</Tag>)}</Space> : <span className="muted">Not used yet — unit and code can still change; admin can delete it.</span>}
      </Card>
      {rates.data && <Card size="small" title={`Vendor rates · ${rates.data.prices.length}`} extra={<a href="/procurement/vendor-prices">Price list</a>}>
        {rates.data.prices.length ? rates.data.prices.map((p: any) => <div key={p.id} className="muted">{p.best ? "👑 " : ""}<b>₹ {Number(p.rate).toLocaleString("en-IN")}</b>/{p.uom} · {p.vendor}{p.best ? "" : ` (+${p.aboveBestPct}%)`}</div>)
          : <span className="muted">No vendor rate yet</span>}
        {rates.data.lastOrdered && <div className="muted mt-8">Last ordered ₹ {Number(rates.data.lastOrdered.rate).toLocaleString("en-IN")} · {rates.data.lastOrdered.vendor} · {rates.data.lastOrdered.documentNo}</div>}
      </Card>}
      <Card size="small" title="Change history">
        {x.history.length ? <Timeline items={x.history.map((h: any, i: number) => ({ key: i, children: <div>
          <b style={{ textTransform: "capitalize" }}>{h.action}</b> · {h.by || "—"} · <span className="muted">{dayjs(h.at).format("DD MMM YYYY, h:mm A")}</span>
          {h.reason && <div className="muted">Reason: {h.reason}</div>}
          {h.action === "edit" && Object.entries(h.data ?? {}).map(([f, v]: any) => <div key={f} className="muted">{FIELD[f] ?? f}: {v?.[0] || "—"} → {v?.[1] || "—"}</div>)}
        </div> }))} /> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No changes yet" />}
      </Card>
    </Space>}
    <ItemForm open={edit} item={x} meta={meta} onClose={() => setEdit(false)} onSaved={() => { setEdit(false); message.success("Saved"); d.refetch(); onChanged(); }} />
    <Modal open={off} title={`Deactivate ${x?.code ?? ""}`} onCancel={() => setOff(false)} okText="Deactivate" okButtonProps={{ danger: true, disabled: !reason.trim() }} onOk={() => act("deactivate", { reason })}>
      <p className="muted">Old records keep the item; it is no longer offered for new requests, indents or POs. Blocked while stock is on hand.</p>
      <Input.TextArea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason, e.g. duplicate of MEC-0123 / not used any more" maxLength={300} />
    </Modal>
  </Drawer>;
}

/** New items asked from material requests: not in the catalogue until stores approve (fix name, code, category, HSN) or reject. */
function ItemRequests({ meta, onChanged }: { meta: any; onChanged: () => void }) {
  const { message } = App.useApp(), qc = useQueryClient();
  const [st, setSt] = useState("pending"), [deciding, setDeciding] = useState<{ x: any; act: "approve" | "reject" }>(), [busy, setBusy] = useState(false);
  const [form] = Form.useForm();
  const q = useQuery({ queryKey: ["item-requests", st], queryFn: () => api<any>(`${A}/requests?status=${st}`) });
  const [params, setParams] = useSearchParams(), wanted = params.get("id");
  const one = useQuery({ queryKey: ["item-requests", "one", wanted], enabled: !!wanted, queryFn: () => api<any>(`${A}/requests?status=pending&id=${wanted}`) });
  useEffect(() => {
    const x = one.data?.items?.[0];
    if (x && one.data?.canDecide) open(x, "approve");
    else if (one.data && !x) message.info("This item request is already decided");
  }, [one.data]);
  const close = () => { setDeciding(undefined); if (wanted) { params.delete("id"); setParams(params, { replace: true }); } };
  const open = (x: any, act: "approve" | "reject") => { setDeciding({ x, act }); form.setFieldsValue({ name: x.name, code: "", categoryId: x.categoryId ?? undefined, baseUomId: x.baseUomId, hsn: x.hsn, note: "" }); };
  const decide = async () => {
    if (!deciding) return;
    const v = await form.validateFields(); setBusy(true);
    try {
      await api(`${A}/${deciding.x.id}/${deciding.act}`, { method: "POST", body: deciding.act === "approve" ? { name: v.name, code: v.code || "", categoryId: v.categoryId ?? null, baseUomId: v.baseUomId, hsn: v.hsn || "" } : { note: v.note } });
      message.success(deciding.act === "approve" ? "Item approved and added to the item master" : "Item request rejected");
      close(); qc.invalidateQueries({ queryKey: ["item-requests"] }); qc.invalidateQueries({ queryKey: ["approvals"] }); onChanged();
    } catch (e) { fieldErrors(e, form); message.error(errorText(e)); } finally { setBusy(false); }
  };
  const can = q.data?.canDecide && st === "pending";
  return <Card className="card" title={<>New item requests {meta?.counts?.requests ? <Tag color="gold" style={{ marginLeft: 6 }}>{meta.counts.requests} waiting</Tag> : null}</>}
    extra={<Segmented size="small" value={st} onChange={(v) => setSt(String(v))} options={[{ value: "pending", label: "Waiting" }, { value: "approved", label: "Approved" }, { value: "rejected", label: "Rejected" }]} />}>
    <Table rowKey="id" size="small" loading={q.isLoading} dataSource={q.data?.items ?? []} pagination={{ pageSize: 10, hideOnSinglePage: true }} scroll={{ x: 760 }}
      locale={{ emptyText: <Empty description={st === "pending" ? "No new item is waiting" : "Nothing here"} /> }}
      columns={[
        { title: "Item asked", dataIndex: "name", render: (v: string, x: any) => <span>{v}{st !== "pending" && <span className="text-muted"> · {x.code}</span>}</span> },
        { title: "Unit", dataIndex: "uom", width: 70 },
        { title: "Asked by", dataIndex: "requestedBy", width: 150, render: (v: string, x: any) => <span>{v}<br /><small className="text-muted">{dayjs(x.requestedAt).format("DD MMM, HH:mm")}</small></span> },
        { title: "Used in", dataIndex: "usedIn", width: 170, render: (v: string[]) => v?.length ? v.join(", ") : "—" },
        ...(st !== "pending" ? [{ title: "Decided", dataIndex: "decidedBy", width: 170, render: (v: string, x: any) => <span>{v}<br /><small className="text-muted">{x.decidedAt ? dayjs(x.decidedAt).format("DD MMM") : ""}{x.approval === "rejected" && x.note ? ` · ${x.note}` : ""}</small></span> }] : []),
        ...(can ? [{ title: "", width: 190, render: (_: any, x: any) => <Space>
          <Button size="small" type="primary" icon={<CheckOutlined />} onClick={() => open(x, "approve")}>Review</Button>
          <Button size="small" danger icon={<CloseOutlined />} onClick={() => open(x, "reject")}>Reject</Button></Space> }] : []),
      ]} />
    <Modal open={!!deciding} width={deciding?.act === "approve" ? 760 : 520} title={deciding?.act === "approve" ? `Review new item — ${deciding?.x.name}` : `Reject item — ${deciding?.x.name}`} onCancel={close}
      destroyOnClose footer={deciding?.act === "approve" ? <Space>
        <Button onClick={close}>Close</Button>
        <Button danger icon={<CloseOutlined />} onClick={() => setDeciding({ x: deciding.x, act: "reject" })}>Reject</Button>
        <Button type="primary" icon={<CheckOutlined />} loading={busy} onClick={decide}>Approve & add to item master</Button></Space>
        : <Space><Button onClick={() => setDeciding({ x: deciding!.x, act: "approve" })}>Back</Button><Button danger type="primary" loading={busy} onClick={decide}>Reject</Button></Space>}>
      {deciding && <div className="ireq-detail">
        <div className="ireq-meta">
          <div><small>Asked by</small><b>{deciding.x.requestedBy}</b><span>{dayjs(deciding.x.requestedAt).format("DD MMM YYYY, HH:mm")}</span></div>
          <div><small>Unit asked</small><b>{deciding.x.uom}</b></div>
          <div><small>Code now</small><b>{deciding.x.code}</b></div>
          {deciding.x.note && <div className="wide"><small>Note</small><span>{deciding.x.note}</span></div>}
        </div>
        <Table size="small" rowKey={(l: any) => l.mrId + l.qty + l.spec} pagination={false} dataSource={deciding.x.lines ?? []} scroll={{ x: 640 }}
          locale={{ emptyText: "Not on any request yet" }}
          columns={[
            { title: "Request", render: (_: any, l: any) => <a href={`/procurement/material-requests/${l.mrId}`} target="_blank" rel="noreferrer">{l.documentNo}</a> },
            { title: "Project / site", render: (_: any, l: any) => <span>{l.project}{l.site ? ` · ${l.site}` : ""}</span> },
            { title: "Qty", align: "right" as const, render: (_: any, l: any) => `${l.qty} ${l.uom}` },
            { title: "Size / grade", render: (_: any, l: any) => [l.grade, l.spec, l.dims].filter(Boolean).join(" · ") || "—" },
            { title: "Type", dataIndex: "usage", render: (v: string) => v === "non_consumable" ? "Non-consumable" : v === "consumable" ? "Consumable" : "—" },
            { title: "Need by", dataIndex: "needBy", render: (v: string) => v ? dayjs(v).format("DD MMM") : "—" },
          ]} />
        {(deciding.x.lines ?? []).some((l: any) => l.remarks) && <div className="ireq-remarks">{deciding.x.lines.filter((l: any) => l.remarks).map((l: any) => <div key={l.mrId + l.remarks}><small>{l.documentNo}:</small> {l.remarks}</div>)}</div>}
      </div>}
      <Form form={form} layout="vertical">
        {deciding?.act === "approve" ? <>
          <Alert type="info" showIcon style={{ margin: "12px 0" }} message="Correct the name, unit, category or HSN if needed. If it already exists in the master, reject and say which item to use." />
          <Form.Item name="name" label="Item name" rules={[{ required: true, message: "Required" }]}><Input maxLength={200} /></Form.Item>
          <Space.Compact block>
            <Form.Item name="categoryId" label="Category" style={{ width: "50%" }}><Select allowClear options={(meta?.categories ?? []).map((c: any) => ({ value: c.value, label: c.label }))} /></Form.Item>
            <Form.Item name="baseUomId" label="Unit" style={{ width: "50%" }} rules={[{ required: true, message: "Choose" }]}><Select showSearch optionFilterProp="label" options={meta?.uoms ?? []} /></Form.Item>
          </Space.Compact>
          <Space.Compact block>
            <Form.Item name="hsn" label="HSN" style={{ width: "50%" }} rules={[{ pattern: /^\s*(\d\s*){4,8}$/, message: "4–8 digits" }]}><Input inputMode="numeric" maxLength={10} /></Form.Item>
            <Form.Item name="code" label="Code" style={{ width: "50%" }} extra="Blank = next code of the category"><Input maxLength={30} placeholder="Auto" /></Form.Item>
          </Space.Compact>
        </> : <Form.Item name="note" label="Reason (the requester sees it)" rules={[{ required: true, message: "Write why" }]}>
          <Input.TextArea rows={3} maxLength={300} placeholder="e.g. Already in the master as ISA 50X50X6 — use that" /></Form.Item>}
      </Form>
    </Modal>
  </Card>;
}

export default function ItemMaster() {
  const { message } = App.useApp(), qc = useQueryClient();
  const [status, setStatus] = useState("active"), [cat, setCat] = useState<string>(), [uom, setUom] = useState<string>(), [hsn, setHsn] = useState<string>(), [text, setText] = useState("");
  const [adding, setAdding] = useState(false), [open, setOpen] = useState<string>(), [editing, setEditing] = useState<any>();
  const [params] = useSearchParams(), showReq = params.get("tab") === "requests" || !!params.get("id");
  const qs = new URLSearchParams({ status, ...(cat ? { category: cat } : {}), ...(uom ? { uom } : {}), ...(hsn ? { hsn } : {}), ...(text.trim() ? { search: text.trim() } : {}) }).toString();
  const r = useQuery({ queryKey: ["item-master-list", qs], queryFn: () => api<any>(`${A}?${qs}`), placeholderData: (p) => p });
  const meta = r.data, perms = meta?.permissions ?? {};
  const catName = meta?.categories?.find((c: any) => c.value === cat)?.label, uomName = meta?.uoms?.find((u: any) => u.value === uom)?.code;
  const active = [
    ...(status !== "active" ? [{ key: "s", label: `Status: ${status === "all" ? "All" : "Inactive"}`, clear: () => setStatus("active") }] : []),
    ...(cat ? [{ key: "c", label: `Category: ${catName ?? "…"}`, clear: () => setCat(undefined) }] : []),
    ...(uom ? [{ key: "u", label: `Unit: ${uomName ?? "…"}`, clear: () => setUom(undefined) }] : []),
    ...(hsn ? [{ key: "h", label: `HSN: ${hsn === "missing" ? "Missing" : "Filled"}`, clear: () => setHsn(undefined) }] : []),
    ...(text.trim() ? [{ key: "t", label: `Search: ${text.trim()}`, clear: () => setText("") }] : []),
  ];
  const clearAll = () => { setStatus("active"); setCat(undefined); setUom(undefined); setHsn(undefined); setText(""); };
  const refresh = () => { qc.invalidateQueries({ queryKey: ["item-master-list"] }); qc.invalidateQueries({ queryKey: ["items"] }); };
  // bulk on ticked rows — only what this role may do; the server checks each row again
  const patch = (x: any, body: any) => api(`${A}/${x.id}`, { method: "PATCH", body: { ...body, expectedVersion: x.version } });
  const bulk: BulkAction<any>[] = [
    ...(perms.edit ? [
      { key: "cat", label: "Set category", icon: <EditOutlined />, run: (x: any, v: any) => patch(x, { categoryId: v.categoryId }),
        form: <Form.Item name="categoryId" label="Category" rules={[{ required: true, message: "Choose" }]}><Select showSearch optionFilterProp="label" options={(meta?.categories ?? []).map((c: any) => ({ value: c.value, label: c.label }))} /></Form.Item> },
      { key: "uom", label: "Set unit", run: (x: any, v: any) => patch(x, { baseUomId: v.baseUomId }),
        form: <Form.Item name="baseUomId" label="Unit" extra="Items already used keep their unit" rules={[{ required: true, message: "Choose" }]}><Select showSearch optionFilterProp="label" options={meta?.uoms ?? []} /></Form.Item> },
      { key: "hsn", label: "Set HSN", run: (x: any, v: any) => patch(x, { hsn: v.hsn }),
        form: <Form.Item name="hsn" label="HSN" rules={[{ required: true, pattern: /^\s*(\d\s*){4,8}$/, message: "4–8 digits" }]}><Input inputMode="numeric" maxLength={10} /></Form.Item> },
    ] : []),
    ...(perms.deactivate ? [
      { key: "off", label: "Deactivate", icon: <StopOutlined />, danger: true, when: (x: any) => x.active,
        run: (x: any, v: any) => api(`${A}/${x.id}/deactivate`, { method: "POST", body: { reason: v.reason, expectedVersion: x.version } }),
        form: <Form.Item name="reason" label="Reason" rules={[{ required: true, message: "Write why" }]}><Input.TextArea rows={2} maxLength={300} /></Form.Item> },
      { key: "on", label: "Reactivate", icon: <UndoOutlined />, when: (x: any) => !x.active,
        run: (x: any) => api(`${A}/${x.id}/reactivate`, { method: "POST", body: { expectedVersion: x.version } }) },
    ] : []),
    ...(perms.delete ? [{ key: "del", label: "Delete", icon: <DeleteOutlined />, danger: true, confirm: "Delete the selected items for good? Items already used are kept.",
      run: (x: any) => api(`${A}/${x.id}`, { method: "DELETE" }) }] : []),
  ];
  return <Space direction="vertical" className="full-width">
    <PageHeader title="Item master" sub="Every material, tool and consumable the company buys or stocks — one code, one unit, one category"
      crumbs={[{ label: "Procurement & Stores", to: "/procurement" }, { label: "Item master" }]}
      actions={<Space wrap>
        {perms.create && <ImportButton kind="items" label="Import" onDone={refresh} />}
        <Button icon={<DownloadOutlined />} onClick={() => downloadCsv(`${A}?${qs}&export=csv`, "item-master.csv").catch((e) => message.error(errorText(e)))}>Export</Button>
        {perms.create && <Button type="primary" icon={<PlusOutlined />} onClick={() => setAdding(true)}>Add item</Button>}
      </Space>} />
    <RegisterOverview loading={!meta} metrics={[
      { label: "Active items", value: meta?.counts.active ?? 0, hint: "offered in requests & POs", tone: "blue", onClick: () => setStatus("active") },
      ...(meta?.categories ?? []).slice(0, 4).map((c: any) => ({ label: c.label, value: c.count, hint: "active items", tone: c.label === "Civil" ? "amber" as const : "green" as const, onClick: () => setCat(c.value) })),
      { label: "HSN missing", value: meta?.counts.noHsn ?? 0, hint: "needed on GST invoices", tone: meta?.counts.noHsn ? "amber" as const : "slate" as const, onClick: () => { setStatus("active"); setHsn("missing"); } },
      { label: "Inactive", value: meta?.counts.inactive ?? 0, hint: "kept for old records", tone: "slate", onClick: () => setStatus("inactive") },
      ...(meta?.counts.requests ? [{ label: "New item requests", value: meta.counts.requests, hint: "waiting for approval", tone: "amber" as const }] : []),
    ]} />
    {(showReq || (meta?.counts?.requests ?? 0) > 0) && <ItemRequests meta={meta} onChanged={refresh} />}
    <Card className="card register-card">
      <RegisterToolbar title="Items" count={meta?.items.length ?? 0} text={text} onSearch={setText} onRefresh={() => r.refetch()} loading={r.isFetching}>
        <div className="filter-bar">
          <div className="filter-field"><label>Status</label>
            <Radio.Group size="small" value={status} onChange={(e) => setStatus(e.target.value)} optionType="button" buttonStyle="solid"
              options={[{ value: "active", label: "Active" }, { value: "inactive", label: "Inactive" }, { value: "all", label: "All" }]} /></div>
          <div className="filter-field"><label>Category</label>
            <Select size="small" allowClear placeholder="All categories" style={{ width: 170 }} value={cat} onChange={setCat}
              options={(meta?.categories ?? []).map((c: any) => ({ value: c.value, label: `${c.label} · ${c.count}` }))} /></div>
          <div className="filter-field"><label>Unit</label>
            <Select size="small" allowClear showSearch optionFilterProp="label" placeholder="All units" style={{ width: 170 }} value={uom} onChange={setUom} options={meta?.uoms ?? []} /></div>
          <div className="filter-field"><label>HSN</label>
            <Select size="small" allowClear placeholder="Any" style={{ width: 130 }} value={hsn} onChange={setHsn}
              options={[{ value: "missing", label: "Missing" }, { value: "present", label: "Filled" }]} /></div>
          {active.length > 0 && <div className="filter-chips">
            {active.map((f) => <Tag key={f.key} closable onClose={(e) => { e.preventDefault(); f.clear(); }}>{f.label}</Tag>)}
            <Button size="small" type="link" onClick={clearAll}>Clear all</Button></div>}
        </div>
      </RegisterToolbar>
      <Table rowKey="id" size="middle" bulk={bulk} onBulkDone={refresh} loading={r.isLoading} dataSource={meta?.items ?? []} pagination={{ defaultPageSize: 50, showSizeChanger: true, hideOnSinglePage: true }}
        onRow={(x) => ({ onClick: () => setOpen(x.id), style: { cursor: "pointer" } })} scroll={{ x: 760 }}
        locale={{ emptyText: <Empty description={perms.create ? "No items — add one or import the Excel" : "No items match"} /> }}
        columns={[
          { title: "Code", dataIndex: "code", width: 120, sorter: (a: any, b: any) => a.code.localeCompare(b.code) },
          { title: "Item", dataIndex: "name", sorter: (a: any, b: any) => a.name.localeCompare(b.name), render: (v: string, x: any) => <span>{v}{!x.active && <Tag className="ml-8">Inactive</Tag>}</span> },
          { title: "Category", dataIndex: "category", width: 130, render: (v: string) => v ? <Tag color={CAT_COLOR[v]}>{v}</Tag> : "—" },
          { title: "Unit", dataIndex: "uom", width: 80 },
          { title: "HSN", dataIndex: "hsn", width: 110, render: (v: string) => v || <span className="text-danger">—</span> },
          ...(perms.edit ? [{ title: "", width: 90, fixed: "right" as const, render: (_: any, x: any) => <Button size="small" icon={<EditOutlined />} aria-label={`Edit ${x.code}`} onClick={(e) => { e.stopPropagation(); setEditing(x); }}>Edit</Button> }] : []),
        ]} />
    </Card>
    <ItemForm open={!!editing} item={editing} meta={meta} onClose={() => setEditing(undefined)} onSaved={(x) => { setEditing(undefined); message.success(`${x.code} saved`); refresh(); }} />
    <ItemForm open={adding} meta={meta} onClose={() => setAdding(false)} onSaved={(x) => { setAdding(false); message.success(`${x.code} added`); refresh(); }} />
    <ItemDetail id={open} perms={perms} meta={meta} onClose={() => setOpen(undefined)} onChanged={refresh} />
  </Space>;
}
