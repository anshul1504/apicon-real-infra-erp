import { Cascader } from "antd";
import { BankOutlined, DownOutlined, RightOutlined } from "@ant-design/icons";
import { useCtx } from "../lib/context";

/** Header company → project → site switcher (multi-entity, ORG-01). */
export default function ContextSwitcher({ compact }: { compact?: boolean }) {
  const { entities, entity, project, site, select } = useCtx();
  const options = entities.map((e) => ({
    value: e.id, label: <span className="ws-opt"><b>{e.code}</b>{e.name}</span>,
    children: e.projects.map((p) => ({
      value: p.id, label: <span className="ws-opt"><b>{p.code}</b>{p.name}</span>,
      children: p.sites.map((s) => ({ value: s.id, label: s.name })),
    })),
  }));
  return (
    <Cascader options={options} allowClear={false} placement="bottomLeft" popupClassName="ws-pop" expandTrigger="hover"
      value={[entity?.id, project?.id, site?.id].filter(Boolean) as string[]}
      onChange={(v) => select(v?.[0] as string, v?.[1] as string, v?.[2] as string)}>
      <button className="ctx" title="Switch company, project or site">
        <span className="ctx-av"><BankOutlined /></span>
        {compact ? (
          <span className="ctx-one"><b>{project?.code ?? "—"}</b>{site ? ` · ${site.name}` : ""}</span>
        ) : (
          <span className="ctx-path">
            <span className="seg"><small>Company</small><b>{entity?.name ?? "Select"}</b></span>
            <RightOutlined className="sep" />
            <span className="seg"><small>Project</small><b>{project ? `${project.code} · ${project.name}` : "—"}</b></span>
            <RightOutlined className="sep" />
            <span className="seg"><small>Site</small><b>{site?.name ?? "All sites"}</b></span>
          </span>
        )}
        <DownOutlined className="ctx-caret" />
      </button>
    </Cascader>
  );
}
