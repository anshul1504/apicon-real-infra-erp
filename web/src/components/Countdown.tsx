import { useEffect, useState } from "react";
import { ClockCircleOutlined, LockOutlined } from "@ant-design/icons";
import dayjs from "dayjs";

/** Live bid-deadline chip: "Closes in 2d 4h" → "Deadline passed". */
export default function Countdown({ to, compact = false }: { to: string; compact?: boolean }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 30_000); return () => clearInterval(t); }, []);
  const ms = dayjs(to).valueOf() - now;
  if (ms <= 0) return <span className="cd over"><LockOutlined /> {compact ? "Closed" : `Deadline passed · ${dayjs(to).format("DD MMM, h:mm A")}`}</span>;
  const d = Math.floor(ms / 86_400_000), h = Math.floor((ms % 86_400_000) / 3_600_000), m = Math.floor((ms % 3_600_000) / 60_000);
  const txt = d > 0 ? `${d}d ${h}h` : h > 0 ? `${h}h ${m}m` : `${m}m`;
  return <span className={`cd ${ms < 86_400_000 ? "soon" : ""}`}><ClockCircleOutlined /> {compact ? txt : `Closes in ${txt} · ${dayjs(to).format("DD MMM, h:mm A")}`}</span>;
}
