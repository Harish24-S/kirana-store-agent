import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// In development the page comes from Vite and the API from server/main.py (make dev starts both).
const server = `http://127.0.0.1:${process.env.PORT || 8000}`;

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": server, "/healthz": server } },
  test: { include: ["src/**/*.test.ts"] },
});
