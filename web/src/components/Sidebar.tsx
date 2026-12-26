import UserAvatar from "./UserAvatar";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Popover, Tooltip } from "antd";
import { DownOutlined, PushpinFilled, PushpinOutlined, RightOutlined, UpOutlined } from "@ant-design/icons";
import { useLocation, useNavigate } from "react-router-dom";
import { useCtx } from "../lib/context";
import { destinations, isActive, navFor, roleLabel, primaryRole, screenOf, type NavItem } from "../lib/nav";
import { togglePin, usePins, visitScreen } from "../lib/pins";
import ProfileMenu from "./ProfileMenu";

type Props = { collapsed: boolean; onNavigate?: () => void; pending: number; chat?: number; mail?: number };
const SCROLL_KEY = "bs.sbScroll";

/** Dark sidebar. Modules with screens open a flyout panel beside the sidebar (closes on pick / outside click). */
export default function Sidebar({ collapsed, onNavigate, pending, chat = 0, mail = 0 }: Props) {
  const nav = useNavigate();
  const { pathname } = useLocation();
  const { me } = useCtx();
  const [fly, setFly] = useState<string | null>(null);
  const scroller = useRef<HTMLElement>(null);
  const go = (key: string) => { setFly(null); nav(key); onNavigate?.(); };
  const { pinned } = usePins();
  const dests = destinations(me?.modules, me?.roles);
  const pinnedItems = pinned.map((k) => dests.find((d) => d.key === k)).filter(Boolean) as ReturnType<typeof destinations>;
  // Remember screens the user opens (⌘K "Recently visited")
  useEffect(() => { const s = screenOf(pathname, me?.modules); if (s?.ready) visitScreen(s.key); }, [pathname, me?.modules]);

  // Keep the sidebar where the user left it (across navigation, drawer re-open and reload)
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = Number(sessionStorage.getItem(SCROLL_KEY) || 0);
  }, [me?.modules?.length, collapsed]);
  // The active module stays visible: if navigation lands on a module scrolled out of view, bring it in (no jump when visible)
  useEffect(() => {
    const id = requestAnimationFrame(() => {
      const el = scroller.current, on = el?.querySelector<HTMLElement>(".sb-item.on");
      if (!el || !on) return;
      const box = el.getBoundingClientRect(), r = on.getBoundingClientRect();
      if (r.top < box.top + 24 || r.bottom > box.bottom - 24)
        el.scrollTo({ top: el.scrollTop + (r.top - box.top) - el.clientHeight / 3, behavior: "smooth" });
    });
    return () => cancelAnimationFrame(id);
  }, [pathname, me?.modules?.length, collapsed]);

  const flyout = (i: NavItem) => {
    const groups: [string, NonNullable<NavItem["children"]>][] = [];
    const live = i.children!.filter((c) => c.ready);
    live.forEach((c) => {
      const g = c.group ?? "";
      const last = groups[groups.length - 1];
      if (last && last[0] === g) last[1].push(c); else groups.push([g, [c]]);
    });
    const n = live.length;
    const cols = n > 16 ? 3 : n > 8 ? 2 : 1;
    return (
      <div className={`fly c${cols}`}>
        <button type="button" className={`fly-head ${pathname === i.key ? "on" : ""}`} onClick={() => go(i.key)}>
          <span className="ic">{i.icon}</span>
          <div><b>{i.label}</b>{i.desc && <small>{i.desc}</small>}<span className="fly-open-link">Open overview <RightOutlined /></span></div>
        </button>
        <div className="fly-body">
          {!live.length && <div className="fly-gt">Screens coming soon</div>}
          {groups.map(([g, list]) => (
            <div key={g} className="fly-grp">
              {groups.length > 1 && g && <div className="fly-gt">{g}</div>}
              <ul>
                {list.map((c) => (
                  <li key={c.key}>
                    <button className={isActive(c.key, pathname) ? "on" : ""} onClick={() => go(c.key)}>
                      <span className="l">{c.label}</span>
                      <Tooltip title={pinned.includes(c.key) ? "Unpin" : "Pin to sidebar"} mouseEnterDelay={0.4}>
                        <span role="button" className={`pin ${pinned.includes(c.key) ? "is" : ""}`} onClick={(e) => { e.stopPropagation(); togglePin(c.key); }}>
                          {pinned.includes(c.key) ? <PushpinFilled /> : <PushpinOutlined />}
                        </span>
                      </Tooltip>
                      <RightOutlined className="go" />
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
    const badge = i.badge === "approvals" && pending > 0 ? pending : i.badge === "chat" && chat > 0 ? chat : i.badge === "mail" && mail > 0 ? mail : 0;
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
            content={flyout(i)} overlayClassName="fly-pop" autoAdjustOverflow={false}
            align={{ offset: [14, -6], overflow: { adjustX: false, adjustY: false, shiftY: true } }}>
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
        {pinnedItems.length > 0 && (
          <div className="sb-sec">
            {!collapsed ? <div className="sb-sec-title">Pinned</div> : <div className="sb-sec-rule" />}
            <ul>{pinnedItems.map((d) => {
              const btn = (
                <button className={`sb-item ${isActive(d.key, pathname) ? "on" : ""}`} onClick={() => go(d.key)}>
                  <span className="ic">{d.icon}</span>
                  {!collapsed && <><span className="lbl">{d.label}</span>
                    <span role="button" className="unpin" title="Unpin" onClick={(e) => { e.stopPropagation(); togglePin(d.key); }}><PushpinFilled /></span></>}
                </button>);
              return <li key={"pin" + d.key}>{collapsed ? <Tooltip title={`${d.label} · ${d.parent}`} placement="right">{btn}</Tooltip> : btn}</li>;
            })}</ul>
          </div>
        )}
        {navFor(me?.modules, me?.roles).map((s) => (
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
            <span className="who"><b>{me?.name ?? "…"}</b><small>{roleLabel(primaryRole(me?.roles))}{(me?.roles.length ?? 0) > 1 ? ` +${me!.roles.length - 1}` : ""}</small></span>
            <span className="updown"><UpOutlined /><DownOutlined /></span>
          </>}
        </button>
      </ProfileMenu>
    </div>
  );
}
