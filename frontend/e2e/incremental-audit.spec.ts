/**
 * 真实页面增量巡检：基于现有 demo-app，覆盖已实现功能，发现页面/交互 bug。
 * 用 Playwright 驱动本机真实 Chrome，走真实 REST/SSE。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

/** seed/清理交给后端 uv 环境的 Python，零新依赖。 */
function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-lesson.py`, action],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('首页 → 项目卡片 → 对话页', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByText('Demo App', { exact: true }).first()).toBeVisible({ timeout: 10000 })

  await page.getByText('Demo App', { exact: true }).first().click()
  await expect(page).toHaveURL(/\/projects\/demo-app/)
  await expect(page.getByRole('button', { name: '总指挥' })).toBeVisible()
  await expect(page.getByRole('textbox', { name: '发消息' })).toBeVisible()
})

test('真实对话：发消息 → 收到总指挥回复', async ({ page }) => {
  test.setTimeout(180_000)
  await page.goto('/projects/demo-app')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 10000 })
  const log = page.getByRole('log', { name: '对话记录' })
  const before = await log.locator('p').count()

  const question = '巡检：请用一句话说明你负责什么'
  await composer.fill(question)
  await page.getByRole('button', { name: '发送', exact: true }).click()

  // 用户消息先回显
  await expect(page.getByText(question, { exact: true }).first()).toBeVisible({ timeout: 20000 })
  // 真实模型回复：等运行态回到「空闲」，且对话记录新增了用户消息 + 助手回复两段
  await expect(page.getByText('空闲', { exact: true })).toBeVisible({ timeout: 150000 })
  await expect.poll(async () => await log.locator('p').count(), { timeout: 30000 })
    .toBeGreaterThanOrEqual(before + 2)
})

test('组织页 → 角色页', async ({ page }) => {
  await page.goto('/projects/demo-app/organization')
  await expect(page.getByText('总指挥')).toBeVisible()
  await expect(page.getByText('开发')).toBeVisible()
  await expect(page.getByText('质检')).toBeVisible()

  await page.goto('/projects/demo-app/roles/lead')
  await expect(page.getByText('定义', { exact: true })).toBeVisible()
  await expect(page.getByText('记忆', { exact: true })).toBeVisible()
})

test('任务页：列表 + 状态筛选 + 经验审核入口', async ({ page }) => {
  await page.goto('/projects/demo-app/tasks')
  await expect(page.getByText('编写 README 文档').first()).toBeVisible()
  await expect(page.getByRole('link', { name: '经验审核' })).toBeVisible()
  await page.getByRole('link', { name: '经验审核' }).click()
  await expect(page).toHaveURL(/\/projects\/demo-app\/lessons/)
})

test('经验审核：真实交互（选目标 + 填理由 + 确认）', async ({ page }) => {
  await page.goto('/projects/demo-app/lessons')
  const card = page.getByRole('listitem').filter({ hasText: '巡检：先写验收标准再编码' })
  await expect(card.getByText('待审核')).toBeVisible({ timeout: 10000 })

  await card.locator('select').selectOption('discard')
  await card.locator('textarea').fill('巡检理由：不适用')
  await card.getByRole('button', { name: '确认审核' }).click()

  await expect(card.getByText('已丢弃')).toBeVisible({ timeout: 10000 })
  await expect(card.getByText('巡检理由：不适用')).toBeVisible()
})

test('提案页：列表 + 查看详情', async ({ page }) => {
  await page.goto('/projects/demo-app/proposals')
  await expect(page.getByText('示例提案').first()).toBeVisible({ timeout: 10000 })
  await page.getByText('示例提案').first().click()
  await expect(page.getByText('变更内容')).toBeVisible({ timeout: 10000 })
})

test('项目设置页 + 全局设置页', async ({ page }) => {
  await page.goto('/projects/demo-app/settings')
  await expect(page.getByText('模型覆盖')).toBeVisible({ timeout: 10000 })

  await page.goto('/settings')
  await expect(page.getByText('默认模型', { exact: true })).toBeVisible({ timeout: 10000 })
  await expect(page.getByRole('button', { name: '测试默认模型' })).toBeVisible()
})
