import { useEffect, useState } from "react";
import { api } from "./api";

/** Unread team-chat messages for the sidebar badge (every 30 s; the chat page itself polls faster). */
export function useChatBadge(enabled: boolean) {
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    let stop = false, t: ReturnType<typeof setTimeout>;
    const tick = () => api<{ total: number }>("/chat/unread").then(d => { if (!stop) setN(d.total); }).catch(() => {}).finally(() => { if (!stop) t = setTimeout(tick, 30000); });
    tick();
    return () => { stop = true; clearTimeout(t); };
  }, [enabled]);
  return n;
}
