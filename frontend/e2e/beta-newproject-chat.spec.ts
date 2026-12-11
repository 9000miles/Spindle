/**
 * 第 1 轮体验官探针：新建项目 + 对话页（只覆盖这两个页面）。
 *
 * 运行（沙盒）：
 *   $env:SPINDLE_E2E_BASE_URL='http://127.0.0.1:5174'
 *   node node_modules/@playwright/test/cli.js test e2e/beta-newproject-chat.spec.ts
 *
 * 用例顺序依赖：用例 1 通过 UI 建项目并把项目 ID 传给后续用例；
 * 用例 2/3 若拿不到项目 ID 会标记跳过。
 * 证据（截图）落在 <sandbox>/workspace/evidence/beta1-*.png。
 */
import { test, expect, type Page } from '@playwright/test'
import path from 'node:path'

const EVIDENCE = path.join(process.env.TEMP!, 'spindle-beta-user', 'workspace', 'evidence')

// 允许只跑用例 2/3 时通过环境变量指定已建项目，避免重复 bootstrap
let projectId = process.env.SPINDLE_BETA_PROJECT ?? ''
const issues: string[] = []

async function shot(page: Page, name: string): Promise<void> {
  await page.screenshot({ path: path.join(EVIDENCE, `beta1-${name}.png`), fullPage: true })
}

/** 收集页面异常与失败请求，用例结束打印，报告里引用。 */
function watch(page: Page, tag: string): void {
  page.on('pageerror', (error) => issues.push(`[${tag}] pageerror: ${error.message}`))
  page.on('console', (message) => {
    if (message.type() === 'error') issues.push(`[${tag}] console.error: ${message.text()}`)
  })
  page.on('requestfailed', (request) => {
    issues.push(
      `[${tag}] requestfailed: ${request.method()} ${request.url()} :: ${request.failure()?.errorText}`,
    )
  })
}

test.describe.configure({ mode: 'serial' })

