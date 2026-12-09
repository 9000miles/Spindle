/**
 * 我的消息定位轨：标记要钉在消息的真实位置上，视口框要跟着滚动走，悬浮单条只出该条的预览。
 * 回归点：①等间距横线表达不了「我在哪」 ②整轨大浮层遮挡对话 ③系统通知消息占位却没锚点。
 * 前置：后端 8765、前端 5173 在跑；运行：pnpm exec playwright test e2e/markrail.spec.ts
 */
import { test, expect, type Page } from '@playwright/test'

const RAIL = '我的消息定位'

async function open(page: Page) {
  await page.goto('/projects/demo-app')
  const rail = page.getByRole('navigation', { name: RAIL })
  await expect(rail).toBeVisible({ timeout: 15000 })
  // 等首次测量完成（标记按真实位置落位后才有 top）。
  await expect(page.locator('.mark').first()).toBeVisible({ timeout: 10000 })
  return rail
}

/** 轨道坐标系：标记与视口框的 top% 都相对它。 */
async function railBox(page: Page) {
  const box = await page.locator('.markrail-track').boundingBox()
  expect(box).not.toBeNull()
  return box!
}

/** 标记只是刻度、不接指针事件，交互统一打在轨道上对应高度（相邻标记可能只差几像素）。 */
async function hoverMark(page: Page, index: number) {
  const track = await railBox(page)
  const top = await page.locator('.mark').nth(index).evaluate((el) => parseFloat((el as HTMLElement).style.top))
  const x = track.x + track.width / 2
  const y = track.y + (top / 100) * track.height
  await page.mouse.move(x, y)
  return { x, y }
}

async function clickMark(page: Page, index: number) {
  const { x, y } = await hoverMark(page, index)
  await page.mouse.click(x, y)
}

test('标记按真实位置分布，不是等间距', async ({ page }) => {
  await open(page)
  const track = await railBox(page)
  const tops = await page.locator('.mark').evaluateAll((els) =>
    els.map((el) => parseFloat((el as HTMLElement).style.top)).sort((a, b) => a - b),
  )
  expect(tops.length).toBeGreaterThan(5)

  // 真实位置由内容长短决定，间距必然有大有小；等间距（如全部 20px）说明又退回列表了。
  const gaps = tops.slice(1).map((top, i) => (top - tops[i]) * track.height)
  const spread = Math.max(...gaps) - Math.min(...gaps)
  expect(spread).toBeGreaterThan(20)
})

test('标记只算我的消息，系统通知不占位', async ({ page }) => {
  await open(page)
  const marks = await page.locator('.mark').count()
  const mine = await page.locator('.msg-user:not(.msg-system)').count()
  // 系统通知渲染成 .msg-system 且没有锚点，不能算进标记。
  expect(marks).toBe(mine)

  // 每个标记都要能落到一条真实存在的消息上（锚点存在，点击不会空转）。
  const ids = await page.locator('.msg-user[id]').evaluateAll((els) => els.map((el) => el.id))
  expect(new Set(ids).size).toBe(mine)
})

test('点击标记跳到对应消息', async ({ page }) => {
  await open(page)
  await clickMark(page, 0)
  await expect
    .poll(async () => page.locator('.stream').evaluate((el) => el.scrollTop), { timeout: 5000 })
    .toBeLessThan(80)

  // 第一条我的消息要真的在视口里。
  const top = await page.locator('.msg-user[id]').first().boundingBox()
  const stream = await page.locator('.stream').boundingBox()
  expect(top!.y).toBeGreaterThanOrEqual(stream!.y - 1)
  expect(top!.y).toBeLessThan(stream!.y + stream!.height)
})

test('视口框跟随滚动，当前标记随内容变化', async ({ page }) => {
  await open(page)
  const view = page.locator('.markrail-view')
  await expect(view).toBeVisible({ timeout: 5000 })

  // 重算在 rAF 里合帧，直接读 style.top 会读到上一帧的值；必须 poll 到稳定。
  const topOf = () => view.evaluate((el) => parseFloat((el as HTMLElement).style.top))

  await page.locator('.stream').evaluate((el) => { el.scrollTop = 0 })
  await expect.poll(topOf, { timeout: 5000 }).toBeLessThan(0.05)
  await expect.poll(async () => page.locator('.mark.active').count(), { timeout: 5000 }).toBe(1)

  await page.locator('.stream').evaluate((el) => { el.scrollTop = el.scrollHeight })
  await expect.poll(topOf, { timeout: 5000 }).toBeGreaterThan(0.5)
})

