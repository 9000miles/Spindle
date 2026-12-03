# MVP 与总体架构

> 定位：定义 Spindle 首个可运行版本的范围、技术形态与核心机制，作为工程实现的基线。

## 1. 目标与边界

### 1.1 MVP 要验证的闭环

单机、单用户、单项目下，跑通一条完整的组织协作链路：

1. 人向总指挥提出需求。
2. 总指挥分析需求，创建任务并按组织关系指派执行角色。
3. 执行角色在自己的职责边界内产出工件，提交报告。
4. 总指挥安排检查角色验收；不通过时先复盘任务定义与指派，再由原角色返工，直到通过。
5. 结果提交给人，人完成最终确认。
6. 过程中的经验写回执行角色与项目教训，在下一次任务中生效。

MVP 入口有两种：新建项目，或选择现有项目目录。打开项目默认进入总指挥会话；总指挥检查角色框架，未创建则先给出方案、经人确认后创建，再进入闭环。

MVP 用文档类项目验证（如撰写产品说明），不依赖代码执行；代码类项目的受控命令执行放在后续里程碑。

### 1.2 MVP 范围

| 范围内 | 说明 |
| --- | --- |
| 本地服务 + Web UI | FastAPI 服务 + React 前端，仅监听 127.0.0.1 |
| 单项目完整闭环 | 总指挥、执行角色、检查角色各一 |
| 项目接入 | 新建项目，或选择现有目录；由总指挥检查并创建角色框架 |
| 总指挥会话 | 每项目唯一，打开项目默认进入 |
| 角色与组织 | YAML 定义，组织树，汇报关系，契约字段占位 |
| 任务流转 | 创建、指派、执行、提交、验收、返工、人确认 |
| 工件管理 | 按项目规范落盘，角色按写边界负责 |
| 经验沉淀 | 角色记忆 + 项目级教训 |
| 事件与审计 | 追加式事件流，UI 实时刷新与历史回看 |
| 并发调度 | 运行队列、并发上限、写路径锁 |
| 模型接入 | 通过配置切换 OpenAI 兼容、Anthropic、Ollama 等 |

| 范围外 | 原因 |
| --- | --- |
| 多用户与权限系统 | 本地单用户，先验证组织机制 |
| 云端部署与远程访问 | 后续产品化 |
| 多机分布式调度 | 先做单机异步队列，后续扩展 |
| 任意 shell / 代码执行 | 需要沙箱与安全边界，放到 M3 |
| 可视化组织编辑器 | MVP 用 YAML + 只读组织图 |
| 临时会议与点名角色直聊 | 先跑通唯一对接人模式，后续扩展 |
| 普通 Agent 会话 | 后续单独设计，MVP 只保留总指挥会话 |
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
| 运行态存储 | SQLite（MVP） | 单机零部署；并发上量后切 PostgreSQL |
| 项目资产 | 文件系统 | 角色定义与记忆在 `.spindle/`，交付工件按项目规范放置 |
| Agent 状态 | LangGraph SQLite checkpointer（MVP） | 会话与运行可恢复、可审计；上量后切 PostgreSQL |
| 并发控制 | 编排层运行队列 + 限流 | 控制跨任务并发，不依赖框架默认值 |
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
    WF[项目目录<br/>.spindle 元数据·工件]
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
| 角色定义 | system_prompt + tools | 每次运行由 `.spindle/roles/<id>/role.yaml` 组装 |
| 角色经验 | 提示词注入（`MEMORY.md`） | 读取 `.spindle/roles/<id>/MEMORY.md`，运行后可写回 |
| 角色技能 | skills（`SKILL.md`） | 按需加载，M3 启用 |
| 角色工作区 | FilesystemBackend + permissions | 根目录为项目工作区，写权限限制在角色声明的项目路径 |
| 角色产出 | 项目文件 | 按项目规范落盘，归属由 `role.yaml` 写边界表达，不由目录归属表达 |
| 单次角色执行 | deep agent run + checkpointer | thread 绑定任务、角色与尝试次数 |
| 角色内部子任务 | subagents | 仅在一次运行内存在，不进入组织 |
| 运行过程 | streaming events | 转为 SSE 推送前端 |
| 敏感工具调用 | interrupt_on | 暂停等待人批准后恢复 |

角色类型（MVP）：`commander`、`executor`、`checker`。`type` 字段可扩展，具体行为由运行时 profile 决定。

