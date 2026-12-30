import { defineConfig, devices } from "@playwright/test";
import path from "path";

const repoRoot = path.resolve(__dirname, "../..");
const apiDir = path.join(repoRoot, "apps/api");

export default defineConfig({
  testDir: "./e2e",
  timeout: 60000,
  expect: { timeout: 10000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  use: {
    baseURL: "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
    {
      name: "firefox",
      use: { ...devices["Desktop Firefox"] },
    },
    {
      name: "webkit",
      use: { ...devices["Desktop Safari"] },
    },
  ],
  webServer: [
    {
      command: `${apiDir}/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000`,
      cwd: apiDir,
      url: "http://127.0.0.1:8000/v1/health",
      reuseExistingServer: true,
      timeout: 30000,
      env: {
        APP_ENV: "local",
        DATABASE_URL: "postgresql+asyncpg://tablepilot:tablepilot@localhost:5433/tablepilot",
        PUBLIC_APP_URL: "http://localhost:3000",
        DEMO_CLOCK_ENABLED: process.env.E2E_DEMO_CLOCK_ENABLED ?? "true",
        PROVIDER_MODE: "fake",
        RATE_LIMIT_AUTH_PER_MINUTE: "300",
        RATE_LIMIT_PUBLIC_PER_MINUTE: "300",
      },
    },
    {
      command: "npm run dev -- --port 3000",
      cwd: path.resolve(__dirname),
      url: "http://localhost:3000",
      reuseExistingServer: true,
      timeout: 60000,
      env: {
        NEXT_PUBLIC_API_URL: "/api/v1",
        API_PROXY_TARGET: "http://127.0.0.1:8000",
      },
    },
  ],
});
