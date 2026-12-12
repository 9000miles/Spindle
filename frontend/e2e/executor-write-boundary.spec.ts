/**
 * Issue #13：总指挥生成的框架必须给执行角色声明业务写路径，否则执行角色
 * 没有可用落盘目录，简单写文件任务也会在反复探索后撞递归上限。
 *
 * 真实页面主链：新建空项目 → 组织页生成组织提案（真模型驱动 bootstrap）
 * → 提案详情确认是完整框架 → 批准应用 → 读取落盘的 role.yaml，
 * 断言至少一个 executor 角色的 boundaries.write 含业务路径（非自身 MEMORY.md）
 * → 组织页就绪。
 *
 * 根因在 commander.py 的框架设计提示词与 schema 说明：旧版写死「只能写 MEMORY.md」，
 * 导致执行角色无业务写边界。executor.py 的落盘指引措辞由单测覆盖。
 *
 * 前置：后端 8765、前端 5173 在跑；运行：
 *   pnpm exec playwright test e2e/executor-write-boundary.spec.ts
 */
import { test, expect } from '@playwright/test'
import { readFileSync, writeFileSync, rmSync, readdirSync, existsSync } from 'node:fs'

const WORKSPACE = String.raw`G:\Spindle\workspace`
const REGISTRY = String.raw`G:\Spindle\workspace\projects.yaml`
const NAME = `e2e-write-boundary-${Date.now()}`

let createdId: string | null = null

test.afterAll(() => {
  if (!createdId) return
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

/** 读取落盘的框架文件，确认至少一个角色带业务写路径。 */
function assertExecutorHasBusinessWritePath(projectId: string) {
  const rolesDir = `${WORKSPACE}\\projects\\${projectId}\\.spindle\\roles`
  const roleFiles = readdirSync(rolesDir, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => `${rolesDir}\\${entry.name}\\role.yaml`)
    .filter((file) => existsSync(file))
  expect(roleFiles.length, '框架应生成角色定义').toBeGreaterThan(0)

  // 兼容行内数组 write: [a, b] 与多行 - a 两种写法，不依赖 type 字段。
  const clean = (v: string) => v.trim().replace(/^["']|["']$/g, '')
  const businessPath = roleFiles.some((file) => {
    const lines = readFileSync(file, 'utf-8').split(/\r?\n/)
    const idx = lines.findIndex((l) => /^\s*write:\s*/.test(l))
    if (idx < 0) return false
    const inline = lines[idx].replace(/^\s*write:\s*/, '')
    const values = inline.startsWith('[')
      ? inline.replace(/^\[|\]$/g, '').split(',').map(clean)
      : lines.slice(idx + 1).filter((l) => /^\s+-\s+/.test(l)).map((l) => clean(l.replace(/^\s+-\s+/, '')))
    return values.some((v) => v.length > 0 && !v.startsWith('.spindle') && !v.startsWith('/') && v !== '..')
  })
  expect(businessPath, '框架应为执行角色声明业务写路径，而不只是自身 MEMORY.md').toBe(true)
}

test('生成的框架给执行角色带业务写路径，批准后可落盘', async ({ page }) => {
  test.setTimeout(240_000)

  // 1) 新建空项目。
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

  // 2) 组织页生成完整框架提案。
  await page.goto(`/projects/${NAME}/organization`)
  await expect(page.getByText('这个项目还没有组织。')).toBeVisible({ timeout: 15000 })
  await page.getByRole('button', { name: '生成组织提案' }).click()
  await expect(page.getByText('提案已生成，去提案页审阅。')).toBeVisible({ timeout: 180_000 })

  // 3) 提案详情确认完整框架。
  await page.getByRole('link', { name: '提案' }).click()
  await expect(page).toHaveURL(new RegExp(`/projects/${NAME}/proposals$`))
  const row = page.locator('.prop-row').first()
  await expect(row).toBeVisible({ timeout: 15000 })
  await row.click()
  const diff = await page.locator('.diff').innerText()
  expect(diff).toContain('.spindle/project.yaml')
  expect(diff).toContain('.spindle/organization.yaml')
  expect(diff).toMatch(/\.spindle\/roles\//)

  // 4) 批准应用后，读取真实落盘的 role.yaml 验证执行角色有业务写路径。
  await page.getByRole('button', { name: '批准并应用' }).click()
  await expect(page.locator('.status-applied')).toBeVisible({ timeout: 15000 })
  assertExecutorHasBusinessWritePath(NAME)

  // 5) 组织页就绪。
  await page.goto(`/projects/${NAME}/organization`)
  await expect(page.locator('.node-card').first()).toBeVisible({ timeout: 15000 })
  await expect(page.getByRole('button', { name: '生成组织提案' })).toHaveCount(0)
})