总指挥有内置默认定义；项目中的 `.spindle/roles/commander/role.yaml` 可覆盖，冲突时项目定义优先。

## 5. 核心数据模型

### 5.1 项目工作区

```text
workspace/
  projects.yaml
  projects/
    <project-id>/
      .spindle/
        project.yaml
        organization.yaml
        lessons.md
        roles/
          commander/
            role.yaml
            MEMORY.md
          writer/
            role.yaml
            MEMORY.md
        runtime/
          state.db
          checkpoints.db
      docs/
      src/
      tests/
```

| 路径 | 用途 |
| --- | --- |
| `.spindle/project.yaml` | 项目元信息、工件规范、默认模型、Spindle 版本 |
| `.spindle/organization.yaml` | 组织树与汇报关系，可版本化、可回退 |
| `.spindle/roles/<role>/role.yaml` | 角色定义，单一真相源 |
| `.spindle/roles/<role>/MEMORY.md` | 角色经验，随角色走 |
| `.spindle/lessons.md` | 项目级共享教训 |
| `.spindle/runtime/` | 任务、运行、事件、检查点，默认不进 Git |
| `docs/`、`src/`、`tests/` | 项目交付工件，按项目规范放置 |

约定：

- `.spindle/` 只放 Spindle 元数据，不放交付工件；代码、文档、测试、剧本等按项目自身规范放在项目根下。
- 具体目录由项目类型决定：软件项目用 `src/`、`tests/`，文档项目用 `docs/`，影视项目用剧本、分镜等目录；Spindle 不强制统一布局。
- `.spindle/project.yaml` 的 `artifact_roots` 声明工件根路径，角色 `boundaries.write` 引用这些路径。
- 角色定义、组织图、经验教训纳入 Git；`.spindle/runtime/` 加入 `.gitignore`。
- `workspace/projects.yaml` 只做项目登记，项目内部以 `.spindle/project.yaml` 为准。
- 运行态数据库不复制角色定义与工件，只保存路径引用；角色记录是可重建的索引。
- 现有项目保持原路径，不复制到 `workspace/`；`.spindle/` 直接生成在原目录，项目文件不移动。

```yaml
# .spindle/project.yaml
spindle_version: 1
id: demo
name: 产品说明
origin: existing          # new | existing
artifact_roots:
  docs: docs/
  src: src/
  tests: tests/
```

```yaml
# workspace/projects.yaml
projects:
  - id: demo
    name: 产品说明
    path: projects/demo    # 托管项目，相对 workspace
    managed: true
  - id: legacy
    name: 现有系统
    path: D:/work/legacy   # 接入项目，绝对路径
    managed: false
```

### 5.2 项目接入与总指挥会话

入口：

| 方式 | 行为 |
| --- | --- |
| 新建项目 | 系统创建目录并登记到 `workspace/projects.yaml`，不预写角色框架 |
| 接入现有目录 | 保持原路径，只登记；不移动、不复制项目文件 |

打开项目：

- 默认进入该项目唯一的总指挥会话。
- 总指挥会话启动时检查 `.spindle/` 角色框架：

| 状态 | 判断 | 行为 |
| --- | --- | --- |
| 已创建 | `.spindle/` 存在且 `project.yaml`、`organization.yaml`、`roles/` 校验通过 | 直接开始工作 |
| 未创建 | 无 `.spindle/` | 总指挥扫描项目，先给出组织/角色方案，人确认后创建 |
| 待修复 | `.spindle/` 存在但校验失败 | 总指挥提示修复，保留原文件；人确认后备份并修复 |

创建流程：

1. 总指挥读取项目结构、README、测试、Git 状态、现有 `AGENTS.md` 等规则文件。
2. 总指挥给出组织与角色方案，包含角色职责、`reports_to` 与 `boundaries`。
3. 人确认或调整方案。
4. 总指挥通过创建工具写入 `.spindle/`；只写 `.spindle/`，按需在 `.gitignore` 追加 `.spindle/runtime/`，不覆盖已有内容。
5. 校验通过后进入正常工作。

规则：

