/**
 * 依赖声明与屏障的页面验收：基于 demo-app 造一对上下游任务。
 * 验证下游详情页展示「前置依赖」链接、可点跳上游。
 * 屏障放行逻辑由后端 test_supervision.py::test_dependency_release_ready_starts_downstream 端到端覆盖，
 * 这里不再断言真实起跑（模型/写锁等外部环境会干扰，且非本页面功能职责）。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/dependency.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const UP = 'pw_dep_upstream'
const DOWN = 'pw_dep_downstream'

function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-deps.py`, action],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('下游展示前置依赖链接、点击跳上游', async ({ page }) => {
  await page.goto(`/projects/demo-app/tasks/${DOWN}`)
  await expect(page.getByRole('heading', { name: '依赖验收：下游任务' })).toBeVisible({ timeout: 15000 })

  // 前置依赖一栏展示上游任务 id 的链接。
  const depLink = page.getByRole('link', { name: UP, exact: true })
  await expect(depLink).toBeVisible({ timeout: 10000 })
  await expect(page.getByText('前置依赖', { exact: true })).toBeVisible()

  // 点链接跳到上游任务详情，标题变成上游。
  await depLink.click()
  await expect(page).toHaveURL(new RegExp(`/projects/demo-app/tasks/${UP}$`))
  await expect(page.getByRole('heading', { name: '依赖验收：上游任务' })).toBeVisible({ timeout: 10000 })
})
