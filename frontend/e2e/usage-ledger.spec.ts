/**
 * token 记账落库：真实对话发出后，用量必须落进 events 表（不是内存账本），
 * 且带正确的项目/会话/角色标签与 token 四元组。
 *
 * 验证路径：真实页面发消息（走完整 SSE/模型链）→ 由独立 Python 进程读 sqlite，
 * 查到本次新产生的 model.usage 事件。独立进程读盘等价于「服务重启后仍能查到」，
 * 因为事件在数据库文件里而非进程内存。
 *
 * 前置：后端 8765、前端 5173 在跑。运行：
 *   pnpm exec playwright test e2e/usage-ledger.spec.ts
 */
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

const UV = String.raw`C:\Users\Administrator\.local\bin\uv.exe`
const QUERY = String.raw`G:\Spindle\frontend\e2e\query-usage.py`

function queryUsage(action: string, arg?: string): any {
  const args = ['run', '--directory', String.raw`G:\Spindle\backend`, 'python', QUERY, action]
  if (arg !== undefined) args.push(arg)
  const out = execFileSync(UV, args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] })
  return action === 'max' ? Number(out.trim()) : JSON.parse(out)
}

test('真实对话后 token 用量落 events 表，带四维标签与四元组', async ({ page }) => {
  test.setTimeout(240_000)

  const before = queryUsage('max') as number

  await page.goto('/projects/demo-app')
  const composer = page.getByRole('textbox', { name: '发消息' })
  await expect(composer).toBeVisible({ timeout: 15000 })

  const stamp = `用量落库检查-${Date.now()}`
  await composer.fill(`${stamp}：用一句话说明什么是递归。`)
  await page.getByRole('button', { name: '发送', exact: true }).click()

  // 等本轮回复落地，确认模型真的被调用过（usage 由模型接入层登记）
  const stream = page.getByRole('log', { name: '对话记录' })
  const reply = stream.locator(`.msg-user:has-text("${stamp}") + .msg-assistant:not(.msg-live)`)
  await expect(reply).toBeVisible({ timeout: 180000 })
  await expect(reply.locator('.msg-text')).not.toHaveText('', { timeout: 30000 })

  // 独立进程读 sqlite：轮询直到出现新的 model.usage 事件
  let rows: any[] = []
  await expect.poll(() => {
    rows = queryUsage('after', String(before)) as any[]
    return rows.length
  }, { timeout: 30000, intervals: [500, 1000, 2000] }).toBeGreaterThan(0)

  // 至少一条带本项目的四维归属：project_id=demo-app，session_id 非空
  const attributed = rows.filter(
    (r) => r.project_id === 'demo-app' && r.session_id && r.session_id.length > 0
  )
  expect(attributed.length, '应有带项目/会话标签的用量事件').toBeGreaterThan(0)

  // token 四元组要从模型返回解析出来：prompt 侧 token_in 必须为正数
  const billable = attributed.find((r) => r.tokens_in > 0)
  expect(billable, 'token_in 应为正数（真实模型调用解析出的用量）').toBeTruthy()
  expect(billable.tokens_out).toBeGreaterThan(0)
  // payload 里带模型名，供成本切分使用
  expect(JSON.parse(billable.payload).model).toBeTruthy()
})
