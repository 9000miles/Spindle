/**
 * issue #9：提案应用失败的错误按「；」拆开、去重、逐条展示，不再是一长串重复文案。
 * 前置：后端 8765、前端 5173 在跑。运行：
 *   pnpm exec playwright test e2e/proposal-error-dedup.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const UV = String.raw`C:\Users\Administrator\.local\bin\uv.exe`
const SEED = String.raw`G:\Spindle\frontend\e2e\seed-proposal-dedup.py`

function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    UV,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python', SEED, action],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('失败错误去重分行：四条相同错误只显示一条、不挤成一长串', async ({ page }) => {
  await page.goto('/projects/demo-app/proposals/prop_pw_dedup')

  const alert = page.getByRole('alert')
  await expect(alert).toContainText('应用失败，具体问题如下：', { timeout: 10000 })
  // 后端拼接的四条重复文案被拆开、去重后只剩一条列表项。
  const items = alert.locator('li')
  await expect(items).toHaveCount(1)
  await expect(items.first()).toHaveText('缺少 role.yaml')
  // 原始长串（四个「缺少 role.yaml」连在一起）不能出现在页面上。
  await expect(page.getByText('缺少 role.yaml；缺少 role.yaml', { exact: false })).toHaveCount(0)
})
