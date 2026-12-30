import { useEffect, useMemo, useState } from "react";
import DocChain from "../../components/DocChain";
import { Alert, App, Button, Card, Empty, Form, Input, InputNumber, Modal, Progress, Space, Tag, Timeline, Tooltip, Typography } from "antd";
import { Table } from "../../components/DataTable";
import { CheckOutlined, ThunderboltOutlined, TrophyFilled, WarningOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import { statusColor } from "../../lib/theme";
import PageHeader from "../../components/PageHeader";
import DocSteps, { AWARD_STEPS } from "../../components/DocSteps";
import { PrintButton } from '../../components/PrintDoc';

const inr = (v: string | number) => `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const num = (v: string | number) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });
const open_ = (ln: any) => Math.max(0, Number(ln.qty) - Number(ln.ordered || 0));
type Pick = { qty: number | null; reason: string };
type Decision = null | "approve" | "return" | "reject" | "cancel";

/** PR-04: normalised landed-cost comparison → (split) award with justification → award approver. */
export default function AwardWorkspace() {
  const { id } = useParams();
  const [sp] = useSearchParams();
  const pickId = sp.get("award");
  const nav = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [picks, setPicks] = useState<Record<string, Pick>>({});
  const [just, setJust] = useState("");
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [decision, setDecision] = useState<Decision>(null);
  const rfq = useQuery({ queryKey: ["rfq", id], queryFn: () => api<any>(`/rfqs/${id}`) });
  const q = useQuery({ queryKey: ["cmp", id, pickId], queryFn: () => api<any>(`/rfqs/${id}/comparison${pickId ? `?award=${pickId}` : ""}`), retry: false });
  const award = q.data?.award;
  const h = useQuery({ queryKey: ["award-h", award?.id], enabled: !!award?.id, queryFn: () => api<any>(`/awards/${award.id}/history`) });
  const allLines: any[] = q.data?.lines ?? [];
  const lines: any[] = allLines.filter((ln) => ln.offers.length > 0);  // items nobody quoted stay in the RFQ
  const unquoted = allLines.filter((ln) => ln.offers.length === 0);

  useEffect(() => {
    if (!q.data || dirty) return;
    const p: Record<string, Pick> = {};
    if (award) award.lines.forEach((l: any) => { p[l.quoteLineId] = { qty: Number(l.qty), reason: l.reason }; });
    else lines.forEach((ln) => { const l1 = ln.offers.find((o: any) => o.rank === 1); if (l1 && open_(ln) > 0) p[l1.quoteLineId] = { qty: open_(ln), reason: "" }; });
    setPicks(p); setJust(award?.justification ?? "");
  }, [q.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const editable = !!q.data?.canAward && (!award || award.permittedActions.includes("edit"));
  const can = (a: string) => !!award?.permittedActions.includes(a);
  const stats = useMemo(() => {
    let value = 0, l1 = 0, vendors = new Set<string>(), split = false, over = false, needReason = false, missingReason = false;
    lines.forEach((ln) => {
      const best = ln.offers.find((o: any) => o.rank === 1);
      if (best) l1 += Number(best.unitLanded) * open_(ln);
      let sum = 0, n = 0;
      ln.offers.forEach((o: any) => {
        const p = picks[o.quoteLineId];
        if (!p?.qty) return;
        sum += p.qty; n += 1; value += p.qty * Number(o.unitLanded); vendors.add(o.vendor.id);
        if (o.rank !== 1 || o.substitute) { needReason = true; if (!p.reason?.trim()) missingReason = true; }
      });
      if (n > 1) split = true;
      if (sum > open_(ln) + 1e-9) over = true;
    });
    return { value, l1, vendors: vendors.size, split, over, needReason, missingReason };
  }, [lines, picks]);

  const set = (qlId: string, patch: Partial<Pick>) => { setDirty(true); setPicks((p) => ({ ...p, [qlId]: { ...({ qty: null, reason: "" } as Pick), ...p[qlId], ...patch } })); };
  const allL1 = () => { const p: Record<string, Pick> = {}; lines.forEach((ln) => { const l1 = ln.offers.find((o: any) => o.rank === 1); if (l1 && open_(ln) > 0) p[l1.quoteLineId] = { qty: open_(ln), reason: "" }; }); setPicks(p); setDirty(true); };
  const refresh = () => { setDirty(false); ["cmp", "rfq", "rfqs", "awards"].forEach((k) => qc.invalidateQueries({ queryKey: [k] })); qc.invalidateQueries({ queryKey: ["award-h"] }); };

  const save = async (): Promise<any> => {
    const body = { justification: just, expectedVersion: award?.version, lines: Object.entries(picks).filter(([, p]) => p.qty && p.qty > 0).map(([k, p]) => ({ quoteLineId: k, qty: Number(p.qty).toFixed(3), reason: p.reason || "" })) };
    return api<any>(`/rfqs/${id}/award`, { method: "POST", body });
  };
  const onSave = async () => { setBusy(true); try { await save(); message.success("Award draft saved"); refresh(); } catch (e) { message.error(errorText(e)); } finally { setBusy(false); } };
  const onSubmit = async () => {
    setBusy(true);
    try {
      const a = dirty || !award ? await save() : award;
      await api(`/awards/${a.id}/transitions`, { method: "POST", body: { action: "submit", expectedVersion: a.version } });
      message.success("Award sent to the award approver"); refresh();
    } catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  const decide = async (note: string) => {
    try {
      await api(`/awards/${award.id}/transitions`, { method: "POST", body: { action: decision, expectedVersion: award.version, note } });
      message.success({ approve: "Award approved — ready for purchase order", return: "Returned to buyer", reject: "Award rejected", cancel: "Award cancelled" }[decision!]);
      setDecision(null); form.resetFields(); refresh();
    } catch (e) { message.error(errorText(e)); }
  };

  if (q.isError) return <Alert type="error" showIcon message={errorText(q.error)} action={<Button onClick={() => nav(`/procurement/rfqs/${id}`)}>Back to RFQ</Button>} />;
  if (!q.data || !rfq.data) return <Card loading />;
  const r = rfq.data;
  const status = award?.status ?? "draft";
  const diff = stats.value - stats.l1;

  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <PageHeader title={<Space wrap>Comparison & award {award && <Tag color={statusColor[award.status]}>{award.status.replace("_", " ")}</Tag>}
        <Typography.Text type="secondary" style={{ fontSize: 13, fontWeight: 400 }}>{award?.documentNo || (award ? "Draft" : "")}</Typography.Text></Space>}
        sub={`${r.documentNo} · ${r.title} · ${r.project.code}`}
        crumbs={[{ label: "Procurement" }, { label: "Quotation Comparison", to: "/procurement/comparison" }, { label: r.documentNo, to: `/procurement/rfqs/${id}` }, { label: "Award" }]}
        actions={<Space wrap><PrintButton to={`/print/comparative/${id}`} label="Comparative PDF"/>
          {editable && <Button icon={<ThunderboltOutlined />} onClick={allL1}>Award all to L1</Button>}
          {editable && <Button loading={busy} disabled={!dirty && !!award} onClick={onSave}>Save draft</Button>}
          {editable && <Button type="primary" loading={busy} disabled={stats.over || stats.missingReason || (stats.split && !just.trim()) || stats.vendors === 0} onClick={onSubmit}>Submit for approval</Button>}
          {can("approve") && <Button type="primary" icon={<CheckOutlined />} onClick={() => setDecision("approve")}>Approve award</Button>}
          {can("return") && <Button onClick={() => setDecision("return")}>Return</Button>}
          {can("reject") && <Button danger onClick={() => setDecision("reject")}>Reject</Button>}
          {can("cancel") && <Button danger type="text" onClick={() => setDecision("cancel")}>Cancel award</Button>}
        </Space>} />
      <DocChain type="award" id={award?.id} />

      <Card className="card doc-top">
        <DocSteps steps={AWARD_STEPS} status={status} />
        <div className="doc-stats">
          <div><span>Award value (landed)</span><b>{inr(Math.round(stats.value))}</b></div>
          <div><span>All-L1 benchmark</span><b>{inr(Math.round(stats.l1))}</b></div>
          <div><span>vs L1</span><b className={diff > 0.5 ? "aw-up" : "aw-ok"}>{Math.abs(diff) < 0.5 ? "At L1" : `${diff > 0 ? "+" : "−"}${inr(Math.round(Math.abs(diff)))} (${((Math.abs(diff) / (stats.l1 || 1)) * 100).toFixed(2)}%)`}</b></div>
          <div><span>Vendors</span><b>{stats.vendors}{stats.split && <Tag color="purple" style={{ marginLeft: 8 }}>Split</Tag>}</b></div>
        </div>
      </Card>

      {r.status === "awarded" && award?.status === "approved" && <Alert type="success" showIcon message="Award approved — convert the awarded quantities into purchase orders, one per vendor. Unawarded quantity went back to the indent for re-sourcing."
        action={<Space direction="vertical">{award.vendors.map((v: any) => <Button key={v.id} size="small" type="primary" onClick={() => nav(`/procurement/purchase-orders/new?award=${award.id}&vendor=${v.id}`)}>Raise PO · {v.name}</Button>)}</Space>} />}
      {award?.status === "returned" && <Alert type="warning" showIcon message="Returned by the award approver — revise and resubmit." description={h.data?.approvals?.at(-1)?.tasks?.find((t: any) => t.status === "returned")?.note} />}
      {stats.over && <Alert type="error" showIcon message="A line is awarded beyond its RFQ / indent balance." />}

      {(q.data?.vendors ?? []).length > 0 && (
        <Card className="card" title="Vendor summary" extra={<small className="muted">{lines.length} item(s) · ranked by L1 items, then landed total</small>}>
          <Table rowKey={(v: any) => v.vendor.id} pagination={false} size="small" dataSource={q.data.vendors} scroll={{ x: 900 }} columns={[
            { title: "Vendor", render: (_, v: any) => <div className="vd-name"><b>{v.vendor.name}</b><small>Rev {v.revision}{v.expired ? " · validity expired" : ""}{!v.eligible && !v.expired ? " · not eligible" : ""}</small></div> },
            { title: "Quoted", width: 100, align: "center", render: (_, v: any) => <span className={v.quoted < v.asked ? "aw-up" : ""}>{v.quoted} / {v.asked}</span> },
            { title: "L1 items", width: 90, align: "center", render: (_, v: any) => v.l1 ? <span className="aw-rank r1"><TrophyFilled />{v.l1}</span> : <span className="muted">0</span> },
            { title: "Landed total (quoted items)", width: 190, align: "right", render: (_, v: any) => <b>{inr(v.landed)}</b> },
            { title: "Max lead", width: 90, align: "right", render: (_, v: any) => `${v.leadMax} d` },
            { title: "Payment", render: (_, v: any) => v.paymentTerms || <span className="muted">—</span> },
            { title: "Delivery", render: (_, v: any) => v.deliveryTerms || <span className="muted">—</span> },
            { title: "Validity", width: 80, align: "right", render: (_, v: any) => `${v.validityDays} d` },
          ]} />
        </Card>
      )}

      {!pickId && (r.vendorPicks ?? []).map((a: any) => <Alert key={a.id} type={a.status === "in_review" ? "warning" : "success"} showIcon
        message={`${a.vendor?.name} · ${a.documentNo || "Award"} · ${a.items} item(s) · ${inr(a.total)} — ${a.status === "in_review" ? "awaiting approval" : a.status === "approved" ? "approved" : a.status}`}
        action={<Space>{a.status === "approved" && !a.poNo && <Button size="small" type="primary" onClick={() => nav(`/procurement/purchase-orders/new?award=${a.id}&vendor=${a.vendor?.id}`)}>Raise PO</Button>}
          <Button size="small" type={a.status === "in_review" ? "primary" : "default"} onClick={() => nav(`/procurement/rfqs/${id}/award?award=${a.id}`)}>{a.status === "in_review" ? "Open & approve" : "Open"}</Button></Space>} />)}
      {award?.vendorPick && <Alert type="info" showIcon message={`Create PO from ${award.vendors?.[0]?.name ?? "vendor"}'s bid — only the items ordered from this vendor are shown.`} />}
      {!award?.vendorPick && unquoted.length > 0 && <Alert type="warning" showIcon message={`${unquoted.length} item(s) without any quote stay in the RFQ: ${unquoted.map((l) => l.item.name).join(", ")}`} />}
      {lines.map((ln) => {
        const l1u = Number(ln.offers.find((o: any) => o.rank === 1)?.unitLanded || 0);
        const awarded = ln.offers.reduce((s: number, o: any) => s + (picks[o.quoteLineId]?.qty || 0), 0);
        const pct = Math.min(100, ((awarded + Number(ln.ordered || 0)) / Number(ln.qty)) * 100);
        return (
          <Card key={ln.id} className="card aw-line" title={<div className="aw-lh"><span className="no">{ln.lineNo}</span><div className="vd-name"><b>{ln.item.name}</b>{ln.spec && <span className="aw-size">Size / spec: {ln.spec}</span>}<small>{ln.item.code} · {ln.offers.filter((o: any) => o.altIndex == null).length} of {ln.asked} vendor(s) quoted</small></div></div>}
            extra={<div className="aw-meter"><span><b>{num(awarded)}</b> / {num(open_(ln))} {ln.uom} awarded{Number(ln.ordered) > 0 && <small className="muted"> · {num(ln.ordered)} already ordered via vendor PO</small>}</span><Progress percent={pct} showInfo={false} size="small" status={awarded > open_(ln) ? "exception" : pct === 100 ? "success" : "active"} /></div>}>
            {ln.missing.length > 0 && <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={`Not quoted by: ${ln.missing.join(", ")}`} />}
            {ln.offers.length === 0 ? <Empty description="No offers in the opening set" /> : (
              <Table rowKey="quoteLineId" pagination={false} dataSource={ln.offers} scroll={{ x: 1100 }} rowClassName={(o: any) => (picks[o.quoteLineId]?.qty ? "aw-picked" : !o.eligible ? "aw-off" : "")} columns={[
                { title: "Rank", width: 70, render: (_, o: any) => o.rank ? <span className={`aw-rank r${Math.min(o.rank, 3)}`}>{o.rank === 1 && <TrophyFilled />}L{o.rank}</span> : <Tag>{o.altIndex != null ? "Alt" : "—"}</Tag> },
                { title: "Vendor", width: 220, render: (_, o: any) => <div className="vd-name"><b>{o.vendor.name}</b><small>Rev {o.revision}{o.via === "buyer" ? " · offline" : ""}{o.isLate ? " · late (accepted)" : ""}</small>
                  <div style={{ marginTop: 2 }}>{o.instead && <div className="cmp-instead"><Tag color="volcano">Offered instead</Tag><small><span>Asked:</span> {ln.item.name}{ln.spec ? ` · ${ln.spec}` : ""}</small><small><span>Offers:</span> <b>{[o.offeredItem, o.offeredDetails?.make, o.offeredDetails?.model, o.offeredSpec].filter(Boolean).join(" · ")}</b></small>{o.remarks && <small className="muted">{o.remarks}</small>}</div>}{o.instead ? null : o.altIndex != null ? <><Tag color="gold">Alternative offer</Tag><small className="cmp-altoffer">{[o.offeredItem, o.offeredSpec].filter(Boolean).join(" · ")}</small></> : o.substitute && <Tooltip title={[o.offeredItem, o.offeredGrade && `Grade ${o.offeredGrade}`, o.offeredSpec].filter(Boolean).join(" · ")}><Tag color="orange">{o.offeredItem ? "Substitute" : "Different spec"}</Tag></Tooltip>}{o.expired && <Tag color="red">Validity expired</Tag>}{o.offeredDetails && Object.keys(o.offeredDetails).length > 0 && <small className="cmp-offer">{["make", "model", "phase", "capacity", "warranty"].map((k) => o.offeredDetails[k]).filter(Boolean).join(" · ")}</small>}{(o.alternatives ?? []).map((a: any, i: number) => <small key={i} className="cmp-altoffer">Alt: {[a.description, a.make, a.model, a.spec].filter(Boolean).join(" · ")} — ₹{Number(a.rate).toLocaleString("en-IN")}</small>)}{!o.eligible && !o.expired && <Tag color="red">Not eligible</Tag>}</div></div> },
                { title: `Rate (₹ / ${ln.uom})`, width: 150, align: "right", render: (_, o: any) => <div className="aw-num"><b>{inr(o.unitRateInr)}</b>{(o.currency !== "INR" || Number(o.uomFactor) !== 1) && <small>{o.currency} {num(o.rate)}{o.quoteUom ? ` / ${o.quoteUom}` : ""}{Number(o.uomFactor) !== 1 ? ` ÷ ${num(o.uomFactor)}` : ""}{o.currency !== "INR" ? ` × ${num(o.fxRate)}` : ""}</small>}</div> },
                { title: "GST", width: 110, align: "right", render: (_, o: any) => <div className="aw-num"><span>{inr(o.tax)}</span><small>{Number(o.taxPct)}%</small></div> },
                { title: "Freight", width: 110, align: "right", render: (_, o: any) => inr(o.freight) },
                { title: "Lead time", width: 90, align: "right", render: (_, o: any) => `${o.leadTimeDays} d` },
                { title: `Landed / ${ln.uom}`, width: 130, align: "right", render: (_, o: any) => <b className={o.rank === 1 ? "aw-best" : ""}>{inr(o.unitLanded)}</b> },
                { title: "vs L1", width: 90, align: "right", render: (_, o: any) => { const d = l1u ? ((Number(o.unitLanded) - l1u) / l1u) * 100 : 0; return o.rank === 1 ? <Tag color="green">L1</Tag> : !l1u ? "—" : <span className={d > 0 ? "aw-up" : "aw-ok"}>{d > 0 ? "+" : ""}{d.toFixed(1)}%</span>; } },
                { title: "Award qty", width: 150, render: (_, o: any) => <InputNumber size="small" min={0} max={open_(ln)} disabled={!editable || !o.eligible || open_(ln) <= 0} value={picks[o.quoteLineId]?.qty ?? undefined}
                  onChange={(v) => set(o.quoteLineId, { qty: v === null ? null : Number(v) })} addonAfter={ln.uom} style={{ width: "100%" }} placeholder="0" /> },
                { title: "Justification", width: 260, render: (_, o: any) => {
                  const p = picks[o.quoteLineId];
                  const need = !!p?.qty && (o.rank !== 1 || o.substitute);
                  if (!editable) return p?.reason ? <i>“{p.reason}”</i> : <span className="muted">—</span>;
                  return p?.qty ? <Input size="small" status={need && !p.reason?.trim() ? "error" : undefined} value={p.reason} onChange={(e) => set(o.quoteLineId, { reason: e.target.value })}
                    placeholder={need ? (o.altIndex != null ? "Why take the alternative?" : o.substitute ? "Why accept the substitute?" : `Why L${o.rank} over L1?`) : "Optional"} /> : <span className="muted">—</span>;
                } },
              ]} />
            )}
          </Card>
        );
      })}

      {(stats.split || just) && (
        <Card className="card" title={<><WarningOutlined style={{ color: "#7B4FC9" }} /> Split award justification</>}>
          {editable ? <Input.TextArea rows={3} value={just} status={stats.split && !just.trim() ? "error" : undefined} onChange={(e) => { setJust(e.target.value); setDirty(true); }}
            placeholder="e.g. Single vendor cannot supply 100 MT inside the pier P4 pour window — second source de-risks the casting cycle" /> : <p style={{ margin: 0 }}>{just || "—"}</p>}
        </Card>
      )}

      {award && (
        <Card className="card" title="Approval & audit trail">
          <Timeline items={(h.data?.audit ?? []).map((e: any) => ({ color: /approve/.test(e.action) ? "green" : /reject|cancel/.test(e.action) ? "red" : /return/.test(e.action) ? "orange" : "blue",
              children: <><b>{e.action.replace(/^(award|workflow)\./, "").replace(/_/g, " ")}</b>{e.actor && ` by ${e.actor}`} · {dayjs(e.at).format("DD MMM YYYY HH:mm")}{e.reason && <div><i>“{e.reason}”</i></div>}</> }))} />
        </Card>
      )}

      <Modal open={!!decision} title={{ approve: "Approve award", return: "Return award to buyer", reject: "Reject award", cancel: "Cancel award" }[decision ?? "approve"]}
        okText={{ approve: "Approve", return: "Return", reject: "Reject", cancel: "Cancel award" }[decision ?? "approve"]} okButtonProps={{ danger: decision === "reject" || decision === "cancel" }}
        onCancel={() => setDecision(null)} onOk={() => form.submit()} destroyOnHidden>
        <Form form={form} layout="vertical" onFinish={(v) => decide(v.note || "")}>
          {decision === "approve" && <Alert type="info" showIcon style={{ marginBottom: 12 }} message={`${stats.vendors} vendor(s) · ${inr(award?.total ?? 0)} landed. On approval the RFQ is marked awarded and any unawarded quantity returns to the indent.`} />}
          <Form.Item name="note" label={decision === "approve" ? "Note (optional)" : "Reason (audited)"} rules={decision === "approve" || (decision === "cancel" && award?.status === "draft") ? [] : [{ required: true, message: "A reason is required" }]}>
            <Input.TextArea rows={3} />
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  );
}
