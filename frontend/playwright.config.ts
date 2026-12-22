import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "@playwright/test";

/**
 * Playwright e2e (B5): drives the real stack - the sample backend
 * over the committed fixture corpus (`scripts/sample_api.py`) and
 * the Next dev server. No mocks anywhere: every assertion is
 * against real API responses rendered by the real UI.
 *
 * Already-running servers on :8000/:3000 are reused locally; in a
 * clean environment Playwright spawns both webServers below.
 * Absolute quoted paths: cmd.exe cannot launch a `../...` command.
 */

const here = path.dirname(fileURLToPath(import.meta.url));
const python =
  process.platform === "win32"
    ? path.join(here, "..", ".venv", "Scripts", "python.exe")
    : path.join(here, "..", ".venv", "bin", "python");
const sampleApi = path.join(here, "..", "scripts", "sample_api.py");

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 60_000,
  expect: {
    timeout: 10_000,
  },
  reporter: [["list"]],
  use: {
    baseURL: "http://localhost:3000",
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: { browserName: "chromium" },
    },
  ],
  webServer: [
    {
      // The sample API loads the real open-source models at startup
      // (semantic modes) - slow on CPU, so the boot budget is generous.
      // HF_HUB_OFFLINE: the models are cached; a hub version-check on a
      // flaky network must never stall server boot.
      command: `"${python}" "${sampleApi}"`,
      env: {
        // Playwright REPLACES the environment with this object: keep the
        // parent env (PATH/SystemRoot on Windows - without it the spawned
        // server hangs on socket init after loading models).
        ...process.env,
        HF_HUB_OFFLINE: "1",
        // A dedicated port: on some machines another relay squats :8000 and
        // answers its health check with 404 even while uvicorn "serves".
        ATLAS_SAMPLE_PORT: "8010",
        // Dev-only tokens for the e2e control room (secrets never in git;
        // these are throwaway test values, overridden in any real setup).
        ATLAS_API__ADMIN_TOKEN: "e2e-operator-token",
        ATLAS_API__ADMIN_READ_TOKEN: "e2e-viewer-token",
        ATLAS_SAMPLE_WORKER: "1", // in-process worker so lab jobs really run
      },
      url: "http://127.0.0.1:8010/api/v1/health",
      reuseExistingServer: true,
      timeout: 300_000,
    },
    {
      command: "npm run dev",
      env: { ...process.env, NEXT_PUBLIC_API_BASE: "http://127.0.0.1:8010" },
      url: "http://localhost:3000",
      reuseExistingServer: true,
      timeout: 180_000,
    },
  ],
});