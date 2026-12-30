import { useEffect, useState } from "react";
import { Alert, App, Button, Card, Empty, Form, Segmented, Select, Space, Spin, Switch, TimePicker } from "antd";
import { CheckOutlined, ClearOutlined, MailOutlined, SettingOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import PageHeader from "../../components/PageHeader";
import { NotificationItem, useNotifications } from "../../components/NotificationCenter";
import { api, errorText } from "../../lib/api";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** /notifications — the full notification centre. */
export function NotificationsPage() {
  const nav = useNavigate(), qc = useQueryClient();
  const [tab, setTab] = useState("all");
  const q = useNotifications(tab, 200), d = q.data;
  const read = async (body: any) => { await api("/notifications/read", { method: "POST", body }); qc.invalidateQueries({ queryKey: ["notifications"] }); };
  const clear = async (body: any) => { await api("/notifications/clear", { method: "POST", body }); qc.invalidateQueries({ queryKey: ["notifications"] }); };
  return <Space direction="vertical" size="middle" className="full-width">
    <PageHeader title="Notifications" sub="Approvals, reminders and alerts" crumbs={[{ label: "Workspace" }, { label: "Notifications" }]}
      actions={<Space wrap><Button icon={<CheckOutlined />} disabled={!d?.unread} onClick={() => read({ all: true })}>Mark all read</Button><Button icon={<ClearOutlined />} disabled={!(d?.items ?? []).length} onClick={() => clear({ all: true })}>Clear all</Button><Link to="/me/notifications"><Button icon={<SettingOutlined />}>Settings</Button></Link></Space>} />
    {q.isError && <Alert type="error" showIcon message={errorText(q.error)} />}
    <Card className="card">
      <Segmented value={tab} onChange={v => setTab(String(v))} options={[{ label: "All", value: "all" }, { label: "Unread", value: "unread" }, { label: "Approvals & reminders", value: "approval" }, { label: "Alerts", value: "alert" }]} />
      <div className="nc-list page">{q.isLoading ? <Spin /> : !(d?.items ?? []).length ? <Empty description="No notifications" /> :
        d.items.map((n: any) => <NotificationItem key={n.id} n={n} onClear={x => clear({ ids: [x.id] })} onOpen={x => { if (!x.read) read({ ids: [x.id] }); if (x.link) nav(x.link); }} />)}</div>
    </Card>
  </Space>;
}

function Days({ value = [], onChange }: { value?: string[]; onChange?: (v: string[]) => void }) {
  return <div className="day-pills">{DAYS.map((l, i) => { const k = String(i), on = value.includes(k);
    return <button type="button" key={k} className={on ? "on" : ""} aria-pressed={on} onClick={() => onChange?.(on ? value.filter(x => x !== k) : [...value, k].sort())}>{l}</button>; })}</div>;
}
const Row = ({ title, sub, children }: { title: string; sub?: string; children: React.ReactNode }) =>
  <div className="set-row"><div className="set-label"><b>{title}</b>{sub && <small>{sub}</small>}</div><div className="set-control">{children}</div></div>;

/** /me/notifications — when and how BridgeLink emails you. */
export function NotificationSettings() {
  const { message } = App.useApp(), [form] = Form.useForm(), qc = useQueryClient();
  const q = useQuery({ queryKey: ["notify-prefs"], queryFn: () => api<any>("/notifications/preferences") }), d = q.data;
  const [busy, setBusy] = useState(false), [err, setErr] = useState("");
  useEffect(() => { if (d) form.setFieldsValue({ ...d, digestTime: dayjs(d.digestTime, "HH:mm"), quiet: d.quietStart ? [dayjs(d.quietStart, "HH:mm"), dayjs(d.quietEnd, "HH:mm")] : [dayjs("21:00", "HH:mm"), dayjs("07:00", "HH:mm")], quietOn: !!d.quietStart, digestDays: d.digestDays.split("") }); }, [d, form]);
  const enabled = Form.useWatch("emailEnabled", form), quietOn = Form.useWatch("quietOn", form), digestOn = Form.useWatch("emailDigest", form);
  const save = async (v: any) => {
    setBusy(true); setErr("");
    try {
      await api("/notifications/preferences", { method: "PUT", body: { emailEnabled: v.emailEnabled, emailApprovals: v.emailApprovals, emailReminders: v.emailReminders, emailAlerts: v.emailAlerts, emailDigest: v.emailDigest,
        reminderEveryHours: v.reminderEveryHours, digestTime: v.digestTime.format("HH:mm"), digestDays: (v.digestDays ?? []).join(""),
        quietStart: v.quietOn && v.quiet ? v.quiet[0].format("HH:mm") : null, quietEnd: v.quietOn && v.quiet ? v.quiet[1].format("HH:mm") : null } });
      message.success("Settings saved"); qc.invalidateQueries({ queryKey: ["notify-prefs"] });
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  const test = async () => { try { const r: any = await api("/notifications/test-email", { method: "POST" }); message.success(`Test summary sent to ${r.sentTo}`); } catch (e) { message.error(errorText(e)); } };
  return <Space direction="vertical" size="middle" className="full-width">
    <PageHeader title="Notification settings" sub="Email, reminders and daily summary (IST)" crumbs={[{ label: "My profile" }, { label: "Notification settings" }]}
      actions={<Space wrap><Button icon={<MailOutlined />} onClick={test} disabled={!d?.mailable}>Send test</Button><Button type="primary" loading={busy} onClick={() => form.submit()} disabled={!d}>Save</Button></Space>} />
    {q.isLoading && <Card className="card"><Spin /></Card>}
    {d && !d.mailable && <Alert type="warning" showIcon message="No deliverable email on your profile — only in-app notifications are active." />}
    {err && <Alert type="error" showIcon message={err} />}
    {d && <Form form={form} layout="vertical" onFinish={save} className="set-form">
      <Card className="card" title="Email" extra={d.email && <span className="set-email"><MailOutlined /> {d.email}</span>}>
        <Row title="Email notifications" sub="Master switch for all emails"><Form.Item name="emailEnabled" valuePropName="checked" noStyle><Switch /></Form.Item></Row>
        <Row title="Approval requests" sub="When a document needs your decision"><Form.Item name="emailApprovals" valuePropName="checked" noStyle><Switch disabled={!enabled} /></Form.Item></Row>
        <Row title="Reminders" sub="While an approval stays pending"><Form.Item name="emailReminders" valuePropName="checked" noStyle><Switch disabled={!enabled} /></Form.Item></Row>
        <Row title="Alerts" sub="QC, snags, BG / document expiry, IT tickets"><Form.Item name="emailAlerts" valuePropName="checked" noStyle><Switch disabled={!enabled} /></Form.Item></Row>
        <Row title="Daily summary" sub="One email with all pending items"><Form.Item name="emailDigest" valuePropName="checked" noStyle><Switch disabled={!enabled} /></Form.Item></Row>
      </Card>
      <Card className="card" title="Schedule">
        <Row title="Reminder interval" sub="From submission time"><Form.Item name="reminderEveryHours" noStyle>
          <Select style={{ width: 160 }} options={(d.reminderChoices ?? []).map((h: number) => ({ value: h, label: h < 24 ? `Every ${h} hours` : h === 24 ? "Every day" : `Every ${h / 24} days` }))} /></Form.Item></Row>
        <Row title="Daily summary time"><Form.Item name="digestTime" noStyle rules={[{ required: true }]}><TimePicker format="HH:mm" minuteStep={15} needConfirm={false} allowClear={false} disabled={!digestOn} style={{ width: 160 }} /></Form.Item></Row>
        <Row title="Summary days"><Form.Item name="digestDays" noStyle rules={[{ required: true, type: "array", min: 1, message: "Pick at least one day" }]}><Days /></Form.Item></Row>
        <Row title="Quiet hours" sub="Emails wait until quiet hours end">
          <Space wrap><Form.Item name="quietOn" valuePropName="checked" noStyle><Switch /></Form.Item>
            <Form.Item name="quiet" noStyle><TimePicker.RangePicker format="HH:mm" minuteStep={15} order={false} needConfirm={false} allowClear={false} disabled={!quietOn} style={{ width: 220 }} /></Form.Item></Space></Row>
        {d.lastDigestOn && <div className="set-foot">Last summary: {dayjs(d.lastDigestOn).format("DD MMM YYYY")}</div>}
      </Card>
    </Form>}
  </Space>;
}
