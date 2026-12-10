/**
 * 任务详情页「当前处理层级」真实页面 E2E。
 * 主链：项目任务列表 →（点任务行）进入任务详情页 →「状态」面板定位「当前处理层级」这一行，
 * 断言 dispatched_by='dev' 显示组织角色名「开发」，dispatched_by='commander' 显示「总指挥」。
 * 基于已有项目 demo-app 增量切入，seed 造两条任务覆盖字段的两种取值，clean 清理。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/handling-level.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-handling-level.py`, action],
    { stdio: 'pipe' },
  )
}

/** 在任务详情页「状态」面板里，定位「当前处理层级」这一行的值。 */
function levelValue(page: import('@playwright/test').Page) {
  return page.locator('.panel').filter({ has: page.locator('.panel-head', { hasText: '状态' }) })
    .locator('.task-facts > div')
    .filter({ has: page.locator('.label', { hasText: '当前处理层级' }) })
    .locator('span.mono')
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('详情页当前处理层级：角色 id 映射为角色名、总指挥直显', async ({ page }) => {
  test.setTimeout(60_000)

  // 真实页面主链：任务列表 → 点任务行 → 任务详情页。
  await page.goto('/projects/demo-app/tasks')
  await expect(page.getByText('当前处理层级验证-dev', { exact: true }))
    .toBeVisible({ timeout: 15000 })
  await page.getByText('当前处理层级验证-dev', { exact: true }).click()
  await expect(page).toHaveURL(/\/projects\/demo-app\/tasks\/task_pw_handling_level_role$/)
  await expect(page.getByText('任务详情')).toBeVisible({ timeout: 15000 })

  // dispatched_by 为角色 id 时，显示组织里的角色 title（demo-app 的 dev 为「开发」）。
  await expect(levelValue(page)).toHaveText('开发', { timeout: 15000 })
  // 旧文案「派单人」不应再出现在这份状态面板里。
  await expect(page.locator('.task-facts .label', { hasText: '派单人' })).toHaveCount(0)

  // dispatched_by='commander' 时直接显示「总指挥」。
  await page.goto('/projects/demo-app/tasks/task_pw_handling_level_commander')
  await expect(page.getByText('任务详情')).toBeVisible({ timeout: 15000 })
  await expect(levelValue(page)).toHaveText('总指挥', { timeout: 15000 })
})
