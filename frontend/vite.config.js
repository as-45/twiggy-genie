import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// npm run dev   -> http://localhost:5173, and /api calls go to the FastAPI server on :8000
// npm run build -> the finished site is written into backend/app/static,
//                  so the same Render server serves the website, /api and /mcp.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
  build: {
    outDir: "../backend/app/static",
    emptyOutDir: true,
  },
});