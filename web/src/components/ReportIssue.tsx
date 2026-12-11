import { useEffect, useState } from "react";
import { Alert, App, Button, Checkbox, Form, Input, Modal, Select, Tooltip, Upload } from "antd";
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

  return <>
    <Tooltip title="Report an issue to IT"><Button className="hdr-btn" type="text" icon={<BugOutlined />} onClick={() => setOpen(true)} aria-label="Report issue">{compact ? null : undefined}</Button></Tooltip>
    <Modal open={open} onCancel={() => setOpen(false)} title="Report an issue to IT" footer={null} width={560} destroyOnHidden>
      {error && <Alert type="error" message={error} style={{ marginBottom: 12 }} />}
      <Form form={form} layout="vertical" onFinish={submit} initialValues={{ category: err ? "bug" : "bug", priority: "medium" }}>
        <Form.Item name="summary" label="What went wrong?" rules={[{ required: true, message: "Describe the issue in a line" }]}><Input maxLength={200} placeholder="e.g. GRN save shows an error" /></Form.Item>
        <Form.Item name="description" label="Details (what you did, what you expected)"><Input.TextArea rows={3} maxLength={8000} /></Form.Item>
        <div className="wo-form-grid">
          <Form.Item name="category" label="Type"><Select options={c.data?.categories ?? []} /></Form.Item>
          <Form.Item name="priority" label="How urgent?" extra={(() => { const s = (c.data?.sla ?? []).find((x: any) => x.priority === form.getFieldValue("priority")); return s ? `IT replies within ${s.responseHours} h` : undefined; })()}>
            <Select options={[{ value: "low", label: "Low — can wait" }, { value: "medium", label: "Medium — slows my work" }, { value: "high", label: "High — blocks my work" }, { value: "critical", label: "Critical — site / many users stopped" }]} />
          </Form.Item>
        </div>
        {(c.data?.assets?.length ?? 0) > 0 && <Form.Item name="assetId" label="Related equipment (optional)"><Select allowClear options={(c.data?.assets ?? []).map((a: any) => ({ value: a.id, label: a.label }))} placeholder="Laptop, printer, network device in your custody" /></Form.Item>}
        <Form.Item label="Screenshot (optional)">
          <Upload accept=".png,.jpg,.jpeg,.webp,.pdf" maxCount={1} beforeUpload={(f) => { if (f.size > 25 * 1024 * 1024) { message.error("Choose a file up to 25 MB."); return Upload.LIST_IGNORE; } setFile(f); return false; }} onRemove={() => setFile(undefined)}>
            <Button icon={<PaperClipOutlined />}>Attach screenshot</Button>
          </Upload>
        </Form.Item>
        {err && <Checkbox checked={attachErr} onChange={(e) => setAttachErr(e.target.checked)} style={{ marginBottom: 12 }}>
          Attach the last error ({err.status} on {err.path.split("?")[0]}{err.traceId ? `, trace ${err.traceId.slice(0, 8)}…` : ""})</Checkbox>}
        <p className="muted" style={{ fontSize: 12 }}>Sent with this page ({loc.pathname}), your browser / screen and the selected project, so IT can reproduce it.</p>
        <Button type="primary" htmlType="submit" loading={busy} icon={<BugOutlined />}>Send to IT</Button>
      </Form>
    </Modal>
  </>;
}
