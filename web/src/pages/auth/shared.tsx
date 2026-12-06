import { useEffect, useState } from "react";
import { Button } from "antd";
import { authApi, challengeStore, errorText } from "../../lib/api";

/** Countdown to next allowed resend, with a resend action. */
export function ResendLink({ onError, onSent }: { onError: (m: string) => void; onSent: () => void }) {
  const calc = () => {
    const c = challengeStore.get();
    return c ? Math.max(0, Math.ceil((c.sentAt + c.resendIn * 1000 - Date.now()) / 1000)) : 0;
  };
  const [left, setLeft] = useState(calc);
  const [busy, setBusy] = useState(false);
  useEffect(() => { const t = setInterval(() => setLeft(calc()), 1000); return () => clearInterval(t); }, []);
  const resend = async () => {
    setBusy(true);
    try { await authApi.resend(); setLeft(calc()); onSent(); } catch (e) { onError(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <div className="resend">
      Didn’t receive the code?{" "}
      {left > 0 ? <span>Resend in <b>0:{String(left).padStart(2, "0")}</b></span>
        : <Button type="link" size="small" style={{ padding: 0 }} loading={busy} onClick={resend}>Resend code</Button>}
    </div>
  );
}

export const PW_RULES = [
  { test: (p: string) => p.length >= 8, label: "8+ characters" },
  { test: (p: string) => /[A-Z]/.test(p), label: "Uppercase letter" },
  { test: (p: string) => /[a-z]/.test(p), label: "Lowercase letter" },
  { test: (p: string) => /\d/.test(p), label: "Number" },
  { test: (p: string) => /[^A-Za-z0-9]/.test(p), label: "Special character" },
];

export function PasswordStrength({ value = "" }: { value?: string }) {
  const score = PW_RULES.filter((r) => r.test(value)).length;
  const color = score <= 2 ? "#DC3545" : score <= 4 ? "#E8A317" : "#367A3F";
  return (
    <>
      <div className="pw-meter">{[0, 1, 2, 3, 4].map((i) => <span key={i} style={{ background: i < score ? color : undefined }} />)}</div>
      <ul className="pw-rules">{PW_RULES.map((r) => <li key={r.label} className={r.test(value) ? "ok" : ""}>{r.test(value) ? "✓" : "•"} {r.label}</li>)}</ul>
    </>
  );
}

export function useCountdown(seconds: number, start: number) {
  const [left, setLeft] = useState(() => Math.max(0, Math.ceil((start + seconds * 1000 - Date.now()) / 1000)));
  useEffect(() => {
    const t = setInterval(() => setLeft(Math.max(0, Math.ceil((start + seconds * 1000 - Date.now()) / 1000))), 1000);
    return () => clearInterval(t);
  }, [seconds, start]);
  return left;
}
