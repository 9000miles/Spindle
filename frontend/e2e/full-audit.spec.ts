/**
 * 全页面系统性巡检（回归用例）：真实 Chrome 走遍所有路由与关键交互，
 * 全程监听 JS 异常、console error 与 HTTP >= 400，任何页面元素出错都让用例失败。
 *
 * 覆盖：首页（卡片/搜索/排序/添加弹窗）→ 对话页（@ 弹层/发消息/侧栏三 tab/群聊跳转）
 *   → 组织页 → 角色页 → 任务页 → 任务详情 → 经验审核 → 提案列表/详情
 *   → 项目设置 → 全局设置 → 打开目录页。
 *
 * 前置：后端 8765、前端 5173 在跑。
 * 运行：pnpm exec playwright test e2e/full-audit.spec.ts
 */
import { test, expect, type Page } from '@playwright/test'

/** 收集页面级错误；favicon 404 与导航中断（ERR_ABORTED）属无害噪声，过滤掉。 */
function watchErrors(page: Page): string[] {
  const errors: string[] = []
  const benign = (text: string) =>
    text.includes('favicon.ico') || text.includes('ERR_ABORTED')
  page.on('console', (m) => {
    // favicon 404 的文本不含 URL，需连 location().url 一起判断。
    const text = `${m.text()} ${m.location().url ?? ''}`
    if (m.type() === 'error' && !benign(text)) errors.push(`CONSOLE: ${text}`)
  })
  page.on('pageerror', (e) => errors.push(`PAGEERROR: ${e.message}`))
  page.on('response', (r) => {
    if (r.status() >= 400 && !benign(r.url())) {
      errors.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`)
    }
  })
  return errors
}

test('全页面巡检：所有路由与交互无报错', async ({ page }) => {
  test.setTimeout(240_000)
  const errors = watchErrors(page)

  // 1. 首页：项目卡片、搜索、排序、添加项目弹窗
  await page.goto('/')
  await expect(page.getByText('Demo App', { exact: true }).first()).toBeVisible()
  await page.getByRole('textbox', { name: '搜索项目' }).fill('demo')
  await page.getByRole('textbox', { name: '搜索项目' }).fill('')
  await page.getByRole('combobox', { name: '排序方式' }).selectOption('name')
  await page.getByRole('combobox', { name: '排序方式' }).selectOption('activity')
  await page.getByRole('button', { name: '＋ 添加项目' }).click()
  await expect(page.getByRole('dialog', { name: '添加项目' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: '添加项目' })).toHaveCount(0)

  // 2. 对话页：@ 弹层、发消息、侧栏三 tab、群聊跳转
  await page.goto('/projects/demo-app')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible()
  // @ 选角色弹层：必须完整可见且可操作（曾因缺定位上下文被顶出屏幕）
  await page.getByRole('button', { name: '选择角色开群聊' }).click()
  await expect(page.getByRole('listbox', { name: '选择群聊角色' })).toBeVisible()
  await page.getByRole('button', { name: '取消' }).click()
  await expect(page.getByRole('listbox', { name: '选择群聊角色' })).toHaveCount(0)

  // 核心：给总指挥发消息，等真实回复
  await composer.fill('巡检：一句话说明你负责什么')
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(page.getByText('巡检：一句话说明你负责什么', { exact: true }).first()).toBeVisible()
  await expect(page.getByText('空闲', { exact: true })).toBeVisible({ timeout: 150000 })

  // 侧栏：展开 → 任务筛选 → 组织 → 群聊对话块跳转
  await page.getByRole('button', { name: '展开右侧面板' }).click()
  await expect(page.getByRole('tab', { name: '任务' })).toBeVisible()
  await page.getByRole('tab', { name: '任务' }).click()
  await page.getByRole('button', { name: '已提交' }).click()
  await page.getByRole('button', { name: '全部' }).click()
  await page.getByRole('tab', { name: '组织' }).click()
  await expect(page.getByRole('button', { name: /折叠下级|展开下级/ }).first()).toBeVisible()
  await page.getByRole('tab', { name: '对话' }).click()
  const groupBlock = page.getByRole('button', { name: /进入.*对话/ }).first()
  if (await groupBlock.count()) {
    await groupBlock.click()
    await expect(page.getByRole('textbox', { name: '发消息' })).toBeVisible()
  }

  // 3~8. 其余所有页面
  await page.goto('/projects/demo-app/organization')
  await expect(page.getByText('开发', { exact: true })).toBeVisible()
  await page.goto('/projects/demo-app/roles/lead')
  await expect(page.getByText('定义', { exact: true })).toBeVisible()
  await expect(page.getByText('记忆', { exact: true })).toBeVisible()
  await page.goto('/projects/demo-app/tasks')
  await expect(page.getByText('编写 README 文档').first()).toBeVisible()
  await page.goto('/projects/demo-app/tasks/task_3218cce0d68f')
  await expect(page.getByText('验收标准', { exact: true })).toBeVisible()
  await page.goto('/projects/demo-app/lessons')
  await page.goto('/projects/demo-app/proposals')
  await expect(page.getByText('示例提案').first()).toBeVisible()
  await page.goto('/projects/demo-app/proposals/prop_cd4392ba1f722ff7')
  await expect(page.getByText('变更内容', { exact: true })).toBeVisible()
  await page.goto('/projects/demo-app/settings')
  await expect(page.getByText('模型覆盖', { exact: true })).toBeVisible()
  await page.goto('/settings')
  await expect(page.getByText('默认模型', { exact: true })).toBeVisible()
  await page.goto('/open')
  await expect(page.getByText('打开已有目录', { exact: true })).toBeVisible()

  // 全程无页面级错误
  expect(errors, `页面报错：\n${errors.join('\n')}`).toEqual([])
})
