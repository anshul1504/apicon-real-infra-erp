import { useEffect, useRef, useState } from "react";
import { Alert, App, Button, Card, Col, Form, Input, Row, Select, Switch } from "antd";
import { DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import { api, errorText, newKey } from "../../lib/api";
import { useCtx } from "../../lib/context";
import PageHeader from "../../components/PageHeader";
import { VENDOR_TYPES } from "./VendorList";

const STATES = ["Andhra Pradesh", "Bihar", "Chhattisgarh", "Delhi", "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand",
  "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Odisha", "Punjab", "Rajasthan", "Tamil Nadu", "Telangana",
  "Uttar Pradesh", "Uttarakhand", "West Bengal", "Assam", "Jammu and Kashmir"];
const upper = (e: React.ChangeEvent<HTMLInputElement>) => e.target.value.toUpperCase().replace(/\s/g, "");

export default function VendorForm() {
  const { id } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const { entity } = useCtx();
  const [form] = Form.useForm();
  const key = useRef(newKey());
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const cats = useQuery({ queryKey: ["vendor-cats"], queryFn: () => api<any[]>("/vendors/categories") });
  const existing = useQuery({ queryKey: ["vendor", id], enabled: !!id, queryFn: () => api<any>(`/vendors/${id}`) });
  const d = existing.data;
  const locked = !!d && ["active", "blocked"].includes(d.status);

  // live duplicate check (VN-01: detect duplicates)
  const [legalName, pan, gstin] = [Form.useWatch("legalName", form), Form.useWatch("pan", form), Form.useWatch("gstin", form)];
  const [dupes, setDupes] = useState<{ exact: any[]; similar: any[] }>({ exact: [], similar: [] });
  useEffect(() => {
    if (locked) return;
    const t = setTimeout(async () => {
      if (!legalName && !pan && !gstin) return setDupes({ exact: [], similar: [] });
      const p = new URLSearchParams({ name: legalName || "", pan: pan || "", gstin: gstin || "", ...(id ? { exclude: id } : {}) });
      try { setDupes(await api(`/vendors/dedupe?${p}`)); } catch { /* advisory only */ }
    }, 450);
    return () => clearTimeout(t);
  }, [legalName, pan, gstin, id, locked]);

  useEffect(() => {
    if (!d) return;
    form.setFieldsValue({
      legalName: d.legalName, tradeName: d.tradeName, vendorType: d.vendorType, pan: d.pan, gstin: d.gstin, msmeNo: d.msmeNo,
      categoryIds: d.categories.map((c: any) => c.id), services: d.services, address: d.address, city: d.city, state: d.state || undefined,
      pincode: d.pincode, bankAccountName: d.bank.accountName, bankAccountNo: d.bank.masked ? "" : d.bank.accountNo,
      bankIfsc: d.bank.ifsc, bankName: d.bank.bankName, contacts: d.contacts.length ? d.contacts : [{ isPrimary: true }],
    });
  }, [d]);

  const save = async (v: any) => {
    setBusy(true); setErr("");
    const body: any = { ...v, contacts: (v.contacts || []).filter((c: any) => c?.name) };
    if (d?.bank.masked && !body.bankAccountNo) delete body.bankAccountNo; // never overwrite a number the user cannot see
    try {
      const r = id
        ? await api<any>(`/vendors/${id}`, { method: "PATCH", body: { ...body, expectedVersion: d.version } })
        : await api<any>("/vendors", { method: "POST", body: { ...body, entityId: entity?.id }, idempotencyKey: key.current });
      message.success(id ? (r.pendingBank && !d.pendingBank ? "Saved — bank change sent to checker" : "Vendor updated") : "Vendor saved as draft");
      qc.invalidateQueries({ queryKey: ["vendors"] }); qc.invalidateQueries({ queryKey: ["vendor", r.id] });
      nav(`/vendors/list/${r.id}`);
    } catch (e: any) {
      setErr(errorText(e));
      if (e.fieldErrors) form.setFields(Object.entries(e.fieldErrors).filter(([k]) => form.getFieldInstance(k) !== undefined || k in form.getFieldsValue())
        .map(([name, errors]) => ({ name, errors: errors as string[] })));
    } finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader title={id ? `Edit ${d?.legalName ?? "vendor"}` : "New vendor"} sub={entity ? `${entity.code} · ${entity.name}` : ""}
        crumbs={[{ label: "Vendors" }, { label: "Vendor Database", to: "/vendors/list" }, { label: id ? "Edit" : "New" }]} />
      {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 16 }} />}
      {locked && <Alert type="info" showIcon style={{ marginBottom: 16 }} message="This vendor is approved — legal identity is locked."
        description="You can update contacts, address, categories and scope. Bank detail changes are sent to an independent checker before they take effect." />}
      <Form form={form} layout="vertical" onFinish={save} requiredMark="optional" initialValues={{ vendorType: "supplier", contacts: [{ isPrimary: true }] }}>
        <Card className="card" title="Identity" style={{ marginBottom: 16 }}>
          {(dupes.exact.length > 0 || dupes.similar.length > 0) && (
            <Alert type={dupes.exact.length ? "error" : "warning"} showIcon style={{ marginBottom: 16 }}
              message={dupes.exact.length ? "A vendor with this PAN/GSTIN already exists" : "Similar vendor names found"}
              description={[...dupes.exact, ...dupes.similar].slice(0, 4).map((x) => (
                <div key={x.legalName + x.documentNo}>{x.id ? <a onClick={() => nav(`/vendors/list/${x.id}`)}>{x.legalName}</a> : x.legalName} · {x.documentNo || "draft"} · {x.status.replace("_", " ")}</div>))} />
          )}
          <Row gutter={16}>
            <Col xs={24} md={12}><Form.Item name="legalName" label="Legal name (as per PAN)" rules={[{ required: true, message: "Enter the legal name" }]}><Input disabled={locked} placeholder="e.g. Konkan Piling Works Pvt Ltd" /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="tradeName" label="Trade name"><Input placeholder="Brand / trade name if different" /></Form.Item></Col>
            <Col xs={24} md={8}><Form.Item name="vendorType" label="Vendor type" rules={[{ required: true }]}><Select disabled={locked} options={VENDOR_TYPES} /></Form.Item></Col>
            <Col xs={24} md={8}><Form.Item name="pan" label="PAN" getValueFromEvent={upper} rules={[{ pattern: /^[A-Z]{5}[0-9]{4}[A-Z]$/, message: "PAN looks like ABCDE1234F" }]}><Input disabled={locked} maxLength={10} placeholder="ABCDE1234F" /></Form.Item></Col>
            <Col xs={24} md={8}><Form.Item name="gstin" label="GSTIN" getValueFromEvent={upper} rules={[{ pattern: /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/, message: "15-character GSTIN, e.g. 27ABCDE1234F1Z5" }]}><Input disabled={locked} maxLength={15} placeholder="27ABCDE1234F1Z5" /></Form.Item></Col>
            <Col xs={24} md={8}><Form.Item name="msmeNo" label="MSME / Udyam no."><Input placeholder="UDYAM-MH-00-0000000" /></Form.Item></Col>
          </Row>
        </Card>

        <Card className="card" title="Scope of supply" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={12}><Form.Item name="categoryIds" label="Material categories"><Select mode="multiple" allowClear placeholder="e.g. Steel, Bearings & expansion joints" loading={cats.isLoading} options={(cats.data ?? []).map((c) => ({ value: c.id, label: c.name }))} /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="services" label="Works / services"><Input placeholder="e.g. Bored piling, launching gantry hire, girder transport" /></Form.Item></Col>
          </Row>
        </Card>

        <Card className="card" title="Address" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24}><Form.Item name="address" label="Address"><Input placeholder="Office / works address" /></Form.Item></Col>
            <Col xs={24} md={8}><Form.Item name="city" label="City"><Input /></Form.Item></Col>
            <Col xs={24} md={8}><Form.Item name="state" label="State"><Select showSearch allowClear options={STATES.map((s) => ({ value: s, label: s }))} /></Form.Item></Col>
            <Col xs={24} md={8}><Form.Item name="pincode" label="PIN code" rules={[{ pattern: /^[1-9][0-9]{5}$/, message: "6-digit PIN" }]}><Input maxLength={6} /></Form.Item></Col>
          </Row>
        </Card>

        <Card className="card" title="Contacts" style={{ marginBottom: 16 }}>
          <Form.List name="contacts">
            {(fields, { add, remove }) => (
              <div className="vd-contacts">
                {fields.map((f) => (
                  <Row gutter={12} key={f.key} align="middle">
                    <Col xs={24} md={6}><Form.Item name={[f.name, "name"]} label="Name" rules={[{ required: true, message: "Name" }]}><Input /></Form.Item></Col>
                    <Col xs={24} md={4}><Form.Item name={[f.name, "designation"]} label="Designation"><Input /></Form.Item></Col>
                    <Col xs={24} md={4}><Form.Item name={[f.name, "phone"]} label="Phone" rules={[{ pattern: /^[0-9+\- ]{7,15}$/, message: "Phone" }]}><Input /></Form.Item></Col>
                    <Col xs={24} md={6}><Form.Item name={[f.name, "email"]} label="Email" rules={[{ type: "email", message: "Email" }]}><Input /></Form.Item></Col>
                    <Col xs={12} md={3}><Form.Item name={[f.name, "isPrimary"]} label="Primary" required={false} valuePropName="checked" className="no-opt"><Switch size="small" /></Form.Item></Col>
                    <Col xs={12} md={1}><Button type="text" danger icon={<DeleteOutlined />} disabled={fields.length === 1} onClick={() => remove(f.name)} aria-label="Remove contact" /></Col>
                  </Row>
                ))}
                <Button type="dashed" icon={<PlusOutlined />} onClick={() => add({})}>Add contact</Button>
              </div>
            )}
          </Form.List>
        </Card>

        <Card className="card" title="Bank details" extra={<span className="muted">Used for vendor payments</span>}>
          {d?.bank.masked && <Alert type="info" showIcon style={{ marginBottom: 16 }} message={`Current account ${d.bank.accountNo} is masked for your role. Leave the number empty to keep it.`} />}
          <Row gutter={16}>
            <Col xs={24} md={12}><Form.Item name="bankAccountName" label="Account holder name"><Input /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="bankAccountNo" label="Account number" rules={[{ pattern: /^[0-9]{9,18}$/, message: "9–18 digits" }]}><Input.Password visibilityToggle autoComplete="off" /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="bankIfsc" label="IFSC" getValueFromEvent={upper} rules={[{ pattern: /^[A-Z]{4}0[A-Z0-9]{6}$/, message: "IFSC looks like SBIN0001234" }]}><Input maxLength={11} /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="bankName" label="Bank & branch"><Input /></Form.Item></Col>
          </Row>
          <div className="form-actions">
            <Button onClick={() => nav(-1)}>Cancel</Button>
            <Button type="primary" htmlType="submit" loading={busy} disabled={dupes.exact.length > 0}>{id ? "Save changes" : "Save draft"}</Button>
          </div>
        </Card>
      </Form>
    </>
  );
}
