/** AUTO-03 document capture: read a challan / invoice / receipt / e-way bill / weighbridge slip, then a person confirms every required value. */
import { useEffect, useState } from "react";
import { Alert, App, Button, Drawer, Empty, Input, Select, Space, Tag, Tooltip, Typography } from "antd";
import { Table } from "./DataTable";
import { ScanOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorText } from "../lib/api";

const LABEL: Record<string, string> = { supplier: "Supplier", gstin: "GSTIN", documentNo: "Document no.", documentDate: "Document date", vehicleNo: "Vehicle no.", ewayBillNo: "E-way bill no.",
  taxAmount: "Tax amount", totalAmount: "Total amount", grossWeight: "Gross weight", tareWeight: "Tare weight", netWeight: "Net weight" };
const FIELDS = ["supplier", "documentNo", "documentDate", "gstin", "vehicleNo", "ewayBillNo", "taxAmount", "totalAmount", "netWeight"];
const conf = (c?: number) => c == null ? <Tag>not found</Tag> : <Tag color={c >= 0.85 ? "green" : c >= 0.7 ? "gold" : "red"}>{Math.round(c * 100)}%</Tag>;

export default function DocumentCapture({ file, open, onClose }: { file?: { id: string; filename: string }; open: boolean; onClose: () => void }) {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const [docType, setDocType] = useState("challan"), [busy, setBusy] = useState(false), [error, setError] = useState(""), [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const hist = useQuery({ queryKey: ["extractions", file?.id], enabled: open && !!file, queryFn: () => api<any>(`/document-extractions?file=${file!.id}`) });
  const latest = hist.data?.items?.[0];
  const x = useQuery({ queryKey: ["extraction", latest?.id], enabled: !!latest, queryFn: () => api<any>(`/document-extractions/${latest.id}`) });
  const items = useQuery({ queryKey: ["items"], enabled: open, queryFn: () => api<any[]>("/items") });
  const [vals, setVals] = useState<Record<string, string>>({});
  const [lines, setLines] = useState<any[]>([]);
  const d = x.data;
  useEffect(() => {
    if (!d) return;
    const h = Object.fromEntries((d.header ?? []).map((c: any) => [c.field, c.value ?? ""]));
    setVals(d.final ? { ...d.final, supplier: d.final.supplierId } : h);
    setLines((d.final?.lines ?? d.lines ?? []).map((l: any) => ({ lineNo: l.lineNo, itemId: l.itemId ?? undefined, qty: l.qty ?? "", uom: l.uom ?? "", rate: l.rate ?? "", src: d.lines?.find((s: any) => s.lineNo === l.lineNo) })));
    setDocType(d.docType); setFieldErrors({});
  }, [d]);
  const read = async () => {
    setBusy(true); setError("");
    try { await api("/document-extractions", { method: "POST", body: { fileId: file!.id, docType } }); await qc.invalidateQueries({ queryKey: ["extractions", file!.id] }); }
    catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };
  const confirm = async () => {
    setBusy(true); setError(""); setFieldErrors({});
    const body: any = { expectedVersion: d.version, lines: lines.filter(l => l.itemId || l.qty).map(l => ({ lineNo: l.lineNo ?? null, itemId: l.itemId ?? null, qty: String(l.qty ?? ""), ...(l.uom ? { uom: l.uom } : {}), ...(l.rate ? { rate: String(l.rate) } : {}) })) };
    FIELDS.filter(f => f !== "supplier").forEach(f => { if (vals[f]) body[f] = String(vals[f]); });
    if (vals.supplier) body.supplierId = vals.supplier;
    try { await api(`/document-extractions/${d.id}/review`, { method: "POST", body }); message.success("Reviewed values saved with the original scan"); qc.invalidateQueries({ queryKey: ["extraction", d.id] }); qc.invalidateQueries({ queryKey: ["extractions", file!.id] }); }
    catch (e: any) { setError(errorText(e)); setFieldErrors(e?.fieldErrors ?? {}); } finally { setBusy(false); }
  };
  const types = hist.data?.docTypes ?? [];
  const required: string[] = d?.requiredReview ?? [];
  const head: Record<string, any> = Object.fromEntries((d?.header ?? []).map((c: any) => [c.field, c]));
  const reviewed = d?.status === "reviewed";
  const itemOpts = (items.data ?? []).filter((i: any) => i.is_active).map((i: any) => ({ value: i.id, label: `${i.code} — ${i.name}` }));
  const err = (k: string) => fieldErrors[k]?.join("; ");
  return <Drawer open={open} onClose={onClose} width={Math.min(980, window.innerWidth)} title={<Space><ScanOutlined />Read document · {file?.filename}</Space>}>
    {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
    <Space wrap style={{ marginBottom: 12 }}>
      <Select aria-label="Document type" value={docType} onChange={setDocType} style={{ width: 220 }} options={types.map((t: any) => ({ value: t.value, label: t.label }))} />
      <Button type={latest ? "default" : "primary"} icon={<ScanOutlined />} loading={busy && !d} onClick={read}>{latest ? "Read again (new revision)" : "Read document"}</Button>
      {latest && <Typography.Text type="secondary">Revision {latest.revision} · {latest.engine} · {latest.status === "reviewed" ? `reviewed by ${latest.reviewedBy}` : "awaiting review"}</Typography.Text>}
    </Space>
    <Typography.Paragraph type="secondary">Values are read locally from the scan; nothing is posted. Confirm supplier, document number, tax and quantities yourself — the original file and what was read are kept with your corrections.</Typography.Paragraph>
    {!latest ? <Empty description="Not read yet" /> : !d ? null : <>
      {(d.warnings ?? []).map((w: string) => <Alert key={w} type="warning" showIcon message={w} style={{ marginBottom: 8 }} />)}
      <Table size="small" rowKey="f" pagination={false} style={{ marginBottom: 16 }} dataSource={FIELDS.filter(f => head[f] || required.includes(f) || (f === "supplier" && required.includes("supplier"))).map(f => ({ f }))} columns={[
        { title: "Field", width: 150, render: (_: any, r: any) => <span>{LABEL[r.f]}{required.includes(r.f) && <Tag color="blue" style={{ marginInlineStart: 6 }}>confirm</Tag>}</span> },
        { title: "Value", render: (_: any, r: any) => r.f === "supplier"
          ? <Select aria-label="Supplier" status={err("supplierId") ? "error" : undefined} disabled={reviewed} allowClear showSearch optionFilterProp="label" style={{ width: "100%" }} placeholder={head.supplier?.ambiguous ? "Several suppliers match — pick one" : "Pick the supplier"}
              value={vals.supplier || undefined} onChange={v => setVals(s => ({ ...s, supplier: v }))} options={(head.supplier?.matches ?? []).map((m: any) => ({ value: m.id, label: m.label }))} />
          : <Input aria-label={LABEL[r.f]} status={err(r.f) ? "error" : undefined} disabled={reviewed} value={vals[r.f] ?? ""} onChange={e => setVals(s => ({ ...s, [r.f]: e.target.value }))} /> },
        { title: "Read", width: 90, render: (_: any, r: any) => conf(head[r.f]?.confidence) },
        { title: "Source", width: 220, render: (_: any, r: any) => head[r.f] ? <Tooltip title={head[r.f].sourceText}><span className="muted">page {head[r.f].page} · “{String(head[r.f].sourceText).slice(0, 28)}…”</span></Tooltip> : "—" },
      ]} />
      <Typography.Title level={5}>Lines {err("lines") && <Typography.Text type="danger" style={{ fontSize: 13 }}> · {err("lines")}</Typography.Text>}</Typography.Title>
      <Table size="small" rowKey={(l: any) => String(l.lineNo ?? l.key)} pagination={false} dataSource={lines.map((l, i) => ({ ...l, key: i }))} scroll={{ x: 760 }} locale={{ emptyText: "No catalogue items recognised" }} columns={[
        { title: "Item", render: (_: any, l: any) => <Select aria-label="Item" disabled={reviewed} status={err(`lines[${l.key}].itemId`) ? "error" : undefined} showSearch optionFilterProp="label" style={{ width: 280 }}
            placeholder={l.src?.ambiguous ? "Several items match — pick one" : "Pick item"} value={l.itemId} onChange={v => setLines(ls => ls.map((x, i) => i === l.key ? { ...x, itemId: v } : x))}
            options={l.src?.matches?.length ? [{ label: "Matches", options: l.src.matches.map((m: any) => ({ value: m.id, label: m.label })) }, { label: "All items", options: itemOpts.filter((o: any) => !l.src.matches.some((m: any) => m.id === o.value)) }] as any : itemOpts} /> },
        { title: "Qty", width: 110, render: (_: any, l: any) => <Input aria-label="Quantity" disabled={reviewed} status={err(`lines[${l.key}].qty`) ? "error" : undefined} value={l.qty} onChange={e => setLines(ls => ls.map((x, i) => i === l.key ? { ...x, qty: e.target.value } : x))} /> },
        { title: "UOM", width: 80, dataIndex: "uom" },
        { title: "Rate", width: 110, render: (_: any, l: any) => <Input aria-label="Rate" disabled={reviewed} value={l.rate} onChange={e => setLines(ls => ls.map((x, i) => i === l.key ? { ...x, rate: e.target.value } : x))} /> },
        { title: "Read", width: 80, render: (_: any, l: any) => conf(l.src?.confidence) },
        { title: "Source", render: (_: any, l: any) => l.src ? <Tooltip title={l.src.sourceText}><span className="muted">p{l.src.page} · {String(l.src.sourceText).slice(0, 30)}…</span></Tooltip> : <span className="muted">added</span> },
      ]} />
      {!reviewed && <Space style={{ marginTop: 12 }}><Button onClick={() => setLines(ls => [...ls, { lineNo: null, itemId: undefined, qty: "", uom: "", rate: "" }])}>Add line</Button>
        <Button type="primary" loading={busy} onClick={confirm}>Confirm reviewed values</Button></Space>}
      {reviewed && <Alert style={{ marginTop: 12 }} type="success" showIcon message={`Reviewed by ${d.reviewedBy} · ${d.corrections} correction${d.corrections === 1 ? "" : "s"} to what was read`}
        description={d.correctionList?.length ? d.correctionList.map((c: any) => `${c.field}: ${c.extracted ?? "—"} → ${typeof c.final === "object" ? JSON.stringify(c.final) : c.final}`).join(" · ") : "No corrections"} />}
    </>}
  </Drawer>;
}
