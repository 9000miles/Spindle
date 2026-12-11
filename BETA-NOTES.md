# Spindle beta-user 笔记

> 跨轮记忆：每轮开始先读，结束更新，提交到 `beta-user` 分支。
> 要换机器，由总控/人执行 `git push origin beta-user`。

最后更新：2026-12-11（第 1 轮：新建项目 + 对话页）

## 基线快照

第 1 轮建立，范围只含「新建项目」「对话」两页。

### 页面与入口

| 页面 | 路由 | 入口 | 本轮观察 |
| --- | --- | --- | --- |
| 全部项目 | `/` | 根路径；右上「＋ 添加项目」 | 卡片列表 + 搜索 + 排序（最近活动/名称/创建时间/路径）；无刷新按钮，窗口聚焦自动更新 |
| 添加项目弹窗 | `/` 上的模态 | 「＋ 添加项目」 | 顶部路径输入框（初始 `/`，Windows 解析为当前盘根）；目录列表每行「进入」按钮；底部「或按名称新建」+ 名称输入 + 新建；Esc/点遮罩关闭 |
| 对话工作台 | `/projects/:id` | 点项目卡片（卡片链接即入口） | 默认与总指挥对话；输入框常驻模型选择器、思考档位、@ 选角色；右侧「对话/任务/组织」面板；顶部运行状态、用量条、框架状态 |

### 新建项目主流程（走到哪）