- 每个项目只有一个总指挥会话，打开项目默认进入；由 `(project_id, type=commander)` 唯一约束保证。
- 没有独立的 Spindle 模式开关；`.spindle/` 是否存在且有效，表示角色框架是否已创建。
- 新建项目首次打开时同样走总指挥创建流程。
- 接入外部目录不移动、不复制项目文件；创建框架只写 `.spindle/` 与必要的 `.gitignore` 条目。
- 重复接入同一路径时复用已有项目记录，不重复注册。
- 打开时校验 `spindle_version`；版本不兼容先备份，再迁移或提示修复。
- 前端通过后端目录浏览 API 选择目录；浏览器不直接读取本机路径。
- 目录浏览与接入 API 只允许本机访问；路径解析后校验真实目录，拒绝符号链接逃逸。
- 普通 Agent 会话暂不实现，后续单独设计。

界面流程：

1. 项目选择页新建项目，或打开现有目录。
2. 点击项目后直接进入总指挥会话。
3. 总指挥检查角色框架：未创建则给出方案并等待确认；待修复则提示修复；已创建则直接工作。
4. 框架创建或修复完成后，进入组织与任务视图。

### 5.3 角色定义

```yaml
id: writer
name: 文档工程师
type: executor
reports_to: commander
model: inherit

mission: 按任务要求产出结构清晰、可验收的文档工件。

responsibilities:
  - 理解任务与验收标准
  - 在项目规范路径下产出与修订工件
  - 提交自检报告

boundaries:
  read:
    - "**"
  write:
    - "docs/**"
    - ".spindle/roles/writer/MEMORY.md"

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
- 角色对工件的所有权由 `boundaries.write` 表达，不由目录归属表达。
- `.spindle/roles/<id>/` 只放定义与记忆，不放交付工件。
- `.spindle/runtime/` 不对角色开放；适配器在权限层统一排除。
- 多个角色写同一路径时由写路径锁串行，不靠目录隔离。
- 角色不能自行修改 `role.yaml`；定义变更由总指挥提议、人确认。

### 5.4 运行态数据

| 表 | 关键字段 | 用途 |
| --- | --- | --- |
| `sessions` | id, project_id, type, thread_id, created_at, last_active_at | 会话索引；总指挥每项目唯一 |
| `roles` | id, name, type, reports_to, definition_path | 角色索引，定义以文件为准 |
| `tasks` | id, title, state, assignee_role_id, reviewer_role_id, acceptance_criteria, parent_task_id, artifact_paths | 任务与组织链路 |
| `runs` | id, task_id, role_id, thread_id, status, attempt, started_at, ended_at | 单次角色执行，`status` 含 `queued`/`running`/`completed`/`failed` |
| `events` | id, task_id, run_id, type, actor_role_id, payload, created_at | 追加式事件流 |
| `path_locks` | path, task_id, run_id, acquired_at, expires_at | 并发写路径锁 |

约束：

- 每个项目独立使用 `.spindle/runtime/state.db`，项目之间不共享连接。
- `sessions` 对 `(project_id, type)` 建唯一索引；`type=commander` 每项目仅一条。
- 若后续合并为全局运行库，所有表必须补 `project_id` 并全链路校验。
- 任务状态只能通过状态机迁移，非法迁移直接报错。
- 事件只追加，不更新、不删除；任务状态可由事件流重建。
- 状态变更、事件与锁写入放在同一事务边界内，避免状态与审计不一致。

### 5.5 任务状态机

```mermaid
stateDiagram-v2
    [*] --> created
    created --> assigned: 总指挥指派
    assigned --> running: 调度启动
    running --> submitted: 角色提交
    submitted --> reviewing: 安排检查
    reviewing --> rework: 不通过（上级复盘后）
    rework --> running: 原角色返工
    reviewing --> awaiting_human: 检查通过
    awaiting_human --> accepted: 人确认
    awaiting_human --> rework: 人驳回
    accepted --> [*]
    running --> blocked: 执行失败
    blocked --> assigned: 复盘后重试/改派/拆任务
    blocked --> escalated: 复盘后上报人
    escalated --> assigned: 人拍板继续
    escalated --> [*]: 终止