test('1. 第一次用：首页新建项目 → 进入对话 → 发第一句话 → 刷新后仍在跑', async ({ browser }) => {
  test.setTimeout(420_000)
  const context = await browser.newContext()
  const page = await context.newPage()
  watch(page, 'create')

  const name = `首轮体验项目-${Date.now().toString(36)}`
  const firstMessage = '你好，这是我第一次用 Spindle。这个项目现在还是空的，请先看看它，再帮我设计一套合适的角色组织。'

  await page.goto('/')
  await expect(page.getByRole('heading', { name: '全部项目' })).toBeVisible()
  await shot(page, '01-home-empty')

  await page.getByRole('button', { name: '＋ 添加项目' }).click()
  const dialog = page.getByRole('dialog', { name: '添加项目' })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('textbox', { name: '目录路径' })).toBeVisible()
  // 等目录列表请求回来（失败时会出 ErrorNote）
  await page.waitForTimeout(2000)
  const dirError = (await dialog.locator('.note-bad').allTextContents()).join(' | ')
  const dirEntries = await dialog.locator('.add-dir').count()
  await shot(page, '02-add-project-dialog')
  console.log(`[create] 初始目录列表：${dirEntries} 项；错误：${dirError || '无'}`)

  await dialog.getByRole('textbox', { name: '新项目名称' }).fill(name)
  await dialog.getByRole('button', { name: '新建', exact: true }).click()
  await expect(dialog).toBeHidden({ timeout: 20_000 })

  const card = page.locator('.card', { hasText: name })
  await expect(card).toBeVisible({ timeout: 20_000 })
  const urlAfterCreate = page.url()
  const cardText = (await card.innerText()).replace(/\s+/g, ' ')
  await shot(page, '03-created-card')
  console.log(`[create] 新建后 URL：${urlAfterCreate}；卡片：${cardText}`)

  await card.click()
  await expect(page).toHaveURL(/\/projects\/[^/]+/, { timeout: 15_000 })
  projectId = page.url().split('/projects/')[1].split(/[/?#]/)[0]
  console.log(`[create] 项目 ID：${projectId}`)

  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 20_000 })
  const blank = (await page.locator('.chat-blank').innerText().catch(() => '')).replace(/\s+/g, ' ')
  const head = (await page.locator('.workbench-head').innerText().catch(() => '')).replace(/\s+/g, ' ')
  const modelBtn = page.getByRole('button', { name: '选择模型' })
  const modelLabel = (await modelBtn.innerText().catch(() => '')).trim()
  console.log(`[chat] 空状态：${blank}`)
  console.log(`[chat] 顶栏：${head}`)
  console.log(`[chat] 模型按钮：${modelLabel}`)
  await shot(page, '04-chat-new-project')

  await composer.fill(firstMessage)
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(page.locator('.msg-user').filter({ hasText: '第一次用 Spindle' })).toBeVisible({
    timeout: 15_000,
  })
  await page.waitForTimeout(1200)
  await shot(page, '05-chat-running')
  const runStateBefore = (await page.locator('.run-state').allInnerTexts()).join(' / ')
  console.log(`[chat] 发送后状态：${runStateBefore}`)

  // 刷新：模拟「等的时候手滑刷新」，看运行态与消息是否还在、回复最终能否回来
  await page.reload()
  await expect(page.getByRole('textbox', { name: '发消息' })).toBeVisible({ timeout: 20_000 })
  // 历史异步加载：等第一条用户消息真正出现再统计，避免「载入中」时读到 0
  await expect(page.locator('.msg-user').first()).toBeVisible({ timeout: 20_000 })
  const userAfterReload = await page.locator('.msg-user').count()
  const runStateAfter = (await page.locator('.run-state').allInnerTexts()).join(' / ')
  await shot(page, '06-chat-after-reload')
  console.log(`[chat] 刷新后：用户消息 ${userAfterReload} 条；状态 ${runStateAfter}`)

  // 等本轮结束：正常回复或失败提示（真实模型，给足时间）
  const outcome = page.locator('.msg-assistant, .note-bad').first()
  await expect(outcome).toBeVisible({ timeout: 300_000 })
  await expect(page.locator('.run-state', { hasText: '运行中' })).toHaveCount(0, {
    timeout: 300_000,
  })
  const reply = (await page.locator('.msg-assistant').last().innerText().catch(() => '')).trim()
  const proposalLink = page.locator('.msg-proposal a')
  const proposalHref = (await proposalLink.getAttribute('href').catch(() => null)) ?? ''
  const errorNote = (await page.locator('.note-bad').allTextContents()).join(' | ')
  await shot(page, '07-chat-first-reply')
  console.log(`[chat] 首轮回复（截断）：${reply.slice(0, 200)}`)
  console.log(`[chat] 提案链接：${proposalHref || '无'}；错误：${errorNote || '无'}`)

  expect(reply.length, '第一轮对话应当有回复（或失败提示）').toBeGreaterThan(0)
  await context.close()
})

