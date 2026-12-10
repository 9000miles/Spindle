/**
 * 「复盘决定升级时沿组织树上移一级」真实页面 E2E。
 * 主链：项目任务列表 → 点进 supervising 任务详情 → 复盘区（已确认的前置复盘）→
 * 生成草案/编辑四项 + 结论 → 选决定「上报」→ 确认提交 → 页面断言状态变「已上报」、
 * 当前处理层级从「开发」变「总指挥」；再用 SQLite 直读补断言 dispatched_by='lead'
 * 且有 task.escalated_to_superior 事件。
 * 主断言是真实页面呈现，SQLite 只作补充。基于已有项目 demo-app 增量切入。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/escalation.spec.ts
 */
import { test, expect, type Page } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const TID = 'task_pw_escalation_dev_to_lead'

function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-escalation.py`, action],
    { stdio: 'pipe' },
  )
}

/** 状态面板里「当前处理层级」这一行的值。 */
function levelValue(page: Page) {
  return page.locator('.panel').filter({ has: page.locator('.panel-head', { hasText: '状态' }) })
    .locator('.task-facts > div')
    .filter({ has: page.locator('.label', { hasText: '当前处理层级' }) })
    .locator('span.mono')
}

/** 用后端 uv 环境的 Python 直读 sqlite，补断言字段与事件。 */
function queryDb(): { dispatched_by: string; state: string; escalated: number } {
  const script = `
import json, sqlite3
c = sqlite3.connect(r'G:\\Spindle\\workspace\\state.db')
row = c.execute("SELECT dispatched_by, state FROM tasks WHERE id=?", ('${TID}',)).fetchone()
escalated = c.execute("SELECT count(*) FROM events WHERE task_id=? AND type='task.escalated_to_superior'", ('${TID}',)).fetchone()[0]
print(json.dumps({'dispatched_by': row[0], 'state': row[1], 'escalated': escalated}))
`
  const out = execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python', '-c', script],
    { stdio: 'pipe', encoding: 'utf8' },
  )
  return JSON.parse(out.trim()) as { dispatched_by: string; state: string; escalated: number }
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('复盘决定上报：页面状态变已上报、处理层级 dev→lead，且落升级事件', async ({ page }) => {
  test.setTimeout(180_000)

  // 1. 真实页面主链：任务列表 → 点任务行进入详情（supervising 状态）。
  await page.goto('/projects/demo-app/tasks')
  const rowTitle = page.getByText('升级上移验证-dev升总指挥', { exact: true })
  await expect(rowTitle).toBeVisible({ timeout: 15000 })
  await rowTitle.click()
  await expect(page).toHaveURL(new RegExp(`/projects/demo-app/tasks/${TID}$`))
  await expect(page.getByText('任务详情')).toBeVisible({ timeout: 15000 })

  // 2. 处理层级初始为「开发」（dev），复盘区出现、前置复盘可见。
  await expect(levelValue(page)).toHaveText('开发', { timeout: 15000 })
  await expect(page.locator('.status-supervising')).toBeVisible({ timeout: 15000 })
  await expect(page.getByText('上级复盘', { exact: true })).toBeVisible({ timeout: 15000 })
  await expect(page.getByText('前置复盘：dev 处理不了，需上报总指挥')).toBeVisible({ timeout: 15000 })

  // 3. 生成草案（真实模型），编辑四项 + 结论，选决定「上报」。
  await page.getByRole('button', { name: '生成复盘草案' }).click()
  await expect(page.getByText('复盘结论（必填）')).toBeVisible({ timeout: 150000 })
  await page.getByText('任务定义', { exact: true }).locator('..').locator('textarea')
    .fill('任务定义清楚，验收标准需细化')
  await page.getByText('指派', { exact: true }).locator('..').locator('textarea').fill('指派合适')
  await page.getByText('支持', { exact: true }).locator('..').locator('textarea').fill('支持到位')
  await page.getByText('组织', { exact: true }).locator('..').locator('textarea').fill('组织无需调整')
  await page.locator('label.field').filter({ hasText: '复盘结论（必填）' })
    .locator('textarea').fill('E2E：dev 职权不足，上报总指挥接手明确验收标准')
  await page.getByRole('radio', { name: '上报' }).check()

  // 4. 确认提交，等待提示与状态刷新。
  await page.getByRole('button', { name: '确认复盘' }).click()
  await expect(page.getByText('复盘已确认，任务按决定流转。')).toBeVisible({ timeout: 30000 })

  // 5. 主断言（真实页面）：状态变「已上报」，处理层级由「开发」变「总指挥」。
  await expect(page.locator('.status-escalated')).toBeVisible({ timeout: 30000 })
  await expect(levelValue(page)).toHaveText('总指挥', { timeout: 30000 })

  // 6. 补充断言（SQLite 直读）：dispatched_by='lead' 且有升级事件。
  const db = queryDb()
  expect(db.state, '任务状态').toBe('escalated')
  expect(db.dispatched_by, '处理层级').toBe('lead')
  expect(db.escalated, 'task.escalated_to_superior 事件数').toBe(1)
})
