import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The page talks to the FastAPI app (app/server.py). In development (`npm run dev`,
// http://localhost:5173) Vite forwards those calls to it; in production FastAPI
// serves the build in dist/ itself.
const backend = process.env.TALAO_BACKEND ?? "http://127.0.0.1:8790";
// changeOrigin: false keeps the browser's Host header, so the app's same-origin
// check (Origin must match Host) accepts the page's own calls through the proxy.
// (The short form "/api": backend would turn changeOrigin on and get them refused.)
const toBackend = { target: backend, changeOrigin: false };

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Also on the local network (http://<this computer's address>:5173), to try
    // the page on a phone. Calls still go through this proxy to the app here.
    host: true,
    proxy: { "/api": toBackend, "/v1": toBackend, "/docs": toBackend },
  },
  build: { outDir: "dist", emptyOutDir: true },
});
