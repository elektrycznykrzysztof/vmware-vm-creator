import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // API_URL: where `npm run dev` forwards /api (default matches `uvicorn app.main:app`).
  server: { proxy: { "/api": process.env.API_URL ?? "http://127.0.0.1:8000" } },
});
