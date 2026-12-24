/** AUTO-06 go-live data: one Excel workbook (a sheet per department) → check all sheets (nothing saved) → import all valid rows. */
import { useState } from "react";
import { Alert, App, Button, Card, Collapse, Space, Steps, Table, Tag, Typography, Upload } from "antd";
import { CloudUploadOutlined, DownloadOutlined, FileExcelOutlined } from "@ant-design/icons";
import { api, errorText } from "../../lib/api";
import PageHeader from "../../components/PageHeader";

const COLOR: Record<string, string> = { valid: "green", created: "green", error: "red", failed: "red", duplicate: "default" };
const SHEET = (j: any) => String(j.filename || "").split(" · ").pop() || j.kindLabel;

export default function GoLiveData() {
  const { message } = App.useApp();
  const [file, setFile] = useState<File>(), [jobs, setJobs] = useState<any[]>(), [busy, setBusy] = useState(""), [error, setError] = useState("");
  const committed = !!jobs?.length && jobs.every(j => j.status === "committed");
  const sum = (k: string) => (jobs ?? []).reduce((n, j) => n + (j[k] || 0), 0);
  const download = async () => {
    setBusy("dl"); setError("");
    try { const b = await api<Blob>("/go-live-data", { responseType: "blob" }); const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "BridgeLink-go-live-data.xlsx"; a.click(); URL.revokeObjectURL(a.href); }
    catch (e) { setError(errorText(e)); } finally { setBusy(""); }
  };
  const send = async (step: "check" | "commit") => {
    if (!file) return;
    setBusy(step); setError("");
    const body = new FormData(); body.append("file", file);
    if (step === "commit") body.append("jobIds", (jobs ?? []).map(j => j.id).join(","));
    try { const r = await api<any>(`/go-live-data/${step}`, { method: "POST", body }); setJobs(r.jobs); if (step === "commit") message.success(`${r.jobs.reduce((n: number, j: any) => n + j.created, 0)} records saved`); }
    catch (e) { setError(errorText(e)); } finally { setBusy(""); }
  };
  const reset = () => { setFile(undefined); setJobs(undefined); setError(""); };
  return <Space direction="vertical" size="middle" className="full-width">
    <PageHeader title="Go-live data import" sub="One Excel file, one sheet per department. Check shows every problem; nothing is saved until you import."
      crumbs={[{ label: "Settings" }, { label: "Go-live data import" }]}
      actions={<Button type="primary" icon={<DownloadOutlined />} loading={busy === "dl"} onClick={download}>Download workbook</Button>} />
    {error && <Alert type="error" showIcon message={error} />}
    <Card className="card">
      <Steps size="small" current={committed ? 3 : jobs ? 2 : file ? 1 : 0} items={[{ title: "Download & fill" }, { title: "Check" }, { title: "Import" }, { title: "Done" }]} style={{ marginBottom: 16 }} />
      {!jobs ? <Upload.Dragger accept=".xlsx" maxCount={1} fileList={file ? [{ uid: "1", name: file.name }] as any : []} beforeUpload={f => { setFile(f); return false; }} onRemove={() => setFile(undefined)}>
        <FileExcelOutlined style={{ fontSize: 30, color: "#367A3F" }} /><p>Drop the filled workbook (.xlsx)</p>
        <Typography.Text type="secondary">Company · Projects · Sites · Employees · Leave opening · Holidays · Vendors · Items · Labour workers</Typography.Text>
      </Upload.Dragger> : <Space wrap>
        <Tag color="blue">{sum("total")} rows</Tag><Tag color="green">{committed ? `${sum("created")} saved` : `${sum("valid")} ready`}</Tag>
        {sum("errors") > 0 && <Tag color="red">{sum("errors")} with errors</Tag>}{sum("duplicates") > 0 && <Tag>{sum("duplicates")} already in BridgeLink (skipped)</Tag>}
      </Space>}
      <Space style={{ marginTop: 16 }}>
        {!jobs && <Button type="primary" disabled={!file} loading={busy === "check"} onClick={() => send("check")}>Check file</Button>}
        {jobs && !committed && <Button type="primary" icon={<CloudUploadOutlined />} disabled={!sum("valid")} loading={busy === "commit"} onClick={() => send("commit")}>Import {sum("valid")} valid rows</Button>}
        {jobs && <Button onClick={reset}>{committed ? "Import another file" : "Choose another file"}</Button>}
      </Space>
      {committed && sum("errors") > 0 && <Alert style={{ marginTop: 12 }} type="info" showIcon message="Fix the red rows in the same file and upload it again — saved rows are skipped, never duplicated." />}
    </Card>
    {jobs && <Collapse defaultActiveKey={jobs.filter(j => j.errors).map(j => j.id)} items={jobs.map(j => ({
      key: j.id,
      label: <Space><b>{SHEET(j)}</b><span className="muted">{j.kindLabel}</span></Space>,
      extra: <Space size={4}><Tag color="green">{j.status === "committed" ? `${j.created} saved` : `${j.valid} ready`}</Tag>{j.errors > 0 && <Tag color="red">{j.errors} errors</Tag>}{j.duplicates > 0 && <Tag>{j.duplicates} skipped</Tag>}</Space>,
      children: <Table size="small" rowKey="row" dataSource={j.errors ? [...j.rows].sort((a: any, b: any) => (b.errors.length ? 1 : 0) - (a.errors.length ? 1 : 0)) : j.rows}
        pagination={{ pageSize: 10, hideOnSinglePage: true }} scroll={{ x: 760 }} columns={[
          { title: "Row", dataIndex: "row", width: 60 },
          { title: "Status", width: 100, render: (_: any, r: any) => <Tag color={COLOR[r.status]}>{r.status === "duplicate" ? "skipped" : r.status}</Tag> },
          { title: "Data", render: (_: any, r: any) => <span className="muted">{Object.entries(r.data).filter(([k, v]) => v && k !== "missing").slice(0, 4).map(([, v]) => String(v)).join(" · ")}</span> },
          { title: "Problem / record", render: (_: any, r: any) => r.errors.length && r.status !== "duplicate" ? <span style={{ color: "#DC3545" }}>{r.errors.map((e: any) => (e.field ? `${e.field}: ` : "") + e.message).join("; ")}</span> : r.recordRef || "—" },
        ]} />,
    }))} />}
  </Space>;
}
