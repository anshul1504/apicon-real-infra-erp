/** ⭐ SEC-09 / 10 Reception & courier: expected guests (pre-registered by staff), walk-ins, visitor pass, host replies, courier / dak register;
 *  plus "My visitors & courier" for every staff member (invite a guest, answer reception, see couriers waiting). Office = company in the header. */
import { useState } from "react";
import dayjs from "dayjs";
import { Alert, App, Button, Card, DatePicker, Empty, Form, Input, InputNumber, Modal, QRCode, Radio, Select, Space, Tabs, Tag } from "antd";
import { Table } from "../../components/DataTable";
import { CheckOutlined, DownloadOutlined, InboxOutlined, LogoutOutlined, PrinterOutlined, SendOutlined, UserAddOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorText, newKey } from "../../lib/api";
import { useCtx } from "../../lib/context";
import PageHeader from "../../components/PageHeader";
import RegisterOverview, { RegisterToolbar, searchRows } from "../../components/RegisterOverview";
import { downloadCsv } from "../contracts/WorkOrders";

const A = "/security";
const CRUMB = { label: "Security & Guards", to: "/security" };
const t = (v?: string) => (v ? dayjs(v).format("DD MMM, h:mm A") : "—");
const save = (path: string, body: any) => api<any>(path, { method: "POST", body, idempotencyKey: newKey() });
const RESP_COLOR: Record<string, string> = { coming: "green", send_up: "blue", wait: "gold", not_available: "red" };
const ST: Record<string, string> = { expected: "purple", in: "blue", out: "default", cancelled: "default", no_show: "default", received: "orange", handed_over: "green", dispatched: "blue", delivered: "green" };
const stTag = (v: string) => <Tag color={ST[v]}>{v.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase())}</Tag>;

/** Printable visitor pass (name, company, host, time, QR of the pass number). */
export function VisitorPass({ v, onClose }: { v: any; onClose: () => void }) {
  return <Modal open={!!v} title="Visitor pass" onCancel={onClose} width={420} footer={<Button type="primary" icon={<PrinterOutlined />} onClick={() => window.print()}>Print</Button>}>
    {v && <div className="visitor-pass">
      <div className="vp-head"><b>VISITOR</b><span>{v.documentNo}</span></div>
      <div className="vp-body"><div><h3>{v.name}</h3><p>{v.company || v.purposeLabel}</p><p>To meet: <b>{v.host || "—"}</b></p><p>In: {t(v.inAt)}{v.badgeNo ? ` · Badge ${v.badgeNo}` : ""}</p></div>
        <QRCode type="svg" value={v.documentNo} size={96} bordered={false} /></div>
      <div className="vp-foot">Wear this pass inside · return at the reception when leaving</div>
    </div>}
  </Modal>;
}

function WalkIn({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: (v: any) => void }) {
  const { entity } = useCtx(), [form] = Form.useForm(), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const people = useQuery({ queryKey: ["cal-people"], queryFn: () => api<any>("/calendar/people"), enabled: open });
  const meta = useQuery({ queryKey: ["vis-meta"], queryFn: () => api<any>(`${A}/visitors/mine`), enabled: open });
  const run = async (v: any) => { setBusy(true); setErr(""); try { onDone(await save(`${A}/visitors`, { ...v, entityId: entity?.id })); form.resetFields(); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); } };
  return <Modal open={open} title="Walk-in visitor" onCancel={onClose} onOk={() => form.submit()} okText="Check in & print pass" confirmLoading={busy} destroyOnHidden>
    {err && <Alert type="error" showIcon message={err} className="mb-12" />}
    <Form form={form} layout="vertical" onFinish={run} initialValues={{ purpose: "meeting", people: 1 }}>
      <Form.Item name="name" label="Visitor name" rules={[{ required: true }]}><Input autoFocus /></Form.Item>
      <Space.Compact className="full-width"><Form.Item name="mobile" label="Mobile" style={{ width: "50%" }}><Input inputMode="numeric" maxLength={10} /></Form.Item>
        <Form.Item name="company" label="Company / from" style={{ width: "50%" }}><Input /></Form.Item></Space.Compact>
      <Form.Item name="hostId" label="To meet"><Select showSearch allowClear optionFilterProp="label" options={(people.data?.items ?? []).map((p: any) => ({ value: p.id, label: p.jobTitle ? `${p.name} · ${p.jobTitle}` : p.name }))} /></Form.Item>
      <Form.Item name="purpose" label="Purpose"><Radio.Group optionType="button" size="small" options={(meta.data?.purposes ?? []).slice(0, 7)} /></Form.Item>
      <Space wrap><Form.Item name="people" label="People"><InputNumber min={1} max={200} /></Form.Item><Form.Item name="badgeNo" label="Badge"><Input style={{ width: 90 }} /></Form.Item>
        <Form.Item name="idType" label="ID shown"><Select allowClear style={{ width: 150 }} options={meta.data?.idTypes ?? []} /></Form.Item><Form.Item name="idNumber" label="ID no. (last 4 kept)"><Input /></Form.Item></Space>
    </Form>
  </Modal>;
}

