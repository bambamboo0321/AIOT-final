import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Web App is served under /app/ (dev: http://localhost:5173/app/).
// /app/api/* is proxied to the local FastAPI (uvicorn on :8000), so the
// Discord OAuth callback and the session cookie stay on the same origin.
export default defineConfig({
  base: "/app/",
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/app/api": "http://127.0.0.1:8000",
    },
  },
});
