import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// `npm run dev`       → proxies /api to a locally running FastAPI on :8000
// `npm run dev:mock`  → uses the in-browser mock API (src/api/mock.ts); no backend needed
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8000",
    },
  },
});
