import { Alert, Button, Card, Segmented, Tag, Tooltip } from "antd";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import { Table } from "../../components/DataTable";
import PageHeader from "../../components/PageHeader";
import RegisterOverview from "../../components/RegisterOverview";
import { api, errorText } from "../../lib/api";
import { useCtx } from "../../lib/context";
import { inr } from "../po/PoDocument";

/** Accounts → Payments due: closed POs sent for vendor payment (received − advance = balance), with Make payment. */
const STATE: Record<string, [string, string]> = { pending: ["Pending", "orange"], in_progress: ["Payment in process", "blue"], paid: ["Paid", "green"], partial: ["Part paid", "gold"] };
export default function PaymentsDue() {
  const { project } = useCtx(); const nav = useNavigate(); const [tab, setTab] = useState("pending");
  const q = useQuery({ queryKey: ["payments-due", project?.id], queryFn: () => api<any>(`/purchase-orders/payments-due${project ? `?project=${project.id}` : ""}`) });
  const all = q.data?.items ?? []; const rows = tab === "all" ? all : all.filter((x: any) => x.state === tab);
  const sum = (l: any[]) => l.reduce((s, x) => s + Number(x.calc.balance || 0), 0);
  const pend = all.filter((x: any) => x.state === "pending");
  return <>
    <PageHeader title="Payments due" sub="POs sent by purchase for vendor payment" />
    {q.isError && <Alert type="error" message={errorText(q.error)} />}
    <RegisterOverview loading={q.isLoading} metrics={[
      { label: "To pay", value: pend.length, hint: inr(sum(pend), 0), tone: "amber" },
      { label: "In process", value: all.filter((x: any) => x.state === "in_progress").length, hint: "Payment raised", tone: "blue" },
      { label: "Paid", value: all.filter((x: any) => x.state === "paid").length, hint: "Bank confirmed", tone: "green" },
    ]} />
    <Card className="card" title={<Segmented value={tab} onChange={(v) => setTab(String(v))} options={[{ label: `Pending (${pend.length})`, value: "pending" }, { label: "In process", value: "in_progress" }, { label: "Paid", value: "paid" }, { label: "All", value: "all" }]} />}>
      <Table rowKey="id" loading={q.isLoading} dataSource={rows} scroll={{ x: 900 }} pagination={{ defaultPageSize: 20, hideOnSinglePage: true }}
        onRow={(r: any) => ({ onClick: () => nav(`/procurement/purchase-orders/${r.poId ?? r.id}`), style: { cursor: "pointer" } })}
        columns={[
          { title: "PO", render: (_, r: any) => <><b>{r.documentNo}</b> <Tag color={r.kind === "advance" ? "gold" : "blue"} style={{ marginLeft: 4 }}>{r.kind === "advance" ? "Advance" : "Final"}</Tag><div className="muted" style={{ fontSize: 11 }}>{r.project} · sent {dayjs(r.sentAt).format("DD MMM")} by {r.sentBy}</div></> },
          { title: "Vendor", render: (_, r: any) => <b>{r.vendor.name}</b> },
          { title: "Received", align: "right", render: (_, r: any) => r.kind === "advance" ? <span className="muted">PO {inr(r.calc.poTotal, 0)}</span> : inr(r.calc.receivedValue, 2) },
          { title: "Advance", align: "right", render: (_, r: any) => r.kind === "advance" ? <span className="muted">—</span> : Number(r.calc.advance) ? `− ${inr(r.calc.advance, 2)}` : "—" },
          { title: "Balance payable", align: "right", render: (_, r: any) => <b>{inr(r.calc.balance, 2)}</b> },
          { title: "Bank", render: (_, r: any) => r.bank?.accountNo ? <Tooltip title={[r.bank.accountName, r.bank.ifsc, r.bank.bankName].filter(Boolean).join(" · ")}>A/c …{String(r.bank.accountNo).slice(-4)}</Tooltip> : <span className="muted">Vendor master</span> },
          { title: "Status", render: (_, r: any) => <Tag color={STATE[r.state][1]}>{STATE[r.state][0]}</Tag> },
          { title: "", width: 150, render: (_, r: any) => r.payment && r.state !== "partial"
              ? <Button size="small" onClick={(e) => { e.stopPropagation(); nav(`/accounts/vendor-payments/${r.payment.id}`); }}>{r.payment.documentNo || "Open payment"}</Button>
              : q.data?.canPay && <Button size="small" type="primary" onClick={(e) => { e.stopPropagation(); nav(`/accounts/vendor-payments/new?vendor=${r.vendor.id}&amount=${r.remaining ?? r.calc.balance}&po=${encodeURIComponent(r.documentNo)}&poId=${r.poId ?? r.id}${r.kind === "advance" ? `&advanceId=${r.advanceId}&advance=1` : ""}`); }}>Make payment</Button> },
        ]} />
    </Card>
  </>;
}
