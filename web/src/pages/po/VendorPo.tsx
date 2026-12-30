import { useEffect, useState } from "react";
import { Alert, App, Button, Input, Result, Space, Spin, Tag } from "antd";
import { CheckCircleFilled, PrinterOutlined } from "@ant-design/icons";
import { useParams } from "react-router-dom";
import dayjs from "dayjs";
import { api, errorText } from "../../lib/api";
import PoDocument from "./PoDocument";
import VendorDispatchForm from "./VendorDispatchForm";

/** Public PO page from the emailed link — vendor views, prints and accepts the purchase order (no login). */
export default function VendorPo() {
  const { code = "" } = useParams();
  const { message } = App.useApp();
  const [d, setD] = useState<any>(null);
  const [err, setErr] = useState("");
  const [name, setName] = useState(""), [remark, setRemark] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<any>(`/public/po/${encodeURIComponent(code)}`, { anon: true }).then((x) => { setD(x); document.title = `${x.documentNo} · Purchase order`; }).catch((e) => setErr(errorText(e))); }, [code]);
  const accept = async () => {
    setBusy(true);
    try { setD(await api<any>(`/public/po/${encodeURIComponent(code)}`, { method: "POST", anon: true, body: { name, remark } })); message.success("PO accepted — thank you"); }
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
          {d.acceptedAt ? <Tag color="green" icon={<CheckCircleFilled />}>Accepted{d.acceptedName ? ` by ${d.acceptedName}` : ""} {dayjs(d.acceptedAt).format("DD MMM, h:mm A")}</Tag>
            : open && <Button type="primary" onClick={() => document.getElementById("po-accept")?.scrollIntoView({ behavior: "smooth" })}>Accept PO</Button>}
          {["released", "amending"].includes(d.status) && (d.dispatchLines ?? []).some((l: any) => Number(l.pending) > 0) && <Button onClick={() => document.getElementById("po-dispatch")?.scrollIntoView({ behavior: "smooth" })}>Material dispatched</Button>}
          <Button icon={<PrinterOutlined />} onClick={() => window.print()}>Download PDF</Button>
        </Space>
      </div>
      {d.amendmentPending && <Alert type="warning" showIcon message="The buyer is revising this PO — a new revision will be sent." style={{ maxWidth: 900, margin: "12px auto" }} />}
      {!open && <Alert type="info" showIcon message={d.status === "awaiting_signature" ? "Draft PO — awaiting Apicon's signature. You can accept it once it is signed; you will get the signed copy on this same link." : `This PO is ${d.status}.`} style={{ maxWidth: 900, margin: "12px auto" }} />}
      {open && !d.acceptedAt && <div id="po-accept" className="po-accept">
        <b>Accept this purchase order</b>
        <Input placeholder="Your name" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
        <Input.TextArea placeholder="Remarks (optional) — delivery date, dispatch plan, any query" value={remark} onChange={(e) => setRemark(e.target.value)} rows={3} maxLength={1000} showCount />
        <Button type="primary" loading={busy} disabled={!name.trim()} onClick={accept}>Accept PO</Button>
      </div>}
      {(d.vendorDispatches ?? []).map((x: any) => <Alert key={x.id} type="success" showIcon style={{ maxWidth: 900, margin: "12px auto" }} message={`Dispatch sent ${dayjs(x.createdAt).format("DD MMM, h:mm A")} · ${x.vehicleNo}`} description={[x.lines.map((l: any) => `${l.item} ${l.qty} ${l.uom}`).join(", "), x.driverName && `Driver ${x.driverName} ${x.driverPhone}`, x.eta && `Arriving ${dayjs(x.eta).format("DD MMM")}`].filter(Boolean).join(" · ")} />)}
      {["released", "amending"].includes(d.status) && <VendorDispatchForm code={code} lines={d.dispatchLines ?? []} onDone={() => api<any>(`/public/po/${encodeURIComponent(code)}`, { anon: true }).then(setD)} />}
      {d.acceptedAt && d.remark && <Alert type="success" showIcon message="Your remark" description={d.remark} style={{ maxWidth: 900, margin: "12px auto" }} />}
      <div className="po-print"><PoDocument po={d} /></div>
    </div>
  );
}
