import { CheckOutlined, CloseOutlined, RollbackOutlined, StopOutlined } from "@ant-design/icons";

type Step = { key: string; label: string };
const SIDE: Record<string, { label: string; icon: JSX.Element; tone: string }> = {
  returned: { label: "Returned", icon: <RollbackOutlined />, tone: "warn" },
  rejected: { label: "Rejected", icon: <CloseOutlined />, tone: "bad" },
  cancelled: { label: "Cancelled", icon: <StopOutlined />, tone: "muted" },
  blocked: { label: "Blocked", icon: <StopOutlined />, tone: "bad" },
};

/** Document lifecycle stepper. Off-path statuses (returned/rejected/cancelled/blocked) mark where the flow stopped. */
export default function DocSteps({ steps, status, at }: { steps: Step[]; status: string; at?: string }) {
  const side = SIDE[status];
  const anchor = side ? (at ?? (status === "returned" ? "in_review" : steps[Math.max(0, steps.findIndex((s) => s.key === "in_review"))].key)) : status;
  const idx = Math.max(0, steps.findIndex((s) => s.key === anchor));
  return (
    <ol className="dsteps">
      {steps.map((s, i) => {
        const state = side && i === idx ? side.tone : i < idx || (!side && i === idx && i === steps.length - 1) ? "done" : i === idx ? "now" : "todo";
        return (
          <li key={s.key} className={`ds ${state}`}>
            <span className="dot">{state === "done" ? <CheckOutlined /> : side && i === idx ? side.icon : i + 1}</span>
            <span className="lbl">{side && i === idx ? side.label : s.label}</span>
            {i < steps.length - 1 && <span className="bar" />}
          </li>
        );
      })}
    </ol>
  );
}

export const MR_STEPS = [{ key: "draft", label: "Draft" }, { key: "in_review", label: "PM review" }, { key: "approved", label: "Approved" }, { key: "closed", label: "Fulfilled" }];
export const INDENT_STEPS = [{ key: "draft", label: "Draft" }, { key: "in_review", label: "Procurement approval" }, { key: "approved", label: "Approved" }, { key: "closed", label: "Sourced" }];
export const VENDOR_STEPS = [{ key: "draft", label: "Draft" }, { key: "in_review", label: "Compliance review" }, { key: "active", label: "Active" }];
export const AWARD_STEPS = [{ key: "draft", label: "Draft award" }, { key: "in_review", label: "Award approval" }, { key: "approved", label: "Approved" }, { key: "ordered", label: "PO raised" }];
