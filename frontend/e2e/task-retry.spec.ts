/**
 * 失败自动重试 → 上报派单人：真实页面上放行一个必然失败的任务（写锁被占），
 * 看它自动重试两次、每次 30 秒，用完后进复盘，派它的总指挥在对话里收到上报并真的接手。
 * 覆盖：任务详情页放行 → 第 2 次尝试 → 第 3 次尝试 → 复盘中 → 总指挥会话出现上报通知 → 总指挥真实回复。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/task-retry.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const TASK_ID = 'task_pw_retry'

/** 每轮都造一个干净的任务和一把占住 src/ 的锁，测试可重复跑。 */
function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-retry.py`, action],
    { stdio: 'pipe' },
  )
}

/** 刷新详情页并读状态面板文本：重试是后台定时跑的，只能靠轮询页面看。 */
async function facts(page: import('@playwright/test').Page): Promise<string> {
  await page.reload()
  return page.locator('.task-facts').innerText()
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('失败自动重试两次后上报派单人，总指挥接手', async ({ page }) => {
  test.setTimeout(300_000)
  await page.goto(`/projects/demo-app/tasks/${TASK_ID}`)
  await expect(page.getByText('任务详情')).toBeVisible({ timeout: 15000 })

  // 派单人必须看得见：这条任务由总指挥派出，失败时通知要回到它那里。
  await expect(page.locator('.task-facts')).toContainText('总指挥')

  await page.getByRole('button', { name: '手动放行' }).click()

  // 第一次失败 → 回到已指派并排期重试，页面能看到尝试次数加一。
  await expect.poll(() => facts(page), { timeout: 90_000, intervals: [2000] })
    .toContain('第 2 次')

  // 第二次重试也失败 → 第 3 次尝试；额度用尽后进复盘。
  await expect.poll(() => facts(page), { timeout: 90_000, intervals: [2000] })
    .toContain('第 3 次')
  await expect.poll(() => facts(page), { timeout: 90_000, intervals: [2000] })
    .toContain('复盘中')

  // 派单人（总指挥）对话里收到上报，且带着自动重试的次数。
  await page.goto('/projects/demo-app')
  const notice = page.locator('.msg-system').filter({ hasText: '已自动重试 2 次仍失败' })
  await expect(notice).toBeVisible({ timeout: 60000 })

  // 总指挥真的被叫起来接手：紧跟这条通知之后的助手回复必须落地。
  const reply = notice.locator('+ .msg-assistant:not(.msg-live)')
  await expect(reply).toBeVisible({ timeout: 180000 })
  await expect(reply.locator('.msg-text')).not.toHaveText('', { timeout: 30000 })
})
