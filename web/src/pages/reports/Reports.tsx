/** Reports module: Report Center (every MIS / register / statement the user can open), Exports log, Audit trail (NFR-03). */
import { useMemo, useState } from "react";
import { Alert, Button, Card, Col, DatePicker, Drawer, Empty, Input, Row, Segmented, Select, Space, Tag, Typography } from "antd";
import { Table } from "../../components/DataTable";
import { DownloadOutlined, FileSearchOutlined, ReloadOutlined, RightOutlined, SearchOutlined } from "@ant-design/icons";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import dayjs, { Dayjs } from "dayjs";
import { api, errorText } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { navFor } from "../../lib/nav";
import PageHeader from "../../components/PageHeader";
import RegisterOverview from "../../components/RegisterOverview";

const REPORTISH = /report|mis|register|statement|dashboard|ledger|balance|cash flow|trial|ageing|aging|forecast|analysis|summary|history|reconciliation|p&l|profit|cost to complete|schedule vs|gantt|stock|count|compliance|tds|gst/i;
const stamp = (v: string) => dayjs(v).format("DD MMM YYYY, h:mm A");

export function ReportCenter() {
  const { me } = useCtx();
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const groups = useMemo(() => navFor(me?.modules).flatMap(s => s.items).filter(m => m.module && m.module !== "reports" && m.children?.length).map(m => ({
    m, reports: (m.children ?? []).filter(c => c.ready && (REPORTISH.test(c.label) || REPORTISH.test(c.group ?? ""))),
  })).filter(g => g.reports.length), [me?.modules]);
  const t = q.trim().toLowerCase();
  const shown = groups.map(g => ({ ...g, reports: g.reports.filter(r => !t || `${r.label} ${r.group} ${g.m.label}`.toLowerCase().includes(t)) })).filter(g => g.reports.length);
  const total = groups.reduce((n, g) => n + g.reports.length, 0);
  return <Space direction="vertical" size="middle" className="full-width">
    <PageHeader title="Report Center" sub={`${total} reports across ${groups.length} modules`}
      crumbs={[{ label: "Reports", to: "/reports" }, { label: "Report Center" }]}
      actions={<Space wrap><Input allowClear prefix={<SearchOutlined />} placeholder="Find a report" aria-label="Find a report" value={q} onChange={e => setQ(e.target.value)} style={{ width: 240 }} />
        <Button onClick={() => nav("/reports/exports")}>Exports</Button>{me?.modules?.includes("settings") && <Button onClick={() => nav("/reports/audit")}>Audit trail</Button>}</Space>} />
    {shown.length === 0 ? <Card className="card"><Empty description={q ? `No report matches “${q}”` : "No reports for your roles"} /></Card> :
      <div className="report-masonry">{shown.map(({ m, reports }) => <section key={m.key} className="report-group">
        <header><span className="report-ic" style={{ background: m.color }}>{m.icon}</span><b>{m.label}</b><em>{reports.length}</em></header>
        {reports.map(r => <button key={r.key} className="report-row" onClick={() => nav(r.key)}>
          <span className="rl">{r.label}</span><RightOutlined />
        </button>)}
      </section>)}</div>}
  </Space>;
}

