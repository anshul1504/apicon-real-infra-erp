import { useEffect } from "react";
import { NAV } from "./nav";

export const APP_NAME = "BridgeLink";
const EXTRA: [string, string][] = [
  ["/login", "Sign in"], ["/settings", "Settings"], ["/profile", "My profile"], ["/print", "Print"],
];

/** Formats a tab title: "<page> · BridgeLink". */
export const tabTitle = (page?: string) => (page?.trim() ? `${page.trim()} · ${APP_NAME}` : `${APP_NAME} ERP`);

/** Best nav label for a route (longest matching nav key wins) — fallback when a page renders no PageHeader. */
export function routeTitle(pathname: string): string | undefined {
  let best: { key: string; label: string } | undefined;
  const consider = (key: string, label: string) => {
    const hit = key === "/" ? pathname === "/" : pathname === key || pathname.startsWith(key + "/");
    if (hit && (!best || key.length > best.key.length)) best = { key, label };
  };
  for (const s of NAV) for (const i of s.items) { consider(i.key, i.label); i.children?.forEach((c) => consider(c.key, c.label)); }
  EXTRA.forEach(([k, l]) => consider(k, l));
  return best?.label;
}

/** Sets the browser tab title while the calling page is mounted. */
export function useDocumentTitle(page?: string) {
  useEffect(() => { if (page) document.title = tabTitle(page); }, [page]);
}