```

- 每次状态变更写入事件，记录操作者与原因。
- 返工与上报前，上级必须完成复盘并记录 `supervision.reviewed` 事件；复盘结论随返工意见下发。
- `accepted` 之后触发经验回写。

### 5.6 事件

| 事件类型 | 触发时机 |
| --- | --- |
| `session.created` | 总指挥会话创建 |
| `framework.checked` | 总指挥检查角色框架 |
| `framework.proposed` | 总指挥给出创建或修复方案 |
| `framework.created` | 角色框架创建完成 |
| `framework.repair_requested` | 框架校验失败，提示修复 |
| `task.created` | 总指挥创建任务 |
| `task.assigned` | 任务指派给角色 |
| `run.queued` | 运行进入调度队列 |
| `run.started` | 角色运行开始 |
| `run.message` | 角色输出消息 |
| `run.tool` | 角色调用工具 |
| `run.completed` | 角色运行成功 |
| `run.failed` | 角色运行失败 |
| `task.submitted` | 角色提交结果 |
| `review.requested` | 安排检查 |
| `review.rejected` | 验收不通过 |
| `review.passed` | 验收通过 |
| `supervision.reviewed` | 上级完成管理复盘 |
| `path.lock_wait` | 写路径冲突，运行排队 |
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
        C->>C: 复盘任务定义与指派
        C->>O: 返工 / 改派 / 拆任务
    else 通过
        O->>C: 进入人确认
        C->>H: 汇总与差异
        H->>O: 确认验收
        O->>E: 回写经验
    end
```

首次打开项目时，总指挥先检查 `.spindle/` 角色框架；未创建或待修复时，先完成创建/修复，再进入任务时序。

### 6.2 调度、并发与触发

- 每个项目只有一个总指挥会话；打开项目或任务事件到达时，编排层把项目上下文与事件作为系统消息追加，触发总指挥下一轮。
- 编排层维护数据库支撑的运行队列，run 状态为 `queued` → `running` → `completed` / `failed`；任务依赖未满足时不入队。
- 同一角色默认串行，不同角色可并行；角色运行是独立后台 run，不阻塞 API。
- run 失败进入 `blocked`，由总指挥复盘后决定重试、改派、拆任务或上报；每次重试 `attempt + 1`，使用新的 thread。

并发事实：

- DeepAgents / LangGraph 没有固定的跨任务并发上限；`max_concurrency` 只约束单次图执行内部的并行分支与子代理。
- DeepAgents 同步子代理可并行但会阻塞父代理，异步子代理非阻塞；Spindle 的角色是独立顶层 run，不占用父代理的并发槽。
- 跨任务并发由 Spindle 编排层控制，不依赖框架默认值。
- 实际瓶颈通常是模型供应商的 RPM/TPM、429 限流、CPU/内存、SQLite 写入和共享文件冲突。

调度参数：

| 控制点 | 默认值 | 说明 |
| --- | --- | --- |
| `max_parallel_runs` | 4 | 全局同时运行的角色数；大型项目可调到 16+ |
| `max_parallel_per_role` | 1 | 同一角色同时只跑一个任务，避免上下文与记忆冲突 |
| `max_subagent_concurrency` | 4 | 单次运行内部子代理并行上限，防止嵌套 fanout 膨胀 |
| `provider_rpm` / `provider_tpm` | 按供应商配置 | 令牌桶限流，429 指数退避 |
| `path_lock_ttl` | 10 分钟 | 写路径锁超时，防死锁 |

并发控制：

- 任务按依赖关系组成 DAG，只有依赖满足的任务进入就绪队列。
- 启动 run 前，按 `role.yaml` 的 `boundaries.write` 申请写路径锁；路径重叠的 run 排队，避免并发写同一文件。
- 锁、run 状态与事件同事务写入；等待锁时记录 `path.lock_wait`，超时释放并标记 `blocked`。
- SQLite 开启 WAL，事务保持短小；单项目并发 run 超过阈值或出现持续写锁竞争时，切换 PostgreSQL 与独立 checkpointer。
- 运行队列、限流器和存储通过接口隔离，后续可替换为 Redis/Celery 等分布式队列。
- 可观测指标：队列深度、运行中数量、锁等待时长、429 次数、单 run 耗时。

10+ 角色同时干活是目标场景：单机异步队列可以支撑，但需要同步提高供应商配额、内存与存储能力。MVP 先在 4 并发下跑通，M3 做 10+ 并发压测。

### 6.3 上下文与记忆

角色提示词按以下顺序组装：

1. 角色定义（职责、边界、契约）。
2. 项目背景与组织位置。
3. 角色记忆 `.spindle/roles/<id>/MEMORY.md`。
4. 项目 `.spindle/lessons.md` 的相关条目。
5. 当前任务、验收标准与依赖工件引用。

