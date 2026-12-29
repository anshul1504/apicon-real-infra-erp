import { useRef, useState } from "react";
import { App, Button, Card, Space, Typography } from "antd";
import { DeleteOutlined, EditOutlined, UploadOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorText } from "../lib/api";

/** Upload the signature printed on documents this person signs (POs). White paper is made transparent. */
export default function MySignature() {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const file = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const q = useQuery({ queryKey: ["my-signature"], queryFn: () => api<{ image: string }>("/me/signature") });
  const upload = async (f: File) => {
    setBusy(true);
    try { const fd = new FormData(); fd.append("file", f); await api("/me/signature", { method: "POST", body: fd }); message.success("Signature saved"); qc.invalidateQueries({ queryKey: ["my-signature"] }); }
    catch (e) { message.error(errorText(e)); } finally { setBusy(false); if (file.current) file.current.value = ""; }
  };
  const remove = async () => {
    setBusy(true);
    try { await api("/me/signature", { method: "DELETE" }); message.success("Signature removed"); qc.invalidateQueries({ queryKey: ["my-signature"] }); }
    catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  const img = q.data?.image;
  return (
    <Card className="card" title={<Space><EditOutlined />My signature</Space>} style={{ marginTop: 20 }}
      extra={<Space>
        <Button size="small" type={img ? "default" : "primary"} icon={<UploadOutlined />} loading={busy} onClick={() => file.current?.click()}>{img ? "Change" : "Upload"}</Button>
        {img && <Button size="small" danger icon={<DeleteOutlined />} loading={busy} onClick={remove} aria-label="Remove signature" />}
      </Space>}>
      <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
      {img ? <div className="sig-preview"><img src={img} alt="My signature" /></div>
        : <Typography.Text type="secondary">Sign on white paper, take a clear photo and upload it. It is printed on the POs you sign & release.</Typography.Text>}
    </Card>
  );
}
