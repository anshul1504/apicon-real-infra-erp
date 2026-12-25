import { ACCEPT_DOCS } from "../../lib/documents";
/** AUTO-06 go-live data: overview of what each department has loaded + per-department Excel sheets (download → check → import). */
import { useState } from "react";
import { Alert, App, Button, Card, Col, Collapse, Empty, Modal, Progress, Row, Space, Steps, Tag, Typography, Upload } from "antd";
import { Table } from "../../components/DataTable";
import { CameraOutlined, CheckCircleFilled, CloudUploadOutlined, DownloadOutlined, FileExcelOutlined, PaperClipOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorText } from "../../lib/api";
import PageHeader from "../../components/PageHeader";

const COLOR: Record<string, string> = { valid: "green", created: "green", error: "red", failed: "red", duplicate: "default" };
const SHEET = (j: any) => String(j.filename || "").split(" · ").pop() || j.kindLabel;
const tone = (n: number) => (n >= 90 ? "#367A3F" : n >= 50 ? "#465AA3" : "#FFB539");
const DEPT_LINK: Record<string, string> = { management: "/settings/projects", hr: "/hr/employees", purchase: "/vendors/list", stores: "/settings/items", assets: "/assets/register", accounts: "/accounts/coa", labour: "/labour/master" };

async function download(dept?: string) {
  const b = await api<Blob>(`/go-live-data${dept ? `?dept=${dept}` : ""}`, { responseType: "blob" });
  const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = `BridgeLink-${dept || "all"}-data.xlsx`; a.click(); URL.revokeObjectURL(a.href);
}

