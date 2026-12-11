/**
 * Issue #7：框架提案入库前必须完整校验（项目清单 + 组织树 + 每个角色定义齐全）。
 * 真实页面主链：新建空项目 → 组织页点「生成组织提案」→ 总指挥一次性提交完整框架
 * → 提案列表出现 pending 提案 → 进详情确认是完整 framework_create → 人批准并应用
 * → 组织页显示角色树、框架状态变 valid。
 *
 * 反面（坏提案被拒）由 API 层单测覆盖（单文件提案 400、不入库），这里不重复。
 * 前置：后端 8765、前端 5173 在跑；运行：
 *   pnpm exec playwright test e2e/framework-proposal-validation.spec.ts
 */
import { test, expect } from '@playwright/test'
import { readFileSync, writeFileSync, rmSync } from 'node:fs'

const WORKSPACE = String.raw`G:\Spindle\workspace`
const REGISTRY = String.raw`G:\Spindle\workspace\projects.yaml`
const NAME = `e2e-framework-${Date.now()}`

let createdId: string | null = null

test.afterAll(() => {
  if (!createdId) return
  // 清理：删项目目录 + 从 projects.yaml 移除该条，避免污染工作区。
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

test('空项目生成完整框架提案 → 审阅 → 批准应用 → 组织就绪', async ({ page }) => {
  test.setTimeout(240_000)

  // 1) 新建空项目，落在对话页。
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '全部项目', exact: true })).toBeVisible({
    timeout: 15000,
  })
  await page.getByRole('button', { name: '＋ 添加项目' }).click()
  const dialog = page.getByRole('dialog', { name: '添加项目' })
  await dialog.getByRole('textbox', { name: '新项目名称' }).fill(NAME)
  await dialog.getByRole('button', { name: '新建', exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`/projects/${NAME}$`), { timeout: 15000 })
  createdId = NAME

  // 2) 进组织页：空框架显示「生成组织提案」入口。
  await page.goto(`/projects/${NAME}/organization`)
  await expect(page.getByText('这个项目还没有组织。')).toBeVisible({ timeout: 15000 })
  const generate = page.getByRole('button', { name: '生成组织提案' })
  await expect(generate).toBeVisible({ timeout: 15000 })

  // 3) 点生成：真实模型跑 bootstrap，一次性提交完整框架。等提案入库提示出现。
  await generate.click()
  await expect(page.getByText('提案已生成，去提案页审阅。')).toBeVisible({ timeout: 180_000 })

  // 4) 去提案列表：出现一条「待审批」提案。
  await page.getByRole('link', { name: '提案' }).click()
  await expect(page).toHaveURL(new RegExp(`/projects/${NAME}/proposals$`))
  const row = page.locator('.prop-row').first()
  await expect(row).toBeVisible({ timeout: 15000 })
  await expect(row.locator('.status-pending')).toBeVisible()

  // 5) 进详情：diff 里确认是完整的框架（含 project.yaml / organization.yaml / role.yaml）。
  await row.click()
  await expect(page.locator('.prop-info')).toBeVisible({ timeout: 15000 })
  const diff = await page.locator('.diff').innerText()
  expect(diff).toContain('.spindle/project.yaml')
  expect(diff).toContain('.spindle/organization.yaml')
  expect(diff).toMatch(/\.spindle\/roles\//)

  // 6) 人批准并应用：框架落盘、组织就绪。
  await page.getByRole('button', { name: '批准并应用' }).click()
  await expect(page.locator('.status-applied')).toBeVisible({ timeout: 15000 })

  // 7) 回组织页：显示角色树，框架校验通过（不再有生成入口）。
  await page.goto(`/projects/${NAME}/organization`)
  await expect(page.locator('.node-card').first()).toBeVisible({ timeout: 15000 })
  await expect(page.getByRole('button', { name: '生成组织提案' })).toHaveCount(0)
})
