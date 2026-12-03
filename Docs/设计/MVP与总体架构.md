# MVP 与总体架构

> 定位：定义 Spindle 首个可运行版本的范围、技术形态与核心机制，作为工程实现的基线。

## 1. 目标与边界

### 1.1 MVP 要验证的闭环

单机、单用户、单项目下，跑通一条完整的组织协作链路：

1. 人向总指挥提出需求。
2. 总指挥分析需求，创建任务并按组织关系指派执行角色。
3. 执行角色在自己的职责边界内产出工件，提交报告。
4. 总指挥安排检查角色验收；不通过则由原角色返工，直到通过。
5. 结果提交给人，人完成最终确认。
6. 过程中的经验写回执行角色与项目教训，在下一次任务中生效。

MVP 用文档类项目验证（如撰写产品说明），不依赖代码执行；代码类项目的受控命令执行放在后续里程碑。

### 1.2 MVP 范围

| 范围内 | 说明 |
| --- | --- |
| 本地服务 + Web UI | FastAPI 服务 + React 前端，仅监听 127.0.0.1 |
| 单项目完整闭环 | 总指挥、执行角色、检查角色各一 |
| 角色与组织 | YAML 定义，组织树，汇报关系，契约字段占位 |
| 任务流转 | 创建、指派、执行、提交、验收、返工、人确认 |
| 工件管理 | 角色目录内的文件产出与引用 |
| 经验沉淀 | 角色记忆 + 项目级教训 |
| 事件与审计 | 追加式事件流，UI 实时刷新与历史回看 |
| 模型接入 | 通过配置切换 OpenAI 兼容、Anthropic、Ollama 等 |

| 范围外 | 原因 |
| --- | --- |
| 多用户与权限系统 | 本地单用户，先验证组织机制 |
| 云端部署与远程访问 | 后续产品化 |
| 任意 shell / 代码执行 | 需要沙箱与安全边界，放到 M3 |
| 可视化组织编辑器 | MVP 用 YAML + 只读组织图 |
| 临时会议与点名角色直聊 | 先跑通唯一对接人模式，后续扩展 |
| 角色市场、模板市场 | 非闭环必需 |
| 向量检索与长期记忆库 | 先用文件记忆，规模上来再引入 |
| 多模型自动路由 | 先按角色配置模型 |

### 1.3 非目标

- 不追求全自动无人值守：关键节点必须有人确认。
- 不把组织决策交给 LLM 自由发挥：组织结构与任务状态由确定性代码维护。

## 2. 技术选型

| 领域 | 选择 | 说明 |
| --- | --- | --- |
| 后端语言 | Python 3.11+ | DeepAgents 要求 Python >= 3.11 |
| Web 框架 | FastAPI + Uvicorn | REST + SSE，类型清晰，开发快 |
| Agent 框架 | DeepAgents（LangGraph runtime） | 内置规划、子代理、虚拟文件系统、记忆、技能、流式事件、检查点 |
| 前端 | React + TypeScript + Vite | 与后端仅通过 HTTP/SSE 契约耦合 |
| 前端数据层 | TanStack Query + EventSource | 请求缓存与事件驱动刷新 |
| 样式 | Tailwind CSS | 快速搭建，不引入重型组件库 |
| 运行态存储 | SQLite | 单机零部署，存任务、运行、事件 |
| 项目资产 | 文件系统 | 角色定义、工件、记忆随项目走，可纳入 Git |
| Agent 状态 | LangGraph SQLite checkpointer | 会话与运行可恢复、可审计 |
| 包管理 | uv（后端）、pnpm（前端） | 锁定版本，安装快 |
| 运行形态 | 本地服务 + 浏览器 | 首版不做桌面壳 |

选型原则：

- 组织与任务编排必须确定性、可审计，LLM 只在角色边界内做判断。
- 项目资产以文件为单一真相源，运行态数据才进数据库。
- DeepAgents 的能力通过一层适配器接入，避免框架升级影响领域模型。

## 3. 总体架构

