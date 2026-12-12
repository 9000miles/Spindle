/**
 * 「生成复盘草案卡在生成中」回归 E2E（GitHub Issue #12）：
 * 后端草案是一次同步模型调用，慢起来前端不能一直停在「生成中…」。
 * 主链：任务列表 → 点进 supervising 任务详情 → 拦截草案请求让它挂着 →
 * 快进前端超时定时器 → 断言按钮从「生成中…」恢复、显示人话超时提示 →
 * 取消拦截后重走，确认恢复可用、草案表单出现。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/draft-timeout.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const TID = 'task_pw_draft_timeout'

function runSeed(action: 'seed' | 'clean') {
  execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-draft-timeout.py`, action],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('草案请求超时后按钮恢复并显示人话，恢复后可重试', async ({ page }) => {
  test.setTimeout(120_000)

  await page.goto('/projects/demo-app/tasks')
  const title = page.getByText('草案超时验证', { exact: true })
  await expect(title).toBeVisible({ timeout: 15000 })
  await title.click()
  await expect(page).toHaveURL(new RegExp(`/projects/demo-app/tasks/${TID}$`))
  const draftButton = page.getByRole('button', { name: '生成复盘草案' })
  await expect(draftButton).toBeVisible({ timeout: 15000 })

  // 1) 安装假时钟（必须在点击前，才能接管按钮点击时创建的超时 timer），
  //    并让草案请求永远挂着（不 resolve、不 reject），模拟后端模型卡住。
  await page.clock.install()
  await page.route(`**/api/projects/demo-app/tasks/${TID}/supervision/draft`, () => {
    // 故意不 fulfill，请求保持 pending。
  })
  await draftButton.click()
  await expect(page.getByRole('button', { name: '生成中…' })).toBeVisible({ timeout: 10000 })

  // 2) 快进前端 35 秒超时定时器，AbortController 触发，按钮必须恢复。
  await page.clock.fastForward(36_000)
  await expect(page.getByRole('button', { name: '生成复盘草案' })).toBeVisible({ timeout: 10000 })
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('请求超时，请稍后重试', { timeout: 10000 })
  await expect(alert).not.toContainText('AbortError')

  // 3) 取消拦截、恢复真实接口（这里用 mock 直接给草案，避免依赖真实模型），
  //    重走一次确认按钮可恢复可用、草案表单正常出现。
  await page.unroute(`**/api/projects/demo-app/tasks/${TID}/supervision/draft`)
  await page.route(`**/api/projects/demo-app/tasks/${TID}/supervision/draft`, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        draft: {
          task_definition: '清楚', assignment: '合适', support: '到位',
          organization: '无需调整', conclusion: '重试成功', decision: 'rework',
        },
      }),
    }),
  )
  await draftButton.click()
  await expect(page.getByText('复盘结论（必填）')).toBeVisible({ timeout: 15000 })
  await expect(alert).toHaveCount(0, { timeout: 10000 })
})
