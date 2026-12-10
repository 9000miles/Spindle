/**
 * 输入框下方的模型 / 思考档位选择器：真人路径全流程。
 *
 * 路径：进项目 → 发一轮消息（确认能对话）→ 点模型选择器换模型 →
 * 点档位选择器看探测结果并选一档 → 再发一轮消息（确认新设置下照样能对话）→
 * 切到角色会话（确认设置按会话隔离，不串台）。
 *
 * 前置：后端 8765、前端 5173 在跑。运行：
 *   pnpm exec playwright test e2e/composer-prefs.spec.ts
 */
import { test, expect, type Page } from '@playwright/test'

/** 发一条消息并等这一轮的回复落地；返回回复文本。 */
async function sendAndWaitReply(page: Page, text: string): Promise<string> {
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 15000 })
  await composer.fill(text)
  await page.getByRole('button', { name: '发送', exact: true }).click()
  const stream = page.getByRole('log', { name: '对话记录' })
  const reply = stream.locator(`.msg-user:has-text("${text}") + .msg-assistant:not(.msg-live)`)
  await expect(reply).toBeVisible({ timeout: 180000 })
  await expect(reply.locator('.msg-text')).not.toHaveText('', { timeout: 30000 })
  return reply.locator('.msg-text').innerText()
}

test('输入框下方可切模型与思考档位，改完下一轮立刻生效且按会话隔离', async ({ page }) => {
  test.setTimeout(420_000)

  await page.goto('/projects/demo-app')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 20000 })

  // 顶栏不该再出现模型 id：模型信息只留在输入框下方那一处
  await expect(page.locator('.chat-meta')).not.toContainText('glm-')

  // 0) 先把会话设置归零：用例可能被上一次中断的运行留在非默认状态
  const modelBtn = page.getByRole('button', { name: '选择模型' })
  await expect(modelBtn).toBeVisible({ timeout: 15000 })
  if (!(await modelBtn.innerText()).includes('glm-5.3-flash')) {
    await modelBtn.click()
    await page
      .getByRole('listbox', { name: '选择模型' })
      .getByRole('option', { name: /glm-5\.3-flash/ })
      .first()
      .click()
    await expect(modelBtn).toHaveText(/glm-5\.3-flash/, { timeout: 15000 })
  }
  const effortBtn = page.getByRole('button', { name: '选择思考档位' })
  await expect(effortBtn).toBeVisible({ timeout: 15000 })
  if ((await effortBtn.innerText()) !== '默认') {
    await effortBtn.click()
    await page
      .getByRole('listbox', { name: '选择思考档位' })
      .getByRole('option', { name: /^默认/ })
      .click()
    await expect(effortBtn).toHaveText('默认', { timeout: 15000 })
  }

  // 1) 先正常聊一轮，确认起点可用
  const first = await sendAndWaitReply(page, `设置检查-${Date.now()}：用一句话说明你是谁。`)
  expect(first.length).toBeGreaterThan(0)

  // 2) 模型选择器：默认是 glm-5.3-flash，换成 glm-4.6
  await modelBtn.click()
  const modelPop = page.getByRole('listbox', { name: '选择模型' })
  await expect(modelPop).toBeVisible()
  await expect(modelPop).toContainText('bigmodel')
  await expect(modelPop).toContainText('nvidia')
  await modelPop.getByRole('option', { name: /glm-4\.6/ }).first().click()
  await expect(modelPop).toBeHidden()
  await expect(modelBtn).toHaveText(/glm-4\.6/, { timeout: 15000 })

  // 3) 档位选择器：换模型后必须重新探测，glm-4.6 四档齐全
  await expect(effortBtn).toHaveText('默认')
  await effortBtn.click()
  const effortPop = page.getByRole('listbox', { name: '选择思考档位' })
  await expect(effortPop).toBeVisible()
  // 首次打开才探测，慢模型可能要几秒
  await expect(effortPop.getByRole('option', { name: /^中/ })).toBeVisible({ timeout: 120000 })
  for (const label of ['低', '中', '高', '最高']) {
    await expect(effortPop.getByRole('option', { name: new RegExp(`^${label}`) })).toBeVisible()
  }
  await effortPop.getByRole('option', { name: /^高/ }).click()
  await expect(effortPop).toBeHidden()
  await expect(effortBtn).toHaveText('高')

  // 4) 新设置下再聊一轮，必须照样能出回复
  const second = await sendAndWaitReply(page, `设置检查-${Date.now()}：用一句话说明 1+1 等于几。`)
  expect(second.length).toBeGreaterThan(0)

  // 5) 刷新页面：设置要持久，不是只活在内存里
  await page.reload()
  await expect(page.getByRole('button', { name: '选择模型' })).toHaveText(/glm-4\.6/, {
    timeout: 30000,
  })
  await expect(page.getByRole('button', { name: '选择思考档位' })).toHaveText('高')

  // 6) 会话隔离：从侧栏进角色对话，必须还是全局默认，不能串成 glm-4.6/高
  await page.getByRole('button', { name: '展开右侧面板' }).click()
  await page.getByRole('button', { name: '进入开发对话' }).first().click()
  await expect(page.getByRole('button', { name: '选择模型' })).toHaveText(/glm-5\.3-flash/, {
    timeout: 30000,
  })
  await expect(page.getByRole('button', { name: '选择思考档位' })).toHaveText('默认')

  // 7) 回到总指挥会话，之前的设置还在
  await page.getByRole('button', { name: '总指挥' }).click()
  await expect(page.getByRole('button', { name: '选择模型' })).toHaveText(/glm-4\.6/, {
    timeout: 30000,
  })

  // 8) 改回默认，不把测试痕迹留给下一个人
  await page.getByRole('button', { name: '选择模型' }).click()
  await page
    .getByRole('listbox', { name: '选择模型' })
    .getByRole('option', { name: /glm-5\.3-flash/ })
    .first()
    .click()
  await expect(page.getByRole('button', { name: '选择模型' })).toHaveText(/glm-5\.3-flash/, {
    timeout: 15000,
  })
  await page.getByRole('button', { name: '选择思考档位' }).click()
  await page
    .getByRole('listbox', { name: '选择思考档位' })
    .getByRole('option', { name: /^默认/ })
    .click()
  await expect(page.getByRole('button', { name: '选择思考档位' })).toHaveText('默认')
})
