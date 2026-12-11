import { useEffect, useState } from "react";
import { Alert, App, Button, Checkbox, Form, Input, Modal, Radio, Select, Tooltip, Upload } from "antd";
import { BugOutlined, PaperClipOutlined } from "@ant-design/icons";
import { useLocation, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api, errorText, newKey } from "../lib/api";
import { moduleOfPath } from "../lib/nav";
import { useCtx } from "../lib/context";
import { useHelpdeskChoices } from "../pages/helpdesk/Helpdesk";

/** IT-01: "Report issue" from any page. Page, module, browser / device and the last failed request's server trace id are attached
 *  automatically; an optional screenshot uploads after the ticket exists. Retries reuse the same client draft id (one ticket). */
function device() {
  const ua = navigator.userAgent;
  const browser = /Edg\/(\d+)/.exec(ua)?.[0].replace("/", " ") ?? /Chrome\/(\d+)/.exec(ua)?.[0].replace("/", " ") ?? /Firefox\/(\d+)/.exec(ua)?.[0].replace("/", " ")
    ?? (/Safari\//.test(ua) ? `Safari ${/Version\/(\d+)/.exec(ua)?.[1] ?? ""}` : "Browser");
  const os = /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iOS" : /Mac OS X/.test(ua) ? "macOS" : /Windows/.test(ua) ? "Windows" : /Linux/.test(ua) ? "Linux" : "Other";
  return `${browser} · ${os} · ${window.innerWidth}×${window.innerHeight}${navigator.onLine ? "" : " · offline"}`.slice(0, 300);
}

function lastError(): { traceId: string; path: string; status: number; message: string; at: number } | null {
  try {
    const e = JSON.parse(sessionStorage.getItem("bs.lastError") ?? "null");
    return e && Date.now() - e.at < 30 * 60 * 1000 ? e : null; // only a failure from the last 30 minutes
  } catch { return null; }
}

export default function ReportIssue({ compact = false }: { compact?: boolean }) {
  const [open, setOpen] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const [draft, setDraft] = useState(newKey), [op, setOp] = useState(newKey), [file, setFile] = useState<File>(), [attachErr, setAttachErr] = useState(true);
  const [form] = Form.useForm(), loc = useLocation(), nav = useNavigate(), qc = useQueryClient(), { message } = App.useApp(), { project, entity } = useCtx();
  const c = useHelpdeskChoices(open), err = open ? lastError() : null;
  useEffect(() => { const f = () => setOpen(true); window.addEventListener("bs:report-issue", f); return () => window.removeEventListener("bs:report-issue", f); }, []);
  useEffect(() => { if (open) { setError(""); setAttachErr(true); } }, [open]);

  const submit = async (v: any) => {
    setBusy(true); setError("");
    try {
      const mod = moduleOfPath(loc.pathname);
      const t = await api<any>("/it-tickets", { method: "POST", idempotencyKey: op, body: {
        clientDraftId: draft, ...v, pageUrl: (loc.pathname + loc.search).slice(0, 500), module: mod?.module ?? "", device: device(),
        traceId: attachErr && err?.traceId ? err.traceId : "", projectId: project?.id ?? null, entityId: entity?.id ?? undefined } });
      if (file) {
        try {
          const body = new FormData();
          body.append("file", file); body.append("operationId", newKey()); body.append("entityId", t.entityId); body.append("ownerType", "helpdesk.ticket"); body.append("ownerId", t.id); body.append("docType", "photo");
          const f = await api<any>("/files/uploads", { method: "POST", body });
          await api(`/files/${f.id}/complete`, { method: "POST", body: { checksum: f.checksum, expectedVersion: f.version } });
        } catch (e) { message.warning(`Ticket raised, but the screenshot did not upload (${errorText(e)}). Add it from the ticket.`); }
      }
      setOpen(false); form.resetFields(); setFile(undefined); setDraft(newKey()); setOp(newKey());
      qc.invalidateQueries({ queryKey: ["it-tickets"] });
      message.success({ content: <span>Ticket <b>{t.documentNo}</b> raised — IT will reply by {new Date(t.responseDueAt).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" })}. <a onClick={() => nav(`/helpdesk/tickets/${t.id}`)}>Open</a></span>, duration: 6 });
    } catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };

  const pri = Form.useWatch("priority", form) ?? "medium", sla = (c.data?.sla ?? []).find((x: any) => x.priority === pri);
  const mod = moduleOfPath(loc.pathname);
  // Paste a screenshot straight from the clipboard (Ctrl/⌘+V) while the dialog is open.
  useEffect(() => {
    if (!open) return;
    const h = (e: ClipboardEvent) => { const it = [...(e.clipboardData?.items ?? [])].find(i => i.type.startsWith("image/")); const f = it?.getAsFile(); if (f) { setFile(new File([f], `screenshot-${Date.now()}.png`, { type: f.type })); message.success("Screenshot pasted"); } };
    window.addEventListener("paste", h); return () => window.removeEventListener("paste", h);
  }, [open, message]);
  return <>
    <Tooltip title="Report an issue to IT"><Button className="hdr-btn" type="text" icon={<BugOutlined />} onClick={() => setOpen(true)} aria-label="Report issue">{compact ? null : undefined}</Button></Tooltip>
    <Modal open={open} onCancel={() => setOpen(false)} footer={null} width={620} destroyOnHidden className="ri-modal" title={null}>
      <div className="ri-head"><span className="ri-icon"><BugOutlined /></span><div><h3>Report an issue to IT</h3><p>Page, device and recent error are attached automatically.</p></div></div>
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      <Form form={form} layout="vertical" onFinish={submit} initialValues={{ category: "bug", priority: "medium" }} requiredMark={false}>
        <Form.Item name="summary" label="What went wrong?" rules={[{ required: true, message: "Describe the issue in a line" }]}><Input size="large" maxLength={200} placeholder="e.g. GRN save shows an error" showCount /></Form.Item>
        <Form.Item name="description" label="Details" ><Input.TextArea rows={3} maxLength={8000} placeholder="Steps, document number, any message you saw…" /></Form.Item>
        <div className="ri-grid">
          <Form.Item name="category" label="Type"><Select options={c.data?.categories ?? []} /></Form.Item>
          {(c.data?.assets?.length ?? 0) > 0 ? <Form.Item name="assetId" label="Related equipment"><Select allowClear options={(c.data?.assets ?? []).map((a: any) => ({ value: a.id, label: a.label }))} placeholder="Laptop, printer, network…" /></Form.Item> : <div />}
        </div>
        <Form.Item name="priority" label="How urgent?" extra={sla ? `IT replies within ${sla.responseHours} h${sla.resolveHours ? ` · fix target ${sla.resolveHours} h` : ""}` : undefined}>
          <Radio.Group className="ri-pri">{[["low", "Low", "Can wait"], ["medium", "Medium", "Slows my work"], ["high", "High", "Blocks my work"], ["critical", "Critical", "Site / many users stopped"]].map(([v, l, d]) =>
            <Radio.Button key={v} value={v} className={v}><b>{l}</b><small>{d}</small></Radio.Button>)}</Radio.Group>
        </Form.Item>
        <Form.Item label="Screenshot">
          <Upload.Dragger className="ri-drop" accept=".png,.jpg,.jpeg,.webp,.pdf" maxCount={1} showUploadList={false} beforeUpload={(f) => { if (f.size > 25 * 1024 * 1024) { message.error("Choose a file up to 25 MB."); return Upload.LIST_IGNORE; } setFile(f); return false; }}>
            {file ? <span className="ri-file"><PaperClipOutlined /> {file.name} <a onClick={e => { e.stopPropagation(); setFile(undefined); }}>Remove</a></span>
              : <span><PaperClipOutlined /> Drop, click to choose, or paste (Ctrl/⌘ + V) a screenshot</span>}
          </Upload.Dragger>
        </Form.Item>
        <div className="ri-context"><span>Attached automatically</span>
          <i className="ri-chip">{mod?.label ?? "Page"} · {loc.pathname}</i><i className="ri-chip">{device().split(" · ").slice(0, 2).join(" · ")}</i>{project && <i className="ri-chip">{project.code}</i>}
          {err && <Checkbox checked={attachErr} onChange={(e) => setAttachErr(e.target.checked)}>Last error: {err.status} on {err.path.split("?")[0]}{err.traceId ? ` (trace ${err.traceId.slice(0, 8)}…)` : ""}</Checkbox>}
        </div>
        <div className="ri-foot"><a onClick={() => { setOpen(false); nav("/helpdesk/tickets"); }}>My tickets</a><span><Button onClick={() => setOpen(false)}>Cancel</Button><Button type="primary" htmlType="submit" loading={busy} icon={<BugOutlined />}>Send to IT</Button></span></div>
      </Form>
    </Modal>
  </>;
}