1. 首页点「＋ 添加项目」→ 弹窗列出盘符目录（本机为 `G:\`），可逐级进入或按名称新建。
2. 填名称点「新建」→ 弹窗关闭，列表出现新卡片（`framework=missing`，0 角色 0 任务）。
3. **不会自动跳转**，需再点卡片进入对话页。
4. 新项目对话页空状态提示「它还没有组织这个项目——先让它看一遍项目内容，再设计角色框架」。
5. 发送第一句话 → 总指挥真实调用模型（本轮约 20 秒）→ 回复组织设计并落一条 `framework_create` 提案；消息流里出现「提案 prop_xxx · 查看变更 →」链接。
6. 提案未确认前，项目框架保持 `missing`、角色数为 0；刷新后消息与运行状态都能恢复（实测运行中刷新，回复仍能到达）。

### 本轮项目池（workspace 内，保留）

| 项目 | ID | 用途 |
| --- | --- | --- |
| 首轮体验项目-mxiepavb | `mxiepavb` | 空项目：建好后因配置错误首轮失败（模型未配置），可继续当空项目用 |
| 首轮体验项目-mxif1wqt | `mxif1wqt` | 正常项目候选：2 条对话、2 条 pending 框架提案；下轮可去提案页确认，得到有效组织 |

> 沙盒资产修正：`beta-assets/settings.yaml` 原来把默认模型写在顶层 `provider:` / `model:`，后端只认 `default.provider` / `default.model`，导致所有对话报「模型未配置」。已改成 `default:` 结构，并同步到 `workspace/settings.yaml`（不入库）。

## 基线不可用清单

现有 e2e 全部依赖主区环境，沙盒无法原样跑（按要求未改 spec、未连主区）。逐个体检结果：

| spec | 不能跑的原因 |
| --- | --- |
| batch2-fixes / context-fold / context-fold-card / dependency / dispatch-display / escalation / handling-level / incremental-audit / lesson-proposal / m2-branch / task-cancel / task-retry / ui-polish / usage-ledger | 硬编码主区绝对路径 `G:\Spindle\...`（seed 脚本 / python 解释器），部分还写死 8765/5173 |
| composer-prefs / full-audit / markrail / scroll-follow / thinking-trace / usage-bar | 写死后端 8765 / 前端 5173 前置说明或请求 |
| mention-popup | 依赖 `/projects/demo-app` 项目；沙盒项目池没有 demo-app |
| 全部 | 沙盒 `workspace` 是干净池，现有 spec 大多依赖主区已 seed 的 demo 数据 |

结论：本轮没有可跑的现有 spec；基线只能靠新写的探针 spec（见下）。下轮若要用现有 spec，需要先做「沙盒化」改造（参数化 baseURL/API 地址与项目 ID），不在本轮范围。

## 已测路径

| 轮次 | 流程/场景 | 结论 |
| --- | --- | --- |
| 1 | 首页 → 添加项目弹窗（目录列表、按名称新建）→ 卡片出现 → 点卡片进对话 | 可用；无自动跳转/成功提示 |
| 1 | 新项目发第一句话 → 总指挥建提案 + 回复；刷新后消息/运行态仍在 | 可用（真实 NVIDIA 模型；约 20 秒；提案链接正确） |
| 1 | 纯空格 + 回车 | 发送按钮 disabled，回车不发送（无多余提示） |
| 1 | 超长 + 表情 + 换行（2164 字） | 输入完整保留、无截断 |
| 1 | 点 @ / 输入 @ 不存在的角色（项目无角色时） | @ 按钮无任何反应；输入无候选、无提示（见 B2） |
| 1 | 连按两次回车 | 只发一条（未见重复提交） |
| 1 | 断网发送 | 报错块出现（英文 `Failed to fetch`），草稿保留；恢复网络后重发成功 |
| 1 | 运行中刷新 | 运行状态与消息恢复，最终回复正常落库 |

探针 spec：`frontend/e2e/beta-newproject-chat.spec.ts`（三个用例；只跑 2/3 时设 `SPINDLE_BETA_PROJECT=<id>` 跳过重复建项目）。
运行方式（不经过 pnpm，见下轮注意事项）：
`node node_modules/@playwright/test/cli.js test e2e/beta-newproject-chat.spec.ts`

## 已知问题

| 编号 | 标题 | 类型 | 严重度 | 状态 | 关联 Issue |
| --- | --- | --- | --- | --- | --- |
| B6 | 不完整的框架提案（organization 登记 4 角色但缺全部 role.yaml）也能 pending 入库，未做入库前框架校验；按 schema 与应用 rehearsal 逻辑，确认时会失败 | 设计/数据完整性 | P2 | 待报 | 无 |
| B2 | 项目还没有角色时，输入框 @ 按钮是死按钮：点了/输入 @ 都没有任何反馈 | 完整性/UX | P2 | 待报 | 无 |
| B3 | 断网发送报错显示英文 `Failed to fetch`，不是人话 | 文案/无障碍 | P3 | 待报 | 无 |
| B4 | 项目卡片状态文案粘连重复：「未初始化尚未设计组织」（valid 会是「已就绪组织已就绪」） | 文案 | P3 | 待报 | 无 |
| B5 | 新建项目成功后不跳转、无提示，新卡片按「最近活动」排在已有活动项目之后 | UX | P3 | 待报 | 无 |

小观察（不单独立 Issue）：

- 每次页面加载都有 `/favicon.ico` 404（浏览器 console 报错噪声），`frontend/index.html` 未声明图标。
- 添加项目弹窗文案「选中目录后自动判断该做什么」与交互不符：目录行点击是进入，真正接入要按「进入」按钮，没有「选中」态。
- 卡片上的项目路径会在任意字符处折行（`mxiepa` / `vb`），mono 路径可读性一般。
- 失败/成功提示：对话失败时以普通 assistant 消息呈现，刷新前后都能看到；未配置模型时输入区模型按钮只剩一条横杠（配置正确后正常显示模型 id）。
- B6 证据：`workspace/evidence/round1-api-snapshot.json` 里 `prop_2f8b5e7b1a4996cf` 的 `file_paths` 只有 `project.yaml` + `organization.yaml`，organization 登记了 4 个角色却没有任何 `roles/<id>/role.yaml`；`bootstrap/schema.py::_validate_role_files` 要求每个角色必须有 role.yaml，而 `ProposalService.create` 入库前只做路径/文件非空校验，不跑框架校验。批准后 `apply_changes` 的 rehearsal 会失败并标记 failed（本轮未走批准流程，未实际验证失败路径）。另一份 `prop_ba169023a47d42f6` 带全 4 个 `role.yaml`。

## 存疑池

| 项 | 为什么存疑 | 什么时候复测 |
| --- | --- | --- |
| “每条消息都再生成一份框架提案”算不算问题（B1） | 《验收风险与决策》第 17 条已拍板「同一项目两次 bootstrap 允许得到不同组织」，所以不算明确 bug；但用户在没要求重新设计时会收到多份 pending 提案，体验是否可接受需产品判断 | 下轮确认提案后复测，补多轮消息观察是否持续堆积 |
| 框架提案确认后的组织是否按提案落盘、角色数变 4、@ 列表可用 | 本轮范围不含提案页，无法确认；提案是 M2/M3 已有能力，未看到明显半成品 | 下轮：提案页确认 `mxif1wqt` 的提案后复测 |
| 项目数很多时「新建后不跳转」的实际观感 | 本轮只有 2 个项目，新卡片仍在首屏；数量多时的坑未实测 | 下轮补 5+ 项目或用 seed 复测 |
| 群聊 @ 多角色、改名等会话能力 | 本轮项目没有有效组织，@ 列表为空，无法进入 | 下轮组织确认后测 |

## 下轮计划

- 提案页：确认 `mxif1wqt` 的框架提案（两份 pending：`prop_2f8b...` 预计因缺 role.yaml 失败，`prop_ba169...` 带全角色文件；先确认失败路径是否给人话，再确认有效的那份），确认后回到对话页看角色数、@ 列表、群聊入口。
- 复测 B6：批准不完整提案应失败且保留原文件——验证错误文案和提案状态是否符合预期。
- 复测存疑池「多轮 bootstrap 重复提案」：提案确认后再发消息，是否还会持续生成提案；以及两份 pending 的取舍体验。
- 任务页/验收页按范围放开后再测（本轮未碰，不当缺陷）。
- 现有 spec 沙盒化改造清单（如需回归）：把 baseURL/API 地址、demo 项目 ID、seed python 路径参数化，随后挑 `mention-popup`、`composer-prefs` 先跑。
- 继续观察新建项目：空项目、特殊名称（表情/超长/斜杠）、目录不存在等错误文案。

## 下轮注意事项（环境）

- 直接 `pnpm.cmd exec playwright ...` 会触发 pnpm 因 node_modules 大小写路径差异要求重装（非 TTY 直接失败）；本轮用 `node node_modules/@playwright/test/cli.js test ...` 绕过。
- Vite 默认只绑 `::1`，Playwright 的 `127.0.0.1` 连不上；沙盒启动加了 `--host 127.0.0.1`（见 `workspace/run-frontend.ps1`）。
- 后端读 `workspace/settings.yaml` 的默认模型只认 `default:` 段；改配置后无需重启（每次请求重新读）。


---

## 第 2 轮：提案确认闭环（2026-12-11，追加）

范围：只测提案列表 → 提案详情 → 批准并应用（坏/好两份）→ 应用后对话页/组织页。未测“编辑提案”流程（失败后提案变为终态，没机会补测）。

### 实测结果

| 路径 | 结果 | 备注 |
| --- | --- | --- |
| 提案列表 /projects/mxif1wqt/proposals | 通过 | 两份 pending 都显示，原因/文件数/时间可见 |
| 坏提案 prop_2f8b5e7b1a4996cf（缺 role.yaml） | 通过（失败路径符合预期） | 点“批准并应用”后状态变“应用失败”，错误可见：缺少 role.yaml（每个缺失角色重复一次，共 4 次）；框架仍 missing，无半落盘 |
| 好提案 prop_ba169023a47d42f6（带 4 个 role.yaml） | 失败（新问题） | 也变“应用失败”：boundaries.write 必须是列表，但提案里写成了字符串（如 .spindle/roles/root-manager/MEMORY.md）；4 个角色都一样。框架仍 missing |
| 应用后对话页 | 阻塞 | 框架没落成，仍显示“未初始化”，@ 按钮不可见 |
| 组织页 /projects/mxif1wqt/org | 不友好 | 框架 missing 时直接落到项目列表页，没有说明为什么进不去组织页 |

### 发现清单（待你挑是否建 Issue）

- B7 P2：总指挥产出的框架提案 role.yaml 字段形状不合法（boundaries.write 为字符串，schema 要求列表），确认后失败。证据：prop_ba169023a47d42f6 应用失败，错误“角色 root-manager/executor/checker/documenter 的 boundaries.write 必须是列表”；提案内容见 workspace/evidence/round1-api-snapshot.json。根因与 #7 同类：ProposalService.create 入库前不做完整框架 schema 校验；同时也说明给模型的组织/角色格式约束不够硬。建议：可作为 #7 补充用例，或单独建 Issue。
- B8 P3：提案应用失败后点“去组织页”落到项目列表，没有解释。证据：workspace/evidence/beta2-05c-good.png、beta2-08b-org.png。
- B9 P3：应用失败错误重复拼接（同一条错按角色重复 4 次连成一长串）。证据：workspace/evidence/beta2-03c-bad.png、beta2-05c-good.png。

### 本轮确认的正向点

- #7 描述的失败路径真实存在但没半落盘：坏提案确认后被标记失败，项目框架仍是 missing，没有把残缺 .spindle/ 写进去。
- 失败原因有展示（虽然重复且不够友好），不是静默失败。

### 阻塞/影响下一轮

- mxif1wqt 两份 pending 提案都已失败且不可再确认，项目卡在“未初始化”。第 3 轮（框架就绪后的对话工作台）无法在这个项目继续。
- 需要你决策下一步：A) 先修 #7/B7 让模型能产出可通过校验的提案，再新建项目走通确认；B) 我在沙盒里手工补一份合法提案（仅沙盒数据，不改产品代码）推进后续体验；C) 先跳过第 3 轮，继续测第 7 轮设置/项目管理等不依赖框架确认的页面。

（注：本文件前面第 1 轮部分存在编码乱码，后续需整理；第 2 轮记录以本段为准。）


---

## 第 3 轮（bootstrap 再次尝试，2026-12-11，追加）

范围：按你的要求走 C，在 mxiepavb（已有空项目）里再次触发总指挥设计框架。

### 实测结果

- 入口：/projects/mxiepavb 对话页，发送“请先看看这个项目，然后帮我设计一套合适的角色组织框架”。
- 模型真实调用成功（nvidia/nemotron-3.5-lightning-30b-a3b），有思考轨迹和工具调用。
- 但总指挥把一次 bootstrap 拆成了 4 份提案（都 pending、都入库）：
  1. prop_ed7dab9e2d6385ed framework_create：只有 .spindle/project.yaml（缺 organization.yaml / roles）
  2. prop_6dae10879d24b08c organization_update：只有 .spindle/organization.yaml（1 个 root-1）
  3. prop_7e93a57c70ce06a8 role_create：root-1 role.yaml（boundaries.write 是字符串，不是列表）
  4. prop_afd1fdcd52f931bf role_create：executor-1 role.yaml（boundaries.write 是字符串，不是列表）
- 聊天消息里只挂了最后一个提案链接（prop_afd1fdcd52f931bf · 查看变更），另外 3 份只能去提案列表页才看得到。
- 提案列表页能看到 4 份 pending，但类型/内容对新项目来说不成套、不可按正常顺序确认。

### 发现清单（待你挑是否建 Issue）

- B10 P2：空项目 bootstrap 被拆成多份碎片提案（framework_create 不完整 + organization_update/role_create 混入），且系统全部接受入库；用户无法按正常流程一次确认出可用框架。根因与 #7 同类（入库前缺少完整性/上下文校验），也暴露模型工具使用约束不足。证据：beta3-05-proposals-list.png、beta3-06-chat-after.png、DB change_proposals 记录。
- B11 P3：一轮里实际创建了 4 份提案，但聊天气泡只显示最后 1 个“查看变更”链接，其余 3 份无入口提示。证据：beta3-06-chat-after.png（消息只链到 prop_afd1fdcd52f931bf）。
- 再次确认 B7：本轮生成的 role.yaml 里 boundaries.write 仍是字符串，不是列表。

### 阻塞

- mxiepavb 也被 4 份碎片提案卡住（未初始化）。目前两个测试项目都没有可用框架。
- 第 3 轮“框架就绪后的对话工作台”及后续依赖框架的流程，无法通过自然路径继续；除非你允许我在沙盒里手工造一份合法提案/框架数据（仅沙盒），或先修 #7/B7/B10。


---

## 第 4 轮：复检 #6-#10 + 自然 bootstrap 恢复（2026-12-11，追加）

### 复检结论
- #6 通过：新建项目后自动进入对话页（证据 recheck-issue6-after-create.png）。
- #7 通过：缺 role.yaml / boundaries.write 非列表 / 框架缺失时碎片提案均被 create 拦截，不入库（代码级实测）；自然 bootstrap 也产出单份完整 framework_create。
- #8 通过：失败提案页按钮改为“返回提案列表”，落到提案列表并有“框架仍未生效”说明。
- #9 通过：失败错误去重、按角色分行标注。
- #10 通过（新逻辑）：前端支持 proposal_ids 全量展示并兼容旧单 proposal_id；旧历史消息因只存单 id 仍显示 1 条（旧数据限制）。

### 新进展
- 用新建项目“复检6临时项目”（id=6）走通自然 bootstrap：总指挥产出 1 份完整 framework_create（project.yaml + organization.yaml + 3 个 role.yaml，boundaries.write 为列表），已批准并应用，框架 valid。
- 框架就绪后对话可正常回复、@ 可见真实角色（执行官/检查官）。

### 项目池补充
- 复检6临时项目（id=6）：框架就绪，可用于后续编排/任务/验收链路测试。

### 下一步
- 继续第 4/5/6 轮：框架就绪后的对话工作台细项、总指挥编排主链、验收/复盘/任务动作。


---

## 第 5 轮：对话工作台细项 + 编排主链冒烟（2026-12-11，追加）

### 对话工作台（project 6，框架就绪）
- 模型选择器可打开，显示当前模型（nvidia/nemotron-3.5-lightning-30b-a3b）。OK。
- 思考档位选择器可打开，显示“正在探测该模型支持的档位...”后出现“默认/交给厂商”。OK（探测有短暂等待）。
- 用量条可见并更新（观察到 29.3% -> 32.8%）。OK。
- 运行中刷新：会话内容保留，状态恢复（看到“运行中/思考中”继续）。OK。
- 观察：运行中未见可点击的停止/中断按钮（可见按钮为总指挥/用量/@/模型/默认/发送/侧栏；“中断 / 附件（即将支持）”只是输入提示文案）。待再确认是否设计如此或遗漏。

### 编排主链冒烟
- 让总指挥创建任务：创建 README.md（executor-1 执行，checker-1 审查，now）。
- 结果：task_eddff525caf6 已创建，状态 supervising，attempt=3；项目目录里没有 README.md；supervision detail 为空（无 review/summary/artifacts）。说明任务链路有推进但结果未落地、状态对用户不够可解释（待深挖：是模型执行问题还是产品流转/反馈问题）。

### 证据
- workspace/evidence/round4b-01-initial.png ~ round4b-07-running-check.png
- workspace/evidence/round5-01-tasks-tab.png