/** Upload → check every sheet (nothing saved) → import valid rows. */
function ImportFlow({ open, title, onClose }: { open: boolean; title: string; onClose: () => void }) {
  const { message } = App.useApp(); const qc = useQueryClient();
  const [file, setFile] = useState<File>(), [jobs, setJobs] = useState<any[]>(), [busy, setBusy] = useState(""), [error, setError] = useState("");
  const committed = !!jobs?.length && jobs.every(j => j.status === "committed");
  const sum = (k: string) => (jobs ?? []).reduce((n, j) => n + (j[k] || 0), 0);
  const reset = () => { setFile(undefined); setJobs(undefined); setError(""); };
  const send = async (step: "check" | "commit") => {
    if (!file) return;
    setBusy(step); setError("");
    const body = new FormData(); body.append("file", file);
    if (step === "commit") body.append("jobIds", (jobs ?? []).map(j => j.id).join(","));
    try {
      const r = await api<any>(`/go-live-data/${step}`, { method: "POST", body }); setJobs(r.jobs);
      if (step === "commit") { message.success(`${r.jobs.reduce((n: number, j: any) => n + j.created, 0)} records saved`); qc.invalidateQueries({ queryKey: ["go-live-status"] }); }
    } catch (e) { setError(errorText(e)); } finally { setBusy(""); }
  };
  const close = () => { reset(); onClose(); };
  return <Modal open={open} width={980} title={title} onCancel={close} destroyOnClose
    footer={<Space>
      <Button onClick={close}>{committed ? "Close" : "Cancel"}</Button>
      {jobs && <Button onClick={reset}>{committed ? "Upload another file" : "Choose another file"}</Button>}
      {!jobs && <Button type="primary" disabled={!file} loading={busy === "check"} onClick={() => send("check")}>Check file</Button>}
      {jobs && !committed && <Button type="primary" icon={<CloudUploadOutlined />} disabled={!sum("valid")} loading={busy === "commit"} onClick={() => send("commit")}>Import {sum("valid")} valid rows</Button>}
    </Space>}>
    <Steps size="small" current={committed ? 3 : jobs ? 2 : file ? 1 : 0} items={[{ title: "Choose file" }, { title: "Check" }, { title: "Import" }, { title: "Done" }]} style={{ margin: "8px 0 16px" }} />
    {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
    {!jobs ? <Upload.Dragger accept=".xlsx" maxCount={1} fileList={file ? [{ uid: "1", name: file.name }] as any : []} beforeUpload={f => { setFile(f); return false; }} onRemove={() => setFile(undefined)}>
      <FileExcelOutlined style={{ fontSize: 30, color: "#367A3F" }} /><p>Drop the filled BridgeLink sheet (.xlsx)</p>
      <Typography.Text type="secondary">Check shows every problem row by row — nothing is saved until you import.</Typography.Text>
    </Upload.Dragger> : <>
      <Space wrap style={{ marginBottom: 12 }}>
        <Tag color="blue">{sum("total")} rows</Tag><Tag color="green">{committed ? `${sum("created")} saved` : `${sum("valid")} ready`}</Tag>
        {sum("errors") > 0 && <Tag color="red">{sum("errors")} with errors</Tag>}{sum("duplicates") > 0 && <Tag>{sum("duplicates")} already in BridgeLink</Tag>}
      </Space>
      {committed && sum("errors") > 0 && <Alert style={{ marginBottom: 12 }} type="info" showIcon message="Fix the red rows in the same file and upload again — saved rows are skipped, never duplicated." />}
      <Collapse size="small" defaultActiveKey={jobs.filter(j => j.errors).map(j => j.id)} items={jobs.map(j => ({
        key: j.id,
        label: <Space><b>{SHEET(j)}</b><span className="muted">{j.kindLabel}</span></Space>,
        extra: <Space size={4}><Tag color="green">{j.status === "committed" ? `${j.created} saved` : `${j.valid} ready`}</Tag>{j.errors > 0 && <Tag color="red">{j.errors} errors</Tag>}{j.duplicates > 0 && <Tag>{j.duplicates} skipped</Tag>}</Space>,
        children: <Table size="small" rowKey="row" dataSource={[...j.rows].sort((a: any, b: any) => (b.errors.length && b.status !== "duplicate" ? 1 : 0) - (a.errors.length && a.status !== "duplicate" ? 1 : 0))}
          pagination={{ pageSize: 8, hideOnSinglePage: true }} scroll={{ x: 760 }} columns={[
            { title: "Row", dataIndex: "row", width: 60 },
            { title: "Status", width: 100, render: (_: any, r: any) => <Tag color={COLOR[r.status]}>{r.status === "duplicate" ? "skipped" : r.status}</Tag> },
            { title: "Data", render: (_: any, r: any) => <span className="muted">{Object.entries(r.data).filter(([k, v]) => v && k !== "missing").slice(0, 4).map(([, v]) => String(v)).join(" · ")}</span> },
            { title: "Problem / record", render: (_: any, r: any) => r.errors.length && r.status !== "duplicate" ? <span style={{ color: "#DC3545" }}>{r.errors.map((e: any) => (e.field ? `${e.field}: ` : "") + e.message).join("; ")}</span> : r.recordRef || "—" },
          ]} />,
      }))} />
    </>}
  </Modal>;
}

function Metric({ m }: { m: any }) {
  const pct = m.total ? Math.round((100 * m.done) / m.total) : null;
  const ok = m.total ? m.done >= m.total : m.done > 0;
  return <div style={{ padding: "7px 0", borderBottom: "1px solid #E9EDF5" }}>
    <div style={{ display: "flex", justifyContent: "space-between", gap: 8, alignItems: "center" }}>
      <span>{ok ? <CheckCircleFilled style={{ color: "#367A3F", marginRight: 6 }} /> : <span style={{ display: "inline-block", width: 8, height: 8, borderRadius: 4, background: "#FFB539", margin: "0 9px 1px 3px" }} />}{m.label}</span>
      <b style={{ whiteSpace: "nowrap" }}>{m.total != null ? `${m.done} / ${m.total}` : m.done}</b>
    </div>
    {pct != null && m.total > 0 && <Progress percent={pct} showInfo={false} size="small" strokeColor={tone(pct)} style={{ margin: "2px 0 0" }} />}
    {m.hint && !ok && <small className="muted">{m.hint}</small>}
  </div>;
}

function DeptCard({ d, onUpload, wide }: { d: any; onUpload: () => void; wide?: boolean }) {
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  return <Card className="card" style={{ height: "100%" }} styles={{ body: { display: "flex", flexDirection: "column", height: "100%" } }}>
    <div style={{ display: "flex", gap: 14, alignItems: "center", marginBottom: 10 }}>
      <Progress type="circle" percent={d.score} size={58} strokeColor={tone(d.score)} />
      <div style={{ minWidth: 0 }}>
        <Typography.Title level={5} style={{ margin: 0 }}>{d.label}</Typography.Title>
        <span className="muted">Filled by {d.owner}</span>
      </div>
    </div>
    <Space size={[4, 4]} wrap style={{ marginBottom: 6 }}>{d.sheets.map((s: string) => <Tag key={s} icon={<FileExcelOutlined />}>{s}</Tag>)}</Space>
    <div style={{ flex: 1, columnCount: wide ? 2 : 1, columnGap: 24 }}>{d.metrics.map((m: any) => <Metric key={m.label} m={m} />)}</div>
    <Space wrap style={{ marginTop: 14 }}>
      {d.canImport ? <>
        <Button icon={<DownloadOutlined />} loading={busy} onClick={async () => { setBusy(true); try { await download(d.key); } catch (e) { message.error(errorText(e)); } finally { setBusy(false); } }}>Download sheet</Button>
        <Button type="primary" icon={<CloudUploadOutlined />} onClick={onUpload}>Upload</Button>
      </> : <Typography.Text type="secondary">Ask {d.owner} to fill this sheet</Typography.Text>}
      <Button type="link" href={DEPT_LINK[d.key]}>Open records</Button>
    </Space>
  </Card>;
}

/** Many scans / photos at once — each file goes to the record its name points at (EMP-001_pan.pdf, CR-01_photo.jpg, AGR-77.pdf). */
function DocsUpload({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [files, setFiles] = useState<File[]>([]), [rows, setRows] = useState<any[]>([]), [busy, setBusy] = useState(false);
  const done = rows.length > 0 && !busy;
  const run = async () => {
    setBusy(true); setRows([]);
    for (const f of files) {
      const body = new FormData(); body.append("file", f);
      let r: any;
      try { r = await api<any>("/go-live-data/attach", { method: "POST", body }); } catch (e) { r = { file: f.name, status: "error", message: errorText(e) }; }
      setRows(x => [...x, r]);
    }
    setBusy(false);
  };
  const close = () => { setFiles([]); setRows([]); onClose(); };
  const n = (s: string) => rows.filter(r => r.status === s).length;
  return <Modal open={open} width={900} title="Documents & photos" onCancel={close} destroyOnClose
    footer={<Space><Button onClick={close}>Close</Button>
      {done && <Button onClick={() => { setFiles([]); setRows([]); }}>Upload more</Button>}
      {!rows.length && <Button type="primary" icon={<CloudUploadOutlined />} disabled={!files.length} loading={busy} onClick={run}>Upload {files.length || ""} files</Button>}</Space>}>
    {!rows.length && !busy ? <>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message="Name each file with its code" description={<div style={{ lineHeight: 1.9 }}>
        <Tag>EMP-001_photo.jpg</Tag><Tag>EMP-001_pan.pdf</Tag><Tag>EMP-001_aadhaar.pdf</Tag><Tag>EMP-001_driving_licence.pdf</Tag><Tag>EMP-001_crane_operator.pdf</Tag>
        <Tag>CR-01_photo.jpg</Tag><Tag>AST-0001_invoice.pdf</Tag><Tag>AGR-77.pdf</Tag><Tag>BG-9.pdf</Tag>
        <div className="muted">Employee code + document type (offer_letter, appointment, pan, aadhaar, bank_proof, education, experience, medical_fitness, welder, rigger, safety_training …), machine code, asset tag, agreement no., BG / FDR no., or any BridgeLink document no. PDF / JPG / PNG up to 25 MB.</div></div>} />
      <Upload.Dragger multiple accept={ACCEPT_DOCS} fileList={files.map((f, i) => ({ uid: String(i), name: f.name })) as any}
        beforeUpload={(f, list) => { setFiles(x => [...x, ...list.filter(y => !x.some(z => z.name === y.name))]); return false; }}
        onRemove={u => setFiles(x => x.filter(f => f.name !== u.name))}>
        <PaperClipOutlined style={{ fontSize: 30, color: "#465AA3" }} /><p>Drop scanned documents and photos (select many at once)</p>
        <Typography.Text type="secondary"><CameraOutlined /> On a phone you can pick photos straight from the gallery.</Typography.Text>
      </Upload.Dragger></> : <>
      <Space wrap style={{ marginBottom: 12 }}>
        <Progress percent={Math.round(100 * rows.length / Math.max(files.length, 1))} size="small" style={{ width: 160 }} />
        <Tag color="green">{n("attached")} attached</Tag>{n("skipped") > 0 && <Tag>{n("skipped")} already there</Tag>}{n("error") > 0 && <Tag color="red">{n("error")} not matched</Tag>}
      </Space>
      <Table size="small" rowKey="file" dataSource={rows} pagination={{ pageSize: 10, hideOnSinglePage: true }} columns={[
        { title: "File", dataIndex: "file" },
        { title: "Status", dataIndex: "status", width: 110, render: (v: string) => <Tag color={v === "attached" ? "green" : v === "error" ? "red" : undefined}>{v === "error" ? "not matched" : v}</Tag> },
        { title: "Attached to / problem", render: (_: any, r: any) => r.status === "error" ? <span style={{ color: "#DC3545" }}>{r.message}</span> : r.record },
      ]} /></>}
  </Modal>;
}

export default function GoLiveData({ dept }: { dept?: string }) {
  const { message } = App.useApp();
  const q = useQuery({ queryKey: ["go-live-status"], queryFn: () => api<any>("/go-live-data/status"), retry: false });
  const [upload, setUpload] = useState<string>(), [busy, setBusy] = useState(false), [docs, setDocs] = useState(false);
  const all: any[] = q.data?.departments ?? [];
  const depts = dept ? all.filter(d => d.key === dept) : all;
  const one = dept ? depts[0] : undefined;
  const canAny = all.some(d => d.canImport);
  const recent = (q.data?.recent ?? []).filter((r: any) => !one || one.sheets.includes(r.sheet));
  return <Space direction="vertical" size="middle" className="full-width">
    <PageHeader title={one ? `${one.label} — data import` : "Go-live data"} sub={one ? `Excel sheets: ${one.sheets.join(", ")}. Download, fill, upload — check shows every error before anything is saved.` : "Every department loads its records from its own Excel sheet. Track what is filled and what is still missing."}
      crumbs={[{ label: one ? one.owner : "Settings" }, { label: one ? "Data import" : "Go-live data" }]}
      actions={canAny ? <Space>
        <Button icon={<PaperClipOutlined />} onClick={() => setDocs(true)}>Documents & photos</Button>
        {!dept && <><Button icon={<DownloadOutlined />} loading={busy} onClick={async () => { setBusy(true); try { await download(); } catch (e) { message.error(errorText(e)); } finally { setBusy(false); } }}>Full workbook</Button>
        <Button type="primary" icon={<CloudUploadOutlined />} onClick={() => setUpload("All departments")}>Upload file</Button></>}</Space> : undefined} />
    {q.isError && <Alert type="error" showIcon message={errorText(q.error)} />}
    {!dept && q.data && <Card className="card">
      <Row gutter={[24, 16]} align="middle" wrap={false}>
        <Col flex="none"><Progress type="dashboard" percent={q.data.score} size={120} strokeColor={tone(q.data.score)} format={p => <span style={{ fontSize: 26, fontWeight: 600 }}>{p}%</span>} /></Col>
        <Col flex="auto">
          <Typography.Title level={4} style={{ marginTop: 0 }}>Go-live readiness</Typography.Title>
          <Typography.Paragraph type="secondary" style={{ marginBottom: 10 }}>Attendance needs employees placed on sites with a location; salary needs pay, bank, UAN and leave opening. Each department's sheet fills its part.</Typography.Paragraph>
          <Space wrap>{all.map(d => <Tag key={d.key} color={d.score >= 90 ? "green" : d.score >= 50 ? "blue" : "gold"}>{d.label}: {d.score}%</Tag>)}</Space>
        </Col>
      </Row>
    </Card>}
    <Row gutter={[16, 16]}>
      {q.isLoading && <Col span={24}><Card loading className="card" /></Col>}
      {depts.map(d => <Col key={d.key} xs={24} md={one ? 24 : 12} xl={one ? 24 : 8}><DeptCard d={d} wide={!!one} onUpload={() => setUpload(d.label)} /></Col>)}
    </Row>
    <Card className="card" title="Recent imports">
      <Table size="small" rowKey="id" dataSource={recent} pagination={false} locale={{ emptyText: <Empty description="Nothing imported yet" /> }} columns={[
        { title: "Sheet", dataIndex: "sheet", render: (v: string) => <b>{v}</b> },
        { title: "Status", dataIndex: "status", render: (v: string) => <Tag color={v === "committed" ? "green" : "blue"}>{v === "committed" ? "imported" : "checked"}</Tag> },
        { title: "Rows", dataIndex: "total", align: "right" as const }, { title: "Saved", dataIndex: "created", align: "right" as const },
        { title: "Errors", dataIndex: "errors", align: "right" as const, render: (v: number) => v ? <span style={{ color: "#DC3545" }}>{v}</span> : 0 },
        { title: "By", dataIndex: "by" }, { title: "When", dataIndex: "at", render: (v: string) => new Date(v).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) },
      ]} />
    </Card>
    <DocsUpload open={docs} onClose={() => setDocs(false)} />
    <ImportFlow open={!!upload} title={`Upload — ${upload ?? ""}`} onClose={() => setUpload(undefined)} />
  </Space>;
}