export function Reception() {
  const { message } = App.useApp(), qc = useQueryClient(), { entity } = useCtx();
  const [tab, setTab] = useState("expected"), [text, setText] = useState(""), [walk, setWalk] = useState(false), [pass, setPass] = useState<any>(), [chk, setChk] = useState<any>(), [cform] = Form.useForm();
  const e = entity?.id ? `entity=${entity.id}&place=office` : "place=office";
  const path = tab === "expected" ? `${A}/visitors?${e}&status=expected&date=${dayjs().format("YYYY-MM-DD")}` : tab === "in" ? `${A}/visitors?${e}&status=in` : `${A}/visitors?${e}&status=out&date=${dayjs().format("YYYY-MM-DD")}`;
  const r = useQuery({ queryKey: ["reception", path], queryFn: () => api<any>(path), refetchInterval: 30_000 }), rows = searchRows(r.data?.items ?? [], text);
  const counts = useQuery({ queryKey: ["reception-dash", entity?.id], queryFn: () => api<any>(`${A}/dashboard`), refetchInterval: 30_000 }).data;
  const refresh = () => { qc.invalidateQueries({ queryKey: ["reception"] }); qc.invalidateQueries({ queryKey: ["reception-dash"] }); };
  const checkin = async (v: any) => { try { const d = await api<any>(`${A}/visitors/${chk.id}/checkin`, { method: "POST", body: { ...v, expectedVersion: chk.version } }); setChk(undefined); cform.resetFields(); refresh(); setPass(d); } catch (x) { message.error(errorText(x)); } };
  const out = async (x: any) => { try { await api(`${A}/visitors/${x.id}/out`, { method: "POST", body: { expectedVersion: x.version } }); message.success(`${x.name} left`); refresh(); } catch (y) { message.error(errorText(y)); } };
  const noShow = async (x: any) => { try { await api(`${A}/visitors/${x.id}/cancel`, { method: "POST", body: { expectedVersion: x.version, noShow: true } }); refresh(); } catch (y) { message.error(errorText(y)); } };
  return <Space direction="vertical" className="full-width">
    <PageHeader title="Reception" sub={`Front desk · ${entity?.name ?? "office"}`} crumbs={[CRUMB, { label: "Reception" }]}
      actions={<Space><Button icon={<InboxOutlined />} href="/security/courier">Courier</Button><Button type="primary" icon={<UserAddOutlined />} onClick={() => setWalk(true)}>Walk-in visitor</Button></Space>} />
    <RegisterOverview loading={!counts} metrics={[
      { label: "Expected today", value: counts?.expectedToday ?? 0, hint: "pre-registered by staff", tone: "blue", onClick: () => setTab("expected") },
      { label: "Inside now", value: counts?.visitorsInside ?? 0, hint: "visitors in the building", tone: "green", onClick: () => setTab("in") },
      { label: "Courier to hand over", value: counts?.couriersPending ?? 0, hint: "received, not collected", tone: counts?.couriersPending ? "amber" : "slate" },
    ]} />
    <Card className="card register-card">
      <RegisterToolbar title="Visitors" count={rows.length} text={text} onSearch={setText} onRefresh={() => r.refetch()} loading={r.isFetching}
        actions={<Button icon={<DownloadOutlined />} onClick={() => downloadCsv(`${A}/visitors?${e}&export=csv`, "reception-visitors.csv").catch((x) => message.error(errorText(x)))}>Export</Button>} />
      <Tabs activeKey={tab} onChange={setTab} items={[{ key: "expected", label: "Expected" }, { key: "in", label: "Inside now" }, { key: "out", label: "Left today" }]} />
      <Table rowKey="id" loading={r.isLoading} dataSource={rows} pagination={{ defaultPageSize: 20, hideOnSinglePage: true }} scroll={{ x: 860 }}
        locale={{ emptyText: <Empty description={tab === "expected" ? "No one expected — staff add guests from My visitors" : tab === "in" ? "Nobody inside" : "No visitors left today"} /> }}
        columns={[
          { title: "Visitor", render: (_: any, x: any) => <div className="vd-name"><b>{x.name}</b><small>{[x.company, x.mobile].filter(Boolean).join(" · ")}</small></div> },
          { title: "To meet", render: (_: any, x: any) => <div className="vd-name"><span>{x.host || "—"}</span>{x.hostResponse && <Tag color={RESP_COLOR[x.hostResponse]}>{x.hostResponseLabel}{x.hostNote ? ` · ${x.hostNote}` : ""}</Tag>}</div> },
          { title: tab === "expected" ? "Expected" : "In / out", render: (_: any, x: any) => tab === "expected" ? <span className={dayjs(x.expectedAt).isBefore(dayjs()) ? "text-danger" : ""}>{t(x.expectedAt)}</span> : <span>{t(x.inAt)}{x.outAt ? ` → ${t(x.outAt)}` : ""}</span> },
          { title: "Purpose", dataIndex: "purposeLabel" },
          { title: "", width: 240, render: (_: any, x: any) => <Space>
            {x.canCheckin && <Button size="small" type="primary" icon={<CheckOutlined />} onClick={() => setChk(x)}>Check in</Button>}
            {x.canCheckin && <Button size="small" onClick={() => noShow(x)}>No-show</Button>}
            {x.status === "in" && <Button size="small" icon={<PrinterOutlined />} onClick={() => setPass(x)}>Pass</Button>}
            {x.canCheckout && <Button size="small" icon={<LogoutOutlined />} onClick={() => out(x)}>Out</Button>}</Space> }]} />
    </Card>
    <WalkIn open={walk} onClose={() => setWalk(false)} onDone={(v) => { setWalk(false); refresh(); setPass(v); }} />
    <Modal open={!!chk} title={`Check in · ${chk?.name ?? ""}`} onCancel={() => setChk(undefined)} onOk={() => cform.submit()} okText="Check in & print pass" destroyOnHidden>
      <Form form={cform} layout="vertical" onFinish={checkin} initialValues={{ people: chk?.people ?? 1 }}>
        <Space wrap><Form.Item name="badgeNo" label="Badge"><Input style={{ width: 90 }} autoFocus /></Form.Item><Form.Item name="people" label="People"><InputNumber min={1} max={200} /></Form.Item></Space>
        <Space wrap><Form.Item name="idType" label="ID shown"><Select allowClear style={{ width: 150 }} options={r.data?.idTypes ?? []} /></Form.Item><Form.Item name="idNumber" label="ID no. (last 4 kept)"><Input /></Form.Item></Space>
        <Form.Item name="vehicleNo" label="Vehicle no."><Input /></Form.Item>
      </Form>
    </Modal>
    <VisitorPass v={pass} onClose={() => setPass(undefined)} />
  </Space>;
}

