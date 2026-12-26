import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  build: {
    chunkSizeWarningLimit: 1500,
    rollupOptions: {
      output: {
        // Speed: big libraries in their own files — they stay cached in the browser across deploys.
        manualChunks: {
          react: ["react", "react-dom", "react-router-dom", "@tanstack/react-query"],
          antd: ["antd", "@ant-design/icons"],
          dayjs: ["dayjs"],
        },
      },
    },
  },
  server: { port: 5173, host: true, proxy: { "/api": "http://localhost:8000", "/admin": "http://localhost:8000", "/static": "http://localhost:8000" } },
});
