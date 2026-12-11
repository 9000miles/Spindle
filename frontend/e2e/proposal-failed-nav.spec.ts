/**
 * issue #8：提案应用失败后，详情页不能把人导向不可用的组织页，要给出明确说明。
 * 前置：后端 8765、前端 5173 在跑。运行：
 *   pnpm exec playwright test e2e/proposal-failed-nav.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const UV = String.raw`C:\Users\Administrator\.local\bin\uv.exe`
const SEED = String.raw`G:\Spindle\frontend\e2e\seed-proposal-failed.py`

function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    UV,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python', SEED, action],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('应用失败页：有说明文案、返回提案列表，没有去组织页', async ({ page }) => {
  await page.goto('/projects/demo-app/proposals/prop_pw_failed')

  // 失败说明与返回出口都在，且没有误导性的「去组织页」。
  await expect(
    page.getByText('应用失败，框架仍未生效。请返回提案列表重新生成并确认。', { exact: true }),
  ).toBeVisible({ timeout: 10000 })
  await expect(page.getByRole('button', { name: '去组织页' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '返回提案列表' })).toBeVisible()

  await page.getByRole('button', { name: '返回提案列表' }).click()
  await expect(page).toHaveURL(/\/projects\/demo-app\/proposals$/)
})
