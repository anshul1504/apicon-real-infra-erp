/** AUTO-01..03 shared UI: source tags, templates, voice / typed capture, spreadsheet import with dry run. */
import { useEffect, useRef, useState } from "react";
import { Alert, App, Button, Checkbox, Dropdown, Empty, Input, Modal, Select, Space, Tag, Tooltip, Typography, Upload } from "antd";
import { Table } from "./DataTable";
import { AudioOutlined, CloudUploadOutlined, DownloadOutlined, FileExcelOutlined, SaveOutlined, SnippetsOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorText } from "../lib/api";
import { flatten, Provenance, SOURCE_COLOR, SOURCE_LABEL } from "../lib/autofill";

/** Small tag beside a label: where the value came from, and "edited" once the user changed it. */
export function SourceTag({ p, field, value }: { p: Provenance; field: string; value?: unknown }) {
  const o = p.get(field);
  if (!o || o.origin === "user") return null;
  const cur = flatten({ v: value }).v;
  const edited = value !== undefined && String(cur ?? "") !== String(o.original ?? "") && !(Number(cur) === Number(o.original) && cur != null && o.original != null && !isNaN(Number(cur)));
  return <Tooltip title={`${SOURCE_LABEL[o.origin]}${o.ref ? ` · ${o.ref}` : ""}${edited ? ` · original: ${o.original}` : ""}`}>
    <Tag className="src-tag" color={edited ? "default" : SOURCE_COLOR[o.origin]} style={{ marginInlineStart: 6, fontSize: 11, lineHeight: "16px", paddingInline: 5 }}>{edited ? "edited" : SOURCE_LABEL[o.origin]}</Tag>
  </Tooltip>;
}

