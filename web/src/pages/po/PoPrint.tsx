import { useEffect } from "react";
import { Alert, Spin } from "antd";
import { useQuery } from "@tanstack/react-query";
import { useParams, useSearchParams } from "react-router-dom";
import { api, errorText } from "../../lib/api";
import PoDocument from "./PoDocument";

/** Print-ready PO (opens the browser's print dialog → Save as PDF). Vendors print the signed revision from the portal. */
export default function PoPrint() {
  const { id } = useParams();
  const [sp] = useSearchParams();
  const portal = sp.get("portal") === "1";
  const q = useQuery({ queryKey: ["po-print", id, portal], queryFn: () => api<any>(portal ? `/portal/purchase-orders/${id}` : `/purchase-orders/${id}`) });
  useEffect(() => { if (q.data) { document.title = `${q.data.documentNo || "PO draft"} — ${q.data.vendor.name}`; setTimeout(() => window.print(), 400); } }, [q.data]);
  if (q.isError) return <Alert type="error" showIcon message={errorText(q.error)} style={{ margin: 24 }} />;
  if (!q.data) return <div style={{ display: "grid", placeItems: "center", height: "100vh" }}><Spin /></div>;
  return <div className="po-print"><PoDocument po={q.data} draft={!portal && q.data.status !== "released"} /></div>;
}
