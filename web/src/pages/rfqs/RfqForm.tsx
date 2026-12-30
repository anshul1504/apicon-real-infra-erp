import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, App, Button, Card, Checkbox, Col, DatePicker, Empty, Form, Input, InputNumber, Row, Tag } from "antd";
import { Table } from "../../components/DataTable";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { PlusOutlined, SearchOutlined } from "@ant-design/icons";
import QuickVendor from "../../components/QuickVendor";
import dayjs from "dayjs";
import { api, errorText, newKey } from "../../lib/api";
import { useCtx } from "../../lib/context";
import PageHeader from "../../components/PageHeader";

type Src = { indentLineId: string; indentId: string; indentNo: string; item: { id: string; code: string; name: string; categoryId: string }; uom: string; toSource: string; requiredBy: string; spec?: string };
type Ven = { id: string; name: string; type: string; city: string; categoryIds: string[] };

/** PR-03: pick approved indent balance + award-eligible vendors, set specs and deadline. */
export default function RfqForm() {
  const nav = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const { project } = useCtx();
  const [form] = Form.useForm();
  const key = useRef(newKey());
  const [picked, setPicked] = useState<string[]>([]);
  const [qty, setQty] = useState<Record<string, number>>({});
  const [spec, setSpec] = useState<Record<string, string>>({});
  const [vendors, setVendors] = useState<string[]>([]);
  const [err, setErr] = useState("");
  const [vq, setVq] = useState("");
  const [addV, setAddV] = useState(false);
  const [extra, setExtra] = useState<Ven[]>([]);
  const [params] = useSearchParams();
  const fromIndent = params.get("indent");
  const [busy, setBusy] = useState(false);
  const [allLines, setAllLines] = useState(false);
  const [allVen, setAllVen] = useState(false);
  const opened = useRef(false);
  const [assign, setAssign] = useState<Record<string, string[]>>({});  // vendorId → indent line ids it quotes
  const src = useQuery({ queryKey: ["rfq-sources", project?.id], enabled: !!project, queryFn: () => api<{ lines: Src[]; vendors: Ven[] }>(`/projects/${project!.id}/rfq-sources`) });
  const allSrc = src.data?.lines ?? [];
  const lines = fromIndent && !allLines ? allSrc.filter((l) => l.indentId === fromIndent) : allSrc;  // from an MR: only its items
  useEffect(() => {  // opened from an indent: its open lines are picked with their full balance
    if (!fromIndent || !lines.length || opened.current) return;
    opened.current = true;  // only once: after a send the buyer picks the next items himself
    const ls = lines.filter((l) => l.indentId === fromIndent);
    setQty(Object.fromEntries(ls.map((l) => [l.indentLineId, Number(l.toSource)])));
    if (ls[0]) form.setFieldsValue({ title: form.getFieldValue("title") || `${ls[0].indentNo} · ${ls.map((l) => l.item.name).slice(0, 2).join(", ")}`.slice(0, 120) });
  }, [fromIndent, lines]); // eslint-disable-line react-hooks/exhaustive-deps
  const cats = useMemo(() => new Set(lines.filter((l) => picked.includes(l.indentLineId)).map((l) => l.item.categoryId)), [lines, picked]);
  const vall = useMemo(() => [...extra, ...(src.data?.vendors ?? []).filter((v) => !extra.some((x) => x.id === v.id))].sort((a, b) =>
    Number(vendors.includes(b.id)) - Number(vendors.includes(a.id)) ||
    Number(b.categoryIds.some((c) => cats.has(c))) - Number(a.categoryIds.some((c) => cats.has(c))) || a.name.localeCompare(b.name)), [src.data, cats, extra]); // eslint-disable-line react-hooks/exhaustive-deps
  const vlist = useMemo(() => { const t = vq.trim().toLowerCase(); const base = !allVen && cats.size && !t ? vall.filter((v) => vendors.includes(v.id) || v.categoryIds.some((c) => cats.has(c))) : vall; return t ? base.filter((v) => `${v.name} ${v.city} ${v.type}`.toLowerCase().includes(t)) : base; }, [vall, vq, allVen, cats, vendors]);
  const matched = vall.filter((v) => v.categoryIds.some((c) => cats.has(c))).length;

  const assigned = Object.keys(assign).length > 0;
  const doAssign = () => {
    if (!picked.length) return setErr("Select the items first");
    if (!vendors.length) return setErr("Select the vendor(s) for these items");
    setErr(""); setAssign((a) => { const n = { ...a }; vendors.forEach((vid) => { n[vid] = Array.from(new Set([...(n[vid] ?? []), ...picked])); }); return n; });
    message.success(`${picked.length} item(s) assigned to ${vendors.length} vendor(s) — pick the next items`);
    setPicked([]); setVendors([]);
  };
  const unassign = (vid: string, lid?: string) => setAssign((a) => { const n = { ...a }; n[vid] = lid ? n[vid].filter((x) => x !== lid) : []; if (!n[vid].length) delete n[vid]; return n; });
  const lineOf = (id: string) => allSrc.find((l) => l.indentLineId === id);
  const save = async (v: any, send = false) => {
    const plan = assigned ? assign : null;
    // every item of the request stays on the RFQ (items no vendor got yet can be sent to another vendor while bidding is open)
    const lineIds = plan ? Array.from(new Set([...Object.values(plan).flat(), ...picked, ...(fromIndent ? lines.map((l) => l.indentLineId) : [])])) : picked;
    const vids = plan ? Object.keys(plan) : vendors;
    if (!lineIds.length) return setErr("Select at least one item");
    if (!vids.length) return setErr("Select at least one vendor");
    if (plan && vendors.length) return setErr("You have vendors selected but not assigned — press Assign or clear them");
    setBusy(true); setErr("");
    try {
      const r = await api<any>(`/projects/${project!.id}/rfqs`, { method: "POST", idempotencyKey: key.current, body: {
        title: v.title, bidDeadline: v.bidDeadline.toISOString(), deliveryTerms: v.deliveryTerms || "", paymentTerms: v.paymentTerms || "", notes: v.notes || "",
        vendorIds: vids, ...(plan ? { vendorLines: plan } : {}),
        lines: allSrc.filter((l) => lineIds.includes(l.indentLineId)).map((l) => ({ indentLineId: l.indentLineId, qty: Number(qty[l.indentLineId] ?? l.toSource).toFixed(3), spec: spec[l.indentLineId] ?? l.spec ?? "" })) } });
      qc.invalidateQueries({ queryKey: ["rfqs"] });
      if (!send) { message.success("RFQ saved as draft — review and publish"); nav(`/procurement/rfqs/${r.id}`); return; }
      // Send: publish now (invited vendors get the quote link), stay here for the next items / vendors
      try { await api(`/rfqs/${r.id}/actions`, { method: "POST", body: { action: "publish", expectedVersion: r.version } }); }
      catch (e) { message.warning(`${r.documentNo || "RFQ"} saved but not sent: ${errorText(e)}`); }
      message.success(`RFQ sent to ${vids.length} vendor(s) for ${lineIds.length} item(s)`);
      nav(`/procurement/rfqs/${r.id}`);
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader title="New RFQ" sub={project ? `${project.code} · ${project.name}` : ""} crumbs={[{ label: "Procurement" }, { label: "RFQ & Comparison", to: "/procurement/rfqs" }, { label: "New" }]} />
      {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 16 }} />}
      <Card className="card" title={fromIndent && !allLines && lines[0] ? `1 · Items of ${lines[0].indentNo}` : "1 · Approved indent balance to source"} style={{ marginBottom: 16 }}
        extra={<span className="muted">{picked.length} selected{fromIndent && <> · <a onClick={() => setAllLines((x) => !x)}>{allLines ? "Only this MR" : "Show all MRs"}</a></>}</span>}>
        <Table<Src> rowKey="indentLineId" loading={src.isLoading} dataSource={lines} pagination={false} scroll={{ x: 900 }}
          locale={{ emptyText: <Empty description="No approved indent balance — approve an indent first" /> }}
          rowSelection={{ selectedRowKeys: picked, onChange: (k) => { const ks = k as string[]; setQty((q) => { const n = { ...q }; ks.forEach((x) => { if (n[x] === undefined) n[x] = Number(lines.find((l) => l.indentLineId === x)?.toSource ?? 0); }); return n; }); setPicked(ks); } }}
          columns={[
            { title: "Item", render: (_, l) => { const n = Object.values(assign).filter((ids) => ids.includes(l.indentLineId)).length; return <div className="vd-name"><b>{l.item.name}</b><small>{l.item.code}</small>{n > 0 && <Tag color="green" style={{ marginTop: 2 }}>{n} vendor(s) assigned</Tag>}</div>; } },
            { title: "Indent", dataIndex: "indentNo", width: 190 },
            { title: "Required by", dataIndex: "requiredBy", width: 120, render: (v) => dayjs(v).format("DD MMM") },
            { title: "To source", width: 110, align: "right", render: (_, l) => <b>{Number(l.toSource)} {l.uom}</b> },
            { title: "RFQ qty", width: 150, render: (_, l) => <InputNumber size="small" min={0.001} max={Number(l.toSource)} disabled={!picked.includes(l.indentLineId)} value={picked.includes(l.indentLineId) ? qty[l.indentLineId] : undefined} addonAfter={l.uom} onChange={(v) => setQty((q) => ({ ...q, [l.indentLineId]: Number(v ?? 0) }))} style={{ width: "100%" }} /> },
            { title: "Specification", width: 300, render: (_, l) => <Input size="small" disabled={!picked.includes(l.indentLineId)} placeholder="e.g. IS 1786 Fe500D, mill TC per lot" value={spec[l.indentLineId] ?? l.spec} onChange={(e) => setSpec((s) => ({ ...s, [l.indentLineId]: e.target.value }))} /> },
          ]} />
      </Card>
      {assigned && <Card className="card rfq-plan" title="Who quotes what" style={{ marginBottom: 16 }} extra={<span className="muted">{Object.keys(assign).length} vendor(s) · {new Set(Object.values(assign).flat()).size} item(s)</span>}>
        {Object.entries(assign).map(([vid, ids]) => { const v = vall.find((x) => x.id === vid); return <div key={vid} className="rfq-plan-row"><b>{v?.name ?? "Vendor"}</b>
          <span>{ids.map((id) => <Tag key={id} closable onClose={(e) => { e.preventDefault(); unassign(vid, id); }}>{lineOf(id)?.item.name}</Tag>)}</span>
          <Button size="small" type="link" danger onClick={() => unassign(vid)}>Remove</Button></div>; })}
        {lines.some((l) => !Object.values(assign).flat().includes(l.indentLineId)) && <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>Not assigned yet: {lines.filter((l) => !Object.values(assign).flat().includes(l.indentLineId)).map((l) => l.item.name).join(", ")}</div>}
      </Card>}
      {project && <QuickVendor open={addV} projectId={project.id} initialName={vq} onClose={() => setAddV(false)}
        onAdded={(v) => { setExtra((x) => [v, ...x]); setVendors((x) => (x.includes(v.id) ? x : [...x, v.id])); setVq(""); }} />}
      <Row gutter={16}>
        <Col xs={24} lg={13}>
          <Card className="card" title="2 · Vendors for the selected items" style={{ marginBottom: 16 }} extra={<span className="muted">{vendors.length} selected{cats.size > 0 && <> · <a onClick={() => setAllVen((x) => !x)}>{allVen ? `Matching only (${matched})` : "All vendors"}</a></>}</span>}>
            {!picked.length && <Alert type="info" showIcon style={{ marginBottom: 10 }} message="Select items first — vendors for those items show here" />}
            {picked.length > 0 && vendors.length > 0 && <Button type="primary" block style={{ marginBottom: 10 }} onClick={doAssign}>Assign {picked.length} item(s) → {vendors.length} vendor(s)</Button>}
            <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
              <Input allowClear prefix={<SearchOutlined />} placeholder="Search vendor, city" value={vq} onChange={(e) => setVq(e.target.value)} />
              <Button icon={<PlusOutlined />} onClick={() => setAddV(true)} disabled={!project}>Add vendor</Button>
            </div>
            {vlist.length === 0 ? <Empty description={vq ? <>No vendor “{vq}” — <a onClick={() => setAddV(true)}>add it</a></> : "No active vendors"} /> : (
              <div style={{ width: "100%" }}>
                <div className="rfq-vendors">
                  {vlist.map((v) => {
                    const match = v.categoryIds.some((c) => cats.has(c));
                    return (
                      <label key={v.id} className={`rfq-ven ${vendors.includes(v.id) ? "on" : ""}`}>
                        {/* own state, not Checkbox.Group: a group drops picks hidden by the search filter */}
                        <Checkbox checked={vendors.includes(v.id)} onChange={(e) => setVendors((x) => e.target.checked ? (x.includes(v.id) ? x : [...x, v.id]) : x.filter((i) => i !== v.id))} />
                        <span className="t"><b>{v.name}</b><small>{v.type} · {v.city}</small></span>
                        {match && <Tag color="green">Suggested</Tag>}
                      </label>
                    );
                  })}
                </div>
              </div>
            )}
          </Card>
        </Col>
        <Col xs={24} lg={11}>
          <Card className="card" title="3 · Terms & deadline">
            <Form form={form} layout="vertical" onFinish={save} requiredMark="optional" initialValues={{ bidDeadline: dayjs().add(3, "day").hour(17).minute(0).second(0), paymentTerms: "30 days after GRN and invoice", deliveryTerms: "Delivered to site, unloading by vendor" }}>
              <Form.Item name="title" label="RFQ title" rules={[{ required: true, message: "Give the RFQ a title" }]}><Input placeholder="e.g. TMT bars for pier P3–P4" /></Form.Item>
              <Form.Item name="bidDeadline" label="Bid deadline" rules={[{ required: true }, { validator: (_, v) => (v && v.isAfter(dayjs()) ? Promise.resolve() : Promise.reject("Deadline must be in the future")) }]}>
                <DatePicker showTime={{ format: "HH:mm" }} format="DD MMM YYYY, HH:mm" style={{ width: "100%" }} disabledDate={(d) => d.isBefore(dayjs(), "day")} />
              </Form.Item>
              <Form.Item name="deliveryTerms" label="Delivery terms"><Input /></Form.Item>
              <Form.Item name="paymentTerms" label="Payment terms"><Input /></Form.Item>
              <Form.Item name="notes" label="Instructions to vendors"><Input.TextArea rows={2} placeholder="Test certificates, packing, validity…" /></Form.Item>
              <div className="form-actions"><Button onClick={() => nav(-1)}>Cancel</Button><Button htmlType="submit" loading={busy} disabled={!picked.length || !vendors.length}>Save draft</Button>
                <Button type="primary" loading={busy} disabled={assigned ? false : (!picked.length || !vendors.length)} onClick={() => form.validateFields().then((v) => save(v, true)).catch(() => {})}>Send RFQ to vendors</Button></div>
            </Form>
          </Card>
        </Col>
      </Row>
    </>
  );
}
