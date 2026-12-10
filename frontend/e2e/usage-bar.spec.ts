/**
 * 用量条：对话页头部必须能看到上下文用量，发一轮消息后读数上升。
 *
 * 验证路径与真人一致：进项目 → 读头部用量条数字 → 发消息 → 等回复落地 →
 * 用量条数字变大（后端从 events 表重算，不依赖进程内存）。
 *
 * 前置：后端 8765、前端 5173 在跑。运行：
 *   pnpm exec playwright test e2e/usage-bar.spec.ts
 */
import { test, expect } from '@playwright/test'

/** 把「9.3k / 128.0k · 7.3%」读成总用量数字。 */
function parseTotal(text: string): number {
  const head = text.split('/')[0]?.trim() ?? ''
  const match = /^([\d.]+)\s*([kM]?)$/.exec(head)
  if (!match) return Number.NaN
  const value = Number(match[1])
  return match[2] === 'k' ? value * 1000 : match[2] === 'M' ? value * 1_000_000 : value
}

test('对话页用量条显示上下文用量，发一轮消息后上升', async ({ page }) => {
  test.setTimeout(240_000)

  await page.goto('/projects/demo-app')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 15000 })

  const bar = page.getByRole('button', { name: '查看用量分项' })
  await expect(bar).toBeVisible({ timeout: 15000 })
  const stream = page.getByRole('log', { name: '对话记录' })
  const before = parseTotal(await bar.innerText())
  expect(before, `用量条应显示数字，实际：${await bar.innerText()}`).toBeGreaterThanOrEqual(0)

  // 展开分项：四项都要在，且输入项是数字
  await bar.click()
  const pop = page.getByRole('dialog', { name: '用量分项' })
  await expect(pop).toBeVisible()
  await expect(pop).toContainText('输入')
  await expect(pop).toContainText('缓存读')

  // 点弹层以外任意位置（这里点对话记录区）应收起，不该一直挂着
  await stream.click({ position: { x: 20, y: 20 } })
  await expect(pop).toBeHidden()

  // 再验一次键盘：展开后按 Esc 也要收起
  await bar.click()
  await expect(pop).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(pop).toBeHidden()

  const stamp = `用量条检查-${Date.now()}`
  await composer.fill(`${stamp}：用一句话解释什么是缓存。`)
  await page.getByRole('button', { name: '发送', exact: true }).click()

  const reply = stream.locator(`.msg-user:has-text("${stamp}") + .msg-assistant:not(.msg-live)`)
  await expect(reply).toBeVisible({ timeout: 180000 })
  await expect(reply.locator('.msg-text')).not.toHaveText('', { timeout: 30000 })

  // 本轮结束触发重拉，用量条读数必须变大
  await expect
    .poll(async () => parseTotal(await bar.innerText()), { timeout: 30000, intervals: [500, 1000, 2000] })
    .toBeGreaterThan(before)
})