- 工件内容按需读取，不整篇塞进提示词。
- 长任务依赖 DeepAgents 自带的摘要与上下文卸载，不手工裁剪。
- 角色记忆每次运行前重新加载，运行结束后由 `record_lesson` 工具写回。

### 6.4 经验回流与上级复盘

- 检查角色在验收结论中给出失败原因与改进建议。
- 角色无法完成或验收不通过时，上级不得只把任务退回；必须先复盘四项：
  1. 任务定义：目标、验收标准、边界是否清晰。
  2. 指派：人选、职责、负载是否匹配。
  3. 支持：上下文、技能、资源、依赖是否到位。
  4. 组织：汇报关系、契约、流程是否需要调整。
- 复盘结论先于返工意见下发；属于管理问题的，写入上级记忆与项目 `.spindle/lessons.md`，并记录 `supervision.reviewed` 事件。
- 复盘后再决定：补上下文、换人、拆任务、加技能、调组织或上报；不能默认是执行角色的问题。
- 总指挥在任务结束后调用 `record_lesson`，写入执行角色 `.spindle/roles/<id>/MEMORY.md` 与项目 `.spindle/lessons.md`。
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
| 供应商限流 | 令牌桶 + 指数退避；持续 429 时降低并发 |
| 角色超时 | 标记 `blocked`，保留现场与已产出工件 |
| 验收不通过 | 上级复盘后回到 `rework`，原角色带检查意见与复盘结论重跑 |
| 角色无法完成 | 上级复盘任务定义与指派后，决定补上下文、换人、拆任务、加技能、调组织或上报人 |
| 并发写冲突 | 写路径锁排队；超时则标记 `blocked` 并通知上级 |
| 状态不一致 | 以事件流重建，提供一致性检查脚本 |

## 7. API 与前端

### 7.1 API 草案

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/projects` | 项目列表，含托管/接入与框架状态 |
| POST | `/api/projects` | 新建托管项目，只登记，不预写框架 |
| POST | `/api/projects/attach` | 接入现有目录 |
| GET | `/api/fs/directories` | 浏览本机目录，仅限 127.0.0.1 |
| GET | `/api/projects/{id}/commander` | 获取或创建唯一总指挥会话 |
| GET | `/api/projects/{id}/framework` | 角色框架状态：missing / valid / invalid |
| GET | `/api/projects/{id}/organization` | 组织树，框架未创建时为空 |
| GET | `/api/projects/{id}/roles/{role_id}` | 角色详情 |
| GET | `/api/projects/{id}/tasks` | 任务列表 |
| GET | `/api/tasks/{id}` | 任务详情与事件 |
| GET | `/api/projects/{id}/runs` | 运行列表、队列深度与并发状态 |
| POST | `/api/runs/{id}/cancel` | 中止运行 |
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
| 项目选择 | 新建项目、打开现有目录、最近项目、框架状态 |
| 项目设置 | 路径、Spindle 版本、框架状态与修复入口 |
| 组织 | 组织树、角色卡片、汇报关系、契约摘要 |
| 总指挥 | 每项目唯一的对话入口、框架检查与创建/修复提案、任务与审批 |
| 任务 | 按状态分组的列表或看板 |
| 任务详情 | 状态轨迹、事件时间线、工件、检查意见、上级复盘 |
| 角色详情 | 定义、记忆、负责范围内的项目工件、参与过的任务 |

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
      orchestrator/ # 派单、验收、人工确认
      scheduler/    # 运行队列、并发限流、写路径锁
      runtime/      # DeepAgents 适配器、提示词、工具
      storage/      # 工作区、SQLite/PostgreSQL
    tests/
  frontend/
    package.json
    src/
      api/
      components/
      pages/
      state/
  workspace/        # 托管项目与 projects.yaml；外部项目保持原位
  Docs/
```

- 后端按领域分层，编排层与调度器不依赖 FastAPI，便于测试。
- `runtime` 是唯一直接依赖 DeepAgents 的模块，框架升级只改这一层。
- `scheduler` 只接收 run 请求并管理队列、限流与锁，不关心角色提示词。
- 前端不感知 DeepAgents，只消费 API 与事件。
- 工作区路径由 `SPINDLE_HOME` 覆盖，默认 `./workspace`。

## 9. MVP 功能清单

