/**
 * M2 验收闭环完整分支巡检：真实页面走「人确认通过 / 驳回→复盘→返工→经验审核」主链。
 * 基于 demo-app，seed 两条 awaiting_human 任务与一条经验候选；Playwright 驱动本机 Chrome。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test m2-branch.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const T_ACCEPT = 'm2pw_accept'
const T_REJECT = 'm2pw_reject'

function runSeed(action: 'seed-branch' | 'clean-branch') {
  execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-m2.py`, action],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => runSeed('seed-branch'))
test.afterAll(() => runSeed('clean-branch'))

/** 进任务详情：任务页点标题进入，断言人确认面板出现。 */
async function enterAwaiting(page: import('@playwright/test').Page, taskId: string) {
  await page.goto(`/projects/demo-app/tasks/${taskId}`)
  await expect(page.getByRole('heading', { name: /M2巡检/ })).toBeVisible({ timeout: 10000 })
  await expect(page.getByText('人确认', { exact: true })).toBeVisible({ timeout: 10000 })
  await expect(page.getByText('检查结论', { exact: true })).toBeVisible()
}

test('分支A：人确认通过 → 已验收', async ({ page }) => {
  await enterAwaiting(page, T_ACCEPT)
  await page.getByRole('button', { name: '确认通过' }).click()
  await expect(page.getByText('已确认通过。')).toBeVisible({ timeout: 10000 })
  // 状态文字与字形图标同在一个 span，按 class 定位比 exact 文字更稳。
  await expect(page.locator('.status-accepted')).toBeVisible({ timeout: 10000 })
})

test('分支B：驳回 → 上级复盘 → 返工 → 经验审核', async ({ page }) => {
  test.setTimeout(180_000)
  await enterAwaiting(page, T_REJECT)

  // 1. 驳回：填理由 → 确认驳回 → 进入复盘中
  await page.getByRole('button', { name: '驳回', exact: true }).click()
  await page.getByPlaceholder('说明哪里不达标，便于上级复盘').fill('巡检：验收标准写得太粗，需返工细化')
  await page.getByRole('button', { name: '确认驳回' }).click()
  await expect(page.getByText('已驳回，进入上级复盘。')).toBeVisible({ timeout: 10000 })
  await expect(page.locator('.status-supervising')).toBeVisible({ timeout: 10000 })

  // 2. 上级复盘：四项草案 + 结论 + 决定返工（用真实模型生成草案，再人编辑确认）
  await expect(page.getByText('上级复盘', { exact: true })).toBeVisible({ timeout: 10000 })
  await page.getByRole('button', { name: '生成复盘草案' }).click()
  // 草案由总指挥模型生成，等四项 textarea 出现
  await expect(page.getByText('复盘结论（必填）')).toBeVisible({ timeout: 150000 })
  await page.getByText('任务定义', { exact: true }).locator('..').locator('textarea')
    .fill('任务定义清楚，验收标准需细化')
  await page.getByText('指派', { exact: true }).locator('..').locator('textarea').fill('指派合适')
  await page.getByText('支持', { exact: true }).locator('..').locator('textarea').fill('支持到位')
  await page.getByText('组织', { exact: true }).locator('..').locator('textarea').fill('组织无需调整')
  await page.locator('label.field').filter({ hasText: '复盘结论（必填）' })
    .locator('textarea').fill('巡检：需求理解偏差，返工补齐验收标准')
  await page.getByRole('radio', { name: '返工' }).check()
  await page.getByRole('button', { name: '确认复盘' }).click()
  await expect(page.getByText('复盘已确认，任务按决定流转。')).toBeVisible({ timeout: 10000 })
  await expect(page.locator('.status-rework').first()).toBeVisible({ timeout: 15000 })

  // 3. 经验审核：返工任务产出的经验候选，人定去向
  await page.goto('/projects/demo-app/lessons')
  const card = page.getByRole('listitem').filter({ hasText: 'M2巡检：先定验收标准再动手' })
  await expect(card.getByText('待审核')).toBeVisible({ timeout: 10000 })
  await card.locator('select').selectOption('project_lesson')
  await card.getByText('理由（必填）').locator('..').locator('textarea').fill('巡检：写入项目教训，后续先定标准')
  await card.getByRole('button', { name: '确认审核' }).click()
  await expect(card.getByText('已写入')).toBeVisible({ timeout: 15000 })
  await expect(card.getByText('巡检：写入项目教训，后续先定标准')).toBeVisible()
})