```mermaid
flowchart TB
    UI[Web UI<br/>React + TS]
    API[API 层<br/>FastAPI / REST / SSE]
    ORCH[编排层<br/>组织·任务状态机·调度]
    RT[角色运行时<br/>DeepAgents 适配器]
    MODEL[模型接入<br/>init_chat_model]
    WF[项目工作区<br/>角色·工件·记忆]
    DB[(SQLite<br/>任务·运行·事件)]
    CK[(Checkpointer<br/>会话状态)]

    UI <-->|HTTP / SSE| API
    API --> ORCH
    ORCH --> RT
    RT --> MODEL
    RT --> WF
    ORCH --> DB
    RT --> CK
    ORCH -->|读定义 / 写事件| WF
```

| 层 | 职责 |
| --- | --- |
| Web UI | 组织视图、总指挥对话、任务与事件展示、人工审批 |
| API | 鉴权占位、参数校验、REST 资源、SSE 推送 |
| 编排层 | 组织与角色注册、任务状态机、派单与调度、验收与升级 |
| 角色运行时 | 组装角色提示词与工具、启动运行、转发流式事件、写回记忆 |
| 存储 | 工作区文件为项目资产真相源，SQLite 为运行态真相源 |

关键边界：任务状态只能由编排层修改；角色和 LLM 通过工具提交结果，不直接改数据库。

## 4. 角色与 DeepAgents 的映射

角色在逻辑上是框架的 subagent：受总指挥调度、拥有独立上下文与状态。但实现上不直接复用 DeepAgents 的临时 `task` 子代理，而是由编排层为每次任务启动独立 run，原因有三点：

- 组织角色需要持久身份、记忆与成长，临时子代理运行结束即消失。
- 任务状态、验收与返工必须由确定性代码控制，不能交给父代理自行决定。
- 每次运行需要独立的 thread、审计与恢复能力。

| Spindle 概念 | DeepAgents 机制 | 说明 |
| --- | --- | --- |
| 角色定义 | system_prompt + tools | 每次运行由 `role.yaml` 组装 |
| 角色经验 | 提示词注入（`MEMORY.md`） | 运行前由适配器读取并拼入，运行后可写回 |
| 角色技能 | skills（`SKILL.md`） | 按需加载，M3 启用 |
| 角色工作区 | FilesystemBackend + permissions | 根目录为项目工作区，写权限限制在角色目录 |
| 单次角色执行 | deep agent run + checkpointer | thread 绑定任务、角色与尝试次数 |
| 角色内部子任务 | subagents | 仅在一次运行内存在，不进入组织 |
| 运行过程 | streaming events | 转为 SSE 推送前端 |
| 敏感工具调用 | interrupt_on | 暂停等待人批准后恢复 |

角色类型（MVP）：`commander`、`executor`、`checker`。`type` 字段可扩展，具体行为由运行时 profile 决定。

总指挥有内置默认定义；项目中的 `roles/commander/role.yaml` 可覆盖，冲突时项目定义优先。

## 5. 核心数据模型

### 5.1 项目工作区

```text
workspace/
  projects/
    <project-id>/
      project.yaml
      organization.yaml
      roles/
        commander/
          role.yaml
          MEMORY.md
        writer/
          role.yaml
          MEMORY.md
          artifacts/
        reviewer/
          role.yaml
          MEMORY.md
          artifacts/
      lessons.md
```

| 路径 | 用途 |
| --- | --- |
| `project.yaml` | 项目元信息、默认模型、工作区设置 |
| `organization.yaml` | 组织树与汇报关系，可版本化、可回退 |
| `role.yaml` | 角色定义，单一真相源 |
| `MEMORY.md` | 角色经验，随角色走 |
| `artifacts/` | 角色产出的工件 |
| `lessons.md` | 项目级共享教训 |

运行态数据库不复制角色定义与工件，只保存路径引用；数据库中的角色记录是可重建的索引。

### 5.2 角色定义

```yaml
id: writer
name: 文档工程师
type: executor
reports_to: commander
model: inherit

mission: 按任务要求产出结构清晰、可验收的文档工件。

responsibilities:
  - 理解任务与验收标准
  - 在 artifacts/ 下产出与修订工件
  - 提交自检报告

boundaries:
  read:
    - "**"
  write:
    - "roles/writer/artifacts/**"
    - "roles/writer/MEMORY.md"

contracts:
  provides:
    - 可供审阅的文档工件
  depends_on:
    - 总指挥下发的任务与验收标准

skills: []
```

