/**
 * 思考过程可见性：真实对话里模型的思维链要能被看到，且事后可回看。
 *
 * 注意：是否输出思维链由模型端决定（glm-5.3-flash 对简单问题常跳过思考），
 * 所以这里不强制「本轮一定有思考」，而是验证 Spindle 侧的确定行为：
 *   1) 运行中不能是死寂：占位/实时思考块必须出现；
 *   2) 本轮回复落地后，运行中临时块消失，正文在；
 *   3) 落库带 trace 的消息，过程块能展开读到真实思考原文。
 *
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/thinking-trace.spec.ts
 */
import { test, expect } from '@playwright/test'

test('思考过程：运行中有活信号 + 落库过程块可回看', async ({ page }) => {
  test.setTimeout(240_000)
  await page.goto('/projects/demo-app')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 15000 })

  const stream = page.getByRole('log', { name: '对话记录' })
  const stamp = `巡检思考过程-${Date.now()}`
  await composer.fill(`${stamp}：为什么递归必须有基准情况？请举例说明缺少基准情况的后果。`)
  await page.getByRole('button', { name: '发送', exact: true }).click()

  // 1) 运行中必须有活信号（占位「正在想…」或实时思考块），不能是死寂。
  const liveBlock = stream.locator('.msg-live')
  await expect(liveBlock).toBeVisible({ timeout: 20000 })
  await expect(liveBlock.locator('details.think, .typing').first()).toBeVisible({ timeout: 20000 })

  // 2) 本轮回复落地：紧跟在带唯一标记的提问之后的那条助手消息。
  const reply = stream.locator(`.msg-user:has-text("${stamp}") + .msg-assistant:not(.msg-live)`)
  await expect(reply).toBeVisible({ timeout: 180000 })
  await expect(reply.locator('.msg-text')).not.toHaveText('', { timeout: 30000 })

  // 运行结束后临时块要消失，否则会一直挂在流末尾。
  await expect(liveBlock).toHaveCount(0, { timeout: 30000 })

  // 3) 过程块可回看：页面上带 trace 的消息，展开后能读到真实思考原文。
  const traces = stream.locator('details.trace')
  await expect(traces.first()).toBeVisible({ timeout: 30000 })
  const trace = traces.last()
  await expect(trace.locator('summary')).toContainText('过程')
  await trace.locator('summary').click()
  const think = trace.locator('.trace-think')
  await expect(think).toBeVisible()
  await expect.poll(async () => (await think.innerText()).trim().length, { timeout: 15000 }).toBeGreaterThan(0)
})
