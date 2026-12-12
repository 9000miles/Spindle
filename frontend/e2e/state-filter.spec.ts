/**
 * 任务列表状态筛选：显式选「已验收/已取消」时，无需叠加「显示已完成」即可看到任务。
 * 基于 demo-app，seed 一条 accepted + 一条 cancelled；Playwright 驱动本机 Chrome。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/state-filter.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const T_ACCEPT = 'filterpw_accept'
const T_CANCEL = 'filterpw_cancel'

function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-state-filter.py`, action],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('选「已验收」直接显示已验收任务，无需点显示已完成', async ({ page }) => {
  await page.goto('/projects/demo-app/tasks')
  const filter = page.getByRole('combobox', { name: '按状态筛选' })
  await expect(filter).toBeVisible({ timeout: 10000 })
  // 默认「全部状态」下两条已完成任务应被隐藏（demo-app 本身还有别的未完成任务）。
  await expect(page.getByRole('link', { name: '筛选巡检：已验收任务' })).toHaveCount(0)
  await expect(page.getByRole('link', { name: '筛选巡检：已取消任务' })).toHaveCount(0)
  // 显式选「已验收」→ 直接出现，showDone 仍是关闭状态。
  await filter.selectOption('accepted')
  await expect(page.getByRole('link', { name: '筛选巡检：已验收任务' })).toBeVisible({ timeout: 10000 })
  await expect(page.getByRole('link', { name: '筛选巡检：已取消任务' })).toHaveCount(0)
})

test('选「已取消」直接显示已取消任务', async ({ page }) => {
  await page.goto('/projects/demo-app/tasks')
  const filter = page.getByRole('combobox', { name: '按状态筛选' })
  await filter.selectOption('cancelled')
  await expect(page.getByRole('link', { name: '筛选巡检：已取消任务' })).toBeVisible({ timeout: 10000 })
  await expect(page.getByRole('link', { name: '筛选巡检：已验收任务' })).toHaveCount(0)
})