test('悬浮单条标记只出该条预览，不遮挡对话', async ({ page }) => {
  await open(page)
  const marks = page.locator('.mark')
  const count = await marks.count()
  expect(count).toBeGreaterThan(2)

  // 悬浮倒数第二条，预览必须是那一条的文本。
  const index = count - 1
  await hoverMark(page, count - 2)
  const peek = page.locator('.markrail-peek')
  await expect(peek).toBeVisible({ timeout: 5000 })
  await expect(peek.locator('.peek-no')).toHaveText(`第 ${index} 条`)

  const texts = await page.locator('.msg-user[id]').evaluateAll((els) => els.map((el) => el.textContent ?? ''))
  const expected = texts[index - 1].trim().slice(0, 12)
  await expect(peek.locator('.peek-text')).toContainText(expected)

  // 预览是窄条贴在标记旁，不能像旧版那样盖住三成对话区。
  const peekBox = await peek.boundingBox()
  const streamBox = await page.locator('.stream').boundingBox()
  expect(peekBox!.width).toBeLessThanOrEqual(280)
  expect(peekBox!.height).toBeLessThan(140)
  expect(peekBox!.x + peekBox!.width).toBeLessThanOrEqual(streamBox!.x + streamBox!.width + 1)

  // 鼠标离开轨道预览消失。
  await page.locator('.stream').hover()
  await expect(peek).toBeHidden({ timeout: 5000 })
})

test('轨道上滚轮滚的是对话', async ({ page }) => {
  await open(page)
  await page.locator('.stream').evaluate((el) => { el.scrollTop = 0 })
  const before = await page.locator('.stream').evaluate((el) => el.scrollTop)
  await page.locator('.markrail').hover()
  await page.mouse.wheel(0, 600)
  await expect
    .poll(async () => page.locator('.stream').evaluate((el) => el.scrollTop), { timeout: 5000 })
    .toBeGreaterThan(before + 100)
})

test('键盘：整条轨道一个 tab 位，方向键逐条跳', async ({ page }) => {
  await open(page)
  // 几十个标记若各占一个 tab 位，键盘用户要按几十次才能过去。
  const focusable = await page.locator('.markrail .mark').evaluateAll((els) =>
    els.filter((el) => (el as HTMLElement).tabIndex >= 0).length,
  )
  expect(focusable).toBe(0)

  await page.locator('.markrail').focus()
  // 从「当前标记」出发：上一条应到它的前一条，下一条再回到它。
  const at = await page.locator('.mark').evaluateAll((els) =>
    els.findIndex((el) => el.classList.contains('active')),
  )
  expect(at).toBeGreaterThan(0)

  await page.keyboard.press('ArrowUp')
  await expect(page.locator('.markrail-peek')).toBeVisible({ timeout: 5000 })
  await expect(page.locator('.markrail-peek .peek-no')).toHaveText(`第 ${at} 条`)

  await page.keyboard.press('ArrowDown')
  await expect(page.locator('.markrail-peek .peek-no')).toHaveText(`第 ${at + 1} 条`)

  await page.keyboard.press('Escape')
  await expect(page.locator('.markrail-peek')).toBeHidden({ timeout: 5000 })
})

test('贴底标记的预览不超出视口', async ({ page }) => {
  await open(page)
  const count = await page.locator('.mark').count()
  await hoverMark(page, count - 1)
  const peek = page.locator('.markrail-peek')
  await expect(peek).toBeVisible({ timeout: 5000 })
  const box = await peek.boundingBox()
  const viewport = page.viewportSize()
  expect(box).not.toBeNull()
  if (box && viewport) {
    expect(box.y).toBeGreaterThanOrEqual(0)
    expect(box.y + box.height).toBeLessThanOrEqual(viewport.height + 1)
  }
})
