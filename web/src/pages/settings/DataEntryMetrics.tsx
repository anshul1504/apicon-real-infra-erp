/** AUTO-05 data-entry metrics: completion time, prefill share, corrections, failures and blocked duplicates on the top field workflows. */
import { useState } from "react";
import { Alert, Card, Select, Space, Tag, Typography } from "antd";
import { Table } from "../../components/DataTable";
import { useQuery } from "@tanstack/react-query";
import { api, errorText } from "../../lib/api";
import PageHeader from "../../components/PageHeader";
import RegisterOverview from "../../components/RegisterOverview";

const pct = (v: number | null) => (v == null ? "—" : `${v}%`);
const sec = (v: number | null) => (v == null ? "—" : `${v} s`);

export default function DataEntryMetrics() {
  const [days, setDays] = useState(30);
  const q = useQuery({ queryKey: ["form-metrics", days], queryFn: () => api<any>(`/form-metrics/summary?days=${days}`), retry: false });
  const rows: any[] = q.data?.forms ?? [];
  const mr = rows.find(r => r.form === "material_request"), dpr = rows.find(r => r.form === "dpr");
  return <Space direction="vertical" size="middle" className="full-width">
    <PageHeader title="Data-entry metrics" sub="How quickly field teams complete the top workflows, how much is prefilled and how often prefilled values are corrected (SRS AUTO-05)."
      crumbs={[{ label: "Settings" }, { label: "Data-entry metrics" }]}
      actions={<Select aria-label="Period" value={days} onChange={setDays} style={{ width: 150 }} options={[7, 30, 90].map(d => ({ value: d, label: `Last ${d} days` }))} />} />
    {q.isError && <Alert type="error" showIcon message={errorText(q.error)} />}
    <RegisterOverview loading={q.isLoading} metrics={[
      { label: "Material request median", value: sec(mr?.medianSeconds ?? null), hint: "Target < 60 s", tone: mr?.meetsTarget === false ? "amber" : "green" },
      { label: "DPR median", value: sec(dpr?.medianSeconds ?? null), hint: "Target < 90 s", tone: dpr?.meetsTarget === false ? "amber" : "green" },
      { label: "Fields prefilled", value: pct(mr?.prefilledPct ?? null), hint: "Material requests", tone: "blue" },
      { label: "Duplicates prevented", value: rows.reduce((n, r) => n + r.duplicatesPrevented, 0), hint: "All five workflows", tone: "slate" },
    ]} />
    <Card className="card" title="Top field workflows">
      <Table rowKey="form" loading={q.isLoading} dataSource={rows} pagination={false} scroll={{ x: 980 }} columns={[
        { title: "Workflow", dataIndex: "label", render: (v: string, r: any) => <div className="vd-name"><b>{v}</b><small>{r.sessions} session{r.sessions === 1 ? "" : "s"} · {r.saved} saved</small></div> },
        { title: "Median", render: (_: any, r: any) => sec(r.medianSeconds) },
        { title: "90th pct", render: (_: any, r: any) => sec(r.p90Seconds) },
        { title: "Target", render: (_: any, r: any) => r.targetSeconds ? <Space size={4}>&lt; {r.targetSeconds} s{r.meetsTarget != null && <Tag color={r.meetsTarget ? "green" : "red"}>{r.meetsTarget ? "met" : "not met"}</Tag>}</Space> : <span className="muted">Measured · to agree</span> },
        { title: "Prefilled", render: (_: any, r: any) => pct(r.prefilledPct) },
        { title: "Corrected", render: (_: any, r: any) => pct(r.correctionPct) },
        { title: "Failed saves", render: (_: any, r: any) => pct(r.failurePct) },
        { title: "Duplicates blocked", dataIndex: "duplicatesPrevented", align: "right" as const },
        { title: "Abandoned", dataIndex: "abandoned", align: "right" as const },
        { title: "On mobile", render: (_: any, r: any) => pct(r.mobileShare) },
      ]} />
      <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>{q.data?.note} Prefilled = values from defaults, approved records, previous reports, templates, voice, OCR or Ask Span; corrected = prefilled values the user changed before saving.</Typography.Paragraph>
    </Card>
  </Space>;
}
