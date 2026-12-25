import { useEffect, useRef, useState } from "react";
import { Alert, App, Button, Modal, Space, Typography } from "antd";
import { CopyOutlined, KeyOutlined, WhatsAppOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { api, errorText } from "../lib/api";

type Temp = { temporaryPassword: string; expiresAt: string; login: string };

/** ⭐ Shows a one-time temporary password (no mail needed) — copy or send on WhatsApp; the user must change it at first sign-in. */
export function TempPasswordModal({ temp, name, onClose, note }: { temp?: Temp; name?: string; onClose: () => void; note?: string }) {
  const { message } = App.useApp();
  if (!temp) return null;
  const url = `${location.origin}/login`;
  const text = `BridgeLink ERP login\nURL: ${url}\nLogin: ${temp.login}\nTemporary password: ${temp.temporaryPassword}\nValid till ${dayjs(temp.expiresAt).format("DD MMM YYYY")}. You will set your own password at first sign-in.`;
  return <Modal open title={`Temporary password${name ? ` · ${name}` : ""}`} onCancel={onClose} footer={<Button type="primary" onClick={onClose}>Done</Button>}>
    <Alert type="warning" showIcon message="Shown only once. Share it privately with this person." style={{ marginBottom: 12 }} />
    {note && <Alert type="info" showIcon message={note} style={{ marginBottom: 12 }} />}
    <Space direction="vertical" className="full-width">
      <Typography.Text type="secondary">Login</Typography.Text><Typography.Text strong copyable>{temp.login}</Typography.Text>
      <Typography.Text type="secondary">Temporary password</Typography.Text>
      <Typography.Text strong copyable style={{ fontSize: 22, letterSpacing: 1, fontFamily: "monospace" }}>{temp.temporaryPassword}</Typography.Text>
      <Typography.Text type="secondary">Valid till {dayjs(temp.expiresAt).format("DD MMM YYYY, HH:mm")}</Typography.Text>
      <Space wrap><Button icon={<CopyOutlined />} onClick={() => { navigator.clipboard?.writeText(text); message.success("Login details copied"); }}>Copy login details</Button>
        <Button icon={<WhatsAppOutlined />} href={`https://wa.me/?text=${encodeURIComponent(text)}`} target="_blank" rel="noopener">WhatsApp</Button></Space>
    </Space>
  </Modal>;
}

export default function TempPasswordButton({ path, name, auto, label = "Temporary password", onDone }: { path: string; name?: string; auto?: boolean; label?: string; onDone?: () => void }) {
  const { message, modal } = App.useApp(); const [temp, setTemp] = useState<Temp>(); const [busy, setBusy] = useState(false); const once = useRef(false);
  const issue = async () => { setBusy(true); try { setTemp(await api<Temp>(path, { method: "POST", body: {} })); onDone?.(); } catch (e) { message.error(errorText(e)); } finally { setBusy(false); } };
  useEffect(() => { if (auto && !once.current) { once.current = true; issue(); } }, [auto]); // eslint-disable-line react-hooks/exhaustive-deps
  const ask = () => modal.confirm({ title: "Give a new temporary password?", content: "The current password stops working and the person is signed out everywhere.", okText: "Generate", onOk: issue });
  return <><Button icon={<KeyOutlined />} loading={busy} onClick={ask}>{label}</Button><TempPasswordModal temp={temp} name={name} onClose={() => setTemp(undefined)} /></>;
}
