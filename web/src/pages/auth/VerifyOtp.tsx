import {safeNext} from "../../lib/api";
import { useEffect, useState } from "react";
import { Alert, Button, Form, Input } from "antd";
import { ArrowLeftOutlined, MailOutlined, SafetyOutlined } from "@ant-design/icons";
import { Link, Navigate, useSearchParams } from "react-router-dom";
import AuthLayout, { AuthHeading } from "../../components/AuthLayout";
import { authApi, challengeStore, errorText } from "../../lib/api";
import { ResendLink, useCountdown } from "./shared";

export default function VerifyOtp() {
  const [sp] = useSearchParams();
  const [ch] = useState(challengeStore.get);
  const [err, setErr] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState("");
  const [sentAt, setSentAt] = useState(ch?.sentAt ?? 0);
  const left = useCountdown(ch?.expiresIn ?? 0, sentAt);

  const submit = async (value = code) => {
    if (value.length !== 6) { setErr("Enter the 6-digit code"); return; }
    setBusy(true); setErr("");
    try { await authApi.verify(value); location.href = safeNext(sp.get("next")); }
    catch (e: any) { setErr(errorText(e)); setCode(""); if (["OTP_LOCKED", "OTP_SESSION_ENDED"].includes(e.code)) challengeStore.clear(); }
    finally { setBusy(false); }
  };
  useEffect(() => { if (code.length === 6) submit(code); }, [code]);

  if (!ch || ch.purpose !== "login") return <Navigate to="/login" replace />;
  return (
    <AuthLayout>
      <AuthHeading icon={ch.reasonText ? <SafetyOutlined /> : <MailOutlined />} title={ch.reasonText ? "Confirm it’s you" : "Check your email"}
        sub={<>We sent a 6-digit code to <b>{ch.maskedEmail}</b>. Enter it below to {ch.reasonText ? "continue" : "sign in"}.</>} />
      {ch.reasonText && <Alert type="warning" showIcon message="Security check" description={ch.reasonText} style={{ marginBottom: 20 }} />}
      {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 20 }} action={!challengeStore.get() ? <Link to="/login">Start again</Link> : undefined} />}
      {info && !err && <Alert type="success" showIcon message={info} style={{ marginBottom: 20 }} />}
      <Form layout="vertical" onFinish={() => submit()}>
        <Form.Item label="Verification code" extra={left > 0 ? `Code expires in ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}` : "Code expired — request a new one"}>
          <Input.OTP length={6} value={code} onChange={setCode} disabled={busy} autoFocus formatter={(s) => s.replace(/\D/g, "")} />
        </Form.Item>
        <Button type="primary" htmlType="submit" block loading={busy} disabled={code.length !== 6}>Verify & sign in</Button>
      </Form>
      <ResendLink onError={setErr} onSent={() => { setErr(""); setInfo("A new code has been sent."); setSentAt(Date.now()); }} />
      <div className="auth-links"><Link to="/login"><ArrowLeftOutlined /> Use a different account</Link></div>
    </AuthLayout>
  );
}
