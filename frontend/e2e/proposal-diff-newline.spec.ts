/**
 * Issue #17：提案 diff 对末尾无换行的行补 `\ No newline at end of file` 标记。
 * 真实链路：调真实 API 建一条末尾无换行的完整框架提案 → 后端 render_diff 现场生成 diff
 * → 真实页面打开提案详情，断言标记存在且行与文件头不粘连。
 * 前置：后端 8765（新代码）、前端 5173 在跑；运行：
 *   pnpm exec playwright test e2e/proposal-diff-newline.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

function clean() {
  execFileSync(
    String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-diff-newline.py`],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => clean())
test.afterAll(() => clean())

test('无换行末行补标准标记，且不与下一文件头粘连', async ({ page, request }) => {
  // 三个末尾均无换行的框架文件；project.yaml 末行内容与现有不同，确保产生 + 行。
  const files = [
    { path: '.spindle/project.yaml', content: 'spindle_version: 1\nid: demo\nmodel: inherit\nname: E2E diff 巡检' },
    { path: '.spindle/organization.yaml', content: 'version: 1\nroot: commander\nroles:\n  - id: commander\n    reports_to: null\n    title: 总指挥\n  - id: lead\n    reports_to: commander\n    title: 组长\n  - id: dev\n    reports_to: lead\n    title: 开发\n  - id: qa\n    reports_to: lead\n    title: 测试' },
    { path: '.spindle/roles/commander/role.yaml', content: 'id: commander\nname: 总指挥\ntype: commander\nboundaries:\n  read: ["**"]\n  write: [".spindle/roles/commander/MEMORY.md"]' },
  ]
  const resp = await request.post('/api/projects/demo-app/proposals', {
    data: { type: 'framework_create', files, reason: 'E2E-diff-newline-marker 巡检' },
  })
  const body = await resp.text()
  expect(resp.ok(), `创建提案失败: ${body}`).toBeTruthy()
  const { id } = JSON.parse(body)

  await page.goto(`/projects/demo-app/proposals/${id}`)
  const diff = await page.locator('.diff').innerText()
  // 三个文件的无换行末行各补一个标准标记。
  expect(diff.match(/\\ No newline at end of file/g)?.length).toBe(3)
  // 不得粘连：任何 + 行内容后直接跟下一个文件头（无换行分隔）。
  expect(diff).not.toMatch(/\+[^\n]+--- /)
})
