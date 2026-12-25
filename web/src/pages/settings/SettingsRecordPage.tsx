import SiteLocationPicker from "../../components/SiteLocationPicker";
import { useEffect, useRef, useState } from "react";
import { Alert, App, Avatar, Button, Card, Descriptions, Empty, Form, Input, InputNumber, DatePicker, Result, Select, Space, Switch, Tag, Typography } from "antd";
import { ArrowLeftOutlined, DeleteOutlined, EditOutlined, SafetyCertificateOutlined, SaveOutlined } from "@ant-design/icons";
import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import PageHeader from "../../components/PageHeader";
import { api, errorText, newKey } from "../../lib/api";
import { initials } from "../../lib/nav";
import UserProfileView from "./UserProfileView";
import { fieldRules, type FieldSchema } from "./formValidation";
import { CONFIG, REFS, basePath, rowLabel, type Field, type Kind, type Row } from "./settingsConfig";

const SINGLE: Record<Kind, string> = { organisation: "company profile", entities: "legal entity", projects: "project", sites: "site", users: "user", roles: "role", assignments: "role assignment", delegations: "delegation" };
const SECTIONS: Partial<Record<Kind, { title: string; keys: string[] }[]>> = {
  entities: [{title:"Company identity",keys:["code","name","legal_type","registration_number","gstin","pan","cin"]},{title:"Contact details",keys:["email","phone","website"]},{title:"Registered address",keys:["address","city","state","pincode","country"]},{title:"Preferences",keys:["base_currency","is_active"]}],
  users: [{ title: "Account details", keys: ["first_name", "last_name", "username", "email"] }, { title: "Contact & preferences", keys: ["mobile", "job_title", "bio", "preferred_language", "initialPassword", "is_active"] }],
  assignments: [{ title: "User & authority", keys: ["user", "role", "entity"] }, { title: "Project & site access", keys: ["all_projects", "projects", "sites"] }, { title: "Validity & amount ceiling", keys: ["valid_from", "valid_to", "amount_ceiling"] }],
  organisation: [{ title: "Company identity", keys: ["name", "registration_number", "pan"] }, { title: "Contact details", keys: ["email", "phone", "website"] }, { title: "Registered address", keys: ["address", "city", "state", "pincode", "country"] }, { title: "Preferences & documents", keys: ["financial_year_start_month", "timezone", "company_profile_url"] }],
};

