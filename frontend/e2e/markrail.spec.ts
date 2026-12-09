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

test('点击标记跳到对应消息，并把它顶到消息窗最上面', async ({ page }) => {
  await open(page)
  await clickMark(page, 0)
  await expect
    .poll(async () => page.locator('.stream').evaluate((el) => el.scrollTop), { timeout: 5000 })
    .toBeLessThan(80)

  // 第一条我的消息要真的在视口里。
  const first = await page.locator('.msg-user[id]').first().boundingBox()
  const stream = await page.locator('.stream').boundingBox()
  expect(first!.y).toBeGreaterThanOrEqual(stream!.y - 1)
  expect(first!.y).toBeLessThan(stream!.y + stream!.height)

  // 点中间某条：它要停在消息窗顶部（留 6px 呼吸位），而不是居中——顶部有固定起点才好认。
  const at = Math.floor((await page.locator('.mark').count()) / 2)
  await clickMark(page, at)
  const target = page.locator('.msg-user[id]').nth(at)
  await expect
    .poll(async () => (await target.boundingBox())!.y, { timeout: 5000 })
    .toBeLessThan(stream!.y + 40)
  const box = await target.boundingBox()
  expect(box!.y).toBeGreaterThan(stream!.y - 1)
  expect(box!.y - stream!.y).toBeLessThan(40)
})

test('点最后一条标记，当前高亮就是最后一条，不退回到倒数第二条', async ({ page }) => {
  await open(page)
  const count = await page.locator('.mark').count()

  // 回归点：用户实际是在已经滚到底部时点的。这时 scrollTo 被夹到同一个位置，
  // 一像素都没滚、不产生 scroll 事件，靠下一次重算才更新高亮就会停在倒数第二条。
  await page.locator('.stream').evaluate((el) => { el.scrollTop = el.scrollHeight })
  await expect.poll(async () => page.locator('.stream').evaluate((el) => el.scrollTop), { timeout: 5000 })
    .toBeGreaterThan(0)

  await clickMark(page, count - 1)
  await expect.poll(async () => page.locator('.mark').evaluateAll((els) =>
    els.findIndex((el) => el.classList.contains('active'))), { timeout: 5000 }).toBe(count - 1)
  // 鼠标离开轨道后，高亮还留着（不靠 hover 维持）。
  await page.mouse.move(10, 10)
  await expect(page.locator('.markrail-peek')).toBeHidden({ timeout: 5000 })
  await expect.poll(async () => page.locator('.mark').evaluateAll((els) =>
    els.findIndex((el) => el.classList.contains('active'))), { timeout: 5000 }).toBe(count - 1)

  // 人自己滚一下，高亮交还视口探测：不再死守最后一条。
  await page.locator('.stream').evaluate((el) => { el.scrollTop = 0 })
  await page.locator('.stream').dispatchEvent('wheel', { deltaY: -100 })
  await expect.poll(async () => page.locator('.mark').evaluateAll((els) =>
    els.findIndex((el) => el.classList.contains('active'))), { timeout: 5000 }).toBe(0)
})

test('悬浮任意高度，光标那条都在预览窗正中间（前 5 后 4）', async ({ page }) => {
  await open(page)
  const count = await page.locator('.mark').count()
  expect(count).toBeGreaterThan(20)

  // 回归点：曾经按鼠标 y 反推行号，行号又依赖窗口位置，循环猜出上 8 下 1、上 9 下 0。
  // 现在固定 10 行、光标那条第 5 行，只有贴近开头/结尾才整体收齐。
  for (const frac of [0.15, 0.3, 0.5, 0.7, 0.85]) {
    const track = await railBox(page)
    await page.mouse.move(track.x + track.width / 2, track.y + track.height * frac)
    const peek = page.locator('.markrail-peek')
    await expect(peek).toBeVisible({ timeout: 5000 })
    await expect(peek.locator('.peek-row')).toHaveCount(10)
    await expect(peek.locator('.peek-row.on')).toHaveCount(1)
    const onAt = await peek.locator('.peek-row').evaluateAll((els) =>
      els.findIndex((el) => el.classList.contains('on')),
    )
    expect(onAt).toBe(5)
  }
})

