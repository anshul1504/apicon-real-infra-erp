import ReportIssue from "./components/ReportIssue";
import Calculator from "./components/Calculator";
import NotificationCenter from "./components/NotificationCenter";
import { useEffect, useState, type ReactNode } from "react";
import { Button, Drawer, Dropdown, Grid, Result, Tooltip } from "antd";
import { DownOutlined, LockOutlined, MenuFoldOutlined, MenuOutlined, MenuUnfoldOutlined, PlusOutlined, QuestionCircleOutlined, SearchOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router-dom";
import UserAvatar from "./components/UserAvatar";
import Sidebar from "./components/Sidebar";
import ErrorBoundary from "./components/ErrorBoundary";
import CommandPalette from "./components/CommandPalette";
import ContextSwitcher from "./components/ContextSwitcher";
import Assistant from "./components/Assistant";
import ModuleNavigation from "./components/ModuleNavigation";
import Footer from "./components/Footer";
import ProfileMenu from "./components/ProfileMenu";
import { useCtx } from "./lib/context";
import { initials, isPortalOnly, moduleOfPath } from "./lib/nav";
import { routeTitle, tabTitle } from "./lib/title";
const IN_APP = typeof navigator !== "undefined" && /BridgeLinkApp\//.test(navigator.userAgent);
import { api, auth } from "./lib/api";
import { useChatBadge } from "./lib/chat";

export default function Shell({ children }: { children: ReactNode }) {
  const nav = useNavigate();
  const { pathname } = useLocation();
  const { me } = useCtx();
  const screens = Grid.useBreakpoint();
  const mobile = !screens.lg;
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("bs.sbCollapsed") === "1");
  const [drawer, setDrawer] = useState(false);
  const [cmdk, setCmdk] = useState(false);
  const inbox = useQuery({ queryKey: ["inbox"], queryFn: () => api<any>("/me/approvals"), refetchInterval: 60_000 });
  const tasks: any[] = inbox.data?.items ?? [];
  const chatUnread = useChatBadge(!!me?.modules?.includes("chat") && pathname !== "/chat");
  const mailUnread = useChatBadge(!!me?.modules?.includes("mail") && pathname !== "/mail", "/mail/unread", 120000);

  const toggle = () => setCollapsed((c) => { localStorage.setItem("bs.sbCollapsed", c ? "0" : "1"); return !c; });

  // ⌘K / Ctrl+K opens quick search
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setCmdk(true); } };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);

  // Shift session: sign out when it ends (9h, or 7 days with "Keep me signed in")
  useEffect(() => {
    const end = auth.sessionEnd;
    if (!end) return;
    const ms = end.getTime() - Date.now();
    const out = () => { auth.clear(); location.href = "/login?expired=1"; };
    if (ms <= 0) { out(); return; }
    const t = setTimeout(out, Math.min(ms, 2 ** 31 - 1));
    return () => clearTimeout(t);
  }, []);

  // Route guard for navigation: modules outside the user's roles show "no access" (API is still RBAC-checked)
  // Route fallback title; pages with a PageHeader set a more specific one (document no., record name).
  useEffect(() => { if (!document.querySelector(".page-head")) document.title = tabTitle(routeTitle(pathname)); }, [pathname]);
  const mod = moduleOfPath(pathname, me?.modules);
  const blocked = !!(me?.modules && mod?.module && !me.modules.includes(mod.module));
  const canProcure = !!me?.modules?.includes("procurement");

  const sidebar = (
    <Sidebar collapsed={!mobile && collapsed} onNavigate={() => setDrawer(false)} pending={tasks.length} chat={chatUnread} mail={mailUnread} />
  );

  // Inside the BridgeLink Android app the phone shows its own header, navigation and assistant: render only the page.
  if (IN_APP) return (
    <div className="app in-app">
      <main className="content">
        {blocked ? <Result icon={<LockOutlined style={{ color: "#888C97" }} />} title="You don’t have access to this module" subTitle={`${mod?.label} isn’t part of your role.`} />
          : <ErrorBoundary resetKey={pathname}>{children}</ErrorBoundary>}
      </main>
    </div>
  );

  return (
    <div className={`app ${!mobile && collapsed ? "sb-collapsed" : ""} ${pathname === "/chat" ? "on-chat" : ""}`}>
      {mobile ? (
        <Drawer open={drawer} onClose={() => setDrawer(false)} placement="left" width={280} closable={false} styles={{ body: { padding: 0 } }}>{sidebar}</Drawer>
      ) : <aside className="app-sider">{sidebar}</aside>}

      <div className="app-main">
        <div className="app-header">
        <header className="topbar">
          {mobile
            ? <Button className="hdr-btn" type="text" icon={<MenuOutlined />} onClick={() => setDrawer(true)} />
            : <Tooltip title={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
                <Button className="hdr-btn" type="text" icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />} onClick={toggle} />
              </Tooltip>}
          {!isPortalOnly(me?.modules) && <ContextSwitcher compact={!screens.xxl} />}
          <div style={{ flex: 1 }} />
          {screens.md && (
            <button className="topbar-search" onClick={() => setCmdk(true)}>
              <SearchOutlined /><span className="ph">Search…</span><kbd>{/Mac/i.test(navigator.platform) ? "⌘" : "Ctrl"} K</kbd>
            </button>
          )}
          {!screens.md && <Button className="hdr-btn" type="text" icon={<SearchOutlined />} onClick={() => setCmdk(true)} />}
          {screens.md && canProcure && (
            <Dropdown trigger={["click"]} placement="bottomRight" menu={{ items: [
              { key: "/procurement/material-requests/new", label: "Material request" },
            ], onClick: ({ key }) => nav(key) }}>
              <Button type="primary" icon={<PlusOutlined />}>Create</Button>
            </Dropdown>
          )}
          {me && !isPortalOnly(me.modules) && <Calculator />}
          <NotificationCenter />
          {me && !(me.modules ?? []).every((m: string) => m === "portal") && <ReportIssue />}
          {screens.md && <Dropdown trigger={["click"]} placement="bottomRight" menu={{ items: [
            { key: "ask", label: "Ask Span — chat help" }, { key: "search", label: `Search records (${/Mac/i.test(navigator.platform) ? "⌘" : "Ctrl"} K)` },
            { key: "/me/notifications", label: "Email & reminder settings" }, { key: "/helpdesk/tickets", label: "My IT tickets" }, { key: "/reports/center", label: "Report Center" },
          ], onClick: ({ key }) => key === "ask" ? window.dispatchEvent(new Event("bs:assistant-open")) : key === "search" ? setCmdk(true) : nav(key) }}>
            <Tooltip title="Help"><Button className="hdr-btn" type="text" icon={<QuestionCircleOutlined />} aria-label="Help" /></Tooltip></Dropdown>}
          <span className="hdr-divider" />
          <ProfileMenu placement="bottomRight">
            <button className="hdr-user">
              <span className="av sm">{me && <UserAvatar id={me.id} name={me.name} hasAvatar={me.has_avatar} version={me.version} size={36}/>}<i className="online" /></span>
              {screens.xl && <span className="who"><b>{me?.name}</b><small>{me?.designation}</small></span>}
              {screens.md && <DownOutlined className="caret" />}
            </button>
          </ProfileMenu>
        </header>
        <ModuleNavigation />
        </div>
        <main className="content">
          {blocked ? (
            <Result icon={<LockOutlined style={{ color: "#888C97" }} />} title="You don’t have access to this module"
              subTitle={`${mod?.label} isn’t part of your role. Ask your administrator if you need it.`}
              extra={<Button type="primary" onClick={() => nav("/")}>Back to modules</Button>} />
          ) : <ErrorBoundary resetKey={pathname}>{children}</ErrorBoundary>}
        </main>
        <Footer />
      </div>
      <CommandPalette open={cmdk} onClose={() => setCmdk(false)} />
      <Assistant />
    </div>
  );
}
