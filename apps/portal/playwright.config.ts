import { defineConfig } from "@playwright/test";

// PORTAL_URL points at the portal of a running stack. CHROMIUM_PATH lets a
// machine with a pre-installed browser skip the download.
export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  // The Build stage runs in a real sandbox, which takes a few seconds.
  expect: { timeout: 30_000 },
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.PORTAL_URL ?? "http://localhost:8080",
    trace: "off",
    launchOptions: process.env.CHROMIUM_PATH
      ? { executablePath: process.env.CHROMIUM_PATH }
      : {},
  },
});
