import { useState } from "react";
import { Badge, Button, Dropdown, Empty, Segmented, Spin, Tooltip } from "antd";
import { AlertOutlined, AuditOutlined, BellOutlined, CheckOutlined, ClearOutlined, CloseOutlined, ClockCircleOutlined, CustomerServiceOutlined, SettingOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import { api } from "../lib/api";
dayjs.extend(relativeTime);

const ICON: Record<string, any> = { approval: <AuditOutlined />, reminder: <ClockCircleOutlined />, alert: <AlertOutlined />, helpdesk: <CustomerServiceOutlined />, system: <BellOutlined /> };
export const useNotifications = (tab = "all", limit = 30) =>
  useQuery({ queryKey: ["notifications", tab, limit], queryFn: () => api<any>(`/notifications?tab=${tab}&limit=${limit}`), refetchInterval: 60_000 });

export function NotificationItem({ n, onOpen, onClear }: { n: any; onOpen: (n: any) => void; onClear?: (n: any) => void }) {
  return <div className="nc-wrap"><button className={`nc-item ${n.read ? "" : "unread"} ${n.severity}`} onClick={() => onOpen(n)}>
    <span className={`nc-ic ${n.category}`}>{ICON[n.category] ?? <BellOutlined />}</span>
    <span className="nc-text"><b>{n.title}</b>{n.body && <span>{n.body}</span>}<small>{dayjs(n.createdAt).fromNow()}{n.emailed ? " · emailed" : ""}{n.resolved ? " · done" : ""}</small></span>
    {!n.read && <i className="nc-dot" />}
  </button>{onClear && <Tooltip title="Clear"><button className="nc-x" aria-label="Clear notification" onClick={() => onClear(n)}><CloseOutlined /></button></Tooltip>}</div>;
}

/** Header bell: approvals waiting on me, reminders and alerts; read state, mark all read, link to settings. */
export default function NotificationCenter() {
  const nav = useNavigate(), qc = useQueryClient();
  const [tab, setTab] = useState("all"), [open, setOpen] = useState(false);
  const q = useNotifications(tab, 12), d = q.data;
  const unread = d?.unread ?? 0;
  const read = async (body: any) => { await api("/notifications/read", { method: "POST", body }); qc.invalidateQueries({ queryKey: ["notifications"] }); };
  const clear = async (body: any) => { await api("/notifications/clear", { method: "POST", body }); qc.invalidateQueries({ queryKey: ["notifications"] }); };
  const openItem = (n: any) => { if (!n.read) read({ ids: [n.id] }); setOpen(false); if (n.link) nav(n.link); };
  const panel = <div className="nc">
    <div className="nc-head"><div><b>Notifications</b>{unread > 0 && <span className="nc-count">{unread} new</span>}</div>
      <div><Tooltip title="Mark all as read"><Button size="small" type="text" icon={<CheckOutlined />} disabled={!unread} onClick={() => read({ all: true })} /></Tooltip>
        <Tooltip title="Clear all"><Button size="small" type="text" icon={<ClearOutlined />} disabled={!(d?.items ?? []).length} onClick={() => clear({ all: true })} /></Tooltip>
        <Tooltip title="Email & reminder settings"><Button size="small" type="text" icon={<SettingOutlined />} onClick={() => { setOpen(false); nav("/me/notifications"); }} /></Tooltip></div></div>
    <Segmented block size="small" value={tab} onChange={v => setTab(String(v))} options={[{ label: "All", value: "all" }, { label: `Approvals${d?.counts?.approval ? ` ${d.counts.approval}` : ""}`, value: "approval" }, { label: `Alerts${d?.counts?.alert ? ` ${d.counts.alert}` : ""}`, value: "alert" }, { label: "Unread", value: "unread" }]} />
    <div className="nc-list">
      {q.isLoading ? <div className="nc-empty"><Spin /></div> : !(d?.items ?? []).length
        ? <div className="nc-empty"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={tab === "unread" ? "You’re all caught up" : "Nothing here yet"} /></div>
        : d.items.map((n: any) => <NotificationItem key={n.id} n={n} onOpen={openItem} onClear={(x) => clear({ ids: [x.id] })} />)}
    </div>
    <div className="nc-foot"><button onClick={() => { setOpen(false); nav("/notifications"); }}>View all notifications</button><button onClick={() => { setOpen(false); nav("/inbox"); }}>Approvals inbox</button></div>
  </div>;
  return <Dropdown open={open} onOpenChange={setOpen} trigger={["click"]} placement="bottomRight" popupRender={() => panel}>
    <Badge count={unread} size="small" offset={[-6, 6]} overflowCount={99}>
      <Button className="hdr-btn" type="text" icon={<BellOutlined />} aria-label={`Notifications${unread ? `, ${unread} new` : ""}`} />
    </Badge>
  </Dropdown>;
}