test('2. 对话输入边界：纯空格、超长表情、@ 不存在的角色', async ({ browser }) => {
  test.setTimeout(120_000)
  test.skip(!projectId, '依赖用例 1 建出的项目')
  const context = await browser.newContext()
  const page = await context.newPage()
  watch(page, 'input')

  await page.goto(`/projects/${projectId}`)
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 20_000 })
  // 历史消息异步加载：等「载入中…」消失后再统计，避免把旧消息算成本次操作产生的
  await expect(page.locator('.stream .empty', { hasText: '载入中…' })).toHaveCount(0, {
    timeout: 20_000,
  })
  const sendBtn = page.getByRole('button', { name: '发送', exact: true })
  const userCount = await page.locator('.msg-user').count()

  // 纯空格
  await composer.fill('   ')
  const spaceDisabled = await sendBtn.isDisabled()
  await composer.press('Enter')
  await page.waitForTimeout(1000)
  const userCountAfterSpace = await page.locator('.msg-user').count()
  console.log(
    `[input] 纯空格：发送按钮 disabled=${spaceDisabled}；回车后用户消息 ${userCount} → ${userCountAfterSpace}`,
  )
  await shot(page, '08-input-spaces')

  // 超长 + 表情 + 换行（只填不发，避免无意义模型调用）
  const longText = ('这是一段很长的测试文本😀🙂🎉\n'.repeat(60) + '尾部').repeat(2)
  await composer.fill(longText)
  const filled = await composer.inputValue()
  await shot(page, '09-input-long-emoji')
  console.log(`[input] 超长表情输入：填写 ${longText.length} 字，实际 ${filled.length} 字`)
  await composer.fill('')

  // @ 不存在的角色
  await page.getByRole('button', { name: '选择角色开群聊' }).click()
  const popup = page.getByRole('listbox', { name: '选择群聊角色' })
  const popupVisible = await popup.isVisible()
  console.log(`[input] 点 @ 按钮后弹层可见：${popupVisible}`)
  await composer.fill('@根本不存在的角色zzz')
  await page.waitForTimeout(500)
  const popupAfterType = await popup.isVisible()
  const options = popupAfterType ? await popup.getByRole('option').count() : -1
  const popupText = popupAfterType ? (await popup.innerText()).replace(/\s+/g, ' ').slice(0, 160) : ''
  console.log(`[input] 输入 @不存在角色：弹层可见=${popupAfterType}，候选 ${options} 个，文案：${popupText}`)
  await shot(page, '10-mention-unknown-role')

  // Esc 收起后不应误发任何消息
  await composer.press('Escape')
  await page.waitForTimeout(400)
  const popupClosed = !(await popup.isVisible())
  const userCountEnd = await page.locator('.msg-user').count()
  console.log(`[input] Esc 后弹层收起=${popupClosed}；用户消息仍为 ${userCountEnd}`)
  expect(userCountEnd, '输入阶段不应产生任何消息').toBe(userCount)
  await composer.fill('')
  await context.close()
})

test('3. 断网发送 → 报错是否说人话 / 草稿是否还在；恢复后再发', async ({ browser }) => {
  test.setTimeout(300_000)
  test.skip(!projectId, '依赖用例 1 建出的项目')
  const context = await browser.newContext()
  const page = await context.newPage()
  watch(page, 'offline')

  await page.goto(`/projects/${projectId}`)
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 20_000 })
  const sendBtn = page.getByRole('button', { name: '发送', exact: true })

  // 断网后发送
  await context.setOffline(true)
  const offlineText = '断网时发的消息'
  await composer.fill(offlineText)
  await sendBtn.click()
  const alert = page.getByRole('alert')
  await expect(alert).toBeVisible({ timeout: 15_000 })
  const alertText = (await alert.innerText()).replace(/\s+/g, ' ')
  const draftKept = await composer.inputValue()
  console.log(`[offline] 报错文案：${alertText}`)
  console.log(`[offline] 草稿是否保留：${draftKept === offlineText}（${JSON.stringify(draftKept)}）`)
  await shot(page, '11-offline-error')

  // 恢复网络后重发；连按两次回车只应产生一条消息
  await context.setOffline(false)
  await composer.fill('恢复网络后发的消息')
  await composer.press('Enter')
  await composer.press('Enter')
  await page.waitForTimeout(1500)
  const duplicates = await page.locator('.msg-user', { hasText: '恢复网络后发的消息' }).count()
  const alertsAfter = await page.locator('.note-bad').count()
  console.log(`[offline] 恢复后重发：同文用户消息 ${duplicates} 条；报错块剩余 ${alertsAfter}`)
  await shot(page, '12-recovered-send')

  await expect(page.locator('.msg-assistant').last()).toBeVisible({ timeout: 240_000 })
  await expect(page.locator('.run-state', { hasText: '运行中' })).toHaveCount(0, {
    timeout: 240_000,
  })
  const reply = (await page.locator('.msg-assistant').last().innerText().catch(() => '')).trim()
  console.log(`[offline] 恢复后回复（截断）：${reply.slice(0, 160)}`)
  await shot(page, '13-recovered-reply')
  expect(duplicates, '连按两次回车不应重复发送').toBe(1)
  await context.close()
})

test.afterAll(() => {
  console.log(`\n[issues] 本轮页面异常/失败请求 ${issues.length} 条`)
  for (const issue of issues) console.log(`  - ${issue}`)
})