- 编辑态：人编辑 `role.yaml`，关注职责、边界、契约。
- 运行态：系统组装提示词、工具与权限，关注可执行。
- 同一字段按态取用；技能、资源可以只在一态生效。
- 角色不能自行修改 `role.yaml`；定义变更由总指挥提议、人确认。

### 5.3 运行态数据

| 表 | 关键字段 | 用途 |
| --- | --- | --- |
| `projects` | id, name, workspace_path | 项目登记 |
| `roles` | id, project_id, name, type, reports_to, definition_path | 角色索引，定义以文件为准 |
| `tasks` | id, project_id, title, state, assignee_role_id, reviewer_role_id, acceptance_criteria, parent_task_id | 任务与组织链路 |
| `runs` | id, task_id, role_id, thread_id, status, attempt, started_at, ended_at | 单次角色执行 |
| `events` | id, project_id, task_id, run_id, type, actor_role_id, payload, created_at | 追加式事件流 |

约束：

- 所有查询必须带 `project_id`，防止跨项目串扰。
- 任务状态只能通过状态机迁移，非法迁移直接报错。
- 事件只追加，不更新、不删除；任务状态可由事件流重建。

### 5.4 任务状态机

```mermaid
stateDiagram-v2
    [*] --> created
    created --> assigned: 总指挥指派
    assigned --> running: 调度启动
    running --> submitted: 角色提交
    submitted --> reviewing: 安排检查
    reviewing --> rework: 不通过
    rework --> running: 原角色返工
    reviewing --> awaiting_human: 检查通过
    awaiting_human --> accepted: 人确认
    awaiting_human --> rework: 人驳回
    accepted --> [*]
    running --> blocked: 执行失败
    blocked --> assigned: 重试或改派
    blocked --> escalated: 上报人
    escalated --> assigned: 人拍板继续
    escalated --> [*]: 终止
```

- 每次状态变更写入事件，记录操作者与原因。
- `accepted` 之后触发经验回写。

### 5.5 事件

| 事件类型 | 触发时机 |
| --- | --- |
| `task.created` | 总指挥创建任务 |
| `task.assigned` | 任务指派给角色 |
| `run.started` | 角色运行开始 |
| `run.message` | 角色输出消息 |
| `run.tool` | 角色调用工具 |
| `run.completed` | 角色运行成功 |
| `run.failed` | 角色运行失败 |
| `task.submitted` | 角色提交结果 |
| `review.requested` | 安排检查 |
| `review.rejected` | 验收不通过 |
| `review.passed` | 验收通过 |
| `task.awaiting_human` | 进入人确认 |
| `task.accepted` | 人确认验收 |
| `lesson.recorded` | 经验写入 |
| `role.created` | 新建角色 |
| `organization.changed` | 组织调整 |

事件 `payload` 使用 JSON，保留原始结构；SSE 帧以事件 id 作为 `Last-Event-ID`，支持断线重放。

## 6. 运行机制

### 6.1 完整时序

```mermaid
sequenceDiagram
    actor H as 人
    participant C as 总指挥
    participant O as 编排层
    participant E as 执行角色
    participant R as 检查角色
    participant S as 存储

    H->>C: 提出需求
    C->>O: create_task + assign
    O->>S: 写任务与事件
    O->>E: 启动执行 run
    E->>E: 在边界内产出工件
    E-->>O: submit_report
    O->>C: 通知任务已提交
    C->>O: request_review
    O->>R: 启动检查 run
    R-->>O: 验收结论
    alt 不通过
        O->>C: 通知返工
        C->>O: 指派原角色返工
    else 通过
        O->>C: 进入人确认
        C->>H: 汇总与差异
        H->>O: 确认验收
        O->>E: 回写经验
    end
```

### 6.2 调度与触发

- 总指挥常驻一个会话线程；任务事件到达时，编排层把事件作为系统消息追加，触发总指挥下一轮。
- 角色运行是独立后台 run，不阻塞 API；同一角色默认串行，不同角色可并行。
- run 失败进入 `blocked`，由总指挥决定重试、改派或上报；每次重试 `attempt + 1`，使用新的 thread。
- MVP 并发上限可配置，默认同时 2 个 run。

### 6.3 上下文与记忆

角色提示词按以下顺序组装：

