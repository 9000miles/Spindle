/**
 * 对话页滚动跟随：模型流式输出时，人往上翻看历史不该被拽回底部。
 *
 * 回归点：以前 live.text 每来一个 token 就无条件 scrollIntoView，
 * 长回复期间用户根本没法往上读。现在只有停在底部时才自动跟随。
 *
 * 前置：后端 8765、前端 5173 在跑。运行：
 *   pnpm exec playwright test e2e/scroll-follow.spec.ts
 */
import { test, expect } from '@playwright/test'

test('流式输出时往上翻不会被拽回底部，回到底部后恢复跟随', async ({ page }) => {
  test.setTimeout(240_000)

  await page.goto('/projects/demo-app')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 15000 })
  const stream = page.getByRole('log', { name: '对话记录' })

  const stamp = `滚动跟随-${Date.now()}`
  await composer.fill(`${stamp}：请详细说明什么是缓存，分点讲，尽量写长一些。`)
  await page.getByRole('button', { name: '发送', exact: true }).click()

  // 等流式内容开始出现
  const live = stream.locator('.msg-live')
  await expect(live).toBeVisible({ timeout: 60000 })

  // 等内容撑出滚动条，否则无从验证「往上翻」
  await expect
    .poll(async () => stream.evaluate((el) => el.scrollHeight - el.clientHeight), {
      timeout: 120000,
      intervals: [500, 1000, 2000],
    })
    .toBeGreaterThan(200)

  // 人往上翻
  await stream.evaluate((el) => {
    el.scrollTop = 0
  })
  const scrolledTo = await stream.evaluate((el) => el.scrollTop)
  expect(scrolledTo).toBeLessThan(50)

  // 再等几个 token 落下来，位置必须基本不动（允许 80px 抖动）
  await page.waitForTimeout(3000)
  const after = await stream.evaluate((el) => el.scrollTop)
  expect(
    after,
    `往上翻后位置应保持，实际从 ${scrolledTo} 变成 ${after}`,
  ).toBeLessThan(scrolledTo + 80)

  // 滚回底部：恢复跟随，等这一轮结束后应贴在底部
  await stream.evaluate((el) => {
    el.scrollTop = el.scrollHeight
  })
  await expect(composer).toBeEnabled({ timeout: 180000 })
  const gap = await stream.evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop)
  expect(gap, '回到底部后应贴住底部').toBeLessThan(80)
})