test('悬浮最后几条时窗口收齐，光标那条仍在窗内', async ({ page }) => {
  await open(page)
  const count = await page.locator('.mark').count()
  await hoverMark(page, count - 1)
  const peek = page.locator('.markrail-peek')
  await expect(peek.locator('.peek-row')).toHaveCount(10)
  await expect(peek.locator('.peek-row.on')).toHaveCount(1)
  // 贴底：最后一条是窗内最后一行，前面 9 条是历史。
  await expect(peek.locator('.peek-row').last()).toHaveClass(/on/)
})

test('鼠标停在标记上，高亮行就是鼠标下那一条', async ({ page }) => {
  await open(page)
  const count = await page.locator('.mark').count()
  const texts = await page.locator('.msg-user[id]').evaluateAll((els) =>
    els.map((el) => (el.textContent ?? '').replace(/\s+/g, ' ').trim().slice(0, 12)),
  )

  // 回归点：预览窗曾经整窗垂直居中，鼠标下看着是上一条、高亮却落在下一条（差 30px）。
  for (const i of [12, 24, 36]) {
    const { y } = await hoverMark(page, i)
    const on = page.locator('.markrail-peek .peek-row.on')
    await expect(on).toHaveCount(1)
    expect(((await on.textContent()) ?? '').slice(0, 12)).toBe(texts[i])

    // 高亮行必须盖住鼠标高度（轨道中部时它正好在鼠标下，贴边时窗收齐也不该跑到别处）。
    const box = (await on.boundingBox())!
    expect(y).toBeGreaterThanOrEqual(box.y - 1)
    expect(y).toBeLessThanOrEqual(box.y + box.height + 1)
  }
  expect(count).toBeGreaterThan(36)
})

test('预览窗里选某条时，轨道上对应标记同步高亮', async ({ page }) => {
  await open(page)
  await hoverMark(page, 20)
  await expect(page.locator('.mark.linked')).toHaveCount(1)

  const rows = page.locator('.markrail-peek .peek-row')
  await rows.nth(1).hover()
  // 轨道高亮仍只有一条，且随预览窗里指着的那行变化。
  await expect(page.locator('.mark.linked')).toHaveCount(1)
  const before = await page.locator('.mark').evaluateAll((els) =>
    els.findIndex((el) => el.classList.contains('linked')),
  )
  await rows.nth(7).hover()
  const after = await page.locator('.mark').evaluateAll((els) =>
    els.findIndex((el) => el.classList.contains('linked')),
  )
  expect(after).toBe(before + 6)

  // 对应的我的消息气泡也要描边，三处指同一件事。
  const texts = await page.locator('.msg-user[id]').evaluateAll((els) =>
    els.map((el) => (el.textContent ?? '').replace(/\s+/g, ' ').trim().slice(0, 12)),
  )
  const linked = (await page.locator('.markrail-peek .peek-row.on').textContent()) ?? ''
  expect(linked.slice(0, 12)).toBe(texts[after])
})

test('鼠标从轨道移进预览窗，中间不踩空、预览不消失', async ({ page }) => {
  await open(page)
  const { y } = await hoverMark(page, 30)
  const peek = page.locator('.markrail-peek')
  await expect(peek).toBeVisible({ timeout: 5000 })
  const box = (await peek.boundingBox())!
  const track = await railBox(page)

  // 回归点：轨道与预览窗之间夹着原生滚动条 + 6px 缝，鼠标横移经过就触发 mouseleave。
  // 现在 stream 隐藏原生滚动条、预览窗紧贴轨道，一路上预览都要在。
  for (let x = track.x + 4; x > box.x + 10; x -= 6) {
    await page.mouse.move(x, y)
    await expect(peek).toBeVisible()
  }
  // 进到窗里还能点。
  await page.mouse.move(box.x + 20, box.y + box.height / 2)
  await expect(peek).toBeVisible()
})

test('对话区不显示原生滚动条，轨道旁也没有多余竖条', async ({ page }) => {
  await open(page)
  // 轨道就是滚动条；原生条会横在轨道和预览窗之间，也让右缘出现两根并排的条。
  const gutter = await page.locator('.stream').evaluate((el) => el.offsetWidth - el.clientWidth)
  expect(gutter).toBe(0)
  const scrollbarWidth = await page.locator('.stream').evaluate((el) => getComputedStyle(el).scrollbarWidth)
  expect(scrollbarWidth).toBe('none')

  // 轨道下方不再有「视口框」那块像滚动条滑块的灰色方块。
  expect(await page.locator('.markrail-view').count()).toBe(0)
})

