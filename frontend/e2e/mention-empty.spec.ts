/**
 * @ 选角色空状态（GitHub Issue #3）：
 * 还没角色的项目点 @ 不能再是死按钮/空白弹层，要说清楚为什么、下一步怎么做；
 * 有角色的项目点 @ 仍照常弹成员列表，不回归。
 *
 * 路径：空项目对话页 → 点 @ 看空态文案、输入 @ 键同样触发 → 点外收起；
 * 再进 demo-app（有角色）点 @ 确认原成员列表仍在。
 *
 * 前置：后端 8765、前端 dev server 在跑。运行：
 *   pnpm exec playwright test e2e/mention-empty.spec.ts
 */
import { test, expect } from '@playwright/test'

const EMPTY_HINT = '这个项目还没有角色'

test('无角色项目点 @ 给出空状态说明，有角色项目仍弹成员列表', async ({ page }) => {
  test.setTimeout(60_000)

  // --- 主链 1：空项目（project-298805e3 没有 .spindle 组织）---
  await page.goto('/projects/project-298805e3')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 20000 })

  const pop = page.getByRole('listbox', { name: '选择群聊角色' })
  await expect(pop).toBeHidden()

  // 1) 点 @ 按钮：必须弹出弹层并显示人话空态，而不是什么都不发生
  await page.getByRole('button', { name: '选择角色开群聊' }).click()
  await expect(pop).toBeVisible()
  await expect(pop.getByText(EMPTY_HINT)).toBeVisible()
  await expect(pop.getByRole('option')).toHaveCount(0)

  // 2) 点弹层外收起
  await page.locator('.workbench-head').click()
  await expect(pop).toBeHidden()

  // 3) 输入框里打 @ 键：同样弹空态（覆盖"输入 @ 没反应"那条复现路径）
  await composer.click()
  await composer.fill('@')
  await expect(pop).toBeVisible()
  await expect(pop.getByText(EMPTY_HINT)).toBeVisible()

  // --- 主链 2：有角色项目（demo-app 有 lead/dev/qa）回归原列表 ---
  await page.goto('/projects/demo-app')
  await expect(composer).toBeVisible({ timeout: 20000 })
  await page.getByRole('button', { name: '选择角色开群聊' }).click()
  await expect(pop).toBeVisible()
  await expect(pop.getByRole('option').first()).toBeVisible()
  await expect(pop.getByText(EMPTY_HINT)).toHaveCount(0)
  await composer.fill('')
})
