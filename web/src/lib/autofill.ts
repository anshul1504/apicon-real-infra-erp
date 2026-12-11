/** AUTO-01 provenance tracking, AUTO-02 recent selections, AUTO-05 form metrics — shared by the top field workflows. */
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, auth, newKey } from "./api";

export type Source = "master_default" | "upstream" | "device" | "import" | "ocr" | "assistant" | "voice" | "template" | "copy_previous" | "user";
export const SOURCE_LABEL: Record<Source, string> = {
  master_default: "Default", upstream: "Approved record", device: "Current context", import: "Imported", ocr: "Read from document",
  assistant: "Ask Span", voice: "Voice", template: "Template", copy_previous: "Previous report", user: "You",
};
export const SOURCE_COLOR: Partial<Record<Source, string>> = { assistant: "purple", voice: "magenta", template: "geekblue", copy_previous: "cyan", upstream: "green", ocr: "orange", import: "gold", master_default: "default", device: "default" };

type Origin = { origin: Source; ref?: string; original: unknown };

const prim = (v: any) => (v && typeof v === "object" && typeof v.format === "function" ? v.format("YYYY-MM-DD") : v);

/** Flatten nested form values into field paths: lines[0].qty, needBy … (empty values dropped). */
export function flatten(v: any, prefix = "", out: Record<string, unknown> = {}): Record<string, unknown> {
  if (Array.isArray(v)) v.forEach((x, i) => flatten(x, `${prefix}[${i}]`, out));
  else if (v && typeof v === "object" && typeof v.format !== "function") Object.entries(v).forEach(([k, x]) => flatten(x, prefix ? `${prefix}.${k}` : k, out));
  else if (v !== undefined && v !== null && v !== "") out[prefix] = prim(v);
  return out;
}
const same = (a: unknown, b: unknown) => String(a ?? "") === String(b ?? "") || (a != null && b != null && !isNaN(Number(a)) && !isNaN(Number(b)) && Number(a) === Number(b));

/** Remembers where each prefilled field came from; compares with the value finally saved. */
export function useProvenance() {
  const map = useRef<Record<string, Origin>>({});
  const [, tick] = useState(0);
  return {
    mark(values: any, origin: Source, ref?: string, prefix = "") {
      Object.entries(flatten(values, prefix)).forEach(([f, v]) => { map.current[f] = { origin, ref, original: v }; });
      tick(n => n + 1);
    },
    forget(prefix: string) { Object.keys(map.current).filter(k => k.startsWith(prefix)).forEach(k => delete map.current[k]); tick(n => n + 1); },
    get(field: string) { return map.current[field]; },
    sources() { return [...new Set(Object.values(map.current).map(o => o.origin))]; },
    /** fields for POST /field-provenance + counts for the metrics hook */
    build(values: any) {
      const flat = flatten(values);
      const fields = Object.entries(flat).map(([field, value]) => {
        const o = map.current[field];
        return o ? { field, origin: o.origin, originRef: o.ref ?? "", original: o.original, value } : { field, origin: "user" as Source, value };
      });
      const prefilled = fields.filter(f => f.origin !== "user").length;
      const corrected = fields.filter(f => f.origin !== "user" && !same((f as any).original, f.value)).length;
      return { fields, total: fields.length, prefilled, corrected };
    },
  };
}
export type Provenance = ReturnType<typeof useProvenance>;

export async function saveProvenance(resource: string, recordId: string, fields: any[]) {
  if (!fields.length) return;
  try { await api("/field-provenance", { method: "POST", body: { resource, recordId, fields: fields.slice(0, 300) } }); } catch { /* provenance never blocks the save */ }
}

const device = () => (window.innerWidth < 768 ? "mobile" : window.innerWidth < 1100 ? "tablet" : "desktop");

/** AUTO-05: time from opening the form to save, prefill share, corrections, failures and blocked duplicates. */
export function useFormMetrics(form: string, projectId?: string) {
  const session = useRef(newKey());
  const started = useRef(new Date());
  const done = useRef(false);
  const dirty = useRef(false);
  const last = useRef<{ total: number; prefilled: number; corrected: number; sources: string[] }>({ total: 0, prefilled: 0, corrected: 0, sources: [] });
  const send = (outcome: string, extra: Record<string, unknown> = {}, keepalive = false) => {
    const body = JSON.stringify({ sessionId: session.current, form, startedAt: started.current.toISOString(), finishedAt: new Date().toISOString(),
      fieldsTotal: last.current.total, fieldsPrefilled: last.current.prefilled, fieldsCorrected: last.current.corrected, sources: last.current.sources,
      outcome, device: device(), ...(projectId ? { projectId } : {}), ...extra });
    fetch("/api/v1/form-metrics", { method: "POST", keepalive, headers: { "Content-Type": "application/json", ...(auth.token ? { Authorization: `Bearer ${auth.token}` } : {}) }, body }).catch(() => undefined);
  };
  useEffect(() => {
    const leave = () => { if (!done.current && dirty.current) { done.current = true; send("abandoned", {}, true); } };
    window.addEventListener("pagehide", leave); // reload / tab closed
    return () => { window.removeEventListener("pagehide", leave); leave(); }; // navigated away inside the app
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return {
    touched() { dirty.current = true; },
    counts(c: { total: number; prefilled: number; corrected: number }, sources: string[] = []) { last.current = { ...c, sources }; },
    saved(recordId?: string, duplicate = false) { done.current = true; send(duplicate ? "duplicate_blocked" : "saved", recordId ? { recordId } : {}); },
    failed(e: any) {
      const code = String(e?.code ?? "ERROR");
      if (/DUPLICATE|IDEMPOTENCY/.test(code)) send("duplicate_blocked", { errorCode: code });
      else send("failed", { errorCode: code });
      session.current = newKey(); // a retry is a new attempt; the clock keeps the whole sitting
    },
  };
}

/** AUTO-02 recent selections for pickers (server re-checks visibility). */
export function useRecent(kind: "item" | "vendor" | "wbs" | "worker" | "work_order" | "trade") {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["recent", kind], queryFn: () => api<{ items: { id: string; label: string; uses: number }[] }>(`/recent-selections?kind=${kind}`), staleTime: 60_000 });
  return {
    items: q.data?.items ?? [],
    push: (ids: string[]) => { const u = [...new Set(ids.filter(Boolean))]; if (u.length) api("/recent-selections", { method: "POST", body: { kind, ids: u.slice(0, 20) } }).then(() => qc.invalidateQueries({ queryKey: ["recent", kind] })).catch(() => undefined); },
  };
}

/** Options for an antd Select with a "Recent" group first. */
export function withRecent<T extends { value: string; label: string }>(all: T[], recent: { id: string }[]) {
  const ids = new Set(recent.map(r => r.id));
  const rec = recent.map(r => all.find(o => o.value === r.id)).filter(Boolean) as T[];
  if (!rec.length) return all;
  return [{ label: "Recent", title: "Recent", options: rec.map(o => ({ ...o, value: o.value })) }, { label: "All", title: "All", options: all.filter(o => !ids.has(o.value)) }] as any;
}
