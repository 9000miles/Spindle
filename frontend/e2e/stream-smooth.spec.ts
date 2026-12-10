/**
 * 流式输出的「顺滑度」：量模型回复在页面上每秒涨多少字。
 *
 * 回归点：事件写入曾是每 token 一次「新建连接 + 重建 WAL」，把推送压到 7 条/秒，
 * 看起来就是一个字一个字往外崩。这里直接量页面上的字符增长速度。
 *
 * 前置：后端 8765、前端 5173 在跑。运行：
 *   pnpm exec playwright test e2e/stream-smooth.spec.ts
 */
import { test, expect } from '@playwright/test'

test('模型回复在页面上连续增长，不是一秒几个字地崩', async ({ page }) => {
  test.setTimeout(240_000)

  await page.goto('/projects/demo-app')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 15000 })
  const stream = page.getByRole('log', { name: '对话记录' })
  const live = stream.locator('.msg-live')

  const stamp = `顺滑度-${Date.now()}`
  await composer.fill(`${stamp}：请分点说明什么是缓存，每点写两三句，尽量写长一些。`)
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(live).toBeVisible({ timeout: 60000 })

  // 采样 12 秒：每 100ms 重新找一次 .msg-live（元素可能被替换），记录文本长度
  const samples = await page.evaluate(async () => {
    const out: { t: number; n: number }[] = []
    const started = performance.now()
    let lastSeen = 0
    while (performance.now() - started < 12_000) {
      const el = document.querySelector('.msg-live')
      if (el) lastSeen = el.textContent?.length ?? 0
      out.push({ t: performance.now() - started, n: lastSeen })
      await new Promise((r) => setTimeout(r, 100))
    }
    return out
  })

  expect(samples.length, '应采到足够样本').toBeGreaterThan(50)

  const first = samples[0].n
  const last = samples[samples.length - 1].n
  const spanMs = samples[samples.length - 1].t - samples[0].t
  const grew = last - first
  const charsPerSec = spanMs > 0 ? (grew / spanMs) * 1000 : 0

  console.log(
    `采到 ${samples.length} 个点，${(spanMs / 1000).toFixed(1)}s 内涨了 ${grew} 字，` +
      `平均 ${charsPerSec.toFixed(1)} 字/秒`,
  )

  // 旧实现（每 token 一次建连接+重建 WAL）实测约 11 字/秒，修好后 77 字/秒；
  // 阈值取中间偏保守，低于 30 就说明推送又被卡住了。
  expect(grew, '这 12 秒内应确实输出了一段').toBeGreaterThan(300)
  expect(charsPerSec, `平均 ${charsPerSec.toFixed(1)} 字/秒，太慢说明推送被卡住`).toBeGreaterThan(30)
})
