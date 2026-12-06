import type { ReactNode } from "react";
import { Button, Dropdown, Grid, Space, Tooltip } from "antd";
import { MoreOutlined } from "@ant-design/icons";
export type TableAction = { key: string; label: string; aria?: string; icon: ReactNode; danger?: boolean; onClick: () => void };
export const useCompactTableActions = () => !Grid.useBreakpoint().md;
export default function TableActions({ actions, record }: { actions: TableAction[]; record: string }) {
  const compact = useCompactTableActions();
  return compact ? <Dropdown trigger={["click"]} placement="bottomRight" menu={{ items: actions.map(a => ({ key: a.key, label: a.label, icon: a.icon, danger: a.danger })), onClick: ({ key }) => actions.find(a => a.key === key)?.onClick() }}><Button type="text" className="table-more-actions" icon={<MoreOutlined />} aria-label={`Actions for ${record}`} /></Dropdown> : <Space size={2} className="table-inline-actions">{actions.map(a => <Tooltip key={a.key} title={a.label}><Button type="text" danger={a.danger} icon={a.icon} aria-label={a.aria || a.label} onClick={a.onClick} /></Tooltip>)}</Space>;
}
