/**
 * 上下文自动压缩（阶段 1）：真实对话页发长消息触发折叠，查库验证事件落库与原文不变。
 *
 * 前置：后端需以测试模式启动（SPINDLE_TEST_MODE=1、SPINDLE_TEST_FOLD_WINDOW=500），
 * 把折叠窗口临时调小到 500 token，否则正常 128K 窗口下发普通消息到不了阈值。
 * 前端 5173、后端 8765 在跑。运行：
 *   pnpm exec playwright test e2e/context-fold.spec.ts
 *
 * 主链：进 demo-app 对话页 → 连发长消息 → 每轮结束 → 查 events 表出现折叠事件 →
 * 查 messages 表确认对话原文未被折叠改动。
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const PY = String.raw`G:\Spindle\backend\.venv\Scripts\python.exe`
const QUERY = String.raw`G:\Spindle\frontend\e2e\query-fold.py`

function query(action: string, arg?: string): any {
  const args = [QUERY, action]
  if (arg !== undefined) args.push(arg)
  const out = execFileSync(PY, args, { encoding: 'utf8', stdio: ['pipe', 'pipe', 'pipe'] })
  return JSON.parse(out)
}

test('长对话自动压缩：折叠事件落库、原文不变', async ({ page }) => {
  test.setTimeout(360_000)

  const beforeMax = Number(String(execFileSync(PY, [QUERY, 'max'], { encoding: 'utf8' })).trim())

  await page.goto('/projects/demo-app')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 15000 })
  const stream = page.getByRole('log', { name: '对话记录' })

  const longText = '这是一段用于触发上下文自动压缩的长对话测试文本，词元数要足够多以越过阈值。'.repeat(10)
  const stamps: string[] = []
  // 连发 3 条长消息，确保历史累计 token 越过 500×0.8=400 的折叠阈值
  for (let i = 0; i < 3; i++) {
    const stamp = `折叠验证-${Date.now()}-${i}`
    stamps.push(stamp)
    await composer.fill(`${stamp}：${longText}`)
    await page.getByRole('button', { name: '发送', exact: true }).click()
    const reply = stream.locator(`.msg-user:has-text("${stamp}") + .msg-assistant:not(.msg-live)`)
    await expect(reply).toBeVisible({ timeout: 180000 })
  }

  // 折叠发生在每轮开始前；等事件落库
  await expect
    .poll(() => query('folds', String(beforeMax)).length, {
      timeout: 60000,
      intervals: [1000, 2000, 3000],
    })
    .toBeGreaterThan(0)

  const folds = query('folds', String(beforeMax))
  const started = folds.filter((e: any) => e.type === 'context.fold_started')
  const folded = folds.filter((e: any) => e.type === 'context.folded')
  expect(started.length, '应有 context.fold_started 事件').toBeGreaterThan(0)
  expect(folded.length, '应有 context.folded 事件').toBeGreaterThan(0)

  // 折叠事件字段完整，可从中还原折叠区间与摘要
  const foldedEvent = folded[0]
  const fp = JSON.parse(foldedEvent.payload)
  expect(fp.trigger).toBe('auto')
  expect(fp.ref_start).toBe(0)
  expect(fp.ref_end).toBeGreaterThan(0)
  expect(fp.tokens_before).toBeGreaterThan(0)
  expect(fp.tokens_saved).toBeGreaterThan(0)
  expect(typeof fp.summary).toBe('string')
  expect(fp.summary.length).toBeGreaterThan(0)
  expect(fp.model).toBeTruthy()
  expect(foldedEvent.session_id).toBeTruthy()
  const sp = JSON.parse(started[0].payload)
  expect(sp.tokens_before).toBeGreaterThan(0)
  expect(sp.model).toBeTruthy()

  // 折叠只改送模型的上下文，messages 表原文一条不动
  const messages = query('messages', foldedEvent.session_id)
  for (const stamp of stamps) {
    const hit = messages.find((m: any) => m.kind === 'user' && m.content.includes(stamp))
    expect(hit, `原文消息 ${stamp} 应仍在 messages 表`).toBeTruthy()
    expect(hit.content).toContain('用于触发上下文自动压缩')
  }
})
