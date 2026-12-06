import UserAvatar from "./UserAvatar";
import { useLayoutEffect, useRef, useState } from "react";
import { Popover, Tooltip } from "antd";
import { DownOutlined, RightOutlined, UpOutlined } from "@ant-design/icons";
import { useLocation, useNavigate } from "react-router-dom";
import { useCtx } from "../lib/context";
import { initials, isActive, navFor, roleLabel, type NavItem } from "../lib/nav";
import ProfileMenu from "./ProfileMenu";

type Props = { collapsed: boolean; onNavigate?: () => void; pending: number };
const SCROLL_KEY = "bs.sbScroll";

/** Dark sidebar. Modules with screens open a flyout panel beside the sidebar (closes on pick / outside click). */
export default function Sidebar({ collapsed, onNavigate, pending }: Props) {
  const nav = useNavigate();
  const { pathname } = useLocation();
  const { me } = useCtx();
  const [fly, setFly] = useState<string | null>(null);
  const scroller = useRef<HTMLElement>(null);
  const go = (key: string) => { setFly(null); nav(key); onNavigate?.(); };

  // Keep the sidebar where the user left it (across navigation, drawer re-open and reload)
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = Number(sessionStorage.getItem(SCROLL_KEY) || 0);
  }, [me?.modules?.length, collapsed]);

  const flyout = (i: NavItem) => {
    const groups: [string, NonNullable<NavItem["children"]>][] = [];
    i.children!.forEach((c) => {
      const g = c.group ?? "";
      const last = groups[groups.length - 1];
      if (last && last[0] === g) last[1].push(c); else groups.push([g, [c]]);
    });
    const n = i.children!.length;
    const cols = n > 16 ? 3 : n > 8 ? 2 : 1;
    return (
      <div className={`fly c${cols}`}>
        <div className="fly-head">
          <span className="ic">{i.icon}</span>
          <div><b>{i.label}</b>{i.desc && <small>{i.desc}</small>}</div>
          <span className="cnt">{i.children!.length} screens</span>
        </div>
        <div className="fly-body">
          {groups.map(([g, list]) => (
            <div key={g} className="fly-grp">
              {groups.length > 1 && g && <div className="fly-gt">{g}</div>}
              <ul>
                {list.map((c) => (
                  <li key={c.key}>
                    <button className={isActive(c.key, pathname) ? "on" : ""} onClick={() => go(c.key)}>
                      <span className="l">{c.label}</span>{c.ready ? <span className="live">Live</span> : <RightOutlined className="go" />}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </div>
    );
  };

  const item = (i: NavItem) => {
    const active = isActive(i.key, pathname);
    const badge = i.badge === "approvals" && pending > 0 ? pending : 0;
    const btn = (
      <button className={`sb-item ${active ? "on" : ""} ${fly === i.key ? "fly-open" : ""}`} onClick={() => (i.children ? undefined : go(i.key))}>
        <span className="ic">{i.icon}{collapsed && badge > 0 && <i className="dot" />}</span>
        {!collapsed && <>
          <span className="lbl">{i.label}</span>
          {badge > 0 && <span className="count">{badge}</span>}
          {i.children && <RightOutlined className="chev" />}
        </>}
      </button>
    );
    if (i.children) {
      return (
        <li key={i.key}>
          <Popover trigger="click" placement="rightTop" arrow={false} open={fly === i.key} onOpenChange={(o) => setFly(o ? i.key : null)}
            content={flyout(i)} overlayClassName="fly-pop" align={{ offset: [14, -6] }}>
            {btn}
          </Popover>
        </li>
      );
    }
    return <li key={i.key}>{collapsed ? <Tooltip title={i.label} placement="right">{btn}</Tooltip> : btn}</li>;
  };

  return (
    <div className={`sb ${collapsed ? "collapsed" : ""}`}>
      <div className="sb-top">
        <div className="sb-brand" onClick={() => go("/")}>
          <span className="logo"><img src="/logo.png" alt="Apicon" /></span>
          {!collapsed && <span className="name">BridgeLink<small>Apicon Real Infra</small></span>}
        </div>
      </div>

      <nav className="sb-nav" ref={scroller} onScroll={(e) => sessionStorage.setItem(SCROLL_KEY, String(e.currentTarget.scrollTop))}>
        {navFor(me?.modules).map((s) => (
          <div key={s.title} className="sb-sec">
            {!collapsed ? <div className="sb-sec-title">{s.title}</div> : <div className="sb-sec-rule" />}
            <ul>{s.items.map(item)}</ul>
          </div>
        ))}
      </nav>

      <ProfileMenu placement={collapsed ? "topLeft" : "top"}>
        <button className="sb-profile">
          <span className="av">{me && <UserAvatar id={me.id} name={me.name} hasAvatar={me.has_avatar} version={me.version} size={36}/>}<i className="online" /></span>
          {!collapsed && <>
            <span className="who"><b>{me?.name ?? "…"}</b><small>{roleLabel(me?.roles[0])}{(me?.roles.length ?? 0) > 1 ? ` +${me!.roles.length - 1}` : ""}</small></span>
            <span className="updown"><UpOutlined /><DownOutlined /></span>
          </>}
        </button>
      </ProfileMenu>
    </div>
  );
}
