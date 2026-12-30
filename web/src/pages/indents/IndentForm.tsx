import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, App, Button, Card, Col, DatePicker, Empty, Form, Input, InputNumber, Row, Select, Tag } from "antd";
import { Table } from "../../components/DataTable";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText, newKey } from "../../lib/api";
import { useCtx } from "../../lib/context";
import PageHeader from "../../components/PageHeader";

type Row = { mrLineId: string; mrId: string; documentNo: string; lineNo: number; item: { id: string; code: string; name: string };
  uom: string; wbs: string; site: string; siteId: string; needBy: string; approved: string; indented: string; open: string; spec?: string; usage?: string };

/** PR-02 buyer queue: pick approved demand lines, adjust quantities, preview consolidated indent lines. */
export default function IndentForm() {
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const { project } = useCtx();
  const [form] = Form.useForm();
  const key = useRef(newKey());
  const [qty, setQty] = useState<Record<string, number>>({});
  const [picked, setPicked] = useState<string[]>([]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const existing = useQuery({ queryKey: ["indent", id], enabled: !!id, queryFn: () => api<any>(`/indents/${id}`) });
  const projectId = id ? existing.data?.project.id : project?.id;
  const demand = useQuery({ queryKey: ["indent-demand", projectId], enabled: !!projectId, queryFn: () => api<{ items: Row[] }>(`/projects/${projectId}/indent-demand`) });
  const sites = useQuery({ queryKey: ["sites", projectId], enabled: !!projectId, queryFn: () => api<any>(`/sites?project=${projectId}`) });
  const siteList: any[] = Array.isArray(sites.data) ? sites.data : sites.data?.items ?? [];

  // When editing, quantities already held by this indent are available again (they are released on save).
  const rows: Row[] = useMemo(() => {
    const base = new Map((demand.data?.items ?? []).map((r) => [r.mrLineId, { ...r }]));
    for (const ln of existing.data?.lines ?? []) for (const a of ln.allocations) {
      const cur = base.get(a.mrLineId);
      if (cur) cur.open = String(Number(cur.open) + Number(a.qty));
      else base.set(a.mrLineId, { mrLineId: a.mrLineId, mrId: a.mrId, documentNo: a.documentNo, lineNo: a.mrLineNo, item: ln.item, uom: ln.uom,
        wbs: a.wbs, site: a.site, siteId: "", needBy: a.needBy, approved: a.requestApproved, indented: a.requestIndented, open: a.qty });
    }
    return [...base.values()];
  }, [demand.data, existing.data]);

  useEffect(() => {
    const d = existing.data;
    if (!d) return;
    form.setFieldsValue({ siteId: d.site?.id, requiredBy: dayjs(d.requiredBy), budgetCode: d.budgetCode, notes: d.notes });
    const q: Record<string, number> = {};
    d.lines.forEach((ln: any) => ln.allocations.forEach((a: any) => { q[a.mrLineId] = Number(a.qty); }));
    setQty(q); setPicked(Object.keys(q));
  }, [existing.data]);

  useEffect(() => { // default "required by" = earliest need-by among picked lines
    if (id || !picked.length) return;
    const earliest = rows.filter((r) => picked.includes(r.mrLineId)).map((r) => r.needBy).sort()[0];
    if (earliest && !form.getFieldValue("requiredBy")) form.setFieldValue("requiredBy", dayjs(earliest));
  }, [picked]);

  const preview = useMemo(() => {
    const g = new Map<string, { item: Row["item"]; uom: string; spec: string; qty: number; from: string[] }>();
    rows.filter((r) => picked.includes(r.mrLineId)).forEach((r) => {
      const k = `${r.item.id}|${r.uom}|${r.spec ?? ""}`; // different sizes / grades stay separate lines
      const cur = g.get(k) ?? { item: r.item, uom: r.uom, spec: r.spec ?? "", qty: 0, from: [] };
      cur.qty += qty[r.mrLineId] ?? 0; cur.from.push(r.documentNo); g.set(k, cur);
    });
    return [...g.values()];
  }, [rows, picked, qty]);

  const save = async (v: any) => {
    const allocations = rows.filter((r) => picked.includes(r.mrLineId)).map((r) => ({ mrLineId: r.mrLineId, qty: Number(qty[r.mrLineId] ?? 0).toFixed(3) }));
    if (!allocations.length) { setErr("Select at least one request line"); return; }
    setBusy(true); setErr("");
    const body = { siteId: v.siteId ?? null, requiredBy: v.requiredBy.format("YYYY-MM-DD"), budgetCode: v.budgetCode || "", notes: v.notes || "", allocations };
    try {
      const r = id ? await api<any>(`/indents/${id}`, { method: "PATCH", body: { ...body, expectedVersion: existing.data.version } })
        : await api<any>(`/projects/${projectId}/indents`, { method: "POST", body, idempotencyKey: key.current });
      message.success(id ? "Indent updated" : "Indent saved as draft");
      qc.invalidateQueries({ queryKey: ["indents"] }); qc.invalidateQueries({ queryKey: ["indent-demand"] }); qc.invalidateQueries({ queryKey: ["indent", r.id] });
      nav(`/procurement/indents/${r.id}`);
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader title={id ? `Edit ${existing.data?.documentNo || "indent"}` : "New indent"}
        sub={project && !id ? `${project.code} · ${project.name} — pick approved demand to source` : undefined}
        crumbs={[{ label: "Procurement" }, { label: "Indents", to: "/procurement/indents" }, { label: id ? "Edit" : "New" }]} />
      {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 16 }} />}
      <Card className="card" title="Approved demand open to indent" style={{ marginBottom: 16 }}
        extra={<span className="muted">{picked.length} selected</span>}>
        <Table<Row> rowKey="mrLineId" size="middle" loading={demand.isLoading} dataSource={rows} pagination={false} scroll={{ x: 980 }}
          locale={{ emptyText: <Empty description="No approved demand is waiting — material requests appear here after the project manager approves them" /> }}
          rowSelection={{ selectedRowKeys: picked, onChange: (k) => {
            const ks = k as string[];
            setQty((q) => { const n = { ...q }; ks.forEach((x) => { if (n[x] === undefined) n[x] = Number(rows.find((r) => r.mrLineId === x)?.open ?? 0); }); return n; });
            setPicked(ks);
          } }}
          columns={[
            { title: "Item", render: (_, r) => <div className="vd-name"><b>{r.item.name}</b><small>{r.item.code}{r.spec ? ` · ${r.spec}` : ""}</small></div> },
            { title: "Request", render: (_, r) => <div className="vd-name"><a onClick={() => nav(`/procurement/material-requests/${r.mrId}`)}>{r.documentNo}</a><small>line {r.lineNo}{r.wbs ? ` · ${r.wbs}` : ""}</small></div> },
            { title: "Site", dataIndex: "site", width: 150 },
            { title: "Need by", dataIndex: "needBy", width: 110, render: (v) => <span className={dayjs(v).isBefore(dayjs(), "day") ? "late" : ""}>{dayjs(v).format("DD MMM")}</span> },
            { title: "Approved", dataIndex: "approved", width: 100, align: "right", render: (v, r) => `${Number(v)} ${r.uom}` },
            { title: "Open", dataIndex: "open", width: 90, align: "right", render: (v) => <b>{Number(v)}</b> },
            { title: "Indent qty", width: 150, render: (_, r) => (
              <InputNumber size="small" min={0.001} max={Number(r.open)} step={1} disabled={!picked.includes(r.mrLineId)} style={{ width: "100%" }}
                value={picked.includes(r.mrLineId) ? qty[r.mrLineId] : undefined} addonAfter={r.uom}
                onChange={(v) => setQty((q) => ({ ...q, [r.mrLineId]: Number(v ?? 0) }))} />) },
          ]} />
      </Card>

      <Row gutter={16}>
        <Col xs={24} lg={14}>
          <Card className="card" title="Indent lines (grouped by item)" style={{ marginBottom: 16 }}>
            {preview.length === 0 ? <Empty description="Select demand lines above" /> : (
              <Table rowKey={(r) => r.item.id + r.uom} size="small" pagination={false} dataSource={preview} columns={[
                { title: "#", width: 40, render: (_, __, i) => i + 1 },
                { title: "Item", render: (_, r) => <>{r.item.name}{r.spec && <div className="text-muted" style={{ fontSize: 12 }}>{r.spec}</div>}</> },
                { title: "Consolidated qty", align: "right", render: (_, r) => <b>{Number(r.qty.toFixed(3))} {r.uom}</b> },
                { title: "From", render: (_, r) => r.from.map((d) => <Tag key={d}>{d}</Tag>) },
              ]} />)}
          </Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card className="card" title="Delivery & budget">
            <Form form={form} layout="vertical" onFinish={save} requiredMark="optional">
              <Form.Item name="siteId" label="Deliver to site"><Select allowClear placeholder="Project store / main site" options={siteList.map((s: any) => ({ value: s.id, label: s.name }))} /></Form.Item>
              <Form.Item name="requiredBy" label="Required by" rules={[{ required: true, message: "Select a date" }]}><DatePicker format="DD MMM YYYY" style={{ width: "100%" }} /></Form.Item>
              <Form.Item name="budgetCode" label="Budget / cost code"><Input placeholder="e.g. SKY-FDN-PILECAP" /></Form.Item>
              <Form.Item name="notes" label="Notes for the approver"><Input.TextArea rows={2} /></Form.Item>
              <div className="form-actions">
                <Button onClick={() => nav(-1)}>Cancel</Button>
                <Button type="primary" htmlType="submit" loading={busy} disabled={!picked.length}>{id ? "Save changes" : "Save draft"}</Button>
              </div>
            </Form>
          </Card>
        </Col>
      </Row>
    </>
  );
}