export function Courier() {
  const { message } = App.useApp(), qc = useQueryClient(), { entity } = useCtx();
  const [dir, setDir] = useState<"in" | "out">("in"), [pending, setPending] = useState(true), [text, setText] = useState(""), [open, setOpen] = useState(false), [hand, setHand] = useState<any>();
  const [form] = Form.useForm(), [hform] = Form.useForm(), [err, setErr] = useState("");
  const e = entity?.id ? `entity=${entity.id}&place=office` : "place=office";
  const path = `${A}/couriers?${e}&direction=${dir}${pending ? "&pending=1" : ""}`;
  const r = useQuery({ queryKey: ["courier", path], queryFn: () => api<any>(path) }), rows = searchRows(r.data?.items ?? [], text);
  const people = useQuery({ queryKey: ["cal-people"], queryFn: () => api<any>("/calendar/people"), enabled: open });
  const refresh = () => { qc.invalidateQueries({ queryKey: ["courier"] }); qc.invalidateQueries({ queryKey: ["reception-dash"] }); };
  const add = async (v: any) => { setErr(""); try { await save(`${A}/couriers`, { ...v, direction: dir, entityId: entity?.id }); message.success(dir === "in" ? "Courier received — the person is told" : "Courier dispatched"); setOpen(false); form.resetFields(); refresh(); } catch (x) { setErr(errorText(x)); } };
  const doHand = async (v: any) => { try { await api(`${A}/couriers/${hand.id}/handover`, { method: "POST", body: { ...v, expectedVersion: hand.version } }); setHand(undefined); hform.resetFields(); refresh(); } catch (x) { message.error(errorText(x)); } };
  return <Space direction="vertical" className="full-width">
    <PageHeader title="Courier & dak register" sub="Inward courier / letters for staff and outward dispatch with docket and proof of delivery" crumbs={[CRUMB, { label: "Courier" }]}
      actions={r.data?.canCreate && <Button type="primary" icon={dir === "in" ? <InboxOutlined /> : <SendOutlined />} onClick={() => { setErr(""); setOpen(true); }}>{dir === "in" ? "Courier received" : "Dispatch courier"}</Button>} />
    <Card className="card register-card">
      <RegisterToolbar title={dir === "in" ? "Inward" : "Outward"} count={rows.length} text={text} onSearch={setText} onRefresh={() => r.refetch()} loading={r.isFetching}
        actions={<Button icon={<DownloadOutlined />} onClick={() => downloadCsv(`${A}/couriers?${e}&export=csv`, "courier-register.csv").catch((x) => message.error(errorText(x)))}>Export</Button>}>
        <Space wrap><Radio.Group value={dir} onChange={(x) => setDir(x.target.value)} optionType="button" options={[{ value: "in", label: "Inward" }, { value: "out", label: "Outward" }]} />
          <Radio.Group value={pending} onChange={(x) => setPending(x.target.value)} optionType="button" options={[{ value: true, label: dir === "in" ? "Not handed over" : "Not delivered" }, { value: false, label: "All" }]} /></Space>
      </RegisterToolbar>
      <Table rowKey="id" loading={r.isLoading} dataSource={rows} pagination={{ defaultPageSize: 20, hideOnSinglePage: true }} scroll={{ x: 900 }} locale={{ emptyText: <Empty description="Nothing here" /> }}
        columns={[{ title: "No", render: (_: any, x: any) => <div className="vd-name"><span>{x.documentNo}</span><small>{t(x.at)}</small></div> },
          { title: dir === "in" ? "From" : "To", render: (_: any, x: any) => <div className="vd-name"><b>{x.party}</b><small>{x.itemLabel}{x.pieces > 1 ? ` · ${x.pieces} pcs` : ""}{x.subject ? ` · ${x.subject}` : ""}</small></div> },
          { title: "Courier / docket", render: (_: any, x: any) => [x.courier, x.docketNo].filter(Boolean).join(" · ") || "—" },
          { title: dir === "in" ? "For" : "Sent by", render: (_: any, x: any) => x.employee || x.department || "—" },
          { title: "State", render: (_: any, x: any) => <div className="vd-name">{stTag(x.status)}<small>{x.handedAt ? `${t(x.handedAt)}${x.handedTo ? ` · ${x.handedTo}` : ""}` : ""}</small></div> },
          { title: "", width: 150, render: (_: any, x: any) => x.canHand && <Button size="small" type="primary" onClick={() => setHand(x)}>{x.handLabel}</Button> }]} />
    </Card>
    <Modal open={open} title={dir === "in" ? "Courier received" : "Dispatch courier"} onCancel={() => setOpen(false)} onOk={() => form.submit()} okText="Save" destroyOnHidden>
      {err && <Alert type="error" showIcon message={err} className="mb-12" />}
      <Form form={form} layout="vertical" onFinish={add} initialValues={{ item: "document", pieces: 1 }}>
        <Form.Item name="party" label={dir === "in" ? "From" : "To"} rules={[{ required: true }]}><Input autoFocus placeholder={dir === "in" ? "NHAI PIU, vendor, bank…" : "PWD division, client, vendor…"} /></Form.Item>
        {dir === "out" && <Form.Item name="partyAddress" label="Address"><Input.TextArea rows={2} /></Form.Item>}
        <Form.Item name="employeeId" label={dir === "in" ? "For (person)" : "Sent by"} rules={[{ required: dir === "in", message: "Choose whom it is for" }]}>
          <Select showSearch allowClear optionFilterProp="label" options={(people.data?.items ?? []).map((p: any) => ({ value: p.id, label: p.jobTitle ? `${p.name} · ${p.jobTitle}` : p.name }))} /></Form.Item>
        <Form.Item name="item" label="Item"><Radio.Group optionType="button" size="small" options={r.data?.itemTypes ?? []} /></Form.Item>
        <Space wrap><Form.Item name="courier" label="Courier"><Select showSearch allowClear style={{ width: 190 }} options={(r.data?.couriers ?? []).map((c: string) => ({ value: c, label: c }))} /></Form.Item>
          <Form.Item name="docketNo" label="Docket / AWB no."><Input /></Form.Item><Form.Item name="pieces" label="Pieces"><InputNumber min={1} max={500} /></Form.Item></Space>
        <Form.Item name="subject" label="Subject / reference"><Input placeholder="RA bill 7, tender docs, cheque no…" /></Form.Item>
        {dir === "out" && <Form.Item name="cost" label="Cost (₹)"><InputNumber min={0} /></Form.Item>}
      </Form>
    </Modal>
    <Modal open={!!hand} title={hand?.handLabel} onCancel={() => setHand(undefined)} onOk={() => hform.submit()} destroyOnHidden>
      <Form form={hform} layout="vertical" onFinish={doHand}><Form.Item name="handedTo" label={hand?.direction === "in" ? "Collected by (blank = the person it was for)" : "Proof of delivery / received by"}><Input /></Form.Item></Form>
    </Modal>
  </Space>;
}

