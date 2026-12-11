/**
 * issue #10：一轮多份提案时，聊天气泡要逐个给「查看变更」入口，不能只挂最后一份。
 * 前置：后端 8765、前端 5173 在跑。运行：
 *   pnpm exec playwright test e2e/multi-proposal-chat.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const UV = String.raw`C:\Users\Administrator\.local\bin\uv.exe`
const SEED = String.raw`G:\Spindle\frontend\e2e\seed-multi-proposal-chat.py`
const IDS = ['prop_pw_multi_1', 'prop_pw_multi_2', 'prop_pw_multi_3', 'prop_pw_multi_4']

function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    UV,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python', SEED, action],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('多份提案逐个显示入口并标份数', async ({ page }) => {
  await page.goto('/projects/demo-app')

  const block = page.locator('.msg-proposal-multi')
  await expect(block).toBeVisible({ timeout: 10000 })
  await expect(block).toContainText('本轮共 4 份提案')
  // 四份提案各有一个「查看变更」链接，不能只留最后一个。
  const links = block.locator('a')
  await expect(links).toHaveCount(4)
  for (const id of IDS) {
    await expect(block.getByText(`${id} · 查看变更 →`)).toBeVisible()
  }
  // 每个链接都指向对应提案详情。
  for (const id of IDS) {
    await expect(block.locator(`a[href="/projects/demo-app/proposals/${id}"]`)).toHaveCount(1)
  }
})