| 优先级 | 功能 |
| --- | --- |
| 必须 | 新建项目或接入现有目录，登记项目 |
| 必须 | 打开项目默认进入唯一总指挥会话 |
| 必须 | 总指挥检查角色框架，未创建时提案创建 |
| 必须 | 框架创建前需人确认，创建只写 `.spindle/` 与必要 `.gitignore` |
| 必须 | 与总指挥对话，创建任务并指派 |
| 必须 | 执行角色按项目规范产出工件 |
| 必须 | 检查角色验收与返工循环 |
| 必须 | 上级复盘后再返工、改派或上报 |
| 必须 | 运行队列、并发上限与写路径锁 |
| 必须 | 人工最终确认 |
| 必须 | 事件流与任务详情 |
| 必须 | 角色记忆与项目教训写回 |
| 必须 | 配置化模型接入 |
| 应该 | 多项目创建与切换 |
| 应该 | 总指挥扫描项目并生成角色框架建议 |
| 应该 | 已有 `.spindle/` 的版本校验与修复 |
| 应该 | 组织图只读展示 |
| 应该 | 运行失败重试与 `blocked` 处理 |
| 应该 | 队列深度与并发状态展示 |
| 可以 | 角色定义表单编辑 |
| 可以 | 工件 diff 查看 |
| 暂不 | 普通 Agent 会话、shell 执行、沙箱、向量记忆、权限系统、云端、PostgreSQL、分布式队列 |

## 10. 里程碑

| 里程碑 | 交付 | 退出标准 |
| --- | --- | --- |
| M0 骨架 | FastAPI + React + SQLite + 项目选择/接入 + 总指挥会话 + 框架检查/创建 | 能新建或接入项目，默认进入总指挥会话，完成框架提案、确认与创建，打开组织页 |
| M1 单角色闭环 | 总指挥 + 执行角色、运行队列、任务创建/执行/提交、SSE | 任务能从需求走到 `submitted`，工件落在项目规范路径 |
| M2 验收闭环 | 检查角色、上级复盘、返工、人确认、经验回写、写路径锁 | 完整闭环跑通，4 并发稳定，路径冲突可排队 |
| M3 扩展 | 10+ 并发压测、PostgreSQL、受限命令执行/沙箱、技能、组织调整 | 10+ run 稳定，代码类项目可运行测试，技能可加载 |

MVP 验收以 M2 为准。

## 11. 验收方式

后端：

- 状态机单测覆盖所有合法与非法迁移。
- 会话测试：每项目总指挥会话唯一，重复打开复用；框架状态 `missing`/`valid`/`invalid` 判定正确。
- 框架创建测试：未确认不写入；确认后只写 `.spindle/` 与必要 `.gitignore`。
- 调度器测试：队列顺序、并发上限、写路径锁、429 退避与锁超时。
- 用 fake model 驱动编排集成测试，跑通「创建 → 执行 → 验收不通过 → 上级复盘 → 返工 → 通过 → 人确认」。
- 事件重放测试：从事件流重建任务状态，与数据库一致。

前端：

- TypeScript 类型检查与生产构建通过。
- SSE 断线重连与 `Last-Event-ID` 重放测试。
- 关键页面组件测试。

端到端：

- 新建项目，打开后默认进入总指挥会话，确认提示创建角色框架。
- 总指挥给出组织/角色方案，人确认后 `.spindle/` 生成，交付目录不变。
- 接入一个没有 `.spindle/` 的现有目录，打开后同样进入总指挥会话并提示创建；创建后原文件未被移动或覆盖。
- 再次打开该目录，直接进入总指挥会话，不再提示创建。
- 多次刷新或重开项目，总指挥会话仍是同一个，不重复创建。
- 接入已有 `.spindle/` 的项目，校验通过后直接进入；损坏时总指挥提示修复，原文件保留。
- 向总指挥提出一个文档需求。
- 观察执行角色在 `docs/` 产出、检查角色驳回、上级复盘、返工、通过。
- 确认工件不在 `.spindle/roles/` 下，角色详情能按写边界展示负责的工件。
- 人确认后检查 `.spindle/roles/<id>/MEMORY.md` 与 `.spindle/lessons.md` 已更新。
- 用 fake model 启动 10 个 run，确认并发不超上限、重叠写路径排队。
- 重启服务，任务、队列与事件仍可查看。

## 12. 风险与对策