export function ExportsLog() {
  const [scope, setScope] = useState<"mine" | "all">("mine");
  const [range, setRange] = useState<[Dayjs, Dayjs]>([dayjs().subtract(30, "day"), dayjs()]);
  const qs = `scope=${scope}&from=${range[0].format("YYYY-MM-DD")}&to=${range[1].format("YYYY-MM-DD")}`;
  const q = useQuery({ queryKey: ["export-log", qs], queryFn: () => api<any>(`/export-log?${qs}`) });
  const rows: any[] = q.data?.items ?? [];
  return <Space direction="vertical" size="middle" className="full-width">
    <PageHeader title="Exports" sub="Downloads and prints"
      crumbs={[{ label: "Reports", to: "/reports" }, { label: "Exports" }]}
      actions={<Space wrap>{q.data?.canSeeAll && <Segmented value={scope} onChange={v => setScope(v as any)} options={[{ value: "mine", label: "My exports" }, { value: "all", label: "Everyone" }]} />}
        <DatePicker.RangePicker allowClear={false} value={range} onChange={v => v && setRange(v as any)} format="DD MMM YYYY" />
        <Button icon={<ReloadOutlined />} aria-label="Refresh" onClick={() => q.refetch()} /></Space>} />
    {q.isError && <Alert type="error" showIcon message={errorText(q.error)} />}
    <RegisterOverview loading={q.isLoading} metrics={[{ label: "Downloads", value: rows.filter(r => r.kind !== "Print / PDF").length, hint: "CSV / Excel / PDF", tone: "blue" },
      { label: "Prints / PDFs", value: rows.filter(r => r.kind === "Print / PDF").length, hint: "Printed records", tone: "green" },
      { label: "People", value: new Set(rows.map(r => r.actor)).size, hint: scope === "all" ? "Who exported" : "You", tone: "slate" },
      { label: "Period", value: `${range[1].diff(range[0], "day") + 1} days`, hint: `${range[0].format("DD MMM")} – ${range[1].format("DD MMM")}`, tone: "amber" }]} />
    <Card className="card"><Table rowKey="id" loading={q.isLoading} dataSource={rows} scroll={{ x: 820 }} pagination={{ pageSize: 20, hideOnSinglePage: true }}
      locale={{ emptyText: <Empty description="No exports in this period" /> }} columns={[
        { title: "When", dataIndex: "at", width: 190, render: stamp },
        ...(scope === "all" ? [{ title: "By", dataIndex: "actor" }] : []),
        { title: "File / record", render: (_: any, r: any) => <div className="vd-name"><b>{r.name}</b><small>{r.path}{r.query ? `?${r.query}` : ""}</small></div> },
        { title: "Type", dataIndex: "kind", width: 120, render: (v: string) => <Tag color={v === "Print / PDF" ? "geekblue" : v === "Excel" ? "green" : "default"}>{v}</Tag> },
        { title: "Size", dataIndex: "bytes", width: 100, align: "right" as const, render: (v: number | null) => v == null ? "—" : v > 1048576 ? `${(v / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(v / 1024))} KB` },
      ]} /></Card>
  </Space>;
}

