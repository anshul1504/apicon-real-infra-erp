export type ApiError = { code: string; message: string; fieldErrors: Record<string, string[]>; traceId: string; retryable: boolean; status: number };

const TOKEN = "bs.access";
const REFRESH = "bs.refresh";

export const auth = {
  get token() { return localStorage.getItem(TOKEN); },
  set(access: string, refresh?: string, sessionExpiresAt?: string) {
    localStorage.setItem(TOKEN, access);
    if (refresh) localStorage.setItem(REFRESH, refresh);
    if (sessionExpiresAt) localStorage.setItem("bs.sessionEnd", sessionExpiresAt);
  },
  /** When this sign-in ends (9h shift, or 7 days with "Keep me signed in"). */
  get sessionEnd() { const v = localStorage.getItem("bs.sessionEnd"); return v ? new Date(v) : null; },
  clear() {
    // ORG-04: purge protected cached views on logout (keep only the remembered email)
    Object.keys(localStorage).filter((k) => k.startsWith("bs.") && !["bs.lastEmail", "bs.device"].includes(k)).forEach((k) => localStorage.removeItem(k));
  },
};

// One refresh at a time: refresh tokens rotate, so parallel 401s (chat / bell / calendar polling) must share one call —
// otherwise the second call uses the already-rotated token and the person is signed out for nothing.
let refreshing: Promise<boolean | "retry"> | null = null;
async function refresh(): Promise<boolean | "retry"> {
  if (refreshing) return refreshing;
  refreshing = (async () => {
    const r = localStorage.getItem(REFRESH);
    if (!r) return false;
    try {
      const res = await fetch("/api/v1/auth/refresh", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh: r }) });
      if (res.status >= 500 || res.status === 429) return "retry";  // server restarting (deploy) / busy: keep the session
      if (!res.ok) return localStorage.getItem(REFRESH) !== r;  // another tab already rotated it: use the new token
      const d = await res.json();
      auth.set(d.access, d.refresh, d.sessionExpiresAt);
      return true;
    } catch { return "retry"; }  // offline
  })();
  try { return await refreshing; } finally { setTimeout(() => { refreshing = null; }, 0); }
}

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; idempotencyKey?: string; anon?: boolean; responseType?: "blob" } = {}, retry = true): Promise<T> {
  const multipart = opts.body instanceof FormData;
  const headers: Record<string, string> = multipart ? {} : { "Content-Type": "application/json" };
  if (!opts.anon && auth.token) headers.Authorization = `Bearer ${auth.token}`;
  if (opts.idempotencyKey) headers["Idempotency-Key"] = opts.idempotencyKey;
  const res = await fetch(`/api/v1${path}`, { method: opts.method ?? "GET", headers, body: multipart ? opts.body as FormData : opts.body ? JSON.stringify(opts.body) : undefined });
  let refreshed: boolean | "retry" = false;
  if (res.status === 401 && retry && !opts.anon) { refreshed = await refresh(); if (refreshed === true) return api(path, opts, false); }
  const data = res.status === 204 ? null : res.ok && opts.responseType === "blob" ? await res.blob() : await res.json().catch(() => null);
  if (!res.ok) {
    const err: ApiError = { code: "ERROR", message: res.statusText, fieldErrors: {}, traceId: "", retryable: false, ...(data || {}), status: res.status };
    // IT-01: the last failed request is offered to "Report issue" so IT gets the server trace id without asking the user
    if (res.status >= 500 || res.status === 403 || (err.traceId && ![400, 401, 404, 409, 422].includes(res.status))) try { sessionStorage.setItem("bs.lastError", JSON.stringify({ traceId: err.traceId || res.headers.get("X-Trace-Id") || "", path, status: res.status, message: err.message, at: Date.now() })); } catch { /* storage full / private mode */ }
    if (res.status === 401 && !opts.anon && refreshed !== "retry") { auth.clear(); location.href = loginUrl(location.pathname + location.search, 'expired=1'); }
    throw err;
  }
  // Paged lists ({items, nextCursor}, 50 per page on the server): a plain GET without its own cursor gets every page,
  // so registers never silently stop at the first 50 rows. Callers that page themselves pass `cursor=`.
  if ((opts.method ?? "GET") === "GET" && data && Array.isArray((data as any).items) && (data as any).nextCursor && !/[?&]cursor=/.test(path)) {
    const all = [...(data as any).items];
    let cur = (data as any).nextCursor;
    for (let i = 0; cur && i < 100; i++) {
      const sep = path.includes("?") ? "&" : "?";
      const next: any = await api(`${path}${sep}cursor=${encodeURIComponent(cur)}${/[?&]limit=/.test(path) ? "" : "&limit=200"}`, opts);
      all.push(...(next?.items ?? []));
      cur = next?.nextCursor;
    }
    return { ...(data as any), items: all, nextCursor: cur ?? null } as T;
  }
  return data as T;
}

