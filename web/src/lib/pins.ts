import { useEffect, useState } from "react";

/** Per-browser pinned screens and recently visited screens (sidebar + ⌘K). */
const PIN_KEY = "bs.pins", RECENT_KEY = "bs.recentScreens", EVT = "bs-pins";
const read = (k: string): string[] => { try { return JSON.parse(localStorage.getItem(k) || "[]"); } catch { return []; } };
const write = (k: string, v: string[]) => { localStorage.setItem(k, JSON.stringify(v)); window.dispatchEvent(new Event(EVT)); };

export const pins = () => read(PIN_KEY);
export const togglePin = (key: string) => { const p = pins(); write(PIN_KEY, p.includes(key) ? p.filter((k) => k !== key) : [...p, key].slice(-12)); };
export const recentScreens = () => read(RECENT_KEY);
export const visitScreen = (key: string) => { const r = recentScreens(); if (r[0] !== key) write(RECENT_KEY, [key, ...r.filter((k) => k !== key)].slice(0, 6)); };

/** Re-renders when pins/recents change (this tab or another). */
export function usePins() {
  const [, tick] = useState(0);
  useEffect(() => {
    const h = () => tick((n) => n + 1);
    window.addEventListener(EVT, h); window.addEventListener("storage", h);
    return () => { window.removeEventListener(EVT, h); window.removeEventListener("storage", h); };
  }, []);
  return { pinned: pins(), recent: recentScreens() };
}