1. 角色定义（职责、边界、契约）。
2. 项目背景与组织位置。
3. 角色 `MEMORY.md`。
4. 项目 `lessons.md` 的相关条目。
5. 当前任务、验收标准与依赖工件引用。

- 工件内容按需读取，不整篇塞进提示词。
- 长任务依赖 DeepAgents 自带的摘要与上下文卸载，不手工裁剪。
- 角色记忆每次运行前重新加载，运行结束后由 `record_lesson` 工具写回。

### 6.4 经验回流

- 检查角色在验收结论中给出失败原因与改进建议。
- 总指挥在任务结束后调用 `record_lesson`，写入执行角色 `MEMORY.md` 与项目 `lessons.md`。
- 角色可以自己记录过程经验，但不能自行修改 `role.yaml`。
- 经验条目包含：场景、问题、有效做法、适用范围；避免流水账。
- 升级链：角色先自我调整；无法解决时提交上级，逐级到总指挥，再到人；全程不替换角色。

### 6.5 人工介入

- 最终验收是任务状态，不依赖 LLM 自觉。
- 敏感工具（越界写文件、执行命令、外部请求）通过 `interrupt_on` 暂停，UI 批准后恢复。
- 人可在关键节点驳回、改派或终止；需要暂停时由编排层中止当前 run。操作全部落事件。

### 6.6 失败处理

| 情况 | 处理 |
| --- | --- |
| 模型调用失败 | 自动重试 2 次，仍失败则 `run.failed` |
| 角色超时 | 标记 `blocked`，保留现场与已产出工件 |
| 验收不通过 | 回到 `rework`，原角色带检查意见重跑 |
| 角色无法完成 | 总指挥判断：加技能、调组织或上报人 |
| 状态不一致 | 以事件流重建，提供一致性检查脚本 |

## 7. API 与前端

### 7.1 API 草案

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/projects` | 项目列表 |
| POST | `/api/projects` | 创建项目 |
| GET | `/api/projects/{id}/organization` | 组织树 |
| GET | `/api/projects/{id}/roles/{role_id}` | 角色详情 |
| GET | `/api/projects/{id}/tasks` | 任务列表 |
| GET | `/api/tasks/{id}` | 任务详情与事件 |
| POST | `/api/projects/{id}/chat` | 给总指挥发消息，返回 202，输出经 SSE 推送 |
| GET | `/api/projects/{id}/events` | SSE 事件流 |
| POST | `/api/tasks/{id}/accept` | 人确认验收 |
| POST | `/api/tasks/{id}/reject` | 人驳回 |
| POST | `/api/tasks/{id}/reassign` | 人改派负责人 |
| POST | `/api/runs/{id}/resume` | 恢复暂停的工具调用 |

### 7.2 SSE 约定

- 事件帧包含 `id`、`type`、`data`，`data` 为事件 JSON。
- 支持 `Last-Event-ID` 断线重放。
- 前端按项目订阅，收到事件后失效对应的 Query 缓存。

### 7.3 页面

| 页面 | 内容 |
| --- | --- |
| 组织 | 组织树、角色卡片、汇报关系、契约摘要 |
| 对话 | 与总指挥的会话、任务卡片、审批操作 |
| 任务 | 按状态分组的列表或看板 |
| 任务详情 | 状态轨迹、事件时间线、工件、检查意见 |
| 角色详情 | 定义、记忆、工件、参与过的任务 |

MVP 不做拖拽编排；组织调整先通过 YAML 与表单完成。

## 8. 工程结构

```text
Spindle/
  backend/
    pyproject.toml
    spindle/
      api/          # 路由、SSE、依赖注入
      core/         # 配置、数据库、事件总线
      domain/       # 项目、角色、组织、任务、状态机
      orchestrator/ # 派单、调度、验收、人工确认
      runtime/      # DeepAgents 适配器、提示词、工具
      storage/      # 工作区与 SQLite
    tests/
  frontend/
    package.json
    src/
      api/
      components/
      pages/
      state/
  workspace/        # 本地项目数据，默认不纳入 Git
  Docs/