export type Challenge = { challengeId: string; maskedEmail: string; expiresIn: number; resendIn: number; purpose: "login" | "reset"; email: string; sentAt: number; reasonText?: string; mode?: "otp" | "password"; remember?: boolean };

/** Stable random id for this browser, used to recognise trusted devices. */
export function deviceId(): string {
  let id = localStorage.getItem("bs.device");
  if (!id) { id = uuid(); localStorage.setItem("bs.device", id); }
  return id;
}

const CH = "bs.challenge";
export const challengeStore = {
  get(): Challenge | null { return JSON.parse(sessionStorage.getItem(CH) || "null"); },
  set(c: Challenge) { sessionStorage.setItem(CH, JSON.stringify(c)); },
  clear() { sessionStorage.removeItem(CH); },
};

const post = <T,>(path: string, body: unknown) => api<T>(path, { method: "POST", body, anon: true });

export const authApi = {
  /** Password sign-in. Returns "done" when signed in, "otp" when the sign-in needs email confirmation. */
  async login(email: string, password: string, remember = false): Promise<"done" | "otp"> {
    const r = await post<any>("/auth/login", { email, password, deviceId: deviceId(), remember });
    if (r.access) { auth.set(r.access, r.refresh, r.sessionExpiresAt); challengeStore.clear(); return "done"; }
    challengeStore.set({ ...r, purpose: "login", mode: "password", email, sentAt: Date.now(), remember });
    return "otp";
  },
  async requestOtp(email: string, remember = false) {
    const r = await post<any>("/auth/otp/request", { email, deviceId: deviceId() });
    challengeStore.set({ ...r, purpose: "login", mode: "otp", email, sentAt: Date.now(), remember });
  },
  async verify(code: string) {
    const c = challengeStore.get();
    const r = await post<{ access: string; refresh: string; sessionExpiresAt: string }>("/auth/otp/verify",
      { challengeId: c?.challengeId, code, deviceId: deviceId(), remember: !!c?.remember });
    auth.set(r.access, r.refresh, r.sessionExpiresAt);
    challengeStore.clear();
  },
  async resend() {
    const c = challengeStore.get()!;
    const r = await post<Challenge>("/auth/otp/resend", { challengeId: c.challengeId });
    challengeStore.set({ ...c, ...r, sentAt: Date.now() });
  },
  async forgot(email: string) {
    const r = await post<Omit<Challenge, "purpose" | "email" | "sentAt">>("/auth/password/forgot", { email });
    challengeStore.set({ ...r, purpose: "reset", email, sentAt: Date.now() });
  },
  async reset(code: string, newPassword: string) {
    const c = challengeStore.get();
    await post("/auth/password/reset", { challengeId: c?.challengeId, code, newPassword });
    challengeStore.clear();
  },
  async logout() {
    const r = localStorage.getItem(REFRESH);
    if (r) await post("/auth/logout", { refresh: r }).catch(() => null);
    auth.clear();
    location.href = "/login";
  },
};

/** RFC 4122 v4 UUID. crypto.randomUUID exists only in secure contexts (HTTPS/localhost),
 *  so LAN access over plain HTTP (e.g. phones on 192.168.x.x) falls back to getRandomValues. */
export function uuid(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40; b[8] = (b[8] & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}
export const newKey = () => uuid();

export function errorText(e: unknown): string {
  const er = e as ApiError;
  if (!er || typeof er !== "object") return String(e);
  if (!er.message) return er.status ? `Server error (${er.status}). Please retry; if it repeats, use Report issue.` : "Something went wrong. Please retry.";
  // Records outside the user's role / project scope come back as a bare 404 (existence is not revealed) — say why in plain words
  if (er.status === 404 && /^not found\.?$/i.test(er.message.trim())) return "Not available — this record or report is outside your role or project access. Ask your administrator if you need it.";
  if (er.status === 403 && /^(forbidden|you do not have permission to perform this action)\.?$/i.test(er.message.trim())) return "You don’t have permission for this in your current role.";
  const fe = Object.entries(er.fieldErrors || {}).map(([k, v]) => `${k}: ${([] as string[]).concat(v as any).join(", ")}`);
  return [er.message, ...fe].join(" — ");
}

/** Restrict sign-in handoff to an internal path. */
export function safeNext(value: string | null) {
  if (!value || !value.startsWith('/') || value.startsWith('//') || /[\\\r\n]/.test(value)) return '/';
  return value;
}

export function savedContext(): {e?: string; p?: string; s?: string} {
  try { const value=JSON.parse(localStorage.getItem('bs.context')||'{}');return value&&typeof value==='object'?value:{}; } catch {return {};}
}

/** Sign-in address; the page to return to is added only when it is not the home page (clean /login). */
export function loginUrl(next: string, extra = '') {
  const q = [extra, next && next !== '/' ? `next=${encodeURIComponent(next)}` : ''].filter(Boolean).join('&');
  return q ? `/login?${q}` : '/login';
}
