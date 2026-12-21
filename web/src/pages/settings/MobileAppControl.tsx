/** MB-ADMIN: administrator controls the BridgeLink Android app from the server — no new APK needed. */
import { useEffect, useState } from "react";
import { Alert, App as AntApp, Button, Card, Col, DatePicker, Input, InputNumber, Row, Segmented, Select, Space, Switch, Tag, Typography } from "antd";
import { ArrowDownOutlined, ArrowUpOutlined, CloseOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import PageHeader from "../../components/PageHeader";

type Cfg = Record<string, any>;

export default function MobileAppControl() {
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["mobile-app-config"], queryFn: () => api<Cfg>("/settings/mobile-app"), retry: false });
  const [f, setF] = useState<Cfg | null>(null);
  useEffect(() => { if (q.data) setF(q.data); }, [q.data]);
  const save = useMutation({
    mutationFn: (body: Cfg) => api<Cfg>("/settings/mobile-app", { method: "PUT", body }),
    onSuccess: d => { qc.setQueryData(["mobile-app-config"], d); setF(d); message.success("Saved — phones pick it up within a minute"); },
    onError: e => message.error(errorText(e)),
  });
  if (q.isError) return <Alert type="error" showIcon message={errorText(q.error)} />;
  if (!f) return <Card className="card" loading />;
  const set = (k: string, v: any) => setF({ ...f, [k]: v });
  const cat = f.catalog;
  const dirty = JSON.stringify({ ...f, catalog: 0 }) !== JSON.stringify({ ...q.data, catalog: 0 });
  const qa: string[] = f.quickActions;
  const move = (i: number, d: number) => { const a = [...qa]; [a[i], a[i + d]] = [a[i + d], a[i]]; set("quickActions", a); };
  const qaLabel = (k: string) => cat.quickActions.find((x: any) => x.key === k)?.label ?? k;
  const submit = () => save.mutate({
    expectedVersion: f.version, minVersionCode: f.minVersionCode, latestVersionCode: f.latestVersionCode, updateUrl: f.updateUrl || "",
    updateMessage: f.updateMessage || "", maintenance: f.maintenance, maintenanceMessage: f.maintenanceMessage || "", announcement: f.announcement || "",
    announcementTone: f.announcementTone, announcementUntil: f.announcementUntil || null, features: f.features, quickActions: qa,
    hiddenModules: f.hiddenModules, blockedRoles: f.blockedRoles, supportPhone: f.supportPhone || "", supportEmail: f.supportEmail || "",
  });
  const status = f.maintenance ? <Tag color="red">Maintenance</Tag> : f.minVersionCode > 1 ? <Tag color="gold">Update forced ≥ v{f.minVersionCode}</Tag> : <Tag color="green">Live</Tag>;

  return <Space direction="vertical" size="middle" className="full-width">
    <PageHeader title="Mobile app" sub="Control the BridgeLink Android app from here. Changes reach every phone without a new install."
      crumbs={[{ label: "Settings" }, { label: "Mobile app" }]}
      actions={<Space>{status}<Button onClick={() => setF(q.data!)} disabled={!dirty}>Discard</Button>
        <Button type="primary" onClick={submit} loading={save.isPending} disabled={!dirty}>Save</Button></Space>} />
    <div className="mac-masonry">
        <Card className="card" title="Availability" size="small">
          <Space direction="vertical" className="full-width">
            <Space><Switch checked={f.maintenance} onChange={v => set("maintenance", v)} aria-label="Maintenance mode" /><b>Maintenance mode</b>
              <Typography.Text type="secondary">Admins still get in</Typography.Text></Space>
            {f.maintenance && <Input value={f.maintenanceMessage} onChange={e => set("maintenanceMessage", e.target.value)} maxLength={300} placeholder="Message on phones (e.g. Back by 6 pm)" />}
            <Typography.Text strong>Announcement banner</Typography.Text>
            <Input.TextArea value={f.announcement} onChange={e => set("announcement", e.target.value)} maxLength={300} autoSize={{ minRows: 1, maxRows: 3 }} placeholder="Shown on every phone's home screen" />
            {f.announcement && <Space wrap>
              <Segmented value={f.announcementTone} onChange={v => set("announcementTone", v)} options={[{ value: "info", label: "Info" }, { value: "warning", label: "Warning" }, { value: "danger", label: "Urgent" }]} />
              <DatePicker showTime={{ format: "HH:mm" }} format="DD MMM YYYY, HH:mm" placeholder="Show until (optional)" value={f.announcementUntil ? dayjs(f.announcementUntil) : null}
                onChange={d => set("announcementUntil", d ? d.toISOString() : null)} />
            </Space>}
          </Space>
        </Card>
        <Card className="card" title="App version" size="small">
          <Row gutter={12}>
            <Col span={12}><Typography.Text type="secondary">Minimum version</Typography.Text>
              <InputNumber className="full-width" min={1} value={f.minVersionCode} onChange={v => set("minVersionCode", v ?? 1)} /></Col>
            <Col span={12}><Typography.Text type="secondary">Latest version</Typography.Text>
              <InputNumber className="full-width" min={1} value={f.latestVersionCode} onChange={v => set("latestVersionCode", v ?? 1)} /></Col>
          </Row>
          <Typography.Text type="secondary" className="mac-note">Below minimum: app is blocked until updated. Below latest: “update available” note.</Typography.Text>
          {(f.minVersionCode > 1 || f.latestVersionCode > 1) && <Space direction="vertical" className="full-width" style={{ marginTop: 10 }}>
            <Input value={f.updateUrl} onChange={e => set("updateUrl", e.target.value)} placeholder="Download link (Play Store / APK URL)" />
            <Input value={f.updateMessage} onChange={e => set("updateMessage", e.target.value)} maxLength={300} placeholder="Update message (optional)" />
          </Space>}
        </Card>
        <Card className="card" title="Features" size="small">
          <div className="mac-grid">{cat.features.map((x: any) =>
            <label key={x.key} className="mac-feat"><Switch size="small" checked={f.features[x.key] !== false} onChange={v => set("features", { ...f.features, [x.key]: v })} />{x.label}</label>)}</div>
          <Typography.Text type="secondary" className="mac-note">Off = hidden in the app and refused by the server for the app. The web ERP is not affected.</Typography.Text>
        </Card>
        <Card className="card" title="Home quick actions" size="small" extra={<Button size="small" type="link" onClick={() => set("quickActions", ["modules", "tasks", "approvals", "material_request", "dpr", "snag", "leave", "machine_log", "helpdesk"])}>Default</Button>}>
          {qa.map((k, i) => <div key={k} className="mac-row"><span className="mac-n">{i + 1}</span><span className="mac-l">{qaLabel(k)}</span>
            <Button size="small" type="text" icon={<ArrowUpOutlined />} disabled={i === 0} onClick={() => move(i, -1)} aria-label="Move up" />
            <Button size="small" type="text" icon={<ArrowDownOutlined />} disabled={i === qa.length - 1} onClick={() => move(i, 1)} aria-label="Move down" />
            <Button size="small" type="text" icon={<CloseOutlined />} onClick={() => set("quickActions", qa.filter(x => x !== k))} aria-label="Remove" /></div>)}
          {qa.length < 12 && <Select className="full-width" style={{ marginTop: 8 }} placeholder="+ Add action" value={null as any}
            options={cat.quickActions.filter((x: any) => !qa.includes(x.key)).map((x: any) => ({ value: x.key, label: x.label }))} onChange={v => set("quickActions", [...qa, v])} />}
          <Typography.Text type="secondary" className="mac-note">Each person only sees actions for modules their role allows.</Typography.Text>
        </Card>
        <Card className="card" title="Access" size="small">
          <Typography.Text type="secondary">Modules hidden in the app</Typography.Text>
          <Select mode="multiple" className="full-width" allowClear value={f.hiddenModules} onChange={v => set("hiddenModules", v)} placeholder="None — all allowed modules show"
            options={cat.modules.map((m: any) => ({ value: m.key, label: m.label }))} />
          <Typography.Text type="secondary" style={{ display: "block", marginTop: 10 }}>Roles that cannot use the app</Typography.Text>
          <Select mode="multiple" className="full-width" allowClear showSearch optionFilterProp="label" value={f.blockedRoles} onChange={v => set("blockedRoles", v)} placeholder="None — every role can sign in"
            options={cat.roles.map((r: any) => ({ value: r.code, label: r.name }))} />
          <Typography.Text type="secondary" className="mac-note">A person is blocked only if all their roles are blocked. Admins are never blocked.</Typography.Text>
        </Card>
        <Card className="card" title="Support contact in app" size="small">
          <Row gutter={12}>
            <Col span={12}><Input value={f.supportPhone} onChange={e => set("supportPhone", e.target.value)} placeholder="Phone" maxLength={25} /></Col>
            <Col span={12}><Input value={f.supportEmail} onChange={e => set("supportEmail", e.target.value)} placeholder="Email" /></Col>
          </Row>
          {f.updatedBy && <Typography.Text type="secondary" className="mac-note">Last changed by {f.updatedBy} · {dayjs(f.updatedAt).format("DD MMM YYYY, HH:mm")}</Typography.Text>}
        </Card>
    </div>
  </Space>;
}
