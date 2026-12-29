import { useEffect, useState } from "react";
import { App, Button, Input, Modal, Space, Typography } from "antd";
import { CopyOutlined, MailOutlined, WhatsAppOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";

type Link = { url: string; vendor: string; emails: string[]; phone: string; documentNo: string; total: string; emailedAt: string | null };

/** Send the released PO to the vendor: copy link, email, WhatsApp (each one is recorded as a dispatch). */
export default function SharePo({ poId, open, onClose, onDone }: { poId: string; open: boolean; onClose: () => void; onDone: () => void }) {
  const { message } = App.useApp();
  const [l, setL] = useState<Link | null>(null), [busy, setBusy] = useState("");
  useEffect(() => {
    if (!open) return;
    setL(null);
    api<Link>(`/purchase-orders/${poId}/vendor-link`, { method: "POST", body: { send: false } }).then(setL).catch((e) => { message.error(errorText(e)); onClose(); });
  }, [open, poId]); // eslint-disable-line react-hooks/exhaustive-deps
  const record = (via: string, to = "") => api(`/purchase-orders/${poId}/dispatch`, { method: "POST", body: { via, to, note: "PO link shared" } }).then(onDone).catch(() => undefined);
  const text = l ? `Purchase Order ${l.documentNo} from Apicon Real Infra.\nView / download the PO PDF and Accept here: ${l.url}` : "";
  const copy = async () => { await navigator.clipboard.writeText(l!.url); message.success("PO link copied"); };
  const email = async () => {
    setBusy("email");
    try { const out = await api<any>(`/purchase-orders/${poId}/vendor-link`, { method: "POST", body: { send: true } });
      if (out.sent) { message.success(`PO emailed to ${out.sentTo.join(", ")}`); onDone(); } else message.warning(out.reason); }
    catch (e) { message.error(errorText(e)); } finally { setBusy(""); }
  };
  const whatsapp = () => {
    const digits = (l!.phone || "").replace(/\D/g, "").replace(/^0+/, "");
    const to = digits.length === 10 ? `91${digits}` : digits;
    window.open(`https://wa.me/${to}?text=${encodeURIComponent(text)}`, "_blank", "noopener");
    record("whatsapp", l!.phone);
  };
  return (
    <Modal open={open} onCancel={onClose} footer={null} title={`Send PO to ${l?.vendor ?? "vendor"}`} destroyOnHidden>
      {!l ? <Typography.Text type="secondary">Getting the link…</Typography.Text> : (
        <Space direction="vertical" style={{ width: "100%" }} size="middle">
          <Input readOnly value={l.url} onFocus={(e) => e.target.select()} />
          <Space style={{ width: "100%" }} wrap>
            <Button type="primary" icon={<CopyOutlined />} onClick={copy}>Copy link</Button>
            <Button icon={<CopyOutlined />} onClick={async () => { await navigator.clipboard.writeText(text); message.success("Message with link copied — paste in WhatsApp"); }}>Copy message</Button>
          </Space>
          <Button block icon={<MailOutlined />} loading={busy === "email"} disabled={!l.emails.length} onClick={email}>
            {l.emails.length ? `Email · ${l.emails.join(", ")}` : "Email — vendor has no email"}
          </Button>
          <Button block icon={<WhatsAppOutlined />} style={{ color: "#1F8F4E", borderColor: "#1F8F4E" }} onClick={whatsapp}>
            {l.phone ? `WhatsApp · ${l.phone}` : "WhatsApp — choose contact"}
          </Button>
          {l.emailedAt && <Typography.Text type="secondary" style={{ fontSize: 12 }}>Last emailed {dayjs(l.emailedAt).format("DD MMM, h:mm A")}</Typography.Text>}
        </Space>
      )}
    </Modal>
  );
}
