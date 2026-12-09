/**
 * 第五批过期 UI 收尾的真实页面验证：侧栏把已上报/返工归入「进行中」、状态文案与筛选齐全、
 * 任务执行角色显示中文名（role id 汉化）。复用 seed-dispatch 造的数据。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test ui-polish.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-dispatch.py`, action],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('侧栏状态分组与角色名汉化', async ({ page }) => {
  await page.goto('/projects/demo-app')

  // 侧栏默认收起，先展开，再切到任务 tab。
  await page.getByRole('button', { name: '展开右侧面板' }).click()
  await page.getByRole('tab', { name: '任务' }).click()
  await expect(page.getByText('派活时机验收入队首任务', { exact: true }))
    .toBeVisible({ timeout: 15000 })

  // 已上报、返工都在「进行中」分组下（不是「已结束」）。
  const running = page.locator('details.task-group').filter({ hasText: '进行中' })
  await expect(running.getByText('派活时机验收已上报任务', { exact: true })).toBeVisible()
  await expect(running.getByText('派活时机验收返工任务', { exact: true })).toBeVisible()

  // 筛选条含「已上报」「返工」两个新增按钮。
  await expect(page.getByRole('group', { name: '按状态筛选' })
    .getByRole('button', { name: '已上报' })).toBeVisible()
  await expect(page.getByRole('group', { name: '按状态筛选' })
    .getByRole('button', { name: '返工' })).toBeVisible()

  // 执行角色显示中文名「开发」而非原始 id「dev」。
  const devRow = running.locator('.task-item').filter({ hasText: '派活时机验收入队首任务' })
  await expect(devRow.locator('.task-meta')).toHaveText('开发')

  // 点已上报筛选出该任务，确认状态文案「已上报」。
  await page.getByRole('group', { name: '按状态筛选' })
    .getByRole('button', { name: '已上报' }).click()
  await expect(page.getByText('派活时机验收已上报任务', { exact: true })).toBeVisible()
  await expect(page.locator('.status-escalated')).toBeVisible()
})
