/**
 * 方案A（记忆更新完整接入调度器）真实页面 E2E。
 * 主链：经验审核页把一条 role_memory 候选确认写入 → 后台起一条 kind=memory_update 任务
 * 走调度器 → 真实模型把经验写进 dev 的 MEMORY.md → 任务 accepted → 页面显示「已写入」。
 * seed 备份 MEMORY.md、verify 校验决策/任务/事件/文件、clean 恢复，保证可重复。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test memory-dispatch.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const SEED = String.raw`G:\Spindle\frontend\e2e\seed-memory-dispatch.py`

function runSeed(action: 'seed' | 'verify' | 'clean'): string {
  return execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python', SEED, action],
    { stdio: 'pipe', encoding: 'utf-8' },
  ).trim()
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('经验审核写入角色记忆：走调度器、真实落盘、任务 accepted', async ({ page }) => {
  test.setTimeout(240_000)
  await page.goto('/projects/demo-app/lessons')

  const card = page.getByRole('listitem').filter({ hasText: 'E2E_MEM_DISPATCH_20261209' })
  await expect(card).toBeVisible({ timeout: 15000 })
  await expect(card.getByText('待审核')).toBeVisible()

  // 去向默认就是 suggested_target=role_memory，确认它并填理由后提交。
  await expect(card.locator('select')).toHaveValue('role_memory')
  await card.getByText('理由（必填）').locator('..').locator('textarea')
    .fill('E2E：验证记忆更新走调度器并真实落盘')
  await card.getByRole('button', { name: '确认审核' }).click()

  // 审核是同步链路：后台起记忆更新任务、调模型写完才落决策，页面重载后显示「已写入」。
  await expect(card.getByText('已写入')).toBeVisible({ timeout: 180000 })
  await expect(card.getByText('写入角色记忆')).toBeVisible()

  // 校验后台链路：决策、memory_update 任务 accepted、started/accepted 事件、MEMORY.md 真变化。
  const verify = JSON.parse(runSeed('verify'))
  expect(verify.decided).toBe(true)
  expect(verify.target).toBe('role_memory')
  expect(verify.applied_run_id).toBeTruthy()
  expect(verify.task_kind).toBe('memory_update')
  expect(verify.task_state).toBe('accepted')
  expect(verify.has_started).toBe(true)
  expect(verify.has_accepted).toBe(true)
  expect(verify.memory_changed).toBe(true)
})
