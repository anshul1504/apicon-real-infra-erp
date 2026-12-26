/** ⭐ FAC-01..06 Facility O&M: lift logbook (operator), ticket counter (collector), ticket checking (checker), breakdowns
 *  (maintenance), mess (chef) and setup (facility manager). Each person sees only the tabs their role allows; big one-tap
 *  actions so a lift operator or collector can work from a phone. */
import { useState } from "react";
import dayjs from "dayjs";
import { Alert, App, Button, Card, Empty, Form, Input, InputNumber, Modal, Radio, Select, Space, Switch, Tag } from "antd";
import { Table } from "../../components/DataTable";
import { CheckOutlined, PlusOutlined, ToolOutlined, WarningOutlined } from "@ant-design/icons";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorText, newKey } from "../../lib/api";
import PageHeader from "../../components/PageHeader";

const t = (v?: string) => (v ? dayjs(v).format("DD MMM, h:mm A") : "—");
const mins = (m: number) => (m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} m` : `${m} m`);
const rs = (v?: string | number | null) => (v == null ? "—" : `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`);
const COL: Record<string, string> = { open: "red", attending: "gold", fixed: "green", closed: "blue", verified: "green" };
const tag = (v: string) => <Tag color={COL[v]}>{v.replace(/^./, (c) => c.toUpperCase())}</Tag>;

type O = any;
const TABS: [string, string, (c: O) => boolean][] = [
  ["today", "Today", () => true],
  ["lift", "Lift logbook", (c) => c.liftLog || c.liftLogs],
  ["counter", "Ticket counter", (c) => c.counter || c.shifts],
  ["checks", "Ticket checking", (c) => c.check || c.checks],
  ["breakdowns", "Breakdowns", (c) => c.breakdowns],
  ["mess", "Mess & kitchen", (c) => c.mess || c.messList],
  ["setup", "Facilities & lifts", (c) => c.setup],
];

export default function Facility() {
  const { tab = "today" } = useParams();
  const nav = useNavigate();
  const ov = useQuery({ queryKey: ["facility"], queryFn: () => api<O>("/facility/overview"), refetchInterval: 60_000 });
  const d = ov.data, c = d?.can ?? {};
  const tabs = TABS.filter(([, , ok]) => ok(c));
  return (
    <>
      <PageHeader title="Facility O&M" crumbs={[{ label: "Facility O&M", to: "/facility" }, { label: tabs.find(([k]) => k === tab)?.[1] ?? "Today" }]}
        actions={<Radio.Group size="small" optionType="button" value={tab} onChange={(e) => nav(`/facility/${e.target.value}`)}
          options={tabs.map(([value, label]) => ({ value, label }))} />} />
      {ov.isError && <Alert type="error" showIcon message={errorText(ov.error)} />}
      {d && !d.facilities.length && (c.setup
        ? <Alert type="info" showIcon style={{ marginBottom: 16 }} message="Add the first facility (FOB / skywalk / building) and its lifts." action={<Button size="small" type="primary" onClick={() => nav("/facility/setup")}>Set up</Button>} />
        : <Alert type="info" showIcon style={{ marginBottom: 16 }} message="No facility is set up yet. Ask the facility manager / admin." />)}
      {d && (tab === "today" ? <Today d={d} /> : tab === "lift" ? <LiftBook d={d} /> : tab === "counter" ? <Counter d={d} /> : tab === "checks" ? <Checks d={d} />
        : tab === "breakdowns" ? <Breakdowns d={d} /> : tab === "mess" ? <Mess d={d} /> : tab === "setup" ? <Setup d={d} /> : null)}
    </>
  );
}

function useSave() {
  const qc = useQueryClient(); const { message } = App.useApp(); const [busy, setBusy] = useState(false);
  const run = async (path: string, body: O, ok: string) => {
    setBusy(true);
    try { const r = await api(path, { method: "POST", body, idempotencyKey: newKey() }); message.success(ok); qc.invalidateQueries({ queryKey: ["facility"] }); return r; }
    catch (e) { message.error(errorText(e)); return null; } finally { setBusy(false); }
  };
  return { run, busy };
}

const lifts = (d: O) => d.facilities.flatMap((f: O) => f.lifts.map((l: O) => ({ value: l.id, label: d.facilities.length > 1 ? `${l.code} · ${f.name}` : l.code })));
const facs = (d: O, tickets = false) => d.facilities.filter((f: O) => !tickets || f.hasTickets).map((f: O) => ({ value: f.id, label: f.name }));

function Stat({ label, value, tone }: { label: string; value: React.ReactNode; tone?: string }) {
  return <div className="fac-stat"><span>{label}</span><b style={tone ? { color: tone } : undefined}>{value}</b></div>;
}

function Today({ d }: { d: O }) {
  const c = d.can, nav = useNavigate();
  const stuck = (d.openBreakdowns ?? []).filter((b: O) => b.peopleStuck);
  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      {stuck.length > 0 && <Alert type="error" showIcon message={`People stuck: ${stuck.map((b: O) => b.lift).join(", ")}`} action={<Button size="small" danger onClick={() => nav("/facility/breakdowns")}>Open</Button>} />}
      <Card className="card"><div className="fac-stats">
        {c.liftLogs && <><Stat label="Lifts running" value={d.liftsRunning} /><Stat label="Trips today" value={d.tripsToday} /></>}
        {c.breakdowns && <Stat label="Open breakdowns" value={d.openBreakdowns?.length ?? 0} tone={d.openBreakdowns?.length ? "#DC3545" : undefined} />}
        {c.shifts && <><Stat label="Tickets today" value={d.ticketsToday} /><Stat label="Collected today" value={rs(d.collectedToday)} />{c.verify && <Stat label="Cash to verify" value={d.toVerify} tone={d.toVerify ? "#B7791F" : undefined} />}</>}
        {c.checks && <Stat label="Checked / without ticket" value={`${d.checksToday?.c ?? 0} / ${d.checksToday?.w ?? 0}`} />}
        {c.messList && <Stat label="Meals today" value={(d.mealsToday ?? []).reduce((s: number, m: O) => s + m.headcount, 0)} />}
      </div></Card>
      <div className="fac-actions">
        {c.liftLog && <Button size="large" type="primary" onClick={() => nav("/facility/lift")}>{d.myLog ? `My lift shift · ${d.myLog.lift}` : "Start lift shift"}</Button>}
        {c.counter && <Button size="large" type="primary" onClick={() => nav("/facility/counter")}>{d.myShift ? "My counter · close shift" : "Open ticket counter"}</Button>}
        {c.check && <Button size="large" type="primary" onClick={() => nav("/facility/checks")}>Record ticket check</Button>}
        {c.report && <Button size="large" danger icon={<WarningOutlined />} onClick={() => nav("/facility/breakdowns?report=1")}>Report breakdown</Button>}
        {c.mess && <Button size="large" type="primary" onClick={() => nav("/facility/mess")}>Add meal</Button>}
      </div>
    </Space>
  );
}

function LiftBook({ d }: { d: O }) {
  const { run, busy } = useSave(); const [f] = Form.useForm(); const [close, setClose] = useState<O>(); const [cf] = Form.useForm();
  const list = useQuery({ queryKey: ["facility", "logs"], enabled: d.can.liftLogs, queryFn: () => api<O>("/facility/lift-logs") });
  const my = d.myLog;
  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      {d.can.liftLog && (my
        ? <Card className="card" title={`Running · ${my.lift}`} extra={<Tag color="green">since {dayjs(my.startedAt).format("h:mm A")}</Tag>}>
            {my.notOk.length > 0 && <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={`Not OK at start: ${my.notOk.join(", ")} — sent to maintenance`} />}
            <Button size="large" type="primary" onClick={() => { setClose(my); cf.resetFields(); }}>Close shift</Button>
          </Card>
        : <Card className="card" title="Start lift shift">
            <Form form={f} layout="vertical" initialValues={{ shift: d.shift, liftId: lifts(d).length === 1 ? lifts(d)[0].value : undefined, checklist: Object.fromEntries(d.checks.map((x: O) => [x.value, "ok"])) }}
              onFinish={(v) => run("/facility/lift-logs", v, "Shift started")}>
              <Space wrap align="start">
                <Form.Item name="liftId" label="Lift" rules={[{ required: true, message: "Choose lift" }]}><Select style={{ width: 200 }} options={lifts(d)} /></Form.Item>
                <Form.Item name="shift" label="Shift"><Select style={{ width: 130 }} options={d.shifts} /></Form.Item>
              </Space>
              <div className="fac-checks">{d.checks.map((x: O) => (
                <Form.Item key={x.value} name={["checklist", x.value]} label={x.label} style={{ marginBottom: 8 }}>
                  <Radio.Group optionType="button" buttonStyle="solid" size="small" options={[{ value: "ok", label: "OK" }, { value: "not_ok", label: "Not OK" }]} />
                </Form.Item>))}</div>
              <Button size="large" type="primary" htmlType="submit" loading={busy}>Start shift</Button>
            </Form>
          </Card>)}
      {d.can.liftLogs && <Card className="card" title="Today's logbook">
        <Table rowKey="id" loading={list.isLoading} dataSource={list.data?.items ?? []} pagination={false} scroll={{ x: 700 }} columns={[
          { title: "Lift", dataIndex: "lift" }, { title: "Operator", dataIndex: "operator" }, { title: "Shift", dataIndex: "shift" },
          { title: "Start", dataIndex: "startedAt", render: (v) => dayjs(v).format("h:mm A") },
          { title: "Close", dataIndex: "closedAt", render: (v) => (v ? dayjs(v).format("h:mm A") : <Tag color="green">Running</Tag>) },
          { title: "Trips", dataIndex: "trips" },
          { title: "Checks", dataIndex: "notOk", render: (v: string[]) => (v.length ? <Tag color="red">{v.join(", ")}</Tag> : <Tag color="green">All OK</Tag>) },
          { title: "Remarks", dataIndex: "remarks" },
          { title: "", render: (_, r: O) => r.canClose && <Button size="small" onClick={() => { setClose(r); cf.resetFields(); }}>Close</Button> },
        ]} />
      </Card>}
      <Modal open={!!close} title={`Close shift · ${close?.lift ?? ""}`} onCancel={() => setClose(undefined)} okText="Close shift" confirmLoading={busy} onOk={() => cf.submit()}>
        <Form form={cf} layout="vertical" onFinish={async (v) => { if (await run(`/facility/lift-logs/${close.id}/close`, { ...v, expectedVersion: close.version }, "Shift closed")) { setClose(undefined); list.refetch(); } }}>
          <Form.Item name="trips" label="Trips in this shift" rules={[{ required: true, message: "Enter trips" }]}><InputNumber min={0} style={{ width: "100%" }} size="large" /></Form.Item>
          <Form.Item name="remarks" label="Remarks"><Input maxLength={500} placeholder="Optional" /></Form.Item>
        </Form>
      </Modal>
    </Space>
  );
}

function Counter({ d }: { d: O }) {
  const { run, busy } = useSave(); const [f] = Form.useForm(); const [cf] = Form.useForm(); const [closing, setClosing] = useState(false);
  const list = useQuery({ queryKey: ["facility", "shifts"], enabled: d.can.shifts, queryFn: () => api<O>("/facility/ticket-shifts") });
  const pending = useQuery({ queryKey: ["facility", "shifts", "closed"], enabled: d.can.verify, queryFn: () => api<O>("/facility/ticket-shifts?status=closed") });
  const fid = Form.useWatch("facilityId", f);
  useQuery({ queryKey: ["facility", "next", fid], enabled: !!fid && !d.myShift, queryFn: async () => { const r = await api<O>(`/facility/ticket-shifts/next-no?facility=${fid}`); if (r.openingNo != null && f.getFieldValue("openingNo") == null) f.setFieldsValue({ openingNo: r.openingNo }); return r; } });
  const my = d.myShift; const close = Form.useWatch([], cf) ?? {};
  const rate = Number(my?.rate ?? 0), tickets = close.closingNo != null && my ? Math.max(close.closingNo - my.openingNo, 0) : 0;
  const short = tickets * rate - Number(close.cash ?? 0) - Number(close.upi ?? 0);
  const verify = async (r: O) => { if (await run(`/facility/ticket-shifts/${r.id}/verify`, { expectedVersion: r.version }, "Cash verified")) { pending.refetch(); list.refetch(); } };
  const cols = [
    { title: "Date", dataIndex: "date", render: (v: string) => dayjs(v).format("DD MMM") }, { title: "Facility", dataIndex: "facility" }, { title: "Collector", dataIndex: "collector" }, { title: "Shift", dataIndex: "shift" },
    { title: "Tickets", render: (_: O, r: O) => `${r.openingNo} → ${r.closingNo ?? "…"} · ${r.tickets}` },
    { title: "Expected", dataIndex: "expected", render: rs }, { title: "Cash", dataIndex: "cash", render: rs }, { title: "UPI", dataIndex: "upi", render: rs },
    { title: "Short", dataIndex: "short", render: (v: string | null) => (v == null ? "—" : <b style={{ color: Number(v) > 0 ? "#DC3545" : Number(v) < 0 ? "#B7791F" : "#367A3F" }}>{rs(v)}</b>) },
    { title: "Status", dataIndex: "status", render: tag },
    { title: "", render: (_: O, r: O) => r.canVerify && <Button size="small" type="primary" icon={<CheckOutlined />} loading={busy} onClick={() => verify(r)}>Verify</Button> },
  ];
  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      {d.can.counter && (my
        ? <Card className="card" title={`Counter open · ${my.facility}`} extra={<Tag color="green">from ticket {my.openingNo} · {rs(my.rate)} each</Tag>}>
            {!closing ? <Button size="large" type="primary" onClick={() => { cf.resetFields(); setClosing(true); }}>Close shift</Button>
              : <Form form={cf} layout="vertical" onFinish={async (v) => { if (await run(`/facility/ticket-shifts/${my.id}/close`, { ...v, expectedVersion: my.version }, "Shift closed — hand over the cash")) setClosing(false); }}>
                  <Space wrap align="start">
                    <Form.Item name="closingNo" label="Next unused ticket no." rules={[{ required: true, message: "Enter ticket no." }]}><InputNumber min={my.openingNo} size="large" style={{ width: 200 }} /></Form.Item>
                    <Form.Item name="cash" label="Cash ₹" initialValue={0}><InputNumber min={0} size="large" style={{ width: 160 }} /></Form.Item>
                    <Form.Item name="upi" label="UPI ₹" initialValue={0}><InputNumber min={0} size="large" style={{ width: 160 }} /></Form.Item>
                  </Space>
                  <div className="fac-stats" style={{ marginBottom: 12 }}><Stat label="Tickets" value={tickets} /><Stat label="Expected" value={rs(tickets * rate)} />
                    <Stat label={short >= 0 ? "Short" : "Excess"} value={rs(Math.abs(short))} tone={short > 0 ? "#DC3545" : short < 0 ? "#B7791F" : "#367A3F"} /></div>
                  <Form.Item name="remarks" label="Remarks"><Input maxLength={500} placeholder={short ? "Reason for short / excess" : "Optional"} /></Form.Item>
                  <Space><Button onClick={() => setClosing(false)}>Back</Button><Button size="large" type="primary" htmlType="submit" loading={busy}>Close & hand over</Button></Space>
                </Form>}
          </Card>
        : <Card className="card" title="Open ticket counter">
            <Form form={f} layout="vertical" initialValues={{ shift: d.shift, facilityId: facs(d, true).length === 1 ? facs(d, true)[0].value : undefined }} onFinish={(v) => run("/facility/ticket-shifts", v, "Counter opened")}>
              <Space wrap align="start">
                <Form.Item name="facilityId" label="Facility" rules={[{ required: true, message: "Choose facility" }]}><Select style={{ width: 220 }} options={facs(d, true)} /></Form.Item>
                <Form.Item name="shift" label="Shift"><Select style={{ width: 130 }} options={d.shifts} /></Form.Item>
                <Form.Item name="openingNo" label="First ticket no." rules={[{ required: true, message: "Enter ticket no." }]}><InputNumber min={0} size="large" style={{ width: 180 }} /></Form.Item>
              </Space>
              <Button size="large" type="primary" htmlType="submit" loading={busy}>Open counter</Button>
            </Form>
          </Card>)}
      {d.can.verify && (pending.data?.items ?? []).length > 0 && <Card className="card" title="Cash to verify"><Table rowKey="id" dataSource={pending.data.items} pagination={false} scroll={{ x: 900 }} columns={cols} /></Card>}
      {d.can.shifts && <Card className="card" title="Today's counter shifts"><Table rowKey="id" loading={list.isLoading} dataSource={list.data?.items ?? []} pagination={false} scroll={{ x: 900 }} columns={cols} /></Card>}
    </Space>
  );
}

function Checks({ d }: { d: O }) {
  const { run, busy } = useSave(); const [f] = Form.useForm();
  const list = useQuery({ queryKey: ["facility", "checks"], enabled: d.can.checks, queryFn: () => api<O>("/facility/ticket-checks") });
  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      {d.can.check && <Card className="card" title="Record a checking round">
        <Form form={f} layout="vertical" initialValues={{ facilityId: facs(d, true).length === 1 ? facs(d, true)[0].value : undefined, withoutTicket: 0, fine: 0 }}
          onFinish={async (v) => { if (await run("/facility/ticket-checks", v, "Check recorded")) { f.resetFields(["checked", "withoutTicket", "fine", "remarks"]); list.refetch(); } }}>
          <Space wrap align="start">
            <Form.Item name="facilityId" label="Facility" rules={[{ required: true, message: "Choose facility" }]}><Select style={{ width: 220 }} options={facs(d, true)} /></Form.Item>
            <Form.Item name="checked" label="Passengers checked" rules={[{ required: true, message: "Enter count" }]}><InputNumber min={0} size="large" style={{ width: 170 }} /></Form.Item>
            <Form.Item name="withoutTicket" label="Without ticket"><InputNumber min={0} size="large" style={{ width: 150 }} /></Form.Item>
            <Form.Item name="fine" label="Fine collected ₹"><InputNumber min={0} size="large" style={{ width: 150 }} /></Form.Item>
          </Space>
          <Form.Item name="remarks" label="Remarks"><Input maxLength={500} placeholder="Optional" /></Form.Item>
          <Button size="large" type="primary" htmlType="submit" loading={busy}>Save</Button>
        </Form>
      </Card>}
      {d.can.checks && <Card className="card" title="Today's checks"><Table rowKey="id" loading={list.isLoading} dataSource={list.data?.items ?? []} pagination={false} columns={[
        { title: "Time", dataIndex: "checkedAt", render: (v) => dayjs(v).format("h:mm A") }, { title: "Facility", dataIndex: "facility" }, { title: "By", dataIndex: "by" },
        { title: "Checked", dataIndex: "checked" }, { title: "Without ticket", dataIndex: "withoutTicket" }, { title: "Fine", dataIndex: "fine", render: rs }, { title: "Remarks", dataIndex: "remarks" },
      ]} /></Card>}
    </Space>
  );
}

function Breakdowns({ d }: { d: O }) {
  const { run, busy } = useSave(); const [f] = Form.useForm(); const [fix, setFix] = useState<O>(); const [ff] = Form.useForm();
  const [report, setReport] = useState(new URLSearchParams(location.search).get("report") === "1");
  const list = useQuery({ queryKey: ["facility", "bd"], queryFn: () => api<O>("/facility/breakdowns") });
  const done = () => list.refetch();
  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      {d.can.report && (report
        ? <Card className="card" title="Report breakdown">
            <Form form={f} layout="vertical" initialValues={{ liftId: lifts(d).length === 1 ? lifts(d)[0].value : undefined, peopleStuck: false }}
              onFinish={async (v) => { if (await run("/facility/breakdowns", v, "Reported — maintenance alerted")) { f.resetFields(); setReport(false); done(); } }}>
              <Space wrap align="start">
                <Form.Item name="liftId" label="Lift" rules={[{ required: true, message: "Choose lift" }]}><Select style={{ width: 200 }} options={lifts(d)} /></Form.Item>
                <Form.Item name="peopleStuck" label="People stuck inside?" valuePropName="checked"><Switch /></Form.Item>
              </Space>
              <Form.Item name="issue" label="What happened" rules={[{ required: true, message: "Describe the problem" }]}><Input.TextArea rows={2} maxLength={500} placeholder="e.g. Door not closing at 2nd landing" /></Form.Item>
              <Space><Button onClick={() => setReport(false)}>Cancel</Button><Button size="large" danger type="primary" htmlType="submit" loading={busy}>Report</Button></Space>
            </Form>
          </Card>
        : <Button danger icon={<WarningOutlined />} onClick={() => setReport(true)}>Report breakdown</Button>)}
      <Card className="card" title="Breakdowns">
        <Table rowKey="id" loading={list.isLoading} dataSource={list.data?.items ?? []} pagination={{ defaultPageSize: 20, hideOnSinglePage: true }} scroll={{ x: 900 }} columns={[
          { title: "Lift", dataIndex: "lift" }, { title: "Issue", dataIndex: "issue", render: (v, r: O) => <>{r.peopleStuck && <Tag color="red">People stuck</Tag>}{v}</> },
          { title: "Reported", dataIndex: "reportedAt", render: (v, r: O) => <>{t(v)}<div className="muted">{r.reportedBy}</div></> },
          { title: "Status", dataIndex: "status", render: tag }, { title: "Down for", dataIndex: "downtimeMin", render: mins },
          { title: "Attended / action", render: (_, r: O) => <>{r.attendedBy}{r.actionTaken && <div className="muted">{r.actionTaken}</div>}</> },
          { title: "", render: (_, r: O) => <Space>
            {r.canAttend && <Button size="small" loading={busy} onClick={async () => { if (await run(`/facility/breakdowns/${r.id}/attend`, { expectedVersion: r.version }, "Marked attending")) done(); }}>Attend</Button>}
            {r.canFix && <Button size="small" type="primary" icon={<ToolOutlined />} onClick={() => { setFix(r); ff.resetFields(); }}>Fixed</Button>}
          </Space> },
        ]} />
      </Card>
      <Modal open={!!fix} title={`Fixed · ${fix?.lift ?? ""}`} onCancel={() => setFix(undefined)} okText="Mark fixed" confirmLoading={busy} onOk={() => ff.submit()}>
        <Form form={ff} layout="vertical" onFinish={async (v) => { if (await run(`/facility/breakdowns/${fix.id}/fix`, { ...v, expectedVersion: fix.version }, "Marked fixed")) { setFix(undefined); done(); } }}>
          <Form.Item name="actionTaken" label="What was done" rules={[{ required: true, message: "Write the action taken" }]}><Input.TextArea rows={3} maxLength={500} /></Form.Item>
        </Form>
      </Modal>
    </Space>
  );
}

function Mess({ d }: { d: O }) {
  const { run, busy } = useSave(); const [f] = Form.useForm();
  const list = useQuery({ queryKey: ["facility", "mess"], enabled: d.can.messList, queryFn: () => api<O>("/facility/mess") });
  const h = dayjs().hour(); const meal = h < 11 ? "breakfast" : h < 16 ? "lunch" : h < 19 ? "snacks" : "dinner";
  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      {d.can.mess && <Card className="card" title="Add meal">
        <Form form={f} layout="vertical" initialValues={{ meal }} onFinish={async (v) => { if (await run("/facility/mess", v, "Meal saved")) { f.resetFields(["menu", "headcount", "cost", "remarks"]); list.refetch(); } }}>
          <Space wrap align="start">
            <Form.Item name="meal" label="Meal"><Radio.Group optionType="button" buttonStyle="solid" options={d.meals} /></Form.Item>
            <Form.Item name="headcount" label="People served" rules={[{ required: true, message: "Enter count" }]}><InputNumber min={0} size="large" style={{ width: 150 }} /></Form.Item>
            <Form.Item name="cost" label="Cost ₹"><InputNumber min={0} size="large" style={{ width: 150 }} /></Form.Item>
          </Space>
          <Form.Item name="menu" label="Menu" rules={[{ required: true, message: "Write the menu" }]}><Input maxLength={300} placeholder="e.g. Dal, chawal, aloo sabzi, roti" /></Form.Item>
          <Button size="large" type="primary" htmlType="submit" loading={busy}>Save</Button>
        </Form>
      </Card>}
      {d.can.messList && <Card className="card" title="Last 7 days" extra={list.data && <span className="muted">{list.data.week.meals} meals · {list.data.week.plates} plates · {rs(list.data.week.cost)}</span>}>
        <Table rowKey="id" loading={list.isLoading} dataSource={list.data?.items ?? []} pagination={false} columns={[
          { title: "Date", dataIndex: "date", render: (v) => dayjs(v).format("DD MMM") }, { title: "Meal", dataIndex: "mealLabel" }, { title: "Menu", dataIndex: "menu" },
          { title: "People", dataIndex: "headcount" }, { title: "Cost", dataIndex: "cost", render: rs }, { title: "Per head", dataIndex: "perHead", render: rs }, { title: "By", dataIndex: "by" },
        ]} /></Card>}
    </Space>
  );
}

function Setup({ d }: { d: O }) {
  const { run, busy } = useSave(); const [f] = Form.useForm(); const [lf] = Form.useForm(); const [edit, setEdit] = useState<O | null>(null); const [liftFor, setLiftFor] = useState<O>();
  const open = (x: O | null) => { setEdit(x ?? {}); f.setFieldsValue(x ? { ...x, ticketRate: Number(x.ticketRate) } : { kind: "fob", hasTickets: true, active: true, ticketRate: 0, name: undefined, location: undefined }); };
  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      <Card className="card" title="Facilities & lifts" extra={<Button type="primary" icon={<PlusOutlined />} onClick={() => open(null)}>Add facility</Button>}>
        {!d.facilities.length ? <Empty description="No facility yet" /> : <Table rowKey="id" dataSource={d.facilities} pagination={false} columns={[
          { title: "Facility", dataIndex: "name", render: (v, r: O) => <><b>{v}</b><div className="muted">{r.kindLabel}{r.location && ` · ${r.location}`}</div></> },
          { title: "Ticket", render: (_, r: O) => (r.hasTickets ? rs(r.ticketRate) : "No ticket") },
          { title: "Lifts", dataIndex: "lifts", render: (l: O[]) => (l.length ? l.map((x) => <Tag key={x.id}>{x.code}</Tag>) : "—") },
          { title: "", render: (_, r: O) => <Space><Button size="small" onClick={() => { setLiftFor(r); lf.resetFields(); }}>Add lift</Button><Button size="small" onClick={() => open(r)}>Edit</Button></Space> },
        ]} />}
      </Card>
      <Modal open={!!edit} title={edit?.id ? "Edit facility" : "Add facility"} onCancel={() => setEdit(null)} okText="Save" confirmLoading={busy} onOk={() => f.submit()}>
        <Form form={f} layout="vertical" onFinish={async (v) => { if (await run("/facility/facilities", { ...v, ...(edit?.id ? { id: edit.id, expectedVersion: edit.version } : {}) }, "Saved")) setEdit(null); }}>
          <Form.Item name="name" label="Name" rules={[{ required: true, message: "Enter name" }]}><Input maxLength={120} placeholder="e.g. Railway station FOB" /></Form.Item>
          <Space wrap align="start">
            <Form.Item name="kind" label="Type"><Select style={{ width: 160 }} options={d.kinds} /></Form.Item>
            <Form.Item name="hasTickets" label="Ticketed" valuePropName="checked"><Switch /></Form.Item>
            <Form.Item name="ticketRate" label="Ticket ₹"><InputNumber min={0} style={{ width: 120 }} /></Form.Item>
          </Space>
          <Form.Item name="location" label="Location"><Input maxLength={200} placeholder="Optional" /></Form.Item>
          <Form.Item name="active" label="Active" valuePropName="checked"><Switch /></Form.Item>
        </Form>
      </Modal>
      <Modal open={!!liftFor} title={`Add lift · ${liftFor?.name ?? ""}`} onCancel={() => setLiftFor(undefined)} okText="Add" confirmLoading={busy} onOk={() => lf.submit()}>
        <Form form={lf} layout="vertical" onFinish={async (v) => { if (await run("/facility/lifts", { ...v, facilityId: liftFor.id }, "Lift added")) setLiftFor(undefined); }}>
          <Form.Item name="code" label="Lift no. / name" rules={[{ required: true, message: "Enter lift no." }]}><Input maxLength={30} placeholder="e.g. L1 (Platform 1 side)" /></Form.Item>
          <Space wrap><Form.Item name="make" label="Make"><Input maxLength={80} placeholder="Optional" /></Form.Item>
            <Form.Item name="capacity" label="Persons"><InputNumber min={0} max={100} /></Form.Item></Space>
        </Form>
      </Modal>
    </Space>
  );
}
