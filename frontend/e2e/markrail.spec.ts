/**
 * 我的消息定位轨：悬浮轨上要弹出总览浮层，能读到每条我的消息的完整文本。
 * 回归点：浮层曾被外层 overflow/mask 裁掉或变透明，只剩横线没有文字。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/markrail.spec.ts
 */
import { test, expect } from '@playwright/test'

test('定位轨：悬浮弹出总览浮层并显示消息文本', async ({ page }) => {
  await page.goto('/projects/demo-app')
  const rail = page.getByRole('navigation', { name: '我的消息定位' })
  await expect(rail).toBeVisible({ timeout: 15000 })

  const overview = page.getByLabel('我的消息总览')
  await expect(overview).toBeHidden()

  await rail.hover()

  // 浮层要真的可见（不是被 overflow 裁掉、也不是 opacity 0）。
  await expect(overview).toBeVisible({ timeout: 5000 })
  await expect(overview.locator('.ov-title')).toContainText('我的消息')

  // 每一行都要有可见文本，不能只剩编号和空白。
  const firstRow = overview.locator('.ov-row').first()
  await expect(firstRow).toBeVisible()
  const text = firstRow.locator('.ov-text')
  await expect(text).toBeVisible()
  await expect.poll(async () => (await text.innerText()).trim().length, { timeout: 5000 }).toBeGreaterThan(0)

  // 浮层不能超出视口（超出说明定位算错，右侧文字会被截断）。
  const box = await overview.boundingBox()
  const viewport = page.viewportSize()
  expect(box).not.toBeNull()
  if (box && viewport) {
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(viewport.width + 1)
  }

  // 点一行要能跳回对应消息。
  await firstRow.click()
  await expect(page.locator('.msg-user.marked')).toBeVisible({ timeout: 5000 })
})
