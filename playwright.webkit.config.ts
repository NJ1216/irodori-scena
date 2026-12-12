import { defineConfig, devices } from "@playwright/test";
import base from "./playwright.config";

/**
 * The desktop app renders in WebKit (macOS WKWebView), so text and inline-box alignment is also checked in WebKit.
 * Limited to the layout-alignment specs and run on request only; the default config and CI stay Chromium-only.
 * Screenshot baselines are Chromium images, so they are not compared here.
 */
export default defineConfig({
  ...base,
  testMatch: ["base-delivery.spec.ts", "line-pronunciations.spec.ts", "expression-bands.spec.ts", "expression-delivery-text.spec.ts", "expression-chips.spec.ts", "line-generating-layout.spec.ts", "ai-busy-indicator.spec.ts", "speech-rate-range.spec.ts"],
  ignoreSnapshots: true,
  outputDir: "test-results-webkit",
  projects: [{ name: "webkit", use: { ...devices["Desktop Safari"], viewport: { width: 1280, height: 900 } } }],
});
