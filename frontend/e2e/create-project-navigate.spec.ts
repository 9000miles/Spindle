/**
 * Issue #6：新建项目成功后应自动进入新项目对话页，给出明确下一步。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/create-project-navigate.spec.ts
 */
import { test, expect } from '@playwright/test'
import { readFileSync, writeFileSync, rmSync } from 'node:fs'

const WORKSPACE = String.raw`G:\Spindle\workspace`
const REGISTRY = String.raw`G:\Spindle\workspace\projects.yaml`
// ASCII 名字：slug 可预测（make_slug 只小写化），便于精确清理。
const NAME = `e2e-guide-${Date.now()}`

let createdId: string | null = null

test.afterAll(() => {
  if (!createdId) return
  // 测试真创建了项目：删目录 + 从 projects.yaml 移除该条，避免污染工作区。
  rmSync(`${WORKSPACE}\\projects\\${createdId}`, { recursive: true, force: true })
  const lines = readFileSync(REGISTRY, 'utf-8').split(/\r?\n/)
  const kept: string[] = []
  let skip = false
  for (const line of lines) {
    if (/^- id:/.test(line)) skip = line.trim() === `- id: ${createdId}`
    if (!skip) kept.push(line)
  }
  writeFileSync(REGISTRY, kept.join('\n'), 'utf-8')
})

test('新建项目成功后自动进入该项目对话页', async ({ page }) => {
  test.setTimeout(60000)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '全部项目', exact: true })).toBeVisible({
    timeout: 15000,
  })

  await page.getByRole('button', { name: '＋ 添加项目' }).click()
  const dialog = page.getByRole('dialog', { name: '添加项目' })
  await dialog.getByRole('textbox', { name: '新项目名称' }).fill(NAME)
  await dialog.getByRole('button', { name: '新建', exact: true }).click()

  // 关键：不再停在列表页，而是跳到新项目对话页；URL 形如 /projects/e2e-guide-xxx。
  await expect(page).toHaveURL(new RegExp(`/projects/${NAME}$`), { timeout: 15000 })
  createdId = NAME

  // 对话页确实可用：发消息框出现，说明用户落地到能直接开干的地方。
  await expect(page.getByRole('textbox', { name: '发消息' })).toBeVisible({ timeout: 15000 })
  await expect(dialog).toHaveCount(0)
})
