/**
 * Issue #5：项目卡片框架状态与就绪标签文案拼接，应改为一句可读的口语化中文。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/project-card-status.spec.ts
 */
import { test, expect } from '@playwright/test'

test('项目卡片用一句完整中文显示框架状态，不再拼接重复文案', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '全部项目', exact: true })).toBeVisible({
    timeout: 15000,
  })

  // 已有组织的项目：显示一句「组织已就绪」，不再有 StatusDot 字形「已就绪」+「组织已就绪」的重复拼接。
  const demo = page.locator('.card').filter({ has: page.getByRole('heading', { name: 'Demo App' }) })
  await expect(demo).toBeVisible()
  await expect(demo.locator('.card-foot')).toContainText('组织已就绪')
  await expect(demo.locator('.card-foot')).not.toContainText('已就绪组织已就绪')

  // 新建的空项目：显示「尚未设计组织」，不再是「未初始化尚未设计组织」这种糊在一起的状态。
  const empty = page.locator('.card').filter({ has: page.getByRole('heading', { name: '交互验证项目' }) })
  await expect(empty).toBeVisible()
  await expect(empty.locator('.card-foot')).toContainText('尚未设计组织')
  await expect(empty.locator('.card-foot')).not.toContainText('未初始化')
})
