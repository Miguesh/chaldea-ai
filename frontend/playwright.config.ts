import {defineConfig, devices} from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  workers: 1,
  timeout: 60_000,
  reporter: "line",
  use: {channel: "chrome", actionTimeout: 8_000, screenshot: "only-on-failure", trace: "retain-on-failure"},
  projects: [
    {name: "desktop", use: {viewport: {width: 1440, height: 960}}},
    {name: "wide-desktop", use: {viewport: {width: 1920, height: 1080}}},
    {name: "tablet-viewport", use: {...devices["iPad Mini"], viewport: {width: 768, height: 1024}, defaultBrowserType: "chromium"}},
    {name: "iphone-viewport", use: {...devices["iPhone 13"], viewport: {width: 390, height: 844}, defaultBrowserType: "chromium"}},
    {name: "large-phone-viewport", use: {...devices["iPhone 13"], viewport: {width: 430, height: 932}, defaultBrowserType: "chromium"}},
  ],
});
