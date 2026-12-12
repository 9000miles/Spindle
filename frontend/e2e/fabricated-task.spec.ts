/**
 * issue #16：模型编造 task ID 时，后端落库前改写并标记失败，对话页要显示人话警告，
 * 而不是让用户拿着假 ID 去查详情。
 *
 * 覆盖主链：项目列表 → 对话页读到被改写的失败消息（失败态 + 警告）→ 真发一条普通消息，
 * 确认正常对话没有被这道兜底校验搞坏。
 *
 * 前置：后端 8765、前端 5173 在跑。运行：
 *   pnpm exec playwright test e2e/fabricated-task.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const UV = String.raw`C:\Users\Administrator\.local\bin\uv.exe`
const SEED = String.raw`G:\Spindle\frontend\e2e\seed-fabricated-task.py`
const NORMAL = '这是条正常对话，不该被当成编造任务'
const SEEDED = 'E2E-SEED-16'

function runSeed(action: 'seed' | 'clean') {
  execFileSync(UV, ['run', '--directory', String.raw`G:\Spindle\backend`, 'python', SEED, action], {
    stdio: 'pipe',
  })
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('编造任务 ID 的回复显示失败态警告，正常对话不受影响', async ({ page }) => {
  test.setTimeout(90_000)

  await page.goto('/projects')
  await expect(page.getByRole('heading', { name: '全部项目' })).toBeVisible({ timeout: 15000 })
  await page.goto('/projects/demo-app')

  // 1) 后端改写过的失败消息：失败态样式 + 人话警告都在。
  const failed = page.locator('.msg-assistant.failed').filter({ hasText: SEEDED })
  await expect(failed).toBeVisible({ timeout: 20000 })
  await expect(failed).toContainText('task_8f9e6c5d4a') // 原文保留，排查看得到模型说了啥

  // 2) 真发一条普通消息：正常落库、正常展示，且没被误判成失败。
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 20000 })
  const before = await page.locator('.msg-assistant').count()
  await composer.fill(NORMAL)
  await page.getByRole('button', { name: '发送', exact: true }).click()
  // 用户消息先出现（确认请求真的发出去了）
  await expect(page.getByText(NORMAL, { exact: true }).first()).toBeVisible({ timeout: 20000 })
  // 助手回了新消息，且不是失败态——正常对话没被编造 ID 兜底校验误伤
  await expect(page.locator('.msg-assistant')).toHaveCount(before + 1, { timeout: 30000 })
  const normal = page.locator('.msg-assistant').last()
  await expect(normal).not.toHaveClass(/failed/)

  // 3) 刷新后失败消息仍在——改写结果确实落库了，不是只在实时事件里闪一下。
  await page.reload()
  const failedAfterReload = page.locator('.msg-assistant.failed').filter({
    hasText: SEEDED,
  })
  await expect(failedAfterReload).toBeVisible({ timeout: 20000 })
})