/** AUTO-02 reusable templates (own + shared with the project team). */
export function TemplateMenu({ form, projectId, getPayload, onApply }: { form: "material_request" | "dpr" | "quality_snag"; projectId?: string; getPayload: () => any; onApply: (payload: any, name: string, warnings: string[]) => void }) {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const key = ["form-templates", form, projectId];
  const q = useQuery({ queryKey: key, queryFn: () => api<{ items: any[] }>(`/form-templates?form=${form}${projectId ? `&project=${projectId}` : ""}`) });
  const [saving, setSaving] = useState(false), [name, setName] = useState(""), [shared, setShared] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const apply = async (id: string) => {
    try { const r = await api<any>(`/form-templates/${id}/use`, { method: "POST" }); onApply(r.payload, r.name, r.warnings); qc.invalidateQueries({ queryKey: key }); message.success(`Template “${r.name}” applied — check and save`); }
    catch (e) { message.error(errorText(e)); }
  };
  const save = async () => {
    setBusy(true); setError("");
    try { await api("/form-templates", { method: "POST", body: { form, name, payload: getPayload(), projectId: projectId ?? null, shared } }); qc.invalidateQueries({ queryKey: key }); setSaving(false); setName(""); message.success("Template saved"); }
    catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };
  const remove = async (id: string) => { try { await api(`/form-templates/${id}`, { method: "DELETE" }); qc.invalidateQueries({ queryKey: key }); } catch (e) { message.error(errorText(e)); } };
  const items = q.data?.items ?? [];
  return <>
    <Dropdown trigger={["click"]} menu={{ items: [
      ...(items.length ? items.map(t => ({ key: t.id, label: <span className="tpl-row"><b>{t.name}</b> <small className="muted">{t.shared ? "shared" : "mine"} · {t.lines} line{t.lines === 1 ? "" : "s"}{t.mine ? "" : ` · ${t.owner}`}</small></span>, onClick: () => apply(t.id) }))
        : [{ key: "none", disabled: true, label: "No templates yet" }]),
      { type: "divider" as const },
      { key: "save", icon: <SaveOutlined />, label: "Save current as template…", onClick: () => setSaving(true) },
      ...items.filter(t => t.mine).length ? [{ key: "manage", label: "Remove a template", children: items.filter(t => t.mine).map(t => ({ key: `rm-${t.id}`, danger: true, label: t.name, onClick: () => remove(t.id) })) }] : [],
    ] }}><Button icon={<SnippetsOutlined />}>Templates</Button></Dropdown>
    <Modal open={saving} title="Save as template" onCancel={() => setSaving(false)} onOk={save} okText="Save template" confirmLoading={busy} okButtonProps={{ disabled: !name.trim() }}>
      {error && <Alert type="error" message={error} style={{ marginBottom: 12 }} />}
      <Typography.Paragraph type="secondary">Saves the materials / resources and notes — never dates, record numbers or approvals.</Typography.Paragraph>
      <Input aria-label="Template name" placeholder="e.g. Pier cap pour" maxLength={120} value={name} onChange={e => setName(e.target.value)} />
      {projectId && <Checkbox style={{ marginTop: 12 }} checked={shared} onChange={e => setShared(e.target.checked)}>Share with this project's team</Checkbox>}
    </Modal>
  </>;
}

type SR = { start(): void; stop(): void; lang: string; interimResults: boolean; continuous: boolean; onresult: (e: any) => void; onerror: (e: any) => void; onend: () => void };
const speechCtor = (): (new () => SR) | null => (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition || null;

/** AUTO-03 voice-to-draft (hi-IN / en-IN). Typing the same sentence always works, so capture never depends on speech. */
export function VoiceCapture({ kind, projectId, siteId, date, onResult, hint }: { kind: "material_request" | "dpr" | "quality_snag"; projectId?: string; siteId?: string; date?: string; onResult: (r: any) => void; hint: string }) {
  const [open, setOpen] = useState(false), [text, setText] = useState(""), [lang, setLang] = useState<"hi" | "en">("hi"), [listening, setListening] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const rec = useRef<SR | null>(null);
  const Ctor = speechCtor();
  useEffect(() => () => rec.current?.stop(), []);
  const listen = () => {
    if (!Ctor) return;
    if (listening) { rec.current?.stop(); return; }
    const r = new Ctor(); rec.current = r;
    r.lang = lang === "hi" ? "hi-IN" : "en-IN"; r.interimResults = true; r.continuous = true;
    const base = text ? text + " " : "";
    r.onresult = (e: any) => setText(base + Array.from(e.results).map((x: any) => x[0].transcript).join(" "));
    r.onerror = (e: any) => { setError(e.error === "not-allowed" ? "Microphone permission was refused — type instead." : "Speech service unavailable — type instead."); setListening(false); };
    r.onend = () => setListening(false);
    setError(""); setListening(true); r.start();
  };
  const fill = async () => {
    setBusy(true); setError("");
    try { const r = await api("/voice-drafts", { method: "POST", body: { kind, text, lang, projectId, ...(siteId ? { siteId } : {}), ...(date ? { date } : {}) } }); onResult(r); setOpen(false); setText(""); }
    catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };
  return <>
    <Button icon={<AudioOutlined />} onClick={() => setOpen(true)} disabled={!projectId}>Speak / type</Button>
    <Modal open={open} title="Fill the form by voice or text" onCancel={() => { rec.current?.stop(); setOpen(false); }} onOk={fill} okText="Fill form" confirmLoading={busy} okButtonProps={{ disabled: !text.trim() }}>
      {error && <Alert type="warning" showIcon message={error} style={{ marginBottom: 12 }} />}
      <Space wrap style={{ marginBottom: 12 }}>
        <Select aria-label="Language" value={lang} onChange={setLang} style={{ width: 130 }} options={[{ value: "hi", label: "हिन्दी / Hinglish" }, { value: "en", label: "English" }]} />
        {Ctor ? <Button type={listening ? "primary" : "default"} danger={listening} icon={<AudioOutlined />} onClick={listen}>{listening ? "Stop" : "Speak"}</Button>
          : <Typography.Text type="secondary">Voice is not supported in this browser — type below.</Typography.Text>}
      </Space>
      <Input.TextArea aria-label="What to record" rows={4} maxLength={2000} value={text} onChange={e => setText(e.target.value)} placeholder={hint} />
      <Typography.Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 0 }}>Nothing is saved: the form is filled for you to check, and only missing details are asked.</Typography.Paragraph>
    </Modal>
  </>;
}

/** Questions the voice / Ask Span draft could not answer — shown once above the form. */
export function MissingAsk({ items, onClose }: { items: { field: string; question: string; choices?: { id: string; label: string }[] }[]; onClose: () => void }) {
  if (!items.length) return null;
  return <Alert type="warning" showIcon closable onClose={onClose} style={{ marginBottom: 16 }} message="Please complete these details"
    description={<ul style={{ margin: 0, paddingInlineStart: 18 }}>{items.map(m => <li key={m.field}>{m.question}{m.choices?.length ? <span className="muted"> — {m.choices.map(c => c.label).join(" / ")}</span> : null}</li>)}</ul>} />;
}

const STATUS_COLOR: Record<string, string> = { valid: "green", created: "green", error: "red", failed: "red", duplicate: "default" };

