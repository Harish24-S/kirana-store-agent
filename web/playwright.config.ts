import { defineConfig } from "@playwright/test";

// Screenshots against the built page with a mocked API: no server, no database, no model.
export default defineConfig({
  testDir: "e2e",
  outputDir: "node_modules/.cache/playwright",
  fullyParallel: true,
  workers: 4,
  timeout: 30_000, // the silk is drawn without a graphics card here,
  reporter: "list",
  use: { baseURL: "http://127.0.0.1:4179", channel: "chromium", timezoneId: "Asia/Kolkata", locale: "en-IN" },
  webServer: { command: "npx vite preview --host 127.0.0.1 --port 4179 --strictPort", url: "http://127.0.0.1:4179" },
});