```

- 后端按领域分层，编排层不依赖 FastAPI，便于测试。
- `runtime` 是唯一直接依赖 DeepAgents 的模块，框架升级只改这一层。
- 前端不感知 DeepAgents，只消费 API 与事件。
- 工作区路径由 `SPINDLE_HOME` 覆盖，默认 `./workspace`。

## 9. MVP 功能清单

| 优先级 | 功能 |
| --- | --- |
| 必须 | 创建项目，生成总指挥与组织文件 |
| 必须 | 与总指挥对话，创建任务并指派 |
| 必须 | 执行角色运行并产出工件 |
| 必须 | 检查角色验收与返工循环 |
| 必须 | 人工最终确认 |
| 必须 | 事件流与任务详情 |
| 必须 | 角色记忆与项目教训写回 |
| 必须 | 配置化模型接入 |
| 应该 | 多项目创建与切换 |
| 应该 | 组织图只读展示 |
| 应该 | 运行失败重试与 `blocked` 处理 |
| 可以 | 角色定义表单编辑 |
| 可以 | 工件 diff 查看 |
| 暂不 | shell 执行、沙箱、向量记忆、权限系统、云端 |

## 10. 里程碑

| 里程碑 | 交付 | 退出标准 |
| --- | --- | --- |
| M0 骨架 | FastAPI + React + SQLite + 工作区初始化 | 能创建项目、加载角色 YAML、打开组织页 |
| M1 单角色闭环 | 总指挥 + 执行角色、任务创建/执行/提交、SSE | 一个任务能从需求走到 `submitted`，工件落盘 |
| M2 验收闭环 | 检查角色、返工、人确认、经验回写 | 完整闭环跑通，刷新后状态可恢复 |
| M3 扩展 | 受限命令执行/沙箱、技能、多项目完善、组织调整 | 代码类项目可运行测试，技能可加载 |

MVP 验收以 M2 为准。

## 11. 验收方式

后端：

- 状态机单测覆盖所有合法与非法迁移。
- 用 fake model 驱动编排集成测试，跑通「创建 → 执行 → 验收不通过 → 返工 → 通过 → 人确认」。
- 事件重放测试：从事件流重建任务状态，与数据库一致。

前端：

- TypeScript 类型检查与生产构建通过。
- SSE 断线重连与 `Last-Event-ID` 重放测试。
- 关键页面组件测试。

端到端：

- 新建项目，向总指挥提出一个文档需求。
- 观察执行角色产出、检查角色驳回、返工、通过。
- 人确认后检查角色 `MEMORY.md` 与 `lessons.md` 已更新。
- 重启服务，任务与事件仍可查看。

## 12. 风险与对策

| 风险 | 影响 | 对策 |
| --- | --- | --- |
| DeepAgents API 迭代快 | 升级破坏 | 锁定版本，`runtime` 适配层隔离 |
| 角色持久性与临时子代理冲突 | 角色成长难落地 | 记忆存文件，每次运行重新组装；组织身份由 Spindle 维护 |
| LLM 不按流程走 | 任务卡住或越权 | 状态机与工具白名单约束，关键节点人确认 |
| 长任务上下文膨胀 | 质量下降、成本上升 | 工件按需读取，依赖框架摘要与卸载 |
| 多项目数据串扰 | 隔离失效 | 全链路校验 `project_id`，文件权限限制在工作区 |
| Windows 路径与编码 | 运行异常 | 内部统一 POSIX 虚拟路径，落盘用 `pathlib`，UTF-8 |
| 本地命令执行安全 | 破坏环境 | MVP 不开放；后续沙箱 + 白名单 + 工作区 jail |

## 13. 待确认决策

| 决策 | 当前默认 | 说明 |
| --- | --- | --- |
| 默认模型 | 待定 | 需选一个支持工具调用、性价比合适的供应商 |
| 项目工作区位置 | `./workspace` | 可用 `SPINDLE_HOME` 覆盖 |
| 角色定义字段 | 本文 5.2 | M0 定稿 JSON Schema |
| 前端组件库 | Tailwind + 原生组件 | 需要时再引入 shadcn/ui |
| 代码执行 | M3 | MVP 用文档类项目验收 |
| 多项目 | 架构支持，UI 简化 | 至少保证 `project_id` 隔离 |

## 14. 下一步

1. 评审本文，确认第 13 节决策。
2. 进入 M0：初始化 `backend/` 与 `frontend/`，实现项目创建、角色加载与组织页。
3. M0 完成后先用 fake model 跑通编排测试，再接真实模型。