/** AUTO-02 spreadsheet import: template → dry run (per-row errors, nothing written) → import valid rows → re-run corrected file safely. */
export function ImportButton({ kind, projectId, label = "Import", onDone }: { kind: "items" | "labour_workers" | "vendor_prices"; projectId?: string; label?: string; onDone?: () => void }) {
  const { message } = App.useApp();
  const [open, setOpen] = useState(false), [file, setFile] = useState<File>(), [job, setJob] = useState<any>(), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const reset = () => { setFile(undefined); setJob(undefined); setError(""); };
  const send = async (path: string) => {
    if (!file) return;
    setBusy(true); setError("");
    const body = new FormData(); body.append("file", file); body.append("kind", kind); if (projectId) body.append("projectId", projectId);
    try { const j = await api<any>(path, { method: "POST", body }); setJob(j); if (j.status === "committed") { message.success(`${j.created} record${j.created === 1 ? "" : "s"} created`); onDone?.(); } }
    catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };
  const template = async () => {
    try { const b = await api<Blob>(`/import-jobs/template?kind=${kind}`, { responseType: "blob" }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = `${kind}-import-template.csv`; a.click(); URL.revokeObjectURL(a.href); }
    catch (e) { message.error(errorText(e)); }
  };
  const committed = job?.status === "committed";
  return <>
    <Button icon={<FileExcelOutlined />} onClick={() => { reset(); setOpen(true); }}>{label}</Button>
    <Modal open={open} width={860} title={committed ? "Import finished" : job ? "Check result (nothing saved yet)" : "Import from spreadsheet"} onCancel={() => setOpen(false)}
      footer={<Space><Button onClick={() => setOpen(false)}>{committed ? "Close" : "Cancel"}</Button>
        {job && !committed && <Button onClick={reset}>Choose another file</Button>}
        {!job && <Button type="primary" loading={busy} disabled={!file} onClick={() => send("/import-jobs")}>Check file (dry run)</Button>}
        {job && !committed && <Button type="primary" icon={<CloudUploadOutlined />} loading={busy} disabled={!job.valid} onClick={() => send(`/import-jobs/${job.id}/commit`)}>Import {job.valid} valid row{job.valid === 1 ? "" : "s"}</Button>}
        {committed && job.errors > 0 && <Button onClick={reset}>Fix and re-run</Button>}</Space>}>
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      {!job ? <>
        <Typography.Paragraph>Fill the template in Excel and save it as <b>.xlsx</b> or <b>CSV UTF-8</b>. The dry run checks every row with the same rules as the form; nothing is saved until you import.</Typography.Paragraph>
        <Button icon={<DownloadOutlined />} onClick={template} style={{ marginBottom: 16 }}>Download template</Button>
        <Upload.Dragger accept=".csv,.xlsx" maxCount={1} beforeUpload={f => { setFile(f); return false; }} onRemove={() => setFile(undefined)}>
          <FileExcelOutlined style={{ fontSize: 28, color: "#367A3F" }} /><p>Choose a .xlsx or .csv file · up to 2,000 rows</p></Upload.Dragger>
      </> : <>
        <Space wrap style={{ marginBottom: 12 }}>
          <Tag color="blue">{job.total} rows</Tag><Tag color="green">{committed ? `${job.created} created` : `${job.valid} ready`}</Tag>
          {job.errors > 0 && <Tag color="red">{job.errors} with errors</Tag>}{job.duplicates > 0 && <Tag>{job.duplicates} already imported / repeated (skipped)</Tag>}
        </Space>
        {committed && job.errors > 0 && <Alert type="info" showIcon style={{ marginBottom: 12 }} message="Correct the red rows in your file and run it again — rows already created are recognised and skipped, never duplicated." />}
        <Table size="small" rowKey="row" dataSource={job.rows} pagination={{ pageSize: 8, hideOnSinglePage: true }} scroll={{ x: 760 }} locale={{ emptyText: <Empty description="No rows" /> }} columns={[
          { title: "Row", dataIndex: "row", width: 60 },
          { title: "Status", width: 110, render: (_: any, r: any) => <Tag color={STATUS_COLOR[r.status]}>{r.status === "duplicate" ? "skipped" : r.status}</Tag> },
          { title: "Data", render: (_: any, r: any) => <span className="muted">{Object.entries(r.data).filter(([, v]) => v).slice(0, 4).map(([k, v]) => `${k}: ${v}`).join(" · ")}</span> },
          { title: "Problem / record", render: (_: any, r: any) => r.errors.length ? <span style={{ color: "#DC3545" }}>{r.errors.map((e: any) => (e.field ? `${e.field}: ` : "") + e.message).join("; ")}</span> : r.recordRef || "—" },
        ]} />
      </>}
    </Modal>
  </>;
}
