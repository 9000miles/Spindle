/**
 * 上下文折叠卡片（阶段 2）：调试模式控制显隐、卡片显示摘要与节省 token、刷新即消失。
 *
 * 前置：后端需以测试模式启动（SPINDLE_TEST_MODE=1、SPINDLE_TEST_FOLD_WINDOW=500），
 * 把折叠窗口临时调小到 500 token；前端 5173、后端 8765 在跑。运行：
 *   pnpm exec playwright test e2e/context-fold-card.spec.ts
 *
 * 主链：调试关 → 进对话页发长消息触发折叠（查库确认）→ 页面无卡片 →
 * 设置页开调试 → 回对话页再发长消息（查库确认）→ 出现折叠卡片（摘要+节省 token）→
 * 刷新页面 → 卡片消失，但 messages 表原文仍在。
 */
import { test, expect, type Page } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const PY = String.raw`G:\Spindle\backend\.venv\Scripts\python.exe`
const QUERY = String.raw`G:\Spindle\frontend\e2e\query-fold.py`
const LONG = '这是一段用于触发上下文自动压缩的长对话测试文本，词元数要足够多以越过阈值。'.repeat(10)

function query(action: string, arg?: string): any {
  const args = [QUERY, action]
  if (arg !== undefined) args.push(arg)
  const out = execFileSync(PY, args, { encoding: 'utf8', stdio: ['pipe', 'pipe', 'pipe'] })
  return JSON.parse(out)
}

/** 连发 3 条长消息（500 token 窗口需累计越阈值），等最后一条的回复落地。 */
async function sendLongBurst(page: Page, tag: string): Promise<string> {
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 15000 })
  const stream = page.getByRole('log', { name: '对话记录' })
  for (let i = 0; i < 3; i += 1) {
    const stamp = `${tag}-${i}`
    await composer.fill(`${stamp}：${LONG}`)
    await page.getByRole('button', { name: '发送', exact: true }).click()
    // 调试开时折叠卡片会插在 user 与 assistant 之间，用 ~ 而非 + 找本轮回复
    const reply = stream
      .locator(`.msg-user:has-text("${stamp}") ~ .msg-assistant:not(.msg-live)`)
      .first()
    await expect(reply).toBeVisible({ timeout: 180000 })
  }
  return `${tag}-2`
}

test('调试模式控制折叠卡片：关时无卡片、开时显示摘要与节省 token、刷新消失', async ({ page }) => {
  test.setTimeout(600_000)

  // 起点：只设一次调试关闭。不能用 addInitScript 每页重置，否则设置页勾选后跳回对话页会被冲掉
  await page.goto('/projects/demo-app')
  await page.evaluate(() => localStorage.setItem('spindle.debug', 'false'))
  await page.reload()
  await expect(page.getByRole('textbox', { name: '发消息' })).toBeVisible({ timeout: 20000 })

  // 1) 调试关：发长消息触发折叠，查库确认折叠发生，页面不该出现卡片
  const beforeA = query('max') as number
  const tagA = `折叠卡片关-${Date.now()}`
  await sendLongBurst(page, tagA)
  await expect
    .poll(() => query('folds', String(beforeA)).filter((e: any) => e.type === 'context.folded').length, {
      timeout: 60000,
      intervals: [1000, 2000],
    })
    .toBeGreaterThan(0)
  await expect(page.locator('.context-fold-card')).toHaveCount(0)

  // 2) 设置页打开调试模式，勾选框持久化到 localStorage
  await page.goto('/settings')
  const toggle = page.getByRole('checkbox', { name: '调试模式' })
  await expect(toggle).toBeVisible({ timeout: 15000 })
  await toggle.check()
  await expect(toggle).toBeChecked()

  // 3) 回对话页再发长消息：折叠发生且这次应出现卡片
  await page.goto('/projects/demo-app')
  const beforeB = query('max') as number
  const tagB = `折叠卡片开-${Date.now()}`
  const lastStampB = await sendLongBurst(page, tagB)
  await expect
    .poll(() => query('folds', String(beforeB)).filter((e: any) => e.type === 'context.folded').length, {
      timeout: 60000,
      intervals: [1000, 2000],
    })
    .toBeGreaterThan(0)
  const card = page.locator('.context-fold-card').first()
  await expect(card).toBeVisible({ timeout: 60000 })
  const cardText = await card.innerText()
  expect(cardText, '卡片应显示标题').toContain('上下文已压缩')
  expect(cardText, '卡片应显示节省的 token 数').toMatch(/节省\s*\d+/)

  // 4) 刷新：卡片是实时消息、不落库，刷新后消失；原文仍在 messages 表
  await page.reload()
  await expect(page.getByRole('textbox', { name: '发消息' })).toBeVisible({ timeout: 20000 })
  await expect(page.locator('.context-fold-card')).toHaveCount(0)
  const folded = query('folds', String(beforeB)).filter((e: any) => e.type === 'context.folded')
  expect(folded.length).toBeGreaterThan(0)
  const messages = query('messages', folded[0].session_id)
  const hit = messages.find((m: any) => m.kind === 'user' && m.content.includes(lastStampB))
  expect(hit, '折叠只改送模型的上下文，原文应仍在').toBeTruthy()
  expect(hit.content).toContain('用于触发上下文自动压缩')
})
