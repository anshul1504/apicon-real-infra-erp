import { useEffect, useRef } from "react";
import { Alert, Button, Space, Spin } from "antd";
import { ArrowLeftOutlined, CloseOutlined, PrinterOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, errorText } from "../../lib/api";
import PoDocument from "./PoDocument";

/** Print-ready PO (browser print → Save as PDF). Toolbar stays on screen so the user is never stranded after printing. */
export default function PoPrint() {
  const { id } = useParams();
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const portal = sp.get("portal") === "1";
  const printed = useRef(false);
  const q = useQuery({ queryKey: ["po-print", id, portal], queryFn: () => api<any>(portal ? `/portal/purchase-orders/${id}` : `/purchase-orders/${id}`) });
  const back = portal ? `/portal-orders/${id}` : `/procurement/purchase-orders/${id}`;
  useEffect(() => {
    if (!q.data || printed.current) return;
    printed.current = true; // StrictMode / refetch must not open the dialog twice
    document.title = `${q.data.documentNo || "PO draft"} — ${q.data.vendor.name}`;
    const t = setTimeout(() => window.print(), 500);
    return () => clearTimeout(t);
  }, [q.data]);
  const close = () => { if (window.opener) window.close(); else nav(back); };
  if (q.isError) return <Alert type="error" showIcon message={errorText(q.error)} style={{ margin: 24 }} />;
  if (!q.data) return <div className="po-print-wrap"><Spin style={{ marginTop: 120 }} /></div>;
  return (
    <div className="po-print-wrap">
      <div className="po-print-bar">
        <Button type="text" icon={<ArrowLeftOutlined />} onClick={() => nav(back)}>Back to {q.data.documentNo || "PO"}</Button>
        <span className="t">{q.data.documentNo || "PO draft"} · Rev {q.data.revision} · {q.data.vendor.name}</span>
        <Space>
          <Button type="primary" icon={<PrinterOutlined />} onClick={() => window.print()}>Print / Save as PDF</Button>
          <Button icon={<CloseOutlined />} onClick={close}>Close</Button>
        </Space>
      </div>
      <div className="po-print"><PoDocument po={q.data} draft={!portal && q.data.status !== "released"} /></div>
    </div>
  );
}
