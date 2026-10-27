// PROTECTED (contract PR only). Dev server on :5173 proxies API + WebSocket paths to the gateway on :8080.
import react from "@vitejs/plugin-react";
import type { ProxyOptions } from "vite";
import { defineConfig } from "vite";

const GATEWAY = "http://localhost:8080";
const API_PREFIXES = ["/auth", "/guests", "/hosts", "/properties", "/bookings", "/threads", "/messages",
  "/reviews", "/events", "/analytics", "/ai"];

// Some API prefixes are also page routes (/properties/:id, /messages). A browser page load asks for
// text/html, so serve the SPA for those and proxy everything else (XHR/fetch) to the gateway.
const api: ProxyOptions = {
  target: GATEWAY,
  changeOrigin: true,
  ws: true,
  bypass: (req) => (req.headers.accept?.includes("text/html") ? "/index.html" : undefined),
};

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      ...Object.fromEntries(API_PREFIXES.map((p) => [p, api])),
      "/ws": { target: GATEWAY, ws: true, changeOrigin: true },
    },
  },
});
