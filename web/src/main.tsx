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

const qc = new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } });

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
