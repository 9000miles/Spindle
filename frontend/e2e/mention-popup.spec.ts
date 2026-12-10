/**
 * @ 成员列表弹层：点弹层以外区域必须收起（GitHub Issue #2）。
 *
 * 路径：进项目对话页 → 点 @ 弹成员列表 → 点顶栏（弹层外）收起；
 * 再确认 Esc 也能收起，且弹层内点多选、输入框里改筛选词时列表不误关。
 *
 * 前置：后端 8765、前端 dev server 在跑。运行：
 *   pnpm exec playwright test e2e/mention-popup.spec.ts
 */
import { test, expect } from '@playwright/test'

test('@ 成员列表点弹层外区域收起，Esc 同样收起，弹层内操作不误关', async ({ page }) => {
  test.setTimeout(60_000)

  await page.goto('/projects/demo-app')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 20000 })

  const pop = page.getByRole('listbox', { name: '选择群聊角色' })
  await expect(pop).toBeHidden()

  // 1) 点 @ 弹出成员列表
  await page.getByRole('button', { name: '选择角色开群聊' }).click()
  await expect(pop).toBeVisible()
  await expect(pop.getByRole('option').first()).toBeVisible()

  // 2) 点列表外的顶栏区域：必须收起
  await page.locator('.workbench-head').click()
  await expect(pop).toBeHidden()

  // 3) Esc 也要能收起
  await page.getByRole('button', { name: '选择角色开群聊' }).click()
  await expect(pop).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(pop).toBeHidden()

  // 4) 回归保护：输入 @ 弹出、弹层内点多选不关、在输入框改筛选词不关
  await composer.click()
  await composer.fill('@')
  await expect(pop).toBeVisible()
  await pop.getByRole('option').first().click()
  await expect(pop).toBeVisible()
  await expect(pop.getByRole('option', { selected: true }).first()).toBeVisible()
  await composer.pressSequentially('开')
  await expect(pop).toBeVisible()

  // 5) 收尾：点顶栏收起，再清掉输入框里的 @，不留测试痕迹
  await page.locator('.workbench-head').click()
  await expect(pop).toBeHidden()
  await composer.fill('')
})