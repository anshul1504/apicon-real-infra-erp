import { useState } from "react";
import { Alert, Button, Form, Input } from "antd";
import { ArrowLeftOutlined, CheckCircleOutlined, LockOutlined, SafetyOutlined } from "@ant-design/icons";
import { Link, Navigate, useNavigate } from "react-router-dom";
import AuthLayout, { AuthHeading } from "../../components/AuthLayout";
import { authApi, challengeStore, errorText } from "../../lib/api";
import { PasswordStrength, PW_RULES, ResendLink } from "./shared";

export default function ResetPassword() {
  const nav = useNavigate();
  const [ch] = useState(challengeStore.get);
  const [form] = Form.useForm();
  const pw = Form.useWatch("password", form);
  const [err, setErr] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  if (done) return (
    <AuthLayout>
      <AuthHeading icon={<CheckCircleOutlined />} tone="success" title="Password updated"
        sub="Your password has been changed and all other sessions were signed out. Sign in with your new password." />
      <Button type="primary" size="large" block onClick={() => nav("/login?reset=1")}>Back to sign in</Button>
    </AuthLayout>
  );
  if (!ch || ch.purpose !== "reset") return <Navigate to="/forgot-password" replace />;

  const submit = async (v: { code: string; password: string }) => {
    setBusy(true); setErr("");
    try { await authApi.reset(v.code, v.password); setDone(true); }
    catch (e: any) { setErr(errorText(e)); if (e.code === "OTP_INVALID") form.setFieldValue("code", ""); }
    finally { setBusy(false); }
  };
  return (
    <AuthLayout>
      <AuthHeading icon={<SafetyOutlined />} title="Reset your password"
        sub={<>If an account exists for <b>{ch.email}</b>, we’ve emailed a 6-digit code to it. Enter the code and choose a new password.</>} />
      {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 20 }} />}
      {info && !err && <Alert type="success" showIcon message={info} style={{ marginBottom: 20 }} />}
      <Form form={form} layout="vertical" onFinish={submit} requiredMark={false}>
        <Form.Item name="code" label="Verification code" rules={[{ required: true, len: 6, message: "Enter the 6-digit code" }]}>
          <Input.OTP length={6} autoFocus formatter={(s) => s.replace(/\D/g, "")} />
        </Form.Item>
        <Form.Item name="password" label="New password" rules={[{ required: true, message: "Enter a new password" },
          { validator: (_, v) => (PW_RULES.every((r) => r.test(v || "")) ? Promise.resolve() : Promise.reject("Password does not meet all requirements")) }]}>
          <Input.Password prefix={<LockOutlined />} placeholder="Create a strong password" autoComplete="new-password" />
        </Form.Item>
        <PasswordStrength value={pw} />
        <Form.Item name="confirm" label="Confirm new password" dependencies={["password"]} rules={[{ required: true, message: "Confirm your password" },
          ({ getFieldValue }) => ({ validator: (_, v) => (!v || v === getFieldValue("password") ? Promise.resolve() : Promise.reject("Passwords do not match")) })]}>
          <Input.Password prefix={<LockOutlined />} placeholder="Re-enter password" autoComplete="new-password" />
        </Form.Item>
        <Button type="primary" htmlType="submit" block loading={busy}>Update password</Button>
      </Form>
      <ResendLink onError={setErr} onSent={() => { setErr(""); setInfo("A new code has been sent."); }} />
      <div className="auth-links"><Link to="/login"><ArrowLeftOutlined /> Back to sign in</Link></div>
    </AuthLayout>
  );
}