/** Every staff member: invite guests, answer reception when they arrive, see couriers waiting at the desk. */
export function MyVisitors() {
  const { message } = App.useApp(), qc = useQueryClient(), { entities, entity } = useCtx();
  const [open, setOpen] = useState(false), [form] = Form.useForm(), [err, setErr] = useState("");
  const v = useQuery({ queryKey: ["my-visitors"], queryFn: () => api<any>(`${A}/visitors/mine`), refetchInterval: 30_000 });
  const c = useQuery({ queryKey: ["my-couriers"], queryFn: () => api<any>(`${A}/couriers/mine`) });
  const places = entities.flatMap((e) => [{ value: `e:${e.id}`, label: `${e.name} — office` }, ...e.projects.map((p) => ({ value: `p:${p.id}`, label: `${p.code} · ${p.name}` }))]);
  const refresh = () => qc.invalidateQueries({ queryKey: ["my-visitors"] });
  const invite = async (x: any) => { setErr(""); const [k, id] = String(x.place).split(":"); try {
    await api(`${A}/visitors/invite`, { method: "POST", body: { ...x, place: undefined, entityId: k === "e" ? id : undefined, projectId: k === "p" ? id : undefined, expectedAt: x.expectedAt.toISOString() } });
    message.success("Reception will expect your guest"); setOpen(false); form.resetFields(); refresh(); } catch (y) { setErr(errorText(y)); } };
  const reply = async (x: any, response: string) => { try { await api(`${A}/visitors/${x.id}/respond`, { method: "POST", body: { expectedVersion: x.version, response } }); message.success("Reception told"); refresh(); } catch (y) { message.error(errorText(y)); } };
  const cancel = async (x: any) => { try { await api(`${A}/visitors/${x.id}/cancel`, { method: "POST", body: { expectedVersion: x.version } }); refresh(); } catch (y) { message.error(errorText(y)); } };
  const waiting = (c.data?.items ?? []).filter((x: any) => x.status === "received");
  return <Space direction="vertical" className="full-width">
    <PageHeader title="My visitors & courier" sub="Tell reception who is coming; answer when they arrive; collect couriers waiting for you" crumbs={[{ label: "My visitors & courier" }]}
      actions={<Button type="primary" icon={<UserAddOutlined />} onClick={() => { setErr(""); setOpen(true); form.setFieldsValue({ place: entity ? `e:${entity.id}` : undefined, purpose: "meeting", people: 1, expectedAt: dayjs().add(1, "hour").startOf("hour") }); }}>Invite visitor</Button>} />
    {waiting.length > 0 && <Alert type="warning" showIcon message={`${waiting.length} courier${waiting.length > 1 ? "s" : ""} waiting for you at reception`} description={waiting.map((x: any) => `${x.itemLabel} from ${x.party}`).join(" · ")} />}
    <Card className="card register-card" title={<span>My visitors <span className="muted">· {v.data?.items?.length ?? 0}</span></span>}>
      <Table rowKey="id" loading={v.isLoading} dataSource={v.data?.items ?? []} pagination={{ defaultPageSize: 15, hideOnSinglePage: true }} locale={{ emptyText: <Empty description="No visitors — invite one so reception expects them" /> }}
        columns={[{ title: "Visitor", render: (_: any, x: any) => <div className="vd-name"><b>{x.name}</b><small>{[x.company, x.place].filter(Boolean).join(" · ")}</small></div> },
          { title: "When", render: (_: any, x: any) => x.inAt ? `In ${t(x.inAt)}${x.outAt ? ` → ${t(x.outAt)}` : ""}` : `Expected ${t(x.expectedAt)}` },
          { title: "State", render: (_: any, x: any) => <Space>{stTag(x.status)}{x.hostResponse && <Tag color={RESP_COLOR[x.hostResponse]}>{x.hostResponseLabel}</Tag>}</Space> },
          { title: "", width: 330, render: (_: any, x: any) => <Space wrap>
            {x.isHost && x.status === "in" && (v.data?.responses ?? []).map((o: any) => <Button key={o.value} size="small" type={o.value === "coming" ? "primary" : "default"} onClick={() => reply(x, o.value)}>{o.label}</Button>)}
            {x.canCancel && <Button size="small" onClick={() => cancel(x)}>Cancel</Button>}</Space> }]} />
    </Card>
    <Card className="card register-card" title={<span>My courier <span className="muted">· {c.data?.items?.length ?? 0}</span></span>}>
      <Table rowKey="id" loading={c.isLoading} dataSource={c.data?.items ?? []} pagination={{ defaultPageSize: 10, hideOnSinglePage: true }} locale={{ emptyText: <Empty description="No courier" /> }}
        columns={[{ title: "No", dataIndex: "documentNo" }, { title: "From / to", render: (_: any, x: any) => <div className="vd-name"><b>{x.party}</b><small>{x.itemLabel}{x.subject ? ` · ${x.subject}` : ""}</small></div> },
          { title: "Courier", render: (_: any, x: any) => [x.courier, x.docketNo].filter(Boolean).join(" · ") || "—" }, { title: "Date", dataIndex: "at", render: t }, { title: "State", dataIndex: "status", render: stTag }]} />
    </Card>
    <Modal open={open} title="Invite visitor" onCancel={() => setOpen(false)} onOk={() => form.submit()} okText="Tell reception" destroyOnHidden>
      {err && <Alert type="error" showIcon message={err} className="mb-12" />}
      <Form form={form} layout="vertical" onFinish={invite}>
        <Form.Item name="name" label="Visitor name" rules={[{ required: true }]}><Input autoFocus /></Form.Item>
        <Space.Compact className="full-width"><Form.Item name="company" label="Company / from" style={{ width: "50%" }}><Input /></Form.Item>
          <Form.Item name="mobile" label="Mobile" style={{ width: "50%" }}><Input inputMode="numeric" maxLength={10} /></Form.Item></Space.Compact>
        <Form.Item name="expectedAt" label="Coming at" rules={[{ required: true }]}><DatePicker showTime={{ minuteStep: 15, format: "h:mm A" }} format="DD MMM YYYY, h:mm A" disabledDate={(d) => d.isBefore(dayjs().startOf("day"))} /></Form.Item>
        <Form.Item name="place" label="Where" rules={[{ required: true }]}><Select options={places} /></Form.Item>
        <Space wrap><Form.Item name="purpose" label="Purpose"><Select style={{ width: 170 }} options={v.data?.purposes ?? []} /></Form.Item><Form.Item name="people" label="People"><InputNumber min={1} max={200} /></Form.Item>
          <Form.Item name="vehicleNo" label="Vehicle no."><Input /></Form.Item></Space>
      </Form>
    </Modal>
  </Space>;
}
