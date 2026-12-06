import { Card, Result } from "antd";
import { ClockCircleOutlined } from "@ant-design/icons";
import { useLocation } from "react-router-dom";
import PageHeader from "../components/PageHeader";
import { brand } from "../lib/theme";
import { routeTitle } from "../lib/title";

const PHASE: [string, string, string][] = [["/procurement", "B", "Procurement & Stores"], ["/vendors", "B", "Vendors"], ["/projects", "C", "Projects & Planning"],
  ["/contracts", "C", "Work & Contractors"], ["/quality", "C", "QC & Snags"], ["/sales", "C", "Sales & Billing"], ["/hr", "D", "HR, Tenant & Parking"],
  ["/labour", "D", "Labour"], ["/assets", "D", "Assets"], ["/plant", "D", "Plant & Machinery"], ["/accounts", "E", "Accounts & Tally"]];

export default function ComingSoon() {
  const p = useLocation().pathname;
  const m = PHASE.find(([k]) => p.startsWith(k));
  return (
    <>
      <PageHeader docTitle={routeTitle(p)} title={m?.[2] ?? "Coming soon"} crumbs={[{ label: m?.[2] ?? "Roadmap" }]} />
      <Card className="card">
        <Result icon={<ClockCircleOutlined style={{ color: brand.primary }} />} title="This module is on the way"
          subTitle={m ? `Scheduled for Phase ${m[1]} of the BridgeLink development plan.` : "This screen is on the roadmap."} />
      </Card>
    </>
  );
}
