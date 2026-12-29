import { useEffect, useState } from "react";
import { Alert, App, Button, Input, Result, Space, Spin, Tag } from "antd";
import { CheckCircleFilled, PrinterOutlined } from "@ant-design/icons";
import { useParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import PoDocument from "./PoDocument";

/** Public PO page from the emailed link — vendor views, prints and accepts the purchase order (no login). */
export default function VendorPo() {
  const { code = "" } = useParams();
  const { message } = App.useApp();
  const [d, setD] = useState<any>(null);
  const [err, setErr] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<any>(`/public/po/${encodeURIComponent(code)}`, { anon: true }).then((x) => { setD(x); document.title = `${x.documentNo} · Purchase order`; }).catch((e) => setErr(errorText(e))); }, [code]);
  const accept = async () => {
    setBusy(true);
    try { setD(await api<any>(`/public/po/${encodeURIComponent(code)}`, { method: "POST", anon: true, body: { name } })); message.success("PO accepted — thank you"); }
    catch (e) { message.error(errorText(e)); } finally { setBusy(false); }
  };
  if (err) return <Result status="404" title="Link not valid" subTitle="This purchase order link is not valid any more. Please contact the buyer." />;
  if (!d) return <div className="po-print-wrap"><Spin style={{ marginTop: 120 }} /></div>;
  const open = d.status === "released";
  return (
    <div className="po-print-wrap">
      <div className="po-print-bar">
        <span className="t">{d.documentNo} · Rev {d.revision} · {d.vendor?.name}</span>
        <Space wrap>
          {d.acceptedAt ? <Tag color="green" icon={<CheckCircleFilled />}>Accepted {dayjs(d.acceptedAt).format("DD MMM, h:mm A")}</Tag>
            : open && <><Input placeholder="Your name" value={name} onChange={(e) => setName(e.target.value)} style={{ width: 180 }} />
              <Button type="primary" loading={busy} disabled={!name.trim()} onClick={accept}>Accept PO</Button></>}
          <Button icon={<PrinterOutlined />} onClick={() => window.print()}>Print / PDF</Button>
        </Space>
      </div>
      {d.amendmentPending && <Alert type="warning" showIcon message="The buyer is revising this PO — a new revision will be sent." style={{ maxWidth: 900, margin: "12px auto" }} />}
      {!open && <Alert type="info" showIcon message={`This PO is ${d.status}.`} style={{ maxWidth: 900, margin: "12px auto" }} />}
      <div className="po-print"><PoDocument po={d} /></div>
    </div>
  );
}
