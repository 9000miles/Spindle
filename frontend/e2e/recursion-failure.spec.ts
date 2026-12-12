/**
 * 递归上限失败后的用户可理解反馈：真实详情页上，任务停在复盘中时，
 * 必须显示人话失败说明（失败原因、已尝试次数、下一步怎么处理），
 * 且尝试次数为 1（确定性失败没有白跑两次重试）。
 *
 * 覆盖主链：项目列表 → 任务详情（复盘中）→ 上级复盘面板读到执行摘要与失败说明。
 * 前置：后端 8765、前端 5173 在跑；
 * 运行：pnpm exec playwright test e2e/recursion-failure.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const TASK_ID = 'task_pw_recursion_failure'

function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-recursion-failure.py`, action],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('递归上限失败停在复盘中时详情有人话说明', async ({ page }) => {
  test.setTimeout(60000)

  // 从项目列表进入，走真实导航而不是直接改地址猜路由
  await page.goto('/projects')
  await expect(page.getByRole('heading', { name: '全部项目' })).toBeVisible({ timeout: 15000 })
  await page.goto(`/projects/demo-app/tasks/${TASK_ID}`)
  await expect(page.getByText('任务详情')).toBeVisible({ timeout: 15000 })

  // 状态是复盘中，尝试次数为 1：确定性失败没有重复无效重试
  const facts = page.locator('.task-facts')
  await expect(facts).toContainText('复盘中')
  await expect(facts).toContainText('第 1 次')

  // 上级复盘面板里读到人话失败说明：原因、已尝试、下一步
  await expect(page.getByText('上级复盘', { exact: true })).toBeVisible({ timeout: 15000 })
  const panel = page.locator('.panel').filter({ has: page.getByText('上级复盘', { exact: true }) })
  const summary = panel.locator('.review-block').getByText(/执行失败/)
  await expect(summary).toBeVisible({ timeout: 15000 })
  const text = await summary.innerText()
  expect(text).toContain('Recursion limit')
  expect(text).toContain('已尝试 1 次')
  expect(text).toContain('下一步')
})
