---
name: spindle-e2e
description: >
  Spindle 项目专用的「真实页面完整业务流程测试」规范。当为 Spindle 开发或修改任何功能、
  需要验证功能是否真正可用、要写或更新页面测试用例时使用；当用户提到「页面测试」「E2E」
  「端到端验证」「真实浏览器测试」「走一遍业务流程」时也使用。核心标准：像真人一样在真实
  页面上走完整业务流程主链（新建项目→对话发消息→总指挥建任务→派单→验收），不是打开单页
  点一次按钮；只跑 pytest 或调接口不算验证通过。
argument-hint: "[功能名或页面路径]"
---

# Spindle 真实页面 E2E 测试规范

服务于 `G:\Spindle` 项目。每次功能更新、每个新功能，都必须按本规范在真实页面上创建并运行
测试用例。本 skill 固化了标准、环境事实和可复用骨架，避免每次现写脚本又理解偏。

## 铁律（不可降级）

- **完整业务流程，不是单点点击**：测试必须覆盖与该功能相关的端到端业务主链，每一步都在
  真实页面上操作、看到真实结果。只打开单个页面点一次按钮、断言一个控件显示，不算通过。
- **基于现有项目做增量**：不必每次都从新建项目开始。默认复用已有项目（如 demo-app）和库里
  数据，从离本次改动最近的已有环节切入；只有「新建项目」本身就是被测功能时才从零开始。
- **真实页面**：用真实浏览器驱动，走真实 REST/SSE，禁止用 mock/空壳冒充业务逻辑。
- **pytest/接口不算数**：单元测试只作补充，不能作为「验证通过」的依据。
- **用例要留存**：测试用例作为文件提交进仓库（放 `frontend/e2e/`），不是验证完就删。
- **可重复运行**：用例自带 seed/重置逻辑，反复跑结果一致；断言失败要报清楚是哪一步。

完整主链参考：新建项目 → 对话页发消息 → 总指挥建任务 → 派单 → 验收 → 经验审核。
某个功能只需覆盖它所在的那一段及前后衔接（基于现有项目增量切入），不必每次全链重跑，
但改动点相关的前后衔接必须真实走通，不能靠直接改库或调接口跳过。

## 驱动方案：Playwright Test（唯一方案）

用 **Playwright Test** 驱动本机已装的 Chrome（`channel: 'chrome'`，不下载浏览器）。不要用手写
CDP / websocket——那是退路，要自己维护消息 id、事件收集、React 受控输入 hack，脆且难维护。
Playwright 自带 locator 自动等待、断言、截图、trace、重试，用例像人话。

- 依赖已装在 `frontend`：`@playwright/test`（devDependency）。
- 配置在 `frontend/playwright.config.ts`：`baseURL=http://127.0.0.1:5173`、`channel:'chrome'`、
  `headless:true`、`trace:'retain-on-failure'`、`screenshot:'only-on-failure'`。
- 用例放 `frontend/e2e/*.spec.ts`。运行：
  `cd G:\Spindle\frontend && pnpm exec playwright test [--project=chromium]`
- 失败会产出 `test-results/<用例名>-chromium/` 下的截图、error-context.md、trace.zip；用
  `pnpm exec playwright show-trace <trace.zip>` 回放定位。
- **注意**：Windows PowerShell 执行策略禁止 `npm.ps1`/`pnpm.ps1`，一律用 `.cmd`：
  `& 'C:\Users\Administrator\AppData\Roaming\npm\pnpm.cmd' ...`。

## 环境事实（已验证，别再试错）

- 后端：`uv run --directory G:\Spindle\backend uvicorn app.main:app --host 127.0.0.1 --port 8765`。
  后端 venv 里**没有 pip**（uv 管理），不要试图在 venv 里装 playwright。
- 前端：`cd G:\Spindle\frontend && pnpm dev`，端口 5173，vite proxy 把 `/api` 转到 8765。
- 浏览器：本机 Chrome `C:\Program Files\Google\Chrome\Application\chrome.exe`，Playwright 用
  `channel:'chrome'` 直接驱动，无需 `playwright install`。
