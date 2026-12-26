import { Button, Card, Form, Input, Select, Tag, Tooltip } from "antd";
import { Table, type BulkAction } from "../../components/DataTable";
import { BankOutlined, CheckCircleFilled, CheckOutlined, DownloadOutlined, PlusOutlined, SearchOutlined, SendOutlined, StopOutlined, TagsOutlined, UndoOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { statusColor } from "../../lib/theme";
import PageHeader from "../../components/PageHeader";
import { exportRegister } from "../../components/RegisterOverview";

export const VENDOR_TYPES = [
  { value: "supplier", label: "Material supplier" }, { value: "contractor", label: "Sub-contractor" },
  { value: "service", label: "Service provider" }, { value: "transporter", label: "Transporter" },
  { value: "equipment", label: "Equipment / crane hire" },
];
const label = (s: string) => s.replace("_", " ");
const TILES: [string, string, string][] = [
  ["active", "Active", "Award eligible"], ["in_review", "In review", "Awaiting compliance"],
  ["draft", "Drafts", "Not yet submitted"], ["returned", "Returned", "Needs correction"],
  ["blocked", "Blocked", "No new awards"], ["bankPending", "Bank changes", "Waiting for checker"],
];

export default function VendorList() {
  const nav = useNavigate();
  const { me } = useCtx();
  const [sp, setSp] = useSearchParams();
  const f = { status: sp.get("status") || "", type: sp.get("type") || "", q: sp.get("q") || "", bankPending: sp.get("bankPending") || "", category: sp.get("category") || "" };
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); v ? n.set(k, v) : n.delete(k); if (k === "status") n.delete("bankPending"); setSp(n, { replace: true }); };
  const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString();
  const list = useQuery({ queryKey: ["vendors", qs], queryFn: () => api<any>(`/vendors${qs ? `?${qs}` : ""}`) });
  const sum = useQuery({ queryKey: ["vendors-summary"], queryFn: () => api<Record<string, number>>("/vendors/summary") });
  const cats = useQuery({ queryKey: ["vendor-cats"], queryFn: () => api<any[]>("/vendors/categories") });
  const rows = list.data?.items ?? [];
  const canCreate = !!me?.roles.some((r) => r === "VENDOR_ADMIN" || r === "SUPER_ADMIN");
  const has = (...rs: string[]) => !!me?.roles.some((r) => r === "SUPER_ADMIN" || rs.includes(r));
  const qc = useQueryClient();
  const refresh = () => { qc.invalidateQueries({ queryKey: ["vendors"] }); qc.invalidateQueries({ queryKey: ["vendors-summary"] }); };
  const move = (x: any, action: string, note = "") => api(`/vendors/${x.id}/transitions`, { method: "POST", body: { action, note, expectedVersion: x.version } });
  const reason = <Form.Item name="note" label="Reason" rules={[{ required: true, message: "Write the reason" }]}><Input.TextArea rows={2} maxLength={300} /></Form.Item>;
  // bulk on ticked vendors — role-wise; the server checks every vendor again
  const bulk: BulkAction<any>[] = [
    ...(has("VENDOR_ADMIN") ? [
      { key: "cat", label: "Add category", icon: <TagsOutlined />, when: (x: any) => !["in_review", "rejected"].includes(x.status),
        run: (x: any, v: any) => api(`/vendors/${x.id}`, { method: "PATCH", body: { categoryIds: [...new Set([...(x.categoryIds ?? []), ...v.categoryIds])], expectedVersion: x.version } }),
        form: <Form.Item name="categoryIds" label="Categories to add" rules={[{ required: true, message: "Choose at least one" }]}>
          <Select mode="multiple" options={(cats.data ?? []).map((c: any) => ({ value: String(c.id), label: c.name }))} /></Form.Item> },
      { key: "submit", label: "Submit for review", icon: <SendOutlined />, when: (x: any) => ["draft", "returned"].includes(x.status), confirm: "Send the selected drafts to compliance review?",
        run: (x: any) => move(x, "submit") },
    ] : []),
    ...(has("PROCUREMENT_APPROVER") ? [{ key: "approve", label: "Approve", icon: <CheckOutlined />, when: (x: any) => x.status === "in_review", confirm: "Approve the selected vendors?",
      run: (x: any) => move(x, "approve") }] : []),
    ...(has("VENDOR_ADMIN", "PROCUREMENT_APPROVER") ? [
      { key: "block", label: "Block", icon: <StopOutlined />, danger: true, when: (x: any) => x.status === "active", form: reason, run: (x: any, v: any) => move(x, "block", v.note) },
      { key: "unblock", label: "Unblock", icon: <UndoOutlined />, when: (x: any) => x.status === "blocked", form: reason, run: (x: any, v: any) => move(x, "unblock", v.note) },
    ] : []),
  ];

  return (
    <>
      <PageHeader title="Vendor Database" sub="Suppliers, sub-contractors, service providers, transporters and crane hire — onboarded, verified and award-eligible"
        crumbs={[{ label: "Vendors" }, { label: "Vendor Database" }]}
        actions={<>
          <Button icon={<DownloadOutlined />} disabled={!rows.length} onClick={() => exportRegister("Vendors", rows.map((r: any) => ({ vendorNo: r.documentNo, legalName: r.legalName, company: r.entityCode, type: r.vendorTypeLabel, gstin: r.gstin, pan: r.pan, categories: (r.categories ?? []).join(", "), city: r.city, contact: r.primaryContact?.name, phone: r.primaryContact?.phone, status: r.status, awardEligible: r.awardEligible ? "Yes" : "No" })))}>Export</Button>
          {canCreate && <Button type="primary" icon={<PlusOutlined />} onClick={() => nav("new")}>New vendor</Button>}</>} />

      <div className="vd-tiles">
        {TILES.map(([k, t, s]) => {
          const on = k === "bankPending" ? f.bankPending === "1" : f.status === k;
          return (
            <button key={k} className={`vd-tile ${on ? "on" : ""} t-${k}`}
              onClick={() => (k === "bankPending" ? (() => { const n = new URLSearchParams(sp); n.delete("status"); on ? n.delete("bankPending") : n.set("bankPending", "1"); setSp(n, { replace: true }); })() : set("status", on ? "" : k))}>
              <b>{sum.data?.[k] ?? 0}</b><span>{t}</span><small>{s}</small>
            </button>
          );
        })}
      </div>

      <Card className="card">
        <div className="vd-filters">
          <Input allowClear prefix={<SearchOutlined />} placeholder="Search name, GSTIN, PAN, city, scope…" defaultValue={f.q}
            onChange={(e) => { if (!e.target.value) set("q", ""); }} onPressEnter={(e) => set("q", (e.target as HTMLInputElement).value.trim())} style={{ maxWidth: 360 }} />
          <Select allowClear placeholder="All types" value={f.type || undefined} onChange={(v) => set("type", v ?? "")} options={VENDOR_TYPES} style={{ width: 210 }} />
          <Select allowClear placeholder="All categories" value={f.category || undefined} onChange={(v) => set("category", v ?? "")} style={{ width: 190 }}
            options={(cats.data ?? []).map((c: any) => ({ value: String(c.id), label: c.name }))} />
          <Select allowClear placeholder="All statuses" value={f.status || undefined} onChange={(v) => set("status", v ?? "")} style={{ width: 170 }}
            options={["draft", "in_review", "returned", "active", "blocked", "rejected"].map((s) => ({ value: s, label: label(s) }))} />
        </div>
        <Table pagination={{defaultPageSize:20,showSizeChanger:true,pageSizeOptions:[20,50,100],hideOnSinglePage:true}} rowKey="id" bulk={bulk} onBulkDone={refresh} loading={list.isLoading} dataSource={rows} scroll={{ x: 1180 }}
          onRow={(r: any) => ({ onClick: () => nav(r.id), className: "clickable-row" })}
          locale={{ emptyText: f.q || f.status || f.type || f.category ? "No vendors match these filters" : "No vendors yet" }}
          columns={[
            { title: "Vendor", width: 280, render: (_, r: any) => <div className="vd-name"><b>{r.legalName}</b><small>{r.documentNo || "Draft"} · {r.entityCode}</small></div> },
            { title: "Type", dataIndex: "vendorTypeLabel", width: 170 },
            { title: "GSTIN", dataIndex: "gstin", width: 170, render: (v) => v || <span className="muted">—</span> },
            { title: "Categories", dataIndex: "categories", render: (c: string[]) => c.length ? c.map((x) => <Tag key={x}>{x}</Tag>) : <span className="muted">—</span> },
            { title: "City", dataIndex: "city", width: 120 },
            { title: "Contact", dataIndex: "primaryContact", render: (c) => c ? <div className="vd-name"><span>{c.name}</span><small>{c.phone}</small></div> : <span className="muted">—</span> },
            { title: "Status", dataIndex: "status", width: 150, render: (v, r: any) => <span className="vd-status">
              <Tag color={statusColor[v]}>{label(v)}</Tag>
              {r.awardEligible && <Tooltip title="Award eligible"><CheckCircleFilled className="ok" /></Tooltip>}
              {v === "blocked" && <Tooltip title="Blocked — no new awards"><StopOutlined className="bad" /></Tooltip>}
              {r.bankChangePending && <Tooltip title="Bank change waiting for checker"><BankOutlined className="warn" /></Tooltip>}
            </span> },
          ]} />
      </Card>
    </>
  );
}
