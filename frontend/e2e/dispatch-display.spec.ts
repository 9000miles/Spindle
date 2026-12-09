/**
 * 执行时机四档 + 任务页改造：真实页面验证任务列表的派活时机文案、状态区分，
 * 默认隐藏已完成、不显示任务 id，详情页仍保留 id 供引用。
 * 基于已有项目 demo-app 增量切入，不改库之外的数据。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/dispatch-display.spec.ts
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

/** 定位标题所在的任务行，避免 strict mode 命中多个元素。 */
function row(page: import('@playwright/test').Page, title: string) {
  return page.locator('.task-row').filter({ has: page.getByText(title, { exact: true }) })
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('任务页展示四档时机、隐藏已完成、状态可辨且不显示 id', async ({ page }) => {
  await page.goto('/projects/demo-app/tasks')
  await expect(page.getByText('派活时机验收入队首任务', { exact: true }))
    .toBeVisible({ timeout: 15000 })

  // 四档派活时机文案：插队 / 捎带 / 排队 / 记着
  await expect(row(page, '派活时机验收入队首任务')).toContainText('插队')
  await expect(row(page, '派活时机验收捎带任务')).toContainText('捎带')
  await expect(row(page, '派活时机验收排队任务')).toContainText('排队')
  await expect(row(page, '派活时机验收记着任务')).toContainText('记着')

  // 默认隐藏已验收/已取消；escalated 是异常，保留在列表
  await expect(row(page, '派活时机验收已验收任务')).toHaveCount(0)
  await expect(row(page, '派活时机验收已取消任务')).toHaveCount(0)
  await expect(row(page, '派活时机验收已上报任务')).toContainText('已上报')

  // 列表不显示任务 id，只显示标题/状态/时机/执行角色
  await expect(page.locator('.task-row .task-id')).toHaveCount(0)
  await expect(page.locator('.task-row').first()).not.toContainText('task_pw_disp_')

  // 状态带字形，不同状态字形不同（色盲也可分辨）
  const runningGlyph = await row(page, '派活时机验收入队首任务')
    .locator('.status i').innerText()
  const queuedGlyph = await row(page, '派活时机验收排队任务')
    .locator('.status i').innerText()
  expect(runningGlyph).not.toBe(queuedGlyph)

  // 点「显示已完成」后，已验收/已取消出现
  await page.getByRole('button', { name: '显示已完成' }).click()
  await expect(row(page, '派活时机验收已验收任务')).toBeVisible()
  await expect(row(page, '派活时机验收已取消任务')).toBeVisible()
})

test('详情页保留任务 id 供引用', async ({ page }) => {
  await page.goto('/projects/demo-app/tasks/task_pw_disp_now')
  await expect(page.getByText('任务详情')).toBeVisible({ timeout: 15000 })
  // id 在面包屑里保留，供人引用任务号。
  await expect(page.locator('.crumb')).toContainText('task_pw_disp_now')
})
