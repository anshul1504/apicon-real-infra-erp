import { Cascader } from "antd";
import { BankOutlined, DownOutlined, RightOutlined } from "@ant-design/icons";
import { useCtx } from "../lib/context";

/** Header company → project → site switcher (multi-entity, ORG-01). */
export default function ContextSwitcher({ compact }: { compact?: boolean }) {
  const { entities, entity, project, site, select } = useCtx();
  const nameOf = (e?: { code: string; name: string }) => e ? (e.name?.trim() || `${e.code} (details pending)`) : "Select";
  const options = entities.map((e) => ({
    value: e.id, label: <span className="ws-opt"><b>{e.code}</b>{e.name?.trim() || <i className="muted">details pending</i>}</span>,
    children: e.projects.length ? e.projects.map((p) => ({
      value: p.id, label: <span className="ws-opt"><b>{p.code}</b>{p.name}</span>,
      children: p.sites.length ? p.sites.map((s) => ({ value: s.id, label: s.name })) : undefined,
    })) : undefined,
  }));
  return (
    <Cascader options={options} allowClear={false} placement="bottomLeft" popupClassName="ws-pop" expandTrigger="hover" changeOnSelect
      value={[entity?.id, project?.id, site?.id].filter(Boolean) as string[]}
      onChange={(v) => select(v?.[0] as string, v?.[1] as string, v?.[2] as string)}>
      <button className="ctx" title="Switch company, project or site">
        <span className="ctx-av"><BankOutlined /></span>
        {compact ? (
          <span className="ctx-one"><b>{project?.code ?? entity?.code ?? "—"}</b>{project ? (site ? ` · ${site.name}` : "") : entity ? ` · ${nameOf(entity)}` : ""}</span>
        ) : (
          <span className="ctx-path">
            <span className="seg"><small>Company</small><b>{nameOf(entity)}</b></span>
            <RightOutlined className="sep" />
            <span className="seg"><small>Project</small><b>{project ? `${project.code} · ${project.name}` : "All projects"}</b></span>
            <RightOutlined className="sep" />
            <span className="seg"><small>Site</small><b>{site?.name ?? "All sites"}</b></span>
          </span>
        )}
        <DownOutlined className="ctx-caret" />
      </button>
    </Cascader>
  );
}
