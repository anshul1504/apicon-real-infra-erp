import UserAvatar from "./UserAvatar";
import type { ReactElement } from "react";
import { Dropdown, type DropdownProps } from "antd";
import { FieldTimeOutlined, GlobalOutlined, LayoutOutlined, LogoutOutlined, QuestionCircleOutlined, SettingOutlined, UserOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router-dom";
import dayjs from "dayjs";
import { auth, authApi } from "../lib/api";
import { useCtx } from "../lib/context";
import { initials, roleLabel } from "../lib/nav";

/** Account menu (identity, roles, session end, sign out) — used by the sidebar footer and the header avatar. */
export default function ProfileMenu({ children, placement = "bottomRight" }: { children: ReactElement; placement?: DropdownProps["placement"] }) {
  const { me } = useCtx();
  const nav = useNavigate();
  const end = auth.sessionEnd;
  const head = (
    <div className="pm-head">
      <span className="av lg">{me && <UserAvatar id={me.id} name={me.name} hasAvatar={me.has_avatar} version={me.version} size={44}/>}<i className="online" /></span>
      <div className="who"><b>{me?.name}</b><span>{me?.email || me?.username}</span></div>
      {!!me?.roles.length && <div className="pm-roles">{me.roles.slice(0, 3).map((r) => <span key={r}>{roleLabel(r)}</span>)}{me.roles.length > 3 && <span>+{me.roles.length - 3}</span>}</div>}
      {end && <div className="pm-session"><FieldTimeOutlined /> Signed in until {dayjs(end).format(dayjs(end).isSame(dayjs(), "day") ? "h:mm A" : "DD MMM, h:mm A")}</div>}
    </div>
  );
  return (
    <Dropdown trigger={["click"]} placement={placement} overlayClassName="pm" popupRender={(m) => <div className="pm-card">{head}{m}</div>}
      menu={{ items: [
        { key: "profile", icon: <UserOutlined />, label: "My profile", onClick: () => nav("/profile") },
        { key: "modules", icon: <LayoutOutlined />, label: "All modules", onClick: () => nav("/") },
        { key: "prefs", icon: <SettingOutlined />, label: "Preferences", onClick: () => nav("/profile/edit") },
        { key: "help", icon: <QuestionCircleOutlined />, label: "Help & support" },
        { key: "site", icon: <GlobalOutlined />, label: <a href="https://apicon.in" target="_blank" rel="noreferrer">apicon.in</a> },
        { type: "divider" },
        { key: "logout", icon: <LogoutOutlined />, danger: true, label: "Sign out", onClick: () => authApi.logout() },
      ] }}>
      {children}
    </Dropdown>
  );
}
