/**
 * Issue #14：验收门禁。检查角色口头判通过但产物路径有问题时，编排层确定性打回，
 * 任务停在复盘中，上级复盘面板必须把门禁原因显示成人话（可读、可据此返工）。
 *
 * 门禁确定性逻辑（产物真实存在、核对范围覆盖执行产物）由 test_review.py 的门禁
 * 单测覆盖；本 E2E 用 seed 构造门禁打回后的落库结果，验证真实页面的可读反馈。
 *
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/review-gate.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const TASK_ID = 'task_pw_review_gate'

function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-review-gate.py`, action],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('门禁打回后真实页面显示可读的验收失败原因', async ({ page }) => {
  test.setTimeout(60000)

  await page.goto(`/projects/demo-app/tasks/${TASK_ID}`)
  await expect(page.getByText('任务详情')).toBeVisible({ timeout: 15000 })

  // 门禁打回 → 停在复盘中，而不是待人确认
  await expect(page.locator('.task-facts')).toContainText('复盘中')

  // 上级复盘面板显示门禁原因：结论人话可读，issues 逐条列出未达标产物
  await expect(page.getByText('上级复盘', { exact: true })).toBeVisible({ timeout: 15000 })
  const panel = page.locator('.panel').filter({ has: page.getByText('上级复盘', { exact: true }) })
  const block = panel.locator('.review-block')
  await expect(block.getByText('验收门禁未通过')).toBeVisible({ timeout: 15000 })
  const issues = block.locator('.review-issues')
  await expect(issues).toContainText('检查角色未核对执行产物：hello.txt')
  await expect(issues).toContainText('检查角色核对的产物路径不存在：src/hello.txt')
})