export function AuditTrail() {
  const [f, setF] = useState<Record<string, string>>({ from: dayjs().subtract(7, "day").format("YYYY-MM-DD"), to: dayjs().format("YYYY-MM-DD") });
  const [sel, setSel] = useState<any>();
  const params = new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString();
  const facets = useQuery({ queryKey: ["audit-facets"], queryFn: () => api<any>("/audit-events/facets"), retry: false });
  const q = useInfiniteQuery({ queryKey: ["audit", params], initialPageParam: "", retry: false,
    queryFn: ({ pageParam }) => api<any>(`/audit-events?${params}${pageParam ? `&cursor=${pageParam}` : ""}`), getNextPageParam: (p: any) => p.nextCursor ?? undefined });
  const rows: any[] = q.data?.pages.flatMap(p => p.items) ?? [];
  const set = (k: string, v?: string) => setF(s => ({ ...s, [k]: v ?? "" }));
  const download = async () => {
    const b = await api<Blob>(`/audit-events/export?${params}`, { responseType: "blob" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = `audit-trail-${dayjs().format("YYYY-MM-DD")}.csv`; a.click(); URL.revokeObjectURL(a.href);
  };
  if (facets.isError) return <Space direction="vertical" className="full-width"><PageHeader title="Audit trail" crumbs={[{ label: "Reports", to: "/reports" }, { label: "Audit trail" }]} />
    <Alert type="info" showIcon message={errorText(facets.error)} description="The audit trail is open to auditors and company administrators. Ask your administrator if you need access." /></Space>;
  return <Space direction="vertical" size="middle" className="full-width">
    <PageHeader title="Audit trail" sub="All changes, approvals, sign-ins and exports"
      crumbs={[{ label: "Reports", to: "/reports" }, { label: "Audit trail" }]}
      actions={<Space><Button icon={<ReloadOutlined />} aria-label="Refresh" onClick={() => q.refetch()} /><Button icon={<DownloadOutlined />} onClick={download}>Export CSV</Button></Space>} />
    <Card className="card"><div className="register-filters audit-filters">
      <DatePicker.RangePicker allowClear={false} format="DD MMM YYYY" value={[dayjs(f.from), dayjs(f.to)]} onChange={v => { if (v) { set("from", v[0]!.format("YYYY-MM-DD")); set("to", v[1]!.format("YYYY-MM-DD")); } }} />
      <Select aria-label="Person" allowClear showSearch optionFilterProp="label" placeholder="Anyone" style={{ minWidth: 180 }} value={f.actor || undefined} onChange={v => set("actor", v)}
        options={(facets.data?.actors ?? []).map((a: any) => ({ value: a.id, label: a.name }))} />
      <Select aria-label="Action" allowClear showSearch placeholder="Any action" style={{ minWidth: 180 }} value={f.action || undefined} onChange={v => set("action", v)}
        options={(facets.data?.actions ?? []).map((a: string) => ({ value: a, label: a.replace(/_/g, " ") }))} />
      <Select aria-label="Record type" allowClear showSearch placeholder="Any record type" style={{ minWidth: 200 }} value={f.objectType || undefined} onChange={v => set("objectType", v)}
        options={(facets.data?.objectTypes ?? []).map((a: string) => ({ value: a, label: a }))} />
      <Input.Search allowClear placeholder="Record id, reason, trace id…" aria-label="Search audit" style={{ maxWidth: 280 }} onSearch={v => set("q", v)} />
    </div></Card>
    {q.isError && <Alert type="error" showIcon message={errorText(q.error)} />}
    <Card className="card"><Table rowKey="id" size="middle" loading={q.isLoading} dataSource={rows} pagination={false} scroll={{ x: 980 }} onRow={r => ({ onClick: () => setSel(r), style: { cursor: "pointer" } })}
      locale={{ emptyText: <Empty description="No events for these filters" /> }} columns={[
        { title: "When", dataIndex: "at", width: 180, render: stamp },
        { title: "Who", render: (_: any, r: any) => <div className="vd-name"><b>{r.actor}</b><small>{r.role || "—"}{r.onBehalfOf ? ` · for ${r.onBehalfOf}` : ""}</small></div> },
        { title: "Action", dataIndex: "action", render: (v: string) => <Tag>{v}</Tag> },
        { title: "Record", render: (_: any, r: any) => <div className="vd-name"><span>{r.objectType || "—"}</span><small>{r.link ? <Link to={r.link} onClick={e => e.stopPropagation()}>{r.objectId}</Link> : r.objectId}{r.version ? ` · v${r.version}` : ""}</small></div> },
        { title: "Reason", dataIndex: "reason", ellipsis: true },
      ]} />
      {q.hasNextPage && <div style={{ textAlign: "center", marginTop: 12 }}><Button loading={q.isFetchingNextPage} onClick={() => q.fetchNextPage()}>Load older events</Button></div>}
    </Card>
    <Drawer open={!!sel} onClose={() => setSel(undefined)} width={Math.min(560, window.innerWidth)} title={<Space><FileSearchOutlined />{sel?.action}</Space>}>
      {sel && <Space direction="vertical" className="full-width">
        <Typography.Text>{stamp(sel.at)} · {sel.actor}{sel.role ? ` (${sel.role})` : ""}</Typography.Text>
        <Typography.Text type="secondary">{sel.objectType} {sel.objectId}{sel.version ? ` · version ${sel.version}` : ""}{sel.traceId ? ` · trace ${sel.traceId}` : ""}</Typography.Text>
        {sel.reason && <Alert type="info" message={sel.reason} />}
        {sel.link && <Link to={sel.link}>Open record</Link>}
        <pre className="audit-json">{JSON.stringify(sel.data ?? {}, null, 2)}</pre>
      </Space>}
    </Drawer>
  </Space>;
}
