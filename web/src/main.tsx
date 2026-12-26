import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { App as AntApp, ConfigProvider } from "antd";
import { theme } from "./lib/theme";
import "./styles/global.css";
import App from "./App";
import ErrorBoundary from "./components/ErrorBoundary";
import { installFlash, FLASH_SECONDS } from "./lib/flash";

installFlash();
// After a deploy an open tab may ask for a page file that no longer exists: reload once to pick up the new version.
window.addEventListener("vite:preloadError", (e) => {
  const k = "bl-chunk-reload", last = Number(sessionStorage.getItem(k) || 0);
  if (Date.now() - last > 60_000) { e.preventDefault(); sessionStorage.setItem(k, String(Date.now())); location.reload(); }
});
// Reports → Exports: every printed / saved-as-PDF screen is recorded (server downloads are logged by the API itself).
let lastPrint = 0;
window.addEventListener("beforeprint", () => {
  const token = localStorage.getItem("bs.access");
  if (!token || Date.now() - lastPrint < 3000) return;
  lastPrint = Date.now();
  fetch("/api/v1/export-log/printed", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify({ title: (document.title || location.pathname).slice(0, 200), path: (location.pathname + location.search).slice(0, 300) }) }).catch(() => undefined);
});

const qc = new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } });
// Speed: masters change rarely — reuse for 5 minutes instead of fetching again on every form (saves still refresh them).
qc.setQueryDefaults(["items"], { staleTime: 300_000 });
qc.setQueryDefaults(["uoms"], { staleTime: 300_000 });

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ConfigProvider theme={theme}>
      <AntApp notification={{ placement: "topRight", top: 16, duration: FLASH_SECONDS, maxCount: 4, stack: false }}>
        <QueryClientProvider client={qc}>
          <BrowserRouter>
            <ErrorBoundary>
              <App />
            </ErrorBoundary>
          </BrowserRouter>
        </QueryClientProvider>
      </AntApp>
    </ConfigProvider>
  </React.StrictMode>,
);
