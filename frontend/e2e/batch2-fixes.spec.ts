/**
 * 第二批修复的真实页面回归：已有群聊追发、快速切会话不串台、提案编辑后保存并落盘。
 * 基于现有 demo-app 做增量，seed 自带清理可反复跑。
 * 前置：后端 8765、前端 5173 在跑。运行：
 *   pnpm exec playwright test e2e/batch2-fixes.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const UV = String.raw`C:\Users\Administrator\.local\bin\uv.exe`
const SEED = String.raw`G:\Spindle\frontend\e2e\seed-batch2.py`

function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    UV,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python', SEED, action],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

/** A：已有群聊不带 members 追发，后端回退首条成员，不再 400；真实模型给出回复。 */
test('已有群聊追发：进入群聊 → 发消息 → 无成员校验错误且收到回复', async ({ page }) => {
  test.setTimeout(240_000)
  await page.goto('/projects/demo-app')

  // 侧栏默认收起，先展开再从「对话」tab 进入种子群聊（标题确定）。
  await page.getByRole('button', { name: '展开右侧面板' }).click()
  await expect(page.getByRole('button', { name: '进入批次二测试群对话' })).toBeVisible({ timeout: 15000 })
  await page.getByRole('button', { name: '进入批次二测试群对话' }).click()

  // 历史消息真实可见：说明进了正确的会话。
  const log = page.getByRole('log', { name: '对话记录' })
  await expect(log.getByText('种子：已有群聊的回复，用于进入后看到历史', { exact: true })).toBeVisible({ timeout: 15000 })

  const followup = `群聊追发校验-${Date.now()}（不带 members 应能发）`
  await page.getByRole('textbox', { name: '发消息' }).fill(followup)
  await page.getByRole('button', { name: '发送', exact: true }).click()

  // 用户消息落地：旧代码在此报 400「群聊至少需要一个有效角色」，ErrorNote 不应出现。
  await expect(log.getByText(followup, { exact: true })).toBeVisible({ timeout: 30000 })
  await expect(page.getByRole('alert')).toHaveCount(0, { timeout: 5000 })

  // 等一轮真实跑完，助手回落到历史消息（运行态回到空闲）。
  await expect(page.getByText('空闲', { exact: true })).toBeVisible({ timeout: 180000 })
  await expect.poll(async () => log.locator('.msg-assistant:not(.msg-live)').count(), { timeout: 30000 })
    .toBeGreaterThan(1)
})

/** B：快速在总指挥与角色/群聊之间切换，旧请求回来不能覆盖新会话的消息。 */
test('快速切会话：群聊 → 总指挥 → 角色，消息不串台', async ({ page }) => {
  test.setTimeout(120_000)
  await page.goto('/projects/demo-app')

  // 展开侧栏，进入种子群聊，确认群聊历史。
  await page.getByRole('button', { name: '展开右侧面板' }).click()
  await page.getByRole('button', { name: '进入批次二测试群对话' }).click()
  const log = page.getByRole('log', { name: '对话记录' })
  await expect(log.getByText('种子：已有群聊的回复，用于进入后看到历史', { exact: true })).toBeVisible({ timeout: 15000 })

  // 立即切回总指挥：群聊的消息不能出现在总指挥会话里。
  await page.getByRole('button', { name: '总指挥' }).click()
  await expect(page.getByText('种子：已有群聊的回复，用于进入后看到历史', { exact: true })).toHaveCount(0, { timeout: 15000 })
  await expect(page.getByRole('textbox', { name: '发消息' })).toBeVisible({ timeout: 10000 })

  // 再切到角色对话：仍不能串到群聊历史。
  // 切回总指挥会收起侧栏，需重新展开；点进总指挥消息里的「总指挥」进入开发者对话。
  await page.getByRole('button', { name: '展开右侧面板' }).click()
  await page.getByRole('button', { name: '进入开发对话' }).first().click()
  await expect(page.getByText('种子：已有群聊的回复，用于进入后看到历史', { exact: true })).toHaveCount(0, { timeout: 15000 })
})

/** C：提案页编辑文件内容后「保存并应用」→ 编辑内容真实落盘，无卡死/无报错。 */
test('提案编辑后保存并应用：编辑内容落盘', async ({ page }) => {
  test.setTimeout(120_000)
  await page.goto('/projects/demo-app/proposals')

  const edited = '批次二巡检：质检视角复核验收标准（E2E 编辑后落盘）'
  await page.getByText('批次二巡检：提案编辑后保存并应用', { exact: true }).click()
  await expect(page).toHaveURL(/\/proposals\/prop_pw_batch2$/)

  await page.getByRole('button', { name: '编辑', exact: true }).click()
  const editor = page.locator('textarea.file-edit')
  await expect(editor).toBeVisible({ timeout: 10000 })
  // 在原内容上替换 mission 一行，保持角色定义其它字段合法；fill 走原生输入事件。
  const original = await editor.inputValue()
  const next = original
    .split('\n')
    .map((line) => (line.startsWith('mission:') ? `mission: ${edited}` : line))
    .join('\n')
  await editor.fill(next)
  await expect(editor).toHaveValue(new RegExp(edited))

  await page.getByRole('button', { name: '保存并应用', exact: true }).click()
  await expect(page.getByText('已保存修改并应用', { exact: true })).toBeVisible({ timeout: 30000 })
  await expect(page.getByRole('alert')).toHaveCount(0, { timeout: 5000 })

  // 组织页重新加载后显示编辑后的职责，证明真的落盘而不是只改前端状态。
  await page.goto('/projects/demo-app/organization')
  await expect(page.getByText(edited, { exact: true })).toBeVisible({ timeout: 15000 })
})
