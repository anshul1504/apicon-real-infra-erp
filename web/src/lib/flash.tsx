import { useMemo, type ReactNode } from "react";
import { App } from "antd";
import { CheckOutlined, CloseOutlined, ExclamationOutlined, InfoOutlined } from "@ant-design/icons";

/**
 * Global flash messages: every `App.useApp().message.*` call is rendered as a
 * top-right flash card (icon bubble, title, text, close X) that auto-hides after 3 s.
 * Call sites stay unchanged.
 */
type Kind = "success" | "error" | "warning" | "info";
const TITLE: Record<Kind, string> = { success: "Done", error: "Something went wrong", warning: "Please check", info: "For your information" };
const ICON: Record<Kind, ReactNode> = { success: <CheckOutlined />, error: <CloseOutlined />, warning: <ExclamationOutlined />, info: <InfoOutlined /> };
export const FLASH_SECONDS = 3;

const original = App.useApp;
let installed = false;

export function installFlash() {
  if (installed) return;
  installed = true;
  (App as any).useApp = function useFlashApp() {
    const ctx = original();
    const notification = ctx.notification;
    const message = useMemo(() => {
      const show = (kind: Kind) => (content: any, duration?: number | (() => void), onClose?: () => void) => {
        const cfg = content && typeof content === "object" && "content" in content ? content : { content };
        const close = typeof duration === "function" ? duration : onClose ?? cfg.onClose;
        notification.open({
          key: cfg.key,
          message: TITLE[kind],
          description: cfg.content,
          icon: <span className="flash-icon">{ICON[kind]}</span>,
          closeIcon: <CloseOutlined />,
          className: `flash flash-${kind}`,
          placement: "topRight",
          duration: typeof duration === "number" ? Math.min(duration, FLASH_SECONDS) : FLASH_SECONDS,
          onClose: close,
          role: kind === "error" ? "alert" : "status",
        });
        return Promise.resolve(true) as any;
      };
      return {
        ...ctx.message,
        success: show("success"),
        error: show("error"),
        warning: show("warning"),
        warn: show("warning"),
        info: show("info"),
        open: (cfg: any) => show((cfg?.type as Kind) ?? "info")(cfg, cfg?.duration),
        destroy: (key?: any) => notification.destroy(key),
      } as typeof ctx.message;
    }, [notification, ctx.message]);
    if (import.meta.env.DEV) (window as any).__flash = message;
    return useMemo(() => ({ ...ctx, message }), [ctx, message]);
  };
}