- 运行时库：`G:\Spindle\workspace\state.db`（sqlite）；项目示例 `demo-app`，角色 id 为
  `lead`/`dev`/`qa`（组织在 `workspace/demo-app/.spindle/organization.yaml`），**没有 writer 角色**，
  造数据时别用 writer。
- seed/清理要操作 sqlite 时，用 `execFileSync` 调后端 uv 环境的 Python（自带 sqlite3），
  脚本如 `frontend/e2e/seed-lesson.py`；**不要**为这点逻辑装 `better-sqlite3`（原生构建被 pnpm 拦）。
- 模型驱动步骤（总指挥对话建任务）依赖 `workspace/settings.yaml` 的真实 provider/key；
  当前 nvidia / stepfun-ai/step-5-preview 可用（ping 实测约 10s）。若模型不可用，用例要能退到
  可断言的确定性路径并说明未覆盖段，不许跳过还声称全通过。

## 用例骨架（复制改造）
```ts
import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'

// seed：插临时数据，结束后清理，保证可重复
function runSeed(action: 'seed' | 'clean') {
  execFileSync(String.raw`C:\Users\Administrator\.local\bin\uv.exe`,
    ['run', '--directory', String.raw`G:\Spindle\backend`, 'python',
     String.raw`G:\Spindle\frontend\e2e\seed-lesson.py`, action], { stdio: 'pipe' })
}
test.beforeAll(() => runSeed('seed'))
test.afterAll(() => runSeed('clean'))

test('某项功能：真实交互', async ({ page }) => {
  await page.goto('/projects/demo-app/...')
  await expect(page.getByText('目标文本', { exact: true })).toBeVisible({ timeout: 10000 })
  await page.getByRole('textbox', { name: '发消息' }).fill('...')
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(page.getByText('预期结果', { exact: true })).toBeVisible({ timeout: 20000 })
})
```

### 关键坑（踩过，别再踩）

- **strict mode**：`getByText('记忆')` 若匹配多个元素会报错，用 `{ exact: true }` 或用
  `getByRole`/更具体的 locator 限定范围。
- **对话输入**：Playwright 的 `locator.fill()` 走原生 input 事件，React 受控组件能正确响应，
  不需要手写原型 setter（那是 CDP 时代才需要的）。
- **定位卡片**：`locator('div').filter({ hasText: 'x' }).last()` 常选到不含目标控件的最内层 div，
  要按语义定位（如 `getByRole('listitem')` 或业务 class），再在里面找 select/button。
- **异步等待**：一律用 `expect(...).toBeVisible({ timeout })` 或 `toHaveText`，别用固定 sleep。
- **SSE/LLM 慢**：总指挥回复可能几十秒，timeout 给足（如 150000），并等运行态回到「空闲」。

## 每次功能更新的执行清单

1. 读本次改动涉及的页面代码，列出要走的业务流程主链和每一步的页面操作路径。
2. 写/更新 `frontend/e2e/<功能>.spec.ts`（沿用本规范骨架），自带 seed 和断言。
3. 启动前后端服务（若未启动），**只跑本次改动对应的 spec**：
   `pnpm exec playwright test e2e/<功能>.spec.ts`。
4. 断言全过 + 无失败截图，才算「验证通过」；失败先看 error-context/trace，修代码/用例再重跑。
5. 在阶段汇报里给出：用例文件路径、运行命令、覆盖的业务步骤、期望结果。
6. 提交用例文件、`playwright.config.ts`、`package.json`、`pnpm-lock.yaml` 进仓库。

### 跑哪些用例（2026-12-09 用户纠正，必须遵守）

- **改哪个功能就只跑对应的 spec**，一条命令几十秒到一分钟。默认不跑全量。
- **全量只在三种时候跑**：提交前的大改动、跨功能重构、用户明确要求。
- 不要因为「想确认没坏别的」就每次全量：全量 20 条串行 1.6 分钟，且大部分与本次改动无关。
- 改动确实可能波及别的页面时，跑那几条相关 spec，而不是整个目录。

## 报告口径

验证通过 = 用例文件已提交 + 真实浏览器跑通完整主链 + 断言全过 + 无失败截图。
缺任何一项，只能说「部分验证」，并明确列出未覆盖的步骤和原因。
