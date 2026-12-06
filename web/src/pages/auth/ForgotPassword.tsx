import { useState } from "react";
import { Alert, Button, Form, Input } from "antd";
import { ArrowLeftOutlined, KeyOutlined, MailOutlined } from "@ant-design/icons";
import { Link, useNavigate } from "react-router-dom";
import AuthLayout, { AuthHeading } from "../../components/AuthLayout";
import { authApi, errorText } from "../../lib/api";

export default function ForgotPassword() {
  const nav = useNavigate();
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (v: { email: string }) => {
    setBusy(true); setErr("");
    try { await authApi.forgot(v.email.trim()); nav("/reset-password"); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <AuthLayout>
      <AuthHeading icon={<KeyOutlined />} title="Forgot password?" sub="Enter your work email and we’ll send you a verification code to reset your password." />
      {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 20 }} />}
      <Form layout="vertical" onFinish={submit} requiredMark={false} initialValues={{ email: new URLSearchParams(location.search).get("email") || localStorage.getItem("bs.lastEmail") || "" }}>
        <Form.Item name="email" label="Work email" rules={[{ required: true, message: "Enter your email" }, { type: "email", message: "Enter a valid email" }]}>
          <Input prefix={<MailOutlined />} placeholder="you@company.com" autoFocus />
        </Form.Item>
        <Button type="primary" htmlType="submit" block loading={busy}>Send reset code</Button>
      </Form>
      <div className="auth-links"><Link to="/login"><ArrowLeftOutlined /> Back to sign in</Link></div>
    </AuthLayout>
  );
}