export default function SettingsRecordPage({ kind }: { kind: Kind }) {
  const nav = useNavigate();
  const { pathname, search } = useLocation();
  const parts = pathname.split("/").filter(Boolean);
  const creating = parts[2] === "new";
  const id = creating ? undefined : parts[2];
  const deleting = parts[3] === "delete";
  const editing = creating || parts[3] === "edit";
  const [form] = Form.useForm();
  const initialized = useRef(false);
  const baseVersion = useRef<number>();
  const [error, setError] = useState("");
  const [stale, setStale] = useState(false);
  const [saving, setSaving] = useState(false);
  const [reason, setReason] = useState("");
  const [key] = useState(newKey);
  const { message } = App.useApp();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["settings-record", kind, id], queryFn: () => api<Row>(`/settings/${kind}/${id}`), enabled: !!id });
  const schema = useQuery({ queryKey: ["settings-schema", kind], queryFn: () => api<{ fields: Record<string, FieldSchema> }>(`/settings/${kind}/schema`) });
  const refs = useQueries({ queries: REFS.map(ref => ({ queryKey: ["settings-ref", ref], queryFn: () => api<{ items: Row[] }>(`/settings/${ref}`) })) });
  const data = (ref: Kind): Row[] => refs[REFS.indexOf(ref)]?.data?.items ?? [];
  const row = q.data;
  const fields = CONFIG[kind].fields.filter(f => !f.createOnly || creating);
  const entity = Form.useWatch("entity", form);
  const projects: string[] = Form.useWatch("projects", form) ?? [];
  const allProjects = Form.useWatch("all_projects", form);
  useEffect(() => {
    if ((!creating && !row) || initialized.current) return;
    initialized.current = true;
    baseVersion.current = row?.version;
    const initial: Row = row ? { ...row } : { is_active: true, all_projects: false, preferred_language: "en", base_currency: "INR", timezone: "Asia/Kolkata", status: "draft", geofence_m: 300, country: "IN", valid_from: dayjs(), projects: [], sites: [] };
    if (creating && kind === "projects") initial.entity = new URLSearchParams(search).get("entity") || undefined;
    if (creating && kind === "sites") initial.project = new URLSearchParams(search).get("project") || undefined;
    if (creating && kind === "assignments") initial.user = new URLSearchParams(search).get("user") || undefined;
    if (initial.financial_year_start_month) initial.financial_year_start_month = String(initial.financial_year_start_month);
    for (const f of CONFIG[kind].fields) if (f.type === "date" && initial[f.key]) initial[f.key] = dayjs(initial[f.key]);
    form.resetFields(); form.setFieldsValue(initial);
  }, [row, creating, kind, form]);
  const opts = (field: Field) => {
    if (field.options) return field.options;
    if (!field.ref) return [];
    let rows = data(field.ref);
    if (editing && kind === "assignments" && field.key === "projects") rows = rows.filter(r => r.entity === entity);
    if (editing && kind === "assignments" && field.key === "sites") rows = rows.filter(r => projects.includes(r.project));
    if (["user", "delegate"].includes(field.key)) rows = rows.filter(r => r.is_active);
    if (field.key === "assignment") rows = rows.filter(r => !r.is_revoked && !["SUPER_ADMIN", "ORG_ADMIN"].includes(r.role));
    return rows.map(r => ({ value: r.id, label: rowLabel(field.ref!, r) }));
  };
  const sections = SECTIONS[kind]?.map(s => ({ title: s.title, fields: fields.filter(f => s.keys.includes(f.key)) })) ?? [{ title: "Details", fields }];
  const invalidate = () => {
    for (const prefix of ["settings", "settings-ref", "settings-record", "organisation-setup", "contexts"]) qc.invalidateQueries({ queryKey: [prefix] });
  };
  const save = async () => {
    let values: Row;
    try { values = await form.validateFields(); } catch { form.scrollToField(form.getFieldsError().find(f => f.errors.length)?.name ?? [], { block: "center" }); return; }
    const payload: Row = {};
    for (const f of fields) {
      if (!creating && f.fixed) continue;
      const value = values[f.key];
      if (f.type === "date") { if (value) payload[f.key] = value.format("YYYY-MM-DD"); else if (!creating || f.key === "valid_to") payload[f.key] = null; }
      else if (value !== undefined && value !== "") payload[f.key] = value;
      else if (f.type === "number") payload[f.key] = null;
      else if (!creating && !f.required && !["select", "multi", "password"].includes(f.type ?? "")) payload[f.key] = "";
    }
    if (payload.financial_year_start_month) payload.financial_year_start_month = Number(payload.financial_year_start_month);
    if (!creating) payload.expectedVersion = baseVersion.current;
    setSaving(true); setError(""); setStale(false);
    try {
      const saved = await api<Row>(`/settings/${kind}${creating ? "" : `/${id}`}`, { method: creating ? "POST" : "PATCH", body: payload, idempotencyKey: creating ? key : undefined });
      invalidate(); message.success(`${SINGLE[kind]} saved`); nav(`${basePath(kind)}/${saved.id}${creating && kind === "users" ? "?issue=1" : ""}`);
    } catch (e: any) {
      setError(errorText(e)); setStale(e.code === "STALE_VERSION");
      const errors = Object.entries(e.fieldErrors ?? {}).filter(([name]) => fields.some(f => f.key === name)).map(([name, errors]) => ({ name, errors: Array.isArray(errors) ? errors.map(String) : [String(errors)] }));
      form.setFields(errors);
      if (errors.length) form.scrollToField(errors[0].name, { block: "center" });
    }
    finally { setSaving(false); }
  };
  const remove = async () => {
    setSaving(true); setError("");
    try {
      const res: any = await api(`/settings/${kind}/${id}`, { method: "DELETE", body: { expectedVersion: row!.version, reason } });
      invalidate(); message.success(kind === "assignments" || kind === "delegations" ? "Authority revoked" : kind === "users" ? (res?.deleted ? "User deleted" : "User deactivated — kept only for the audit trail of their past actions") : "Record removed from active use"); nav(basePath(kind));
    } catch (e: any) { setError(errorText(e)); setStale(e.code === "STALE_VERSION"); }
    finally { setSaving(false); }
  };
  if (q.isError) return <Result status="warning" title="Record unavailable" subTitle={errorText(q.error)} extra={<Button onClick={() => nav(basePath(kind))}>Back to list</Button>} />;
  if (!creating && !row) return <Card loading />;
  if (kind === "roles" || creating && kind === "organisation") return <Result title="Use the organisation setup or role catalogue" extra={<Button onClick={() => nav(basePath(kind))}>Back</Button>} />;
  if (!creating && (editing && !row!.permissions.edit || deleting && !row!.permissions.delete)) return <Result status="403" title="This action is not available for this record" extra={<Button onClick={() => nav(basePath(kind))}>Back to list</Button>} />;
  if (kind === "users" && !editing && !deleting) return <UserProfileView user={row!} assignments={data("assignments")} projects={data("projects")} sites={data("sites")} loading={refs.some(q => q.isPending)} />;
  const title = creating ? `Create ${SINGLE[kind]}` : deleting ? `Delete ${SINGLE[kind]}` : editing ? `Edit ${SINGLE[kind]}` : row?.name || row?.userName || row?.delegateName || row?.username || CONFIG[kind].title;
  const back = <Button icon={<ArrowLeftOutlined />} onClick={() => nav(basePath(kind))}>Back to {CONFIG[kind].title.toLowerCase()}</Button>;
  const preview = (field: Field) => {
    const value = row?.[field.key];
    if (field.ref) { const names = opts(field); return Array.isArray(value) ? value.map(v => names.find(n => n.value === v)?.label ?? v).join(", ") || "All within assigned scope" : names.find(n => n.value === value)?.label ?? value; }
    if (field.options) return field.options.find(o => String(o.value) === String(value))?.label ?? value;
    if (field.type === "date") return value ? dayjs(value).format("DD MMM YYYY") : field.key === "valid_to" ? "No expiry" : "Not added";
    if (typeof value === "boolean") return <Tag color={value ? "green" : "default"}>{value ? "Yes" : "No"}</Tag>;
    return value === null || value === "" || value === undefined ? "Not added" : String(value);
  };
  return <>
    <PageHeader title={title} sub={creating ? `Enter the details to create a ${SINGLE[kind]}.` : deleting ? "Review the record and confirm the action." : editing ? `Update ${SINGLE[kind]} details.` : "Record details and access information."} actions={<Space wrap>{back}{!editing && !deleting && row?.permissions.edit && <Button type="primary" icon={<EditOutlined />} onClick={() => nav(`${basePath(kind)}/${id}/edit`)}>Edit</Button>}{!editing && !deleting && row?.permissions.delete && <Button danger icon={<DeleteOutlined />} onClick={() => nav(`${basePath(kind)}/${id}/delete`)}>Delete</Button>}</Space>} />
    {schema.isError && editing && <Alert type="error" showIcon message="Could not load form requirements" action={<Button onClick={() => schema.refetch()}>Retry</Button>} style={{ marginBottom: 20 }} />}
    {error && <Alert type="error" showIcon message={error} action={stale ? <Button onClick={() => { initialized.current = false; q.refetch(); setError(""); setStale(false); }}>Reload record</Button> : undefined} style={{ marginBottom: 20 }} />}
    {deleting ? <Card className="card record-delete"><div className="record-delete-icon"><DeleteOutlined /></div><h2>{rowLabel(kind, row!)}</h2><Typography.Paragraph>{kind === "users" ? "This account will be deactivated and its sessions revoked." : kind === "assignments" || kind === "delegations" ? "This authority will be revoked immediately." : kind === "projects" ? "This project will be closed." : "This record will be deactivated."} Existing records and audit history will be preserved.</Typography.Paragraph><Form layout="vertical"><Form.Item label="Reason" required><Input.TextArea aria-label="Deletion reason" value={reason} onChange={e => setReason(e.target.value)} rows={4} placeholder="Why are you removing this record?" /></Form.Item></Form><Space><Button onClick={() => nav(`${basePath(kind)}/${id}`)}>Cancel</Button><Button type="primary" danger disabled={!reason.trim()} loading={saving} onClick={remove}>Confirm delete</Button></Space></Card> : editing ? <Form form={form} className="record-editor" layout="vertical" disabled={saving} requiredMark onValuesChange={changed => { if (kind === "assignments" && ("entity" in changed || changed.all_projects)) form.setFieldsValue({ projects: [], sites: [] }); else if (kind === "assignments" && "projects" in changed) form.setFieldValue("sites", []); }} onFinish={save}>
      {sections.map((section, index) => <Card key={section.title} className="card record-form-card" title={<Space><span className="record-step">{index + 1}</span>{section.title}</Space>}><div className="settings-form-grid">{section.fields.map(f => <Form.Item key={f.key} name={f.key} className={f.wide || ["projects", "sites"].includes(f.key) ? "field-wide" : undefined} label={f.label} dependencies={["all_projects", "valid_from", "start_date", "latitude", "longitude"].filter(key => key !== f.key)} valuePropName={f.type === "switch" ? "checked" : "value"} rules={fieldRules(f, schema.data?.fields[f.key], kind, form, allProjects)}>
        {f.type === "switch" ? <Switch /> : f.type === "date" ? <DatePicker style={{ width: "100%" }} /> : f.type === "number" ? <InputNumber stringMode min={schema.data?.fields[f.key]?.min_value} max={schema.data?.fields[f.key]?.max_value} precision={schema.data?.fields[f.key]?.decimal_places ?? (f.key === "geofence_m" ? 0 : 2)} style={{ width: "100%" }} /> : f.type === "select" || f.type === "multi" ? <Select showSearch optionFilterProp="label" options={opts(f)} mode={f.type === "multi" ? "multiple" : undefined} allowClear={!(f.required || schema.data?.fields[f.key]?.required || schema.data?.fields[f.key]?.hasDefault)} disabled={!creating && f.fixed || kind === "assignments" && allProjects && ["projects", "sites"].includes(f.key)} /> : f.type === "password" ? <Input.Password autoComplete="new-password" maxLength={schema.data?.fields[f.key]?.max_length} /> : f.type === "textarea" ? <Input.TextArea rows={3} maxLength={schema.data?.fields[f.key]?.max_length} /> : <Input disabled={!creating && f.fixed} autoComplete="off" maxLength={schema.data?.fields[f.key]?.max_length} />}
      </Form.Item>)}</div>{kind === "sites" && section.fields.some(f => f.key === "latitude") && <Form.Item noStyle shouldUpdate>{() => <SiteLocationPicker form={form} />}</Form.Item>}</Card>)}
      <div className="record-savebar"><Typography.Text type="secondary">{creating ? "Review the details before creating this record." : "Changes apply when you save."}</Typography.Text><Space><Button onClick={() => nav(basePath(kind))}>Cancel</Button><Button type="primary" htmlType="submit" icon={<SaveOutlined />} loading={saving} disabled={schema.isPending || schema.isError}>{creating ? "Create" : "Save changes"}</Button></Space></div>
    </Form> : <div className="record-read-layout"><Card className="card"><div className="record-identity"><Avatar size={64} className="directory-avatar">{initials(String(title))}</Avatar><div><h2>{title}</h2><Typography.Text type="secondary">{row?.email || row?.code || row?.roleName || SINGLE[kind]}</Typography.Text></div></div><Descriptions layout="vertical" column={{ xs: 1, md: 2 }} colon={false}>{fields.map(f => <Descriptions.Item key={f.key} label={f.label}>{preview(f)}</Descriptions.Item>)}</Descriptions>{kind === "users" && <><h3 className="directory-drawer-heading">Role access</h3><Space wrap>{row?.assignments?.map((role: string) => <Tag key={role} color="blue">{role.replace(/_/g, " ")}</Tag>)}</Space><Button icon={<SafetyCertificateOutlined />} style={{ marginTop: 20, display: "block" }} onClick={() => nav(`/settings/assignments?user=${id}`)}>Manage access</Button></>}</Card></div>}
  </>;
}
