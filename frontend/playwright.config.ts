import { defineConfig, devices } from '@playwright/test'

/** Spindle 真实页面 E2E：复用本机 Chrome，不下载浏览器。 */
export default defineConfig({
  testDir: './e2e',
  // 所有用例共用同一个 demo-app 与真实模型：并发跑会互相插话（正在跑时发不出消息、
  // 页面自动滚到底与用例手动设 scrollTop 打架），所以强制单 worker 串行。
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    // 沙盒等隔离场景用 SPINDLE_E2E_BASE_URL 覆盖，默认保持主区 5173。
    baseURL: process.env.SPINDLE_E2E_BASE_URL ?? 'http://127.0.0.1:5173',
    channel: 'chrome',
    headless: true,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
})
