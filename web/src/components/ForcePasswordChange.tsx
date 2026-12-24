import { useState } from "react";
import { Alert, Button, Card, Form, Input, Typography } from "antd";
import { LockOutlined } from "@ant-design/icons";
import { api, auth, errorText } from "../lib/api";

/** ⭐ First sign-in with a temporary password: nothing else opens until the user sets their own password. */
export default function ForcePasswordChange({ name }: { name?: string }) {
  const [form] = Form.useForm(); const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  const go = async (v: any) => {
    setBusy(true); setError("");
    try { await api("/me/password", { method: "POST", body: { currentPassword: v.currentPassword, newPassword: v.newPassword } }); auth.clear(); location.href = "/login?changed=1"; }
    catch (e: any) { const fe = e.fieldErrors ?? {}; setError(Object.keys(fe).length ? "" : errorText(e)); form.setFields(Object.entries(fe).map(([n, er]) => ({ name: n, errors: Array.isArray(er) ? er.map(String) : [String(er)] }))); }
    finally { setBusy(false); }
  };
  return <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", background: "#F3F4F6", padding: 16 }}>
    <Card style={{ width: "100%", maxWidth: 420 }}>
      <Typography.Title level={4} style={{ marginTop: 0 }}><LockOutlined /> Set your password</Typography.Title>
      <Typography.Paragraph type="secondary">{name ? `Welcome ${name}. ` : ""}You signed in with a temporary password. Choose your own to continue.</Typography.Paragraph>
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      <Form form={form} layout="vertical" onFinish={go} requiredMark={false}>
        <Form.Item name="currentPassword" label="Temporary password" rules={[{ required: true }]}><Input.Password autoComplete="current-password" /></Form.Item>
        <Form.Item name="newPassword" label="New password" rules={[{ required: true, min: 8, message: "At least 8 characters" }]}><Input.Password autoComplete="new-password" /></Form.Item>
        <Form.Item name="confirm" label="Confirm new password" dependencies={["newPassword"]} rules={[{ required: true }, ({ getFieldValue }) => ({ validator: (_, v) => !v || v === getFieldValue("newPassword") ? Promise.resolve() : Promise.reject(new Error("Passwords do not match")) })]}><Input.Password autoComplete="new-password" /></Form.Item>
        <Button type="primary" htmlType="submit" block loading={busy}>Save and sign in again</Button>
        <Button type="link" block onClick={() => { auth.clear(); location.href = "/login"; }}>Sign out</Button>
      </Form>
    </Card>
  </div>;
}