| 风险 | 影响 | 对策 |
| --- | --- | --- |
| DeepAgents API 迭代快 | 升级破坏 | 锁定版本，`runtime` 适配层隔离 |
| 角色持久性与临时子代理冲突 | 角色成长难落地 | 记忆存文件，每次运行重新组装；组织身份由 Spindle 维护 |
| LLM 不按流程走 | 任务卡住或越权 | 状态机与工具白名单约束，关键节点人确认 |
| 长任务上下文膨胀 | 质量下降、成本上升 | 工件按需读取，依赖框架摘要与卸载 |
| 并发写同一文件 | 工件互相覆盖 | 写路径锁；角色写边界尽量不重叠 |
| 模型限流 | 429、任务堆积 | 令牌桶、指数退避、可调并发与队列 |
| SQLite 写瓶颈 | 并发 run 变慢、锁等待 | WAL + 短事务；超过阈值切 PostgreSQL |
| 上级把问题只丢回下级 | 组织不改进 | 强制复盘并记录 `supervision.reviewed` |
| 总指挥会话重复创建 | 多开或并发打开产生多个入口 | 数据库唯一约束 + 单例获取 |
| 总指挥未经确认创建框架 | 误写 `.spindle/` | 创建工具要求人确认，写入前展示方案 |
| 框架修复覆盖原文件 | 数据丢失 | 先备份，保留原文件 |
| 多项目数据串扰 | 隔离失效 | 每项目独立 `.spindle/runtime/`；全局库迁移时补 `project_id` |
| 接入目录被移动/删除 | 项目无法打开 | 保存绝对路径，打开时校验；提供重新定位 |
| 已有 `.spindle/` 版本不兼容 | 创建或修复时覆盖 | 校验版本，备份后迁移，不静默覆盖 |
| 目录浏览 API 被滥用 | 本机文件泄露 | 仅绑定 127.0.0.1，校验真实路径，拒绝符号链接逃逸 |
| 框架创建误改项目文件 | 现有项目受损 | 只写 `.spindle/` 与 `.gitignore`，先方案后确认 |
| Windows 路径与编码 | 运行异常 | 内部统一 POSIX 虚拟路径，落盘用 `pathlib`，UTF-8 |
| 本地命令执行安全 | 破坏环境 | MVP 不开放；后续沙箱 + 白名单 + 工作区 jail |

## 13. 待确认决策

| 决策 | 当前默认 | 说明 |
| --- | --- | --- |
| 默认模型 | 待定 | 需选一个支持工具调用、性价比合适的供应商 |
| 项目工作区位置 | `./workspace` | 仅托管新项目；可用 `SPINDLE_HOME` 覆盖 |
| 项目接入 | 新建 + 现有目录 | 现有目录保持原位，框架只写 `.spindle/` |
| 会话入口 | 打开项目默认进入总指挥会话 | 每项目唯一，重复打开复用 |
| 框架创建 | 总指挥先方案，人确认后创建 | 只写 `.spindle/` 与必要 `.gitignore` |
| 无效 `.spindle/` | 总指挥提示修复 | 保留原文件，修复前备份 |
| 普通 Agent 会话 | 暂不做 | 后续单独设计 |
| 外部目录路径 | 绝对路径 | 打开时校验，支持重新定位 |
| 项目扫描 | 总指挥读取项目结构与规则 | 角色框架必须由人确认后写入 |
| 工件规范 | 项目根下按项目自身规范 | 由 `.spindle/project.yaml` 的 `artifact_roots` 声明 |
| 角色定义字段 | 本文 5.3 | M0 定稿 JSON Schema |
| 默认并发 | `max_parallel_runs=4` | 大型项目可调到 16+，M3 做 10+ 压测 |
| 运行态数据库 | 每项目 SQLite | 并发上量后切 PostgreSQL |
| 前端组件库 | Tailwind + 原生组件 | 需要时再引入 shadcn/ui |
| 代码执行 | M3 | MVP 用文档类项目验收 |
| 多项目 | 架构支持，UI 简化 | 每项目独立 `.spindle/runtime/` |

## 14. 下一步

1. 评审本文，确认第 13 节决策。
2. 进入 M0：初始化 `backend/` 与 `frontend/`，实现项目选择、接入现有目录、总指挥会话、框架检查/提案/创建、角色 schema、工件规范与组织页。
3. M0 完成后先用 fake model 跑通编排与调度测试，再接真实模型。
