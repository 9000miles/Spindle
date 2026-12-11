/**
 * 后端不可用时发送消息的错误文案（GitHub Issue #4）：
 * 网络层失败不能再把浏览器原始 "Failed to fetch" 暴露给用户，要显示人话 + 下一步，且保留草稿。
 *
 * 路径：进对话页 → 用 page.route 让 chat 接口在传输层断掉（等价于后端停掉）→ 发消息
 * → 断言人话提示出现、原文不出现、草稿保留 → 取消拦截后重发成功，确认恢复可用。
 *
 * 前置：后端 8765、前端 dev server 在跑。运行：
 *   pnpm exec playwright test e2e/offline-error.spec.ts
 */
import { test, expect } from '@playwright/test'

const HINT = '连不上服务，请确认后端已启动，或稍后重试'
const DRAFT = '断网测试消息'

test('后端连不上时发消息显示人话提示、保留草稿，恢复后可重发', async ({ page }) => {
  test.setTimeout(60_000)

  await page.goto('/projects/demo-app')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 20000 })

  // 1) 让发消息接口在传输层断掉：abort 产生网络层 TypeError，等价于后端没启动。
  await page.route('**/api/projects/demo-app/chat*', (route) => route.abort('failed'))
  await composer.fill(DRAFT)
  await page.getByRole('button', { name: '发送', exact: true }).click()

  // 2) 人话提示出现，浏览器原始异常文案不再出现。
  const alert = page.getByRole('alert')
  await expect(alert).toContainText(HINT, { timeout: 10000 })
  await expect(alert).not.toContainText('Failed to fetch')
  // 3) 草稿保留，用户网络恢复后能直接重发。
  await expect(composer).toHaveValue(DRAFT)

  // 4) 取消拦截后重发成功：错误消失、消息落到流里，确认功能未受回归影响。
  await page.unroute('**/api/projects/demo-app/chat*')
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(alert).toHaveCount(0, { timeout: 20000 })
  await expect(page.getByText(DRAFT, { exact: true }).first()).toBeVisible({ timeout: 20000 })
})

test('后端停掉后 Vite 代理返回 500 时，也显示人话提示', async ({ page }) => {
  test.setTimeout(60_000)

  await page.goto('/projects/demo-app')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 20000 })

  // 按 Issue 原始复现：停掉后端、Vite 代理仍在时返回 500（实测 text/plain、空 body）。
  await page.route('**/api/projects/demo-app/chat*', (route) =>
    route.fulfill({ status: 500, contentType: 'text/plain', body: '' }),
  )
  await composer.fill(DRAFT)
  await page.getByRole('button', { name: '发送', exact: true }).click()

  const alert = page.getByRole('alert')
  await expect(alert).toContainText(HINT, { timeout: 10000 })
  await expect(alert).not.toContainText('Failed to fetch')
  await expect(alert).not.toContainText('请求失败')
  await expect(composer).toHaveValue(DRAFT)
})

test('后端真实 500 错误（带中文 detail）仍显示原文，不被人话覆盖', async ({ page }) => {
  test.setTimeout(60_000)

  await page.goto('/projects/demo-app')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 20000 })

  const detail = '任务编排失败：模型未配置'
  await page.route('**/api/projects/demo-app/chat*', (route) =>
    route.fulfill({
      status: 500,
      contentType: 'application/json',
      body: JSON.stringify({ detail }),
    }),
  )
  await composer.fill(DRAFT)
  await page.getByRole('button', { name: '发送', exact: true }).click()

  const alert = page.getByRole('alert')
  await expect(alert).toContainText(detail, { timeout: 10000 })
  await expect(alert).not.toContainText(HINT)
})