test('悬浮出鼠标附近 10 条消息，点其中一条跳过去', async ({ page }) => {
  await open(page)
  const count = await page.locator('.mark').count()
  expect(count).toBeGreaterThan(12)

  // 悬停在中间某条：预览窗应是「以它为中心」的 10 行，不含编号。
  const at = Math.floor(count / 2)
  await hoverMark(page, at)
  const peek = page.locator('.markrail-peek')
  await expect(peek).toBeVisible({ timeout: 5000 })
  await expect(peek.locator('.peek-row')).toHaveCount(10)

  const texts = await page.locator('.msg-user[id]').evaluateAll((els) =>
    els.map((el) => (el.textContent ?? '').replace(/\s+/g, ' ').trim()),
  )
  // 中心行就是鼠标下那条，上下各 5 条。
  const rows = peek.locator('.peek-row')
  await expect(rows.nth(5)).toHaveText(texts[at].slice(0, 20) + (texts[at].length > 20 ? '…' : ''))

  // 每行只有一行、固定 20 字：不能换行成多行块。
  const heights = await rows.evaluateAll((els) => els.map((el) => el.getBoundingClientRect().height))
  expect(Math.max(...heights)).toBeLessThan(26)
  const longRow = rows.filter({ hasText: '…' }).first()
  if (await longRow.count()) {
    expect((await longRow.textContent())!.length).toBeLessThanOrEqual(21)
  }

  // 点预览窗里靠上的一行，跳到那条消息去。
  const target = Math.max(0, at - 3)
  await rows.nth(2).click()
  await expect.poll(async () => page.locator('.stream').evaluate((el) => el.scrollTop), { timeout: 5000 })
    .toBeGreaterThan(0)
  const box = await page.locator('.msg-user[id]').nth(target).boundingBox()
  const streamBox = await page.locator('.stream').boundingBox()
  expect(box!.y).toBeGreaterThanOrEqual(streamBox!.y - 1)
  expect(box!.y).toBeLessThan(streamBox!.y + streamBox!.height)
  await expect(peek).toBeHidden({ timeout: 5000 })
})

test('预览窗贴在轨道旁，不盖住大半对话区', async ({ page }) => {
  await open(page)
  await hoverMark(page, 5)
  const peek = page.locator('.markrail-peek')
  await expect(peek).toBeVisible({ timeout: 5000 })
  const peekBox = await peek.boundingBox()
  const streamBox = await page.locator('.stream').boundingBox()
  expect(peekBox!.width).toBeLessThanOrEqual(260)
  // 10 行缩略列表，高度受控；旧版 320x504 的整轨浮层盖掉了三成对话区。
  expect(peekBox!.height).toBeLessThan(260)
  expect(peekBox!.x).toBeGreaterThan(streamBox!.x + streamBox!.width * 0.5)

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
  await expect(page.locator('.markrail-peek .peek-row.on')).toHaveCount(1)
  const upRow = (await page.locator('.markrail-peek .peek-row.on').textContent()) ?? ''
  expect(upRow.length).toBeGreaterThan(0)

  await page.keyboard.press('ArrowDown')
  await expect(page.locator('.markrail-peek .peek-row.on')).toHaveCount(1)
  await expect(page.locator('.markrail-peek .peek-row.on')).not.toHaveText(upRow)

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

test('先点标记跳到中间，再发消息，对话和高亮都自动回到底部', async ({ page }) => {
  test.setTimeout(240_000)
  await open(page)

  // 回归点：跳走之后发消息，页面自动滚回底部，但高亮还钉在刚才点的那条上。
  await clickMark(page, 5)
  await expect.poll(async () => page.locator('.mark').evaluateAll((els) =>
    els.findIndex((el) => el.classList.contains('active'))), { timeout: 5000 }).toBe(5)

  const stamp = `巡检回底-${Date.now()}`
  await page.getByRole('textbox', { name: '发消息' }).fill(`${stamp}：只回一句话`)
  await page.getByRole('button', { name: '发送', exact: true }).click()

  // 我发的那条落地 → 对话在底部、高亮是最后一条。
  const mine = page.locator(`.msg-user:has-text("${stamp}")`)
  await expect(mine).toBeVisible({ timeout: 30000 })
  await expect.poll(async () => {
    const count = await page.locator('.mark').count()
    return page.locator('.mark').evaluateAll(
      (els, n) => els.findIndex((el) => el.classList.contains('active')) === n - 1,
      count,
    )
  }, { timeout: 20000 }).toBe(true)

  const near = await page.locator('.stream').evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop)
  expect(near).toBeLessThan(30)
})
