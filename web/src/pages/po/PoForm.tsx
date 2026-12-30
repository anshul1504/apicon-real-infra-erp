import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, App, Button, Card, Checkbox, Col, DatePicker, Empty, Form, Input, InputNumber, Row, Select, Space, Tag } from "antd";
import { DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import dayjs, { Dayjs } from "dayjs";
import { api, errorText, newKey } from "../../lib/api";
import { useCtx } from "../../lib/context";
import PageHeader from "../../components/PageHeader";
import { inr, qn } from "./PoDocument";

type Lot = { date: Dayjs | null; qty: number | null };
type Ln = { key: string; awardLineId?: string; lineId?: string; item: { code: string; name: string }; uom: string; spec: string; rate: number; taxPct: number;
  max: number; min: number; on: boolean; qty: number | null; schedule: Lot[]; requiredBy?: string };
const INSPECTION = [{ value: "none", label: "No pre-dispatch inspection" }, { value: "apicon", label: "Apicon QA at vendor works" }, { value: "third_party", label: "Third-party inspection (RITES / client engineer)" }];

/** PR-05: approved award → vendor PO with delivery schedule, GST place of supply and contract terms. Also edits drafts and amendments. */
export default function PoForm() {
  const { id } = useParams();
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const { project } = useCtx();
  const [form] = Form.useForm();
  const key = useRef(newKey());
  const [pick, setPick] = useState<string>(sp.get("award") && sp.get("vendor") ? `${sp.get("award")}|${sp.get("vendor")}` : "");
  const [lines, setLines] = useState<Ln[]>([]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const po = useQuery({ queryKey: ["po", id], enabled: !!id, queryFn: () => api<any>(`/purchase-orders/${id}`) });
  const pid = id ? po.data?.project.id : project?.id;
  const src = useQuery({ queryKey: ["po-sources", pid], enabled: !!pid, queryFn: () => api<any>(`/projects/${pid}/po-sources`) });
  const amending = !!po.data && (po.data.status === "amending" || po.data.revisions.length > 0);

  const options = useMemo(() => (src.data?.awards ?? []).flatMap((a: any) => a.vendors.map((v: any) => ({ a, v, key: `${a.id}|${v.id}` }))), [src.data]);
  const chosen = options.find((o: any) => o.key === pick);

  useEffect(() => { // new PO: lines from the chosen award/vendor
    if (id || !chosen) return;
    setLines(chosen.v.lines.map((l: any) => ({ key: l.awardLineId, awardLineId: l.awardLineId, item: l.item, uom: l.uom, spec: l.spec, rate: Number(l.rate), taxPct: Number(l.taxPct),
      max: Number(l.open), min: 0, on: true, qty: Number(l.open), requiredBy: l.requiredBy,
      schedule: [{ date: dayjs(l.requiredBy).isAfter(dayjs()) ? dayjs(l.requiredBy) : dayjs().add(7, "day"), qty: Number(l.open) }] })));
    form.setFieldsValue({ paymentTerms: chosen.v.paymentTerms, deliveryTerms: chosen.v.deliveryTerms });
  }, [pick, src.data]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { // edit / amendment
    const d = po.data;
    if (!d) return;
    setLines(d.lines.map((l: any) => ({ key: l.id, lineId: l.id, awardLineId: l.awardLineId, item: l.item, uom: l.uom, spec: l.spec, rate: Number(l.rate), taxPct: Number(l.taxPct),
      max: Number(l.releasedQty) + Number(l.awardOpen), min: Number(l.receivedQty), on: true, qty: Number(l.qty),
      schedule: l.schedule.map((s: any) => ({ date: dayjs(s.date), qty: Number(s.qty) })) })));
    form.setFieldsValue({ issuingEntityId: d.issuingEntity?.id, siteId: d.site?.id, shipTo: d.shipTo, placeOfSupply: d.placeOfSupply, paymentTerms: d.paymentTerms, deliveryTerms: d.deliveryTerms,
      retentionPct: Number(d.retentionPct), ldClause: d.ldClause, inspection: d.inspection, testCertificate: d.testCertificate, qcRequired: d.qcRequired ?? true, labTestRequired: !!d.labTestRequired, warranty: d.warranty, notes: d.notes, amendmentReason: d.amendmentReason });
  }, [po.data]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (!id && src.data && !form.getFieldValue("placeOfSupply")) form.setFieldsValue({ placeOfSupply: src.data.defaults.placeOfSupply, issuingEntityId: src.data.defaults.issuingEntityId }); }, [src.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const upd = (k: string, patch: Partial<Ln>) => setLines((ls) => ls.map((l) => (l.key === k ? { ...l, ...patch } : l)));
  const setLot = (k: string, i: number, patch: Partial<Lot>) => setLines((ls) => ls.map((l) => (l.key === k ? { ...l, schedule: l.schedule.map((s, j) => (j === i ? { ...s, ...patch } : s)) } : l)));
  const active = lines.filter((l) => l.on && l.qty);
  const sub = active.reduce((s, l) => s + (l.qty ?? 0) * l.rate, 0);
  const tax = active.reduce((s, l) => s + (l.qty ?? 0) * l.rate * l.taxPct / 100, 0);
  const vendorState = chosen?.v.state ?? po.data?.vendorInfo.state ?? "";
  const pos = Form.useWatch("placeOfSupply", form) ?? "";
  const intra = !!vendorState && vendorState.trim().toLowerCase() === String(pos).trim().toLowerCase();
  const problems = active.flatMap((l) => {
    const sum = l.schedule.reduce((s, x) => s + (x.qty ?? 0), 0);
    const p: string[] = [];
    if ((l.qty ?? 0) > l.max + 1e-9) p.push(`${l.item.name}: max ${qn(l.max)} ${l.uom} available on the award`);
    if (Math.abs(sum - (l.qty ?? 0)) > 1e-9) p.push(`${l.item.name}: schedule totals ${qn(sum)} but line is ${qn(l.qty ?? 0)} ${l.uom}`);
    if (l.schedule.some((s) => !s.date)) p.push(`${l.item.name}: pick a date for every lot`);
    return p;
  });

  const save = async (v: any) => {
    if (!active.length) return setErr("Order at least one line");
    if (problems.length) return setErr(problems[0]);
    setBusy(true); setErr("");
    const ls = active.map((l) => ({ ...(amending ? { lineId: l.lineId } : { awardLineId: l.awardLineId }), qty: Number(l.qty).toFixed(3),
      schedule: l.schedule.map((s) => ({ date: s.date!.format("YYYY-MM-DD"), qty: Number(s.qty).toFixed(3) })) }));
    const terms = { ...(v.issuingEntityId ? { issuingEntityId: v.issuingEntityId } : {}), siteId: v.siteId ?? null, shipTo: v.shipTo, placeOfSupply: v.placeOfSupply, paymentTerms: v.paymentTerms || "", deliveryTerms: v.deliveryTerms || "",
      retentionPct: Number(v.retentionPct ?? 0).toFixed(2), ldClause: v.ldClause || "", inspection: v.inspection, testCertificate: !!v.testCertificate, qcRequired: v.qcRequired !== false, labTestRequired: !!v.labTestRequired, warranty: v.warranty || "", notes: v.notes || "" };
    try {
      if (id) {
        await api(`/purchase-orders/${id}`, { method: "PATCH", body: { expectedVersion: po.data.version, ...terms, ...(amending ? { amendmentReason: v.amendmentReason || "" } : {}), lines: ls } });
        message.success(amending ? "Amendment saved — submit it for signature" : "PO updated");
        qc.invalidateQueries({ queryKey: ["po", id] }); nav(`/procurement/purchase-orders/${id}`);
      } else {
        const [awardId, vendorId] = pick.split("|");
        const r = await api<any>(`/projects/${pid}/purchase-orders`, { method: "POST", idempotencyKey: key.current, body: { awardId, vendorId, ...terms, lines: ls } });
        message.success("PO draft created — review and submit for signature");
        qc.invalidateQueries({ queryKey: ["pos"] }); nav(`/procurement/purchase-orders/${r.id}?share=1`);
      }
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };

  const title = id ? (amending ? `Amend ${po.data?.documentNo ?? ""}` : `Edit ${po.data?.documentNo || "PO draft"}`) : "New purchase order";
  return (
    <>
      <PageHeader title={title} sub={id ? po.data?.vendor.name : project ? `${project.code} · ${project.name}` : ""}
        crumbs={[{ label: "Procurement" }, { label: "Purchase Orders", to: "/procurement/purchase-orders" }, { label: id ? (po.data?.documentNo || "Draft") : "New" }]} />
      {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 16 }} closable onClose={() => setErr("")} />}
      {!id && (
        <Card className="card" title="1 · Approved award & vendor" style={{ marginBottom: 16 }} loading={src.isLoading}>
          {options.length === 0 ? <Empty description="No approved award with open quantity — approve an award first" /> : (
            <div className="po-pick">
              {options.map((o: any) => (
                <button type="button" key={o.key} className={`po-opt ${pick === o.key ? "on" : ""}`} onClick={() => setPick(o.key)} disabled={!o.v.eligible}>
                  <b>{o.v.name}</b><small>{o.a.documentNo} · {o.a.rfq.title}</small>
                  <span>{o.v.lines.map((l: any) => `${l.item.name} ${qn(l.open)} ${l.uom} open`).join(" · ")}</span>
                  {!o.v.eligible && <Tag color="red">Not award eligible</Tag>}
                </button>))}
            </div>)}
        </Card>
      )}
      {(id || chosen) && (
        <>
          <Card className="card" title={`${id ? "" : "2 · "}Lines & delivery schedule`} style={{ marginBottom: 16 }}
            extra={!id && lines.length > 1 && <Space>
              <Checkbox checked={lines.every((l) => l.on)} indeterminate={lines.some((l) => l.on) && !lines.every((l) => l.on)}
                onChange={(e) => setLines((ls) => ls.map((l) => ({ ...l, on: e.target.checked })))}>Select all</Checkbox>
              <Tag color={lines.every((l) => l.on) ? "blue" : "gold"}>{lines.filter((l) => l.on).length} of {lines.length} items in this PO</Tag></Space>}>
            {!id && lines.length > 1 && <div className="muted" style={{ marginBottom: 8, fontSize: 12.5 }}>Untick items you don't want in this PO — they stay open on the award for a later PO.</div>}
            {lines.map((l) => {
              const sum = l.schedule.reduce((s, x) => s + (x.qty ?? 0), 0);
              return (
                <div key={l.key} className={`po-ln ${l.on ? "" : "off"}`}>
                  <div className="po-ln-h">
                    {!id && <Checkbox checked={l.on} onChange={(e) => upd(l.key, { on: e.target.checked })} />}
                    <div className="vd-name"><b>{l.item.name}</b><small>{l.item.code}{l.spec && ` · ${l.spec}`}</small></div>
                    <span className="muted">₹{l.rate.toLocaleString("en-IN")} / {l.uom} · GST {l.taxPct}%</span>
                    <InputNumber disabled={!l.on} min={Math.max(l.min, 0.001)} max={l.max} value={l.qty ?? undefined} addonAfter={l.uom} style={{ width: 170 }}
                      onChange={(v) => upd(l.key, { qty: v === null ? null : Number(v), schedule: l.schedule.length === 1 ? [{ ...l.schedule[0], qty: v === null ? null : Number(v) }] : l.schedule })} />
                    <small className="muted">of {qn(l.max)} available{l.min > 0 ? ` · ${qn(l.min)} received` : ""}</small>
                  </div>
                  {l.on && (
                    <div className="po-lots">
                      {l.schedule.map((s, i) => (
                        <Space key={i} className="po-lot">
                          <span className="lot-no">Lot {i + 1}</span>
                          <DatePicker value={s.date} format="DD MMM YYYY" disabledDate={(d) => d.isBefore(dayjs(), "day")} onChange={(d) => setLot(l.key, i, { date: d })} />
                          <InputNumber min={0.001} value={s.qty ?? undefined} addonAfter={l.uom} style={{ width: 160 }} onChange={(v) => setLot(l.key, i, { qty: v === null ? null : Number(v) })} />
                          {l.schedule.length > 1 && <Button type="text" icon={<DeleteOutlined />} onClick={() => upd(l.key, { schedule: l.schedule.filter((_, j) => j !== i) })} />}
                        </Space>))}
                      <div className="po-lot-f">
                        <Button size="small" icon={<PlusOutlined />} onClick={() => upd(l.key, { schedule: [...l.schedule, { date: (l.schedule[l.schedule.length - 1]?.date ?? dayjs()).add(7, "day"), qty: Math.max((l.qty ?? 0) - sum, 0) || null }] })}>Add lot</Button>
                        <span className={Math.abs(sum - (l.qty ?? 0)) > 1e-9 ? "bad" : "ok"}>Scheduled {qn(sum)} / {qn(l.qty ?? 0)} {l.uom}</span>
                      </div>
                    </div>)}
                </div>);
            })}
          </Card>
          <Form form={form} layout="vertical" onFinish={save} requiredMark="optional" initialValues={{ retentionPct: 5, inspection: "none", testCertificate: true, qcRequired: true, labTestRequired: false, ldClause: "0.5% of the delayed portion per week of delay, maximum 10% of order value" }}>
            <Row gutter={16}>
              <Col xs={24} lg={14}>
                <Card className="card" title={`${id ? "" : "3 · "}Delivery & terms`} style={{ marginBottom: 16 }}>
                  {amending && <Form.Item name="amendmentReason" label="Reason for amendment (audited, shown on the new revision)" rules={[{ required: true, message: "Explain the amendment" }]}><Input.TextArea rows={2} placeholder="e.g. Pier P4 redesign reduces TMT requirement; lot 2 moved to match the revised pour cycle" /></Form.Item>}
                  {(src.data?.entities ?? []).length > 1 && <Form.Item name="issuingEntityId" label="PO from company" extra="Letterhead, GSTIN and PO number series of this company">
                    <Select options={src.data.entities.map((e: any) => ({ value: e.id, label: e.gstin ? `${e.name} · ${e.gstin}` : e.name }))}
                      onChange={(v) => { const e = src.data.entities.find((x: any) => x.id === v); if (e?.state) form.setFieldsValue({ placeOfSupply: e.state }); }} /></Form.Item>}
                  <Row gutter={12}>
                    <Col xs={24} md={12}><Form.Item name="siteId" label="Deliver to site"><Select allowClear options={(src.data?.sites ?? []).map((s: any) => ({ value: s.id, label: s.name }))}
                      onChange={(v) => { const s = src.data?.sites.find((x: any) => x.id === v); if (s?.address) form.setFieldsValue({ shipTo: s.address }); else if (s) form.setFieldsValue({ shipTo: `${s.name}, ${po.data?.project.name ?? project?.name ?? ""}` }); }} /></Form.Item></Col>
                    <Col xs={24} md={12}><Form.Item name="placeOfSupply" label="Place of supply (state)" rules={[{ required: true }]} extra={vendorState ? `Vendor state: ${vendorState} → ${intra ? "CGST + SGST" : "IGST"}` : "Vendor state not on record → IGST"}><Input /></Form.Item></Col>
                  </Row>
                  <Form.Item name="shipTo" label="Ship-to address" rules={[{ required: true }]}><Input.TextArea rows={2} placeholder="Site store / casting yard address" /></Form.Item>
                  <Row gutter={12}>
                    <Col xs={24} md={12}><Form.Item name="paymentTerms" label="Payment terms"><Input /></Form.Item></Col>
                    <Col xs={24} md={12}><Form.Item name="deliveryTerms" label="Delivery terms"><Input /></Form.Item></Col>
                    <Col xs={24} md={8}><Form.Item name="retentionPct" label="Retention %"><InputNumber min={0} max={20} style={{ width: "100%" }} /></Form.Item></Col>
                    <Col xs={24} md={16}><Form.Item name="inspection" label="Inspection"><Select options={INSPECTION} /></Form.Item></Col>
                  </Row>
                  <Form.Item name="ldClause" label="Liquidated damages"><Input /></Form.Item>
                  <Form.Item name="warranty" label="Warranty / guarantee"><Input placeholder="e.g. Bearings: 5 years from commissioning" /></Form.Item>
                  <Form.Item name="testCertificate" valuePropName="checked"><Checkbox>Manufacturer's test certificate required with every lot</Checkbox></Form.Item>
                  <Form.Item name="qcRequired" valuePropName="checked" extra="Untick for items that need no quality check — material goes straight to stock when the GRN is posted."><Checkbox>QC mandatory on receipt</Checkbox></Form.Item>
                  <Form.Item name="labTestRequired" valuePropName="checked" extra="QC cannot be submitted until the third-party lab reference and test report are attached."><Checkbox>Third-party lab test mandatory</Checkbox></Form.Item>
                  <Form.Item name="notes" label="Other conditions"><Input.TextArea rows={2} /></Form.Item>
                </Card>
              </Col>
              <Col xs={24} lg={10}>
                <Card className="card po-total-card" title="Order value">
                  <dl className="po-tot">
                    <dt>Sub-total</dt><dd>{inr(sub)}</dd>
                    {intra ? <><dt>CGST</dt><dd>{inr(tax / 2)}</dd><dt>SGST</dt><dd>{inr(tax / 2)}</dd></> : <><dt>IGST</dt><dd>{inr(tax)}</dd></>}
                    <dt>Freight</dt><dd className="muted">pro-rata of award</dd>
                    <dt className="t">Before freight</dt><dd className="t">{inr(sub + tax)}</dd>
                  </dl>
                  {problems.length > 0 && <Alert type="warning" showIcon style={{ marginTop: 12 }} message={problems[0]} />}
                  <div className="form-actions"><Button onClick={() => nav(-1)}>Cancel</Button><Button type="primary" htmlType="submit" loading={busy} disabled={!active.length}>{id ? (amending ? "Save amendment" : "Save") : "Create PO draft"}</Button></div>
                </Card>
              </Col>
            </Row>
          </Form>
        </>
      )}
    </>
  );
}
