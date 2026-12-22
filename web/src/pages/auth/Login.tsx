import {safeNext} from "../../lib/api";
import { useState } from "react";
import { Alert, Button, Checkbox, Form, Input } from "antd";
import { ArrowRightOutlined, KeyOutlined, LockOutlined, MailOutlined } from "@ant-design/icons";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import AuthLayout, { AuthHeading } from "../../components/AuthLayout";
import { authApi, errorText } from "../../lib/api";

/** Identifier-first sign-in: email → password (default) or email code. */
export default function Login() {
  const nav = useNavigate();
  const [sp] = useSearchParams();
  const remembered = localStorage.getItem("bs.lastEmail") || "";
  const [email, setEmail] = useState("");
  const [rememberMe, setRememberMe] = useState(!!remembered);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState<"" | "password" | "otp">("");
  const next = safeNext(sp.get("next"));
  const toVerify = () => nav(next === "/" ? "/login/verify" : `/login/verify?next=${encodeURIComponent(next)}`);

  const keep = (e: string) => rememberMe ? localStorage.setItem("bs.lastEmail", e) : localStorage.removeItem("bs.lastEmail");

  const withPassword = async (v: { password: string }) => {
    setBusy("password"); setErr("");
    try {
      keep(email);
      if ((await authApi.login(email, v.password, rememberMe)) === "done") location.href = next;
      else toVerify();
    } catch (e) { setErr(errorText(e)); } finally { setBusy(""); }
  };

  const withCode = async () => {
    setBusy("otp"); setErr("");
    try { keep(email); await authApi.requestOtp(email, rememberMe); toVerify(); }
    catch (e) { setErr(errorText(e)); } finally { setBusy(""); }
  };

  const banners = (
    <>
      {sp.get("reset") && <Alert type="success" showIcon message="Password updated. Sign in with your new password." style={{ marginBottom: 20 }} />}
      {sp.get("expired") && <Alert type="warning" showIcon message="Your session expired. Please sign in again." style={{ marginBottom: 20 }} />}
      {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 20 }} />}
    </>
  );

  if (!email) {
    return (
      <AuthLayout>
        <AuthHeading title="Sign in" sub="Enter your work email to continue." />
        {banners}
        <Form layout="vertical" requiredMark={false} initialValues={{ email: remembered }}
          onFinish={(v: { email: string }) => { setErr(""); setEmail(v.email.trim().toLowerCase()); }}>
          <Form.Item name="email" label="Work email" rules={[{ required: true, message: "Enter your email" }, { type: "email", message: "Enter a valid email" }]}>
            <Input prefix={<MailOutlined />} placeholder="you@company.com" autoComplete="username" autoFocus />
          </Form.Item>
          <Button type="primary" htmlType="submit" block>Continue <ArrowRightOutlined /></Button>
        </Form>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout>
      <AuthHeading title="Welcome back" sub="Enter your password to sign in." />
      <div className="auth-id">
        <span className="auth-id-avatar">{email[0].toUpperCase()}</span>
        <span className="auth-id-email" title={email}>{email}</span>
        <button type="button" className="auth-id-change" onClick={() => { setEmail(""); setErr(""); }}>Change</button>
      </div>
      {banners}
      <Form layout="vertical" requiredMark={false} onFinish={withPassword}>
        {/* hidden username keeps browser password managers paired with the email */}
        <input type="email" name="username" value={email} autoComplete="username" readOnly hidden />
        <Form.Item name="password" label="Password" rules={[{ required: true, message: "Enter your password" }]}>
          <Input.Password prefix={<LockOutlined />} placeholder="Enter your password" autoComplete="current-password" autoFocus />
        </Form.Item>
        <div className="auth-row">
          <Checkbox checked={rememberMe} onChange={(e) => setRememberMe(e.target.checked)}>Keep me signed in</Checkbox>
          <Link to={`/forgot-password?email=${encodeURIComponent(email)}`}>Forgot password?</Link>
        </div>
        <Button type="primary" htmlType="submit" block loading={busy === "password"} disabled={busy === "otp"}>Sign in</Button>
      </Form>
      <div className="auth-or"><span>or</span></div>
      <Button block icon={<KeyOutlined />} onClick={withCode} loading={busy === "otp"} disabled={busy === "password"}>
        Sign in with email code
      </Button>
      <p className="auth-note">
        {rememberMe ? "You’ll stay signed in on this device for 7 days." : "For security, you’ll be signed out after 9 hours."}
      </p>
    </AuthLayout>
  );
}
