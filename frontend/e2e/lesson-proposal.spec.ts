/**
 * 经验处置提案真实页面 E2E。
 * 主链：首页 → demo-app → 提案列表看到「经验处置」提案 → 点进去逐条改原文/看去向 →
 * 「保存并应用」→ 页面显示已处理 → verify 校验 SQLite 状态、编辑后原文落进 entries、
 * role_memory 真写进 dev/MEMORY.md、discard 那条没写进任何文件。
 * 另含多提案共存：两份 pending 经验处置提案同时在列表显示。
 * seed/verify/clean 用 seed-lesson-proposal.py，带唯一标记，保证可重复。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test lesson-proposal.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

// 复用本机 Chrome（config 亦已全局配置）。
test.use({ channel: 'chrome' })

const SEED = String.raw`G:\Spindle\frontend\e2e\seed-lesson-proposal.py`
const MARKER = 'E2E_LESSON_PROP_20261210'

function runSeed(action: 'seed' | 'verify' | 'clean'): string {
  return execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python', SEED, action],
    { stdio: 'pipe', encoding: 'utf-8' },
  ).trim()
}

test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('经验处置：逐条改文字并落盘，discard 不写文件', async ({ page }) => {
  test.setTimeout(120_000)
  // 真实页面主链：首页 → 项目卡片 → 任务页 →「经验审核」入口 → 提案列表 → 提案详情。
  await page.goto('/')
  await page.getByRole('link', { name: /Demo App/ }).click({ timeout: 15000 })
  await expect(page).toHaveURL(/\/projects\/demo-app$/)

  // 任务页顶部的「经验审核」入口（本次把入口从旧经验审核页改到了这里）。
  await page.goto('/projects/demo-app/tasks')
  await page.getByRole('button', { name: '经验审核' }).click()
  await expect(page).toHaveURL(/\/projects\/demo-app\/proposals$/)

  // 用完整的 reason 精确定位本次提案（另一份 reason 带 _MULTI 后缀，避免误点）。
  const row = page.locator('.prop-row').filter({ hasText: `${MARKER}：经验处置提案逐条改文字并落盘` })
  await expect(row).toBeVisible({ timeout: 15000 })
  await expect(row.getByText('经验处置', { exact: true })).toBeVisible()
  await row.click()
  await expect(page).toHaveURL(/\/proposals\/prop_e2e_lesson_disposal$/)

  // 详情里两条经验、两个去向下拉；修改第一条原文。
  const first = page.getByRole('textbox', { name: '经验 1 原文' })
  await expect(first).toHaveValue(new RegExp(MARKER))
  await expect(page.getByRole('combobox', { name: '经验 1 去向' })).toHaveValue('role_memory')
  await expect(page.getByRole('combobox', { name: '经验 2 去向' })).toHaveValue('discard')
  await first.fill(`${await first.inputValue()} E2E已核对`)

  // 改动后按钮变为「保存并应用」；点击后走 PATCH entries + approve。
  await page.getByRole('button', { name: '保存并应用' }).click()
  await expect(page.getByText('已保存修改并应用', { exact: true })).toBeVisible({ timeout: 20000 })
  // 状态点文案可能带空白，用 contains 而非 exact 断言终态。
  await expect(page.locator('.status').filter({ hasText: '已应用' })).toBeVisible()

  const verify = JSON.parse(runSeed('verify'))
  expect(verify.status).toBe('applied')
  expect(verify.entry_count).toBe(2)
  expect(verify.first_text_edited).toBe(true)
  expect(verify.first_target).toBe('role_memory')
  expect(verify.memory_written).toBe(true)
  expect(verify.discard_absent).toBe(true)
})

test('多提案共存：两份 pending 经验处置提案同时显示', async ({ page }) => {
  test.setTimeout(120_000)
  await page.goto('/projects/demo-app/proposals')

  await expect(page.locator('.prop-row').filter({ hasText: `${MARKER}：经验处置提案逐条改文字并落盘` })).toBeVisible({ timeout: 15000 })
  await expect(page.locator('.prop-row').filter({ hasText: `${MARKER}_MULTI` })).toBeVisible({ timeout: 15000 })
  // 两份提案同时在列表可见（顺序：两个 test 共享 seed，第一份可能已被前一个用例应用）。
  await expect(page.locator('.prop-row').filter({ hasText: '经验处置' })).toHaveCount(2)
})
