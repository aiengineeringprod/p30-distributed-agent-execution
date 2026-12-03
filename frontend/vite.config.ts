import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const apiTarget = process.env.P30_API_URL || "http://127.0.0.1:8230";
const proxy = Object.fromEntries(
  ["/api", "/health", "/openapi.json", "/docs", "/metrics", "/redoc"].map((path) => [path, apiTarget]),
);

export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", port: 5230, strictPort: true, proxy },
  preview: { host: "127.0.0.1", port: 5230, strictPort: true, proxy },
});
