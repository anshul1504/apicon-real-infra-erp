import { Button, Card, Tag } from "antd";
import { ArrowRightOutlined, RightOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";

type Doc = { id: string; no: string; status: string; link: string; current: boolean };
type Chain = { stages: { key: string; label: string; docs: Doc[] }[]; next: { label: string; link: string }[] };
const COLOR: Record<string, string> = { approved: "green", released: "green", posted: "green", awarded: "green", received: "green", issued: "green", closed: "default",
  in_review: "gold", submitted: "gold", published: "blue", opened: "blue", counted: "blue", draft: "default", returned: "orange", rejected: "red", cancelled: "red" };

/** Purchase chain strip: every linked document (request → indent → RFQ → comparison → PO → arrival → GRN → bill → issue) + next step buttons. */
export default function DocChain({ type, id }: { type: string; id?: string }) {
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["doc-chain", type, id], enabled: !!id, retry: false, queryFn: () => api<Chain>(`/procurement/chain?type=${type}&id=${id}`) });
  if (!q.data) return null;
  const stages = q.data.stages.filter((s) => s.docs.length);
  if (stages.length < 2 && !q.data.next.length) return null;
  return (
    <Card className="card doc-chain" size="small">
      <div className="dc-row">
        {stages.map((s, i) => (
          <div key={s.key} className="dc-stage">
            {i > 0 && <RightOutlined className="dc-arrow" />}
            <div>
              <small>{s.label}</small>
              <div className="dc-docs">{s.docs.map((d) => (
                <a key={d.id} className={`dc-doc ${d.current ? "on" : ""}`} onClick={() => !d.current && nav(d.link)}>
                  {d.no}<Tag color={COLOR[d.status] ?? "default"}>{d.status.replace(/_/g, " ")}</Tag>
                </a>))}
              </div>
            </div>
          </div>
        ))}
      </div>
      {q.data.next.length > 0 && <div className="dc-next"><span>Next</span>{q.data.next.map((n) => <Button key={n.link} type="primary" size="small" icon={<ArrowRightOutlined />} onClick={() => nav(n.link)}>{n.label}</Button>)}</div>}
    </Card>
  );
}
