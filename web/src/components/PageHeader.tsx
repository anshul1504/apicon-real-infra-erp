import type { ReactNode } from "react";
import { Breadcrumb } from "antd";
import { HomeOutlined } from "@ant-design/icons";
import { Link } from "react-router-dom";

export default function PageHeader({ title, sub, crumbs = [], actions }: {
  title: ReactNode; sub?: ReactNode; crumbs?: { label: string; to?: string }[]; actions?: ReactNode;
}) {
  return (
    <div className="page-head">
      <div>
        <Breadcrumb items={[{ title: <Link to="/"><HomeOutlined /></Link> },
          ...crumbs.map((c) => ({ title: c.to ? <Link to={c.to}>{c.label}</Link> : c.label }))]} />
        <h2>{title}</h2>
        {sub && <div className="sub">{sub}</div>}
      </div>
      {actions && <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>{actions}</div>}
    </div>
  );
}
