/**
 * 任务取消 → 通知派单人：真实页面上取消任务，派它的总指挥要在对话里收到系统通知并真的重新规划。
 * 覆盖：任务详情页取消 → 状态变 cancelled → 对话页出现系统通知 → 总指挥跑完一轮给出真实回复。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/task-cancel.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const TASK_ID = 'task_pw_cancel'

/** 每轮都造一个干净的可取消任务，测试可重复跑。 */
function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-task.py`, action],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('任务取消：详情页取消 → 派单人收到通知并重新规划', async ({ page }) => {
  test.setTimeout(240_000)
  await page.goto(`/projects/demo-app/tasks/${TASK_ID}`)
  await expect(page.getByText('任务详情')).toBeVisible({ timeout: 15000 })

  const cancelBtn = page.getByRole('button', { name: '取消任务' })
  await expect(cancelBtn).toBeVisible({ timeout: 10000 })
  await cancelBtn.click()

  const reason = `巡检取消-${Date.now()}`
  await page.getByPlaceholder('例如：方向变了，先别做这个').fill(reason)
  await page.getByRole('button', { name: '确认取消' }).click()

  // 取消成功：有明确提示，状态变终态。
  await expect(page.getByText('已取消，派单人已收到通知。')).toBeVisible({ timeout: 30000 })
  await expect(page.getByText('已取消', { exact: false }).first()).toBeVisible({ timeout: 15000 })

  // 派单人（总指挥）对话里出现系统通知，且带着人给的原因。
  await page.goto('/projects/demo-app')
  const notice = page.locator('.msg-system').filter({ hasText: reason })
  await expect(notice).toBeVisible({ timeout: 30000 })

  // 总指挥真的被叫起来了：紧跟在「这条」通知之后的助手回复必须落地（运行中占位块与历史旧回复都不算）。
  const reply = notice.locator('+ .msg-assistant:not(.msg-live)')
  await expect(reply).toBeVisible({ timeout: 180000 })
  await expect(reply.locator('.msg-text')).not.toHaveText('', { timeout: 30000 })
})
