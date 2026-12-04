# MVP 与总体架构

> 定位：定义 Spindle 首个可运行版本的范围、技术形态与核心机制，作为工程实现的基线。

## 1. 目标与边界

### 1.1 MVP 要验证的闭环

单机、单用户、单项目下，跑通一条完整的组织协作链路：

1. 人向总指挥提出需求。
2. 总指挥分析需求，创建任务并按组织关系指派执行角色。
3. 执行角色在自己的职责边界内产出工件，提交报告与经验候选。
4. 检查角色按验收标准检查；不通过时总指挥进入复盘，再决定返工、拆任务或上报。
5. 结果提交给人；人驳回时总指挥先复盘，再返工；人确认后任务完成。
6. 任务结束后，总指挥审核经验候选并决定去向；角色写自己的记忆，总指挥写项目教训。
7. 框架、角色与组织的每次变更都先提案，经人确认后由编排层原子应用。

MVP 入口有两种：新建项目，或选择现有项目目录。打开项目默认进入总指挥会话；总指挥检查角色框架，未创建则先给出方案、经人确认后创建，再进入闭环。

MVP 用文档类项目验证（如撰写产品说明），不依赖代码执行；代码类项目的受控命令执行放在后续里程碑。

### 1.2 MVP 范围

| 范围内 | 说明 |
| --- | --- |
| 本地服务 + Web UI | FastAPI 服务 + React 前端，仅监听 127.0.0.1，启用本地 token |
| 单项目完整闭环 | 总指挥、执行角色、检查角色各一 |
| 项目接入 | 新建项目，或选择现有目录；由总指挥检查并以提案方式创建角色框架 |
| 总指挥会话 | 每项目唯一，打开项目默认进入 |
| 组织单一真相源 | `organization.yaml` 管组织树与汇报关系，`role.yaml` 管角色定义 |
| 变更审批 | 由总指挥发起的框架、角色、组织变更先提案，人确认后原子应用 |
| 任务流转 | 创建、指派、执行、提交、验收、复盘、返工、人确认 |
| 工件管理 | 按项目规范落盘，角色按写边界负责 |
| 经验沉淀 | 角色提交候选，总指挥审核；角色写自己的记忆，总指挥写项目教训 |
| 事件与审计 | 追加式事件流，UI 实时刷新与历史回看 |
| 并发调度 | 运行队列、并发上限、写路径锁；MVP 验收 4 并发 |
| 本地安全 | 本地 token、Origin/Host 校验、目录浏览只返回目录名 |
| 模型接入 | 分层配置 + 多厂商：全局默认、项目覆盖、每角色单独配置；默认 NVIDIA NIM，设计上支持所有 OpenAI 兼容厂商 |
| 内置总指挥 | `.spindle` 缺失或无效时由内置默认定义进入 bootstrap 模式，由它设计角色框架并提案 |

| 范围外 | 原因 |
| --- | --- |
| 多用户与权限系统 | 本地单用户，先验证组织机制 |
| 云端部署与远程访问 | 后续产品化 |
| 多机分布式调度 | 先做单机异步队列，后续扩展 |
| 任意 shell / 代码执行 | 需要沙箱与安全边界，放到 M3；项目扫描只用内置只读工具 |
| 可视化组织编辑器 | MVP 用 YAML + 只读组织图 |
| 临时会议与点名角色直聊 | 先跑通唯一对接人模式，后续扩展 |
| 普通 Agent 会话 | 后续单独设计，MVP 只保留总指挥会话 |
| 角色市场、模板市场 | 非闭环必需 |
| 向量检索与长期记忆库 | 先用文件记忆，规模上来再引入 |
| 多模型自动路由 | 先按角色配置模型 |

### 1.3 非目标

- 不追求全自动无人值守：关键节点必须有人确认。
- 组织设计由总指挥智能体自主完成：角色集合、id、头衔、职责、边界、工件根与汇报关系都由它按项目内容决定，代码不提供任何默认组织结构模板。
- 组织的结构合法性、文件写入与任务状态由确定性代码维护：总指挥只提交提案，schema 校验、原子应用与状态机在编排层，LLM 不直接写框架文件、不直接改数据库。

## 2. 技术选型

| 领域 | 选择 | 说明 |
| --- | --- | --- |
| 后端语言 | Python 3.12 | DeepAgents 要求 Python >= 3.11；M0 固定 3.12，避免 3.14 兼容风险 |
| Web 框架 | FastAPI + Uvicorn | REST + SSE，类型清晰，开发快 |
| Agent 框架 | DeepAgents（LangGraph runtime） | 内置规划、子代理、虚拟文件系统、记忆、技能、流式事件、检查点 |
| 前端 | React + TypeScript + Vite | 与后端仅通过 HTTP/SSE 契约耦合 |
| 前端数据层 | TanStack Query + EventSource | 请求缓存与事件驱动刷新 |
| 样式 | Tailwind CSS | 快速搭建，不引入重型组件库 |
| 运行态存储 | SQLite（MVP） | 单机零部署；并发上量后切 PostgreSQL |
| 项目资产 | 文件系统 | 角色定义与记忆在 `.spindle/`，交付工件按项目规范放置 |
| Agent 状态 | LangGraph SQLite checkpointer（MVP） | 会话与运行可恢复、可审计；上量后切 PostgreSQL |
| 并发控制 | 编排层运行队列 + 限流 | 控制跨任务并发，不依赖框架默认值 |
| 本地安全 | 启动令牌 + Origin/Host 校验 | 仅监听 127.0.0.1；目录浏览只返回目录名 |
| 变更审批 | change_proposal + 人工审批 | LLM 只提案，编排层原子应用 |
| 模型接入 | OpenAI Chat Completions 协议 | 统一走 OpenAI 兼容接口；默认 NVIDIA NIM，换厂商只改 base_url、key 与模型 id |
| 模型配置 | 三级覆盖：全局 → 项目 → 角色 | 形如 DSH/OpenCode/Claude 的全局设置；`inherit` 表示跟随上层 |
| 模型密钥 | 本机配置文件 + 环境变量引用 | `workspace/settings.yaml` 存 provider 与 key，`${ENV_VAR}` 可引用环境变量；不进 Git、不明文外露 |
| 包管理 | uv（后端）、pnpm（前端） | 锁定版本；Windows 下用 `pnpm.cmd` |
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
    PROP[提案与审批<br/>change_proposal]
    RT[角色运行时<br/>DeepAgents 适配器]
    MODEL[模型接入<br/>init_chat_model]
    WF[项目目录<br/>.spindle 元数据·工件]
    DB[(SQLite<br/>任务·运行·事件·提案)]
    CK[(Checkpointer<br/>会话状态)]

    UI <-->|HTTP / SSE| API
    API --> ORCH
    ORCH --> PROP
    ORCH --> RT
    RT --> MODEL
    RT --> WF
    PROP -->|批准后原子应用| WF
    ORCH --> DB
    RT --> CK
    ORCH -->|读定义 / 写事件| WF
```

| 层 | 职责 |
| --- | --- |
| Web UI | 组织视图、总指挥对话、任务与事件展示、提案与人工审批 |
| API | 本地 token 校验、参数校验、REST 资源、SSE 推送 |
| 编排层 | 组织与角色注册、任务状态机、提案审批、派单与调度、验收与升级 |
| 角色运行时 | 组装角色提示词与工具、启动运行、转发流式事件、执行记忆更新 |
| 存储 | 工作区文件为项目资产真相源，SQLite 为运行态真相源；组织树以 organization.yaml 为准 |

关键边界：任务状态只能由编排层写入；框架文件（`project.yaml`、`organization.yaml`、`role.yaml`）由编排层在应用经确认的提案时写入，LLM 不直接改数据库、不直接写框架文件。人直接编辑 YAML 属于人工变更，下次加载时校验。角色记忆与项目教训是受控例外：分别在记忆更新 run 与总指挥审核后写入。

### 3.1 内置总指挥与模型配置

内置总指挥的定义分三级来源，越靠左优先级越低：

| 来源 | 位置 | 生效条件 |
| --- | --- | --- |
| 内置默认 | 随框架发布（`spindle/commander/default.yaml`） | 始终可用，`.spindle` 缺失或无效时唯一生效 |
| 工作区覆盖 | `workspace/commander.yaml` | 有该文件时覆盖内置默认；供人改总指挥职责，不碰代码 |
| 项目定义 | `.spindle/roles/commander/role.yaml` | 框架校验通过后生效，优先级最高 |

bootstrap 模式（`.spindle` 缺失或无效）下，内置总指挥只开放只读工具：`scan_project` 读取项目结构、README、`AGENTS.md`、测试与 Git 标记；`read_framework_schema` 读取框架 schema 与校验规则；`propose_change` 提交变更提案。它不执行项目命令、不写任何文件。框架有效后才加载项目的总指挥定义，并开放任务编排工具。

模型配置同样分三级，`inherit` 表示跟随上层：

| 层级 | 位置 | 内容 | 优先级 |
| --- | --- | --- | --- |
| 全局 | `workspace/settings.yaml` | provider、`base_url`、`api_key`、默认模型 id | 最低 |
| 项目 | `.spindle/project.yaml` 的 `model` | 覆盖全局；`inherit` 表示跟随 | 中 |
| 角色 | `.spindle/roles/<id>/role.yaml` 的 `model` | 覆盖项目；`inherit` 表示跟随 | 最高 |

```yaml
# workspace/settings.yaml
models:
  default: nvidia                 # 默认 provider
  providers:
    nvidia:                       # NVIDIA NIM，OpenAI 兼容，注册即有免费额度
      base_url: https://integrate.api.nvidia.com/v1
      api_key: ${NVIDIA_API_KEY}  # 支持环境变量引用；也可直接写字面量
      models:
        - stepfun-ai/step-5-preview
        - nemotron-3-ultra-550b-a55b
    openai:
      base_url: https://api.openai.com/v1
      api_key: ${OPENAI_API_KEY}
    anthropic:                    # 非 OpenAI 协议，经 runtime 适配层实现
      adapter: anthropic
    local:                        # Ollama / LM Studio / vLLM 等本地端点
      base_url: http://127.0.0.1:11434/v1
      api_key: ollama
```

规则：

- 首个版本默认接 NVIDIA NIM（`https://integrate.api.nvidia.com/v1`，OpenAI 兼容，免费额度）；默认模型 id 可配置，人可在两三个候选间切换。
- 设计目标是支持所有主流厂商；新增厂商只加 provider 配置，不改编排层与领域模型。
- 密钥只放本机：`workspace/settings.yaml` 已被 `.gitignore` 忽略；`${ENV_VAR}` 引用优先；接口返回与日志不打印 key。
- 模型不可用或未配置时，bootstrap 明确失败并提示去配置；不用代码模板静默替代，保证组织决策的唯一来源是总指挥。

## 4. 角色与 DeepAgents 的映射

角色在逻辑上是框架的 subagent：受总指挥调度、拥有独立上下文与状态。但实现上不直接复用 DeepAgents 的临时 `task` 子代理，而是由编排层为每次任务启动独立 run，原因有三点：

- 组织角色需要持久身份、记忆与成长，临时子代理运行结束即消失。
- 任务状态、验收与返工必须由确定性代码控制，不能交给父代理自行决定。
- 每次运行需要独立的 thread、审计与恢复能力。

| Spindle 概念 | DeepAgents 机制 | 说明 |
| --- | --- | --- |
| 角色定义 | system_prompt + tools | 每次运行由 `.spindle/roles/<id>/role.yaml` 组装 |
| 角色经验 | 提示词注入（`MEMORY.md`） | 读取 `.spindle/roles/<id>/MEMORY.md`；任务结束后由总指挥审核候选，触发角色记忆更新 run 写回 |
| 角色技能 | skills（`SKILL.md`） | 按需加载，M3 启用 |
| 角色工作区 | FilesystemBackend + permissions | 根目录为项目工作区；写权限限制在 `boundaries.write`；默认排除 `.spindle/runtime/`、`.git/`、`.env` 等 |
| 角色产出 | 项目文件 | 按项目规范落盘，归属由 `role.yaml` 写边界表达，不由目录归属表达 |
| 单次角色执行 | deep agent run + checkpointer | thread 绑定任务、角色与尝试次数 |
| 角色内部子任务 | subagents | 仅在一次运行内存在，不进入组织 |
| 运行过程 | streaming events | 转为 SSE 推送前端 |
| 变更提案 | 工具提案 + 编排层应用 | 角色/组织/框架变更不直接写文件 |
| 敏感工具调用 | interrupt_on / FilesystemPermission | 越界写默认拒绝；显式配置为 `interrupt` 的路径才暂停审批 |

角色类型（MVP）：`commander`、`executor`、`checker`。`type` 字段可扩展，具体行为由运行时 profile 决定。

总指挥有内置默认定义（三级来源与 bootstrap 工具清单见 3.1）。`.spindle` 缺失或无效时，系统以内置总指挥进入 bootstrap 模式，只开放扫描、提案与修复工具；框架校验通过后才加载项目 `.spindle/roles/commander/role.yaml`。项目定义与内置定义冲突时，项目定义优先。

| 角色 | MVP 关键工具 |
| --- | --- |
| 总指挥 | `scan_project`、`propose_change`、`create_task`、`assign_task`、`request_review`、`record_supervision`、`decide_lesson`、`write_project_lesson` |
| 执行角色 | 文件读写、`submit_report`（含经验候选） |
| 检查角色 | 文件读取、`submit_review` |
| 记忆更新 run | 读取候选、`write_memory`（仅目标 `MEMORY.md`） |

| 结构化对象 | 关键字段 | 用途 |
| --- | --- | --- |
| `TaskReport` | summary, artifact_paths, self_check, open_issues, lesson_candidates | 执行角色提交 |
| `ReviewResult` | passed, criteria_results, issues, suggestions | 检查角色提交 |
| `SupervisionReview` | task_definition, assignment, support, organization, conclusion, actions | 上级复盘 |
| `LessonCandidate` | content, suggested_target, context | 角色经验候选 |
| `LessonDecision` | target, reason | 总指挥审核 |
| `ChangeProposal` | type, payload, diff, rationale | 框架/角色/组织变更 |

## 5. 核心数据模型

### 5.1 项目工作区

```text
workspace/
  projects.yaml
  audit.log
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
          backups/
      docs/
      src/
      tests/
```

| 路径 | 用途 |
| --- | --- |
| `.spindle/project.yaml` | 项目元信息、工件规范、默认模型、Spindle 版本 |
| `.spindle/organization.yaml` | 组织树与汇报关系，唯一真相源，可版本化、可回退 |
| `.spindle/roles/<role>/role.yaml` | 角色定义，不含 `reports_to` |
| `.spindle/roles/<role>/MEMORY.md` | 角色经验，由角色自己写 |
| `.spindle/lessons.md` | 项目级共享教训，由总指挥写 |
| `.spindle/runtime/` | 任务、运行、事件、检查点、备份，默认不进 Git |
| `docs/`、`src/`、`tests/` | 项目交付工件，按项目规范放置 |

约定：

- `.spindle/` 只放 Spindle 元数据，不放交付工件；代码、文档、测试、剧本等按项目自身规范放在项目根下。
- 具体目录由项目类型决定：软件项目用 `src/`、`tests/`，文档项目用 `docs/`，影视项目用剧本、分镜等目录；Spindle 不强制统一布局。
- `.spindle/project.yaml` 的 `artifact_roots` 声明工件根路径；角色的工件写路径必须落在其中，`.spindle/roles/<id>/MEMORY.md` 是唯一记忆例外，其余 `.spindle/` 路径不可写；加载时校验。
- 角色定义、组织图、经验教训纳入 Git；`.spindle/runtime/` 加入 `.gitignore`。
- `workspace/projects.yaml` 只做项目登记；`workspace/audit.log` 记录项目级事件，如创建、接入、重新定位。
- 运行态数据库不复制角色定义与工件，只保存路径引用；角色记录是可重建的索引。
- 现有项目保持原路径，不复制到 `workspace/`；`.spindle/` 直接生成在原目录，项目文件不移动。

项目身份与路径：

- 新建项目：用户输入名称，系统生成 ASCII slug ID；冲突时拒绝或要求改 ID；目录为 `workspace/projects/<id>/`。
- 接入现有目录：已有 `.spindle/project.yaml` 时以其中 `id` 为准；与登记表冲突、或同一 ID 指向不同路径时拒绝；无 `.spindle` 时按目录名生成 slug，允许在接入对话框中修改。
- 同一真实路径重复接入时复用已有记录，不重复注册。
- 路径解析为真实路径；Windows 按大小写不敏感比较；拒绝符号链接/重解析点逃逸。
- 托管项目在 `projects.yaml` 存相对 `workspace/` 的路径；接入项目存绝对路径。
- 路径不可用时项目标记 `unavailable`；提供重新定位，定位后校验 `.spindle/project.yaml` 的 ID 一致。

新项目初始内容：

- 只创建项目目录并登记，不预写角色框架。
- 不自动初始化 Git。
- artifact roots 在框架提案确认后按需创建。
- 仅当项目是 Git 仓库时，才追加 `.spindle/runtime/` 到 `.gitignore`。

```yaml
# .spindle/project.yaml
spindle_version: 1
id: demo
name: 产品说明
model: inherit                     # inherit 跟随全局默认；也可写具体 provider/model
artifact_roots:
  docs: docs/
  src: src/
  tests: tests/
```

```yaml
# .spindle/organization.yaml
version: 1
root: commander
roles:
  - id: commander
    reports_to: null
    title: 总指挥
  - id: writer
    reports_to: commander
    title: 文档工程师
  - id: reviewer
    reports_to: commander
    title: 检查角色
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

组织校验：

- `organization.yaml` 是组织树与汇报关系的唯一真相源；`role.yaml` 不得包含 `reports_to`。
- 有且只有一个根，根必须是 `commander`。
- 所有 `reports_to` 必须指向已列出的角色；禁止环。
- `organization.yaml` 必须列出全部角色；每个角色必须有对应的 `role.yaml`。
- 校验失败时框架状态为 `invalid`，不加载项目角色定义，由内置总指挥进入修复流程。

### 5.2 项目接入与总指挥会话

入口：

| 方式 | 行为 |
| --- | --- |
| 新建项目 | 用户输入名称，系统生成唯一 ID，创建 `workspace/projects/<id>/` 并登记；不预写角色框架，不自动初始化 Git |
| 接入现有目录 | 保持原路径，只登记；不移动、不复制项目文件 |

打开项目：

- 默认进入该项目唯一的总指挥会话。
- 系统先检查项目可用性与 `.spindle/` 角色框架：

| 状态 | 判断 | 行为 |
| --- | --- | --- |
| 已创建 | 项目可用，`.spindle/` 存在且校验通过 | 直接开始工作 |
| 未创建 | 项目可用，无 `.spindle/` | 内置总指挥扫描项目，生成框架提案，等人确认 |
| 待修复 | `.spindle/` 存在但校验失败 | 内置总指挥提示修复；人确认后备份并原子修复 |
| 不可用 | 项目路径不存在或不可读 | 暂停项目，提示重新定位；不启动新 run |

创建/修复流程：

1. 总指挥用只读扫描器读取项目结构、README、测试、Git 仓库标记、`AGENTS.md` 等；忽略 `.git` 内容、`.env`、`node_modules`、构建目录、二进制与大文件，限制文件数与总大小。扫描结果只作为它的事实输入，不直接执行项目命令。
2. 总指挥自己决定组织：角色集合与 id、头衔、职责、`boundaries`、`artifact_roots` 与汇报关系，产出 `change_proposal`，类型为 `framework_create` 或 `framework_repair`；内容包含文件列表、理由与 diff。提案必须先通过 schema 校验才进入审批，不通过由总指挥重新产出。
3. 人在审批页查看、编辑、确认或驳回。
4. 确认后由编排层执行：修复先备份到 `.spindle/runtime/backups/<timestamp>/`；新建与修复都写临时文件、校验后按文件原子替换，不整体替换项目目录；框架文件只写 `.spindle/`，Git 仓库追加或创建 `.gitignore` 的 `.spindle/runtime/`；新建托管项目按提案创建 artifact roots，接入现有目录不额外创建交付目录。
5. 校验通过后进入正常工作；失败保留原 `.spindle/`，提案标记失败。

规则：

- 每个项目只有一个总指挥会话；由 `(project_id, type=commander)` 唯一约束保证。
- 没有独立的 Spindle 模式开关；`.spindle/` 是否存在且有效，表示角色框架是否已创建。
- 总指挥不直接写框架与角色定义；总指挥发起的框架、角色、组织变更都先提案，人确认后由编排层应用。人直接编辑 YAML 视为人工变更，下次加载时重新校验并记 `framework.checked`；`.spindle/lessons.md` 由总指挥在审核后写。
- `.spindle` 缺失或无效时，内置总指挥始终可用，只开放扫描、提案、修复工具；项目 `commander/role.yaml` 仅在框架有效后加载。
- 框架内容只来自总指挥：角色集合、id、头衔、职责、边界、工件根与汇报关系都由它按项目内容设计；代码的 `bootstrap` 层只做 schema 校验、diff 生成与原子写入，不内置任何组织结构模板。
- 扫描器与 schema 说明是总指挥的只读输入，不是提案生成器；同一项目两次 bootstrap 允许得到不同组织。
- 新建项目首次打开时同样走内置总指挥提案流程。
- 接入外部目录不移动、不复制项目文件；初始化只写 `.spindle/` 与必要的 `.gitignore`；新建项目额外按提案创建 artifact roots。
- 打开时校验 `spindle_version`；版本不兼容先备份，再迁移或提示修复。
- 前端通过后端目录浏览 API 选择目录；浏览器不直接读取本机路径。
- 目录浏览与接入 API 需要本地 token，校验 Origin/Host；只返回目录名，路径解析后校验真实目录。
- 项目扫描把项目内容当作数据，不当作指令；扫描结果只作为提案依据，不直接执行项目命令。
- 普通 Agent 会话暂不实现，后续单独设计。

界面流程：

1. 项目选择页新建项目，或打开现有目录。
2. 点击项目后直接进入总指挥会话。
3. 总指挥检查项目可用性与角色框架：未创建/待修复时显示提案卡片与 diff；已创建则直接工作。
4. 人在审批页确认、编辑或驳回；确认后编排层应用，进入组织与任务视图。

### 5.3 角色定义

```yaml
id: writer
name: 文档工程师
type: executor
model: inherit                    # 也可写 provider/model，覆盖项目与全局默认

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

- 组织关系由 `.spindle/organization.yaml` 管理；`role.yaml` 不写 `reports_to`，也不作为组织树真相源。
- 编辑态：人编辑 `role.yaml`（人工变更，加载时校验），关注职责、边界、契约。
- 运行态：系统组装提示词、工具与权限，关注可执行。
- 同一字段按态取用；技能、资源可以只在一态生效。
- `artifact_roots` 声明工件根路径；角色的工件写路径必须落在其中，`.spindle/roles/<id>/MEMORY.md` 是唯一记忆例外，其余 `.spindle/` 路径不可写；加载时校验。
- 角色对工件的所有权由 `boundaries.write` 表达，不由目录归属表达。
- `.spindle/roles/<id>/` 只放定义与记忆，不放交付工件。
- `.spindle/runtime/` 不对角色开放；读权限默认排除 `.git/`、`.env`、`node_modules/`、构建目录与二进制。
- 多个角色写同一路径时由写路径锁串行，不靠目录隔离。
- 角色不能自行修改 `role.yaml`；定义变更由总指挥提案、人确认。
- 角色只写自己的 `MEMORY.md`，且必须在总指挥审核经验候选并触发记忆更新 run 后写入；项目 `lessons.md` 由总指挥写。
- 角色可以提交经验候选，但不能直接写项目教训，也不能自行修改组织关系。

### 5.4 运行态数据

| 表 | 关键字段 | 用途 |
| --- | --- | --- |
| `sessions` | id, project_id, type, thread_id, status, created_at, last_active_at | 会话索引；总指挥每项目唯一；status `idle/running/waiting_approval` |
| `roles` | id, name, type, definition_path | 角色索引；组织关系从 organization.yaml 读取 |
| `tasks` | id, title, state, assignee_role_id, reviewer_role_id, acceptance_criteria, parent_task_id, artifact_paths | 任务与组织链路 |
| `task_dependencies` | task_id, depends_on_task_id | 任务依赖 DAG；禁止环 |
| `runs` | id, run_type, task_id, role_id, thread_id, status, attempt, started_at, ended_at | 单次运行；run_type `task/memory_update`；status `queued/running/waiting_approval/completed/failed/cancelled` |
| `events` | id, task_id, run_id, type, actor_type, actor_id, reason, payload, created_at | 追加式事件流；actor_type `human/role/system` |
| `path_locks` | path, task_id, run_id, acquired_at, expires_at | 并发写路径锁；path 唯一 |
| `change_proposals` | id, project_id, type, payload, edited_payload, diff, status, created_by, created_at, edited_at, decided_by, decided_at, reason | 框架/角色/组织变更提案与审批；应用以 edited_payload 为准 |
| `approvals` | id, run_id, type, payload, status, created_at, decided_at | 工具级审批索引，重启后可恢复 |
| `lesson_candidates` | id, task_id, run_id, role_id, content, suggested_target, status, created_at | 角色提交的经验候选 |
| `lesson_decisions` | id, candidate_id, target, reason, decided_by, created_at, applied_run_id | 总指挥审核结果；target `role_memory/project_lesson/discard` |

约束：

- 每个项目独立使用 `.spindle/runtime/state.db`，项目之间不共享连接。
- `sessions` 对 `(project_id, type)` 建唯一索引；`type=commander` 每项目仅一条。
- `task_dependencies` 对 `(task_id, depends_on_task_id)` 唯一；写入前检测环；父任务在所有子任务 `accepted` 后才可汇总提交。
- `path_locks.path` 唯一；一次申请多个锁时按路径字典序排序；运行中续租；run 结束、失败或取消时释放；启动时清理过期锁。
- 任务状态只能通过状态机迁移，非法迁移直接报错。
- 事件只追加，不更新、不删除；任务状态可由事件流重建；`task.state_changed` 记录 from/to、actor 与原因。
- 状态变更、事件与锁写入放在同一事务边界内，避免状态与审计不一致。
- `state.db` 是运行状态真相源；checkpoints 只用于恢复 agent，二者不一致时以 state.db 为准，失败 run 使用新 thread 重试。
- 提案只能由编排层应用；应用使用临时文件、校验、按文件原子替换；失败保留原文件，不整体替换项目目录。
- 提案类型：`framework_create`、`framework_repair`、`role_create`、`role_update`、`organization_update`。
- 人编辑提案时写 `edited_payload` 并记 `proposal.edited`；应用以 `edited_payload` 为准，原 `payload` 保留。
- 记忆更新 run 的 `task_id` 为空，占用 `max_parallel_per_role=1`，只允许写该角色的 `MEMORY.md`。
- 若后续合并为全局运行库，所有表补 `project_id` 并全链路校验。

### 5.5 任务状态机

```mermaid
stateDiagram-v2
    [*] --> created
    created --> assigned: 总指挥指派
    assigned --> running: 调度启动
    running --> submitted: 角色提交
    submitted --> reviewing: 安排检查
    reviewing --> supervising: 检查不通过
    reviewing --> awaiting_human: 检查通过
    awaiting_human --> supervising: 人驳回
    awaiting_human --> accepted: 人确认
    supervising --> rework: 复盘后返工
    supervising --> assigned: 复盘后重试/拆任务
    supervising --> escalated: 复盘后上报人
    rework --> running: 原角色返工
    escalated --> assigned: 人拍板继续
    escalated --> [*]: 终止
    running --> blocked: 执行失败
    blocked --> supervising: 进入复盘
    created --> cancelled: 人取消
    assigned --> cancelled: 人取消
    running --> cancelled: 人取消
    submitted --> cancelled: 人取消
    reviewing --> cancelled: 人取消
    awaiting_human --> cancelled: 人取消
    supervising --> cancelled: 人取消
    blocked --> cancelled: 人取消
    cancelled --> [*]
    accepted --> [*]
```

- 每次状态变更写入 `task.state_changed`，记录 from/to、操作者与原因。
- 除人取消外，`supervision.reviewed` 是离开 `supervising` 的硬条件；复盘覆盖任务定义、指派、支持、组织四项。
- 人驳回进入 `supervising`，不直接回到 `rework`。
- 检查角色必须是执行角色之外的角色；验收标准在指派时冻结，检查角色不能修改。
- 返工次数由项目配置限制，达到上限转 `escalated` 由人决定；默认值待定。
- 工具审批不改变任务状态；run 标记 `waiting_approval`，审批超时或驳回按失败路径处理。
- `cancelled` 会中止当前 run、释放写路径锁并记录原因。
- 任务进入终态后触发经验候选审核；`role_memory` 决策排入记忆更新 run，不直接写角色记忆。

### 5.6 事件

| 事件类型 | 触发时机 |
| --- | --- |
| `project.created` / `project.attached` | 项目登记，写入 workspace/audit.log |
| `project.relocated` | 项目重新定位，写入 workspace/audit.log |
| `session.created` | 总指挥会话创建 |
| `framework.checked` | 检查角色框架 |
| `proposal.created` | 创建变更提案 |
| `proposal.edited` | 人编辑提案内容，记录原值与新值 |
| `proposal.approved` | 人确认提案 |
| `proposal.rejected` | 人驳回提案 |
| `proposal.applied` | 编排层应用提案 |
| `proposal.failed` | 应用失败，原文件保留 |
| `framework.repair_requested` | 框架校验失败，提示修复 |
| `task.created` | 总指挥创建任务 |
| `task.assigned` | 任务指派 |
| `task.state_changed` | 任意任务状态迁移，含 from/to/actor/reason |
| `run.queued` | 运行进入调度队列 |
| `run.started` | 角色运行开始 |
| `run.message` | 角色输出消息 |
| `run.tool` | 角色调用工具 |
| `run.waiting_approval` | 等待工具审批 |
| `run.resumed` | 审批后恢复 |
| `run.completed` | 角色运行成功 |
| `run.failed` | 角色运行失败 |
| `run.cancelled` | 运行取消 |
| `task.submitted` | 角色提交结果 |
| `review.requested` | 安排检查 |
| `review.rejected` | 检查不通过 |
| `review.passed` | 检查通过 |
| `supervision.reviewed` | 上级完成管理复盘 |
| `task.awaiting_human` | 进入人确认 |
| `task.accepted` | 人确认验收 |
| `task.cancelled` | 人取消任务 |
| `path.lock_wait` | 写路径冲突，运行排队 |
| `path.lock_timeout` | 写路径锁超时 |
| `lesson.proposed` | 角色提交经验候选 |
| `lesson.decided` | 总指挥审核候选 |
| `lesson.recorded` | 记忆或项目教训写入完成 |
| `lesson.discarded` | 候选被丢弃 |
| `role.created` / `role.updated` | 角色变更，经提案 |
| `organization.changed` | 组织调整，经提案 |
| `approval.requested` | 工具级审批请求 |
| `approval.granted` | 工具审批通过 |
| `approval.rejected` | 工具审批驳回 |

事件 `payload` 使用 JSON，保留原始结构；任务事件与运行事件写入项目 `state.db`，项目级事件写入 `workspace/audit.log`。SSE 帧以事件 id 作为 `Last-Event-ID`，支持断线重放。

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
    E-->>O: submit_report（含经验候选）
    O->>C: 通知任务已提交
    C->>O: request_review
    O->>R: 启动检查 run
    R-->>O: 验收结论
    alt 不通过
        O->>C: 进入 supervising
        C->>C: 复盘任务定义、指派、支持、组织
        C->>O: record_supervision
        C->>O: 返工 / 拆任务 / 上报
    else 通过
        O->>C: 进入人确认
        C->>H: 汇总与差异
        H->>O: 确认或驳回
        alt 驳回
            O->>C: 进入 supervising，先复盘
        else 确认
            O->>C: 审核经验候选
            C->>O: decide_lesson
            O->>E: 按决策触发记忆更新 run
            E->>S: 按决策写 MEMORY.md
            C->>S: 按决策写 lessons.md
        end
    end
```

首次打开项目时，总指挥先检查 `.spindle/` 角色框架；未创建或待修复时，先完成创建/修复提案，再进入任务时序。框架、角色与组织的任何变更都走同一提案通道。

### 6.2 调度、并发与触发

- 每个项目只有一个总指挥会话；打开项目或任务事件到达时，编排层把项目上下文与事件作为系统消息追加，触发总指挥下一轮。
- 编排层维护数据库支撑的运行队列，run 状态为 `queued` → `running` → `completed` / `failed`；任务依赖未满足时不入队。
- 同一角色默认串行，不同角色可并行；角色运行是独立后台 run，不阻塞 API。
- run 失败进入 `blocked`，由总指挥复盘后决定重试、拆任务或上报；每次重试 `attempt + 1`，使用新的 thread。
- 记忆更新 run 与任务 run 共用队列，但只允许写该角色的 `MEMORY.md`。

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

10+ 角色同时干活是目标场景，但不作为 MVP 硬验收标准：MVP 先在 4 并发下跑通，M3 做 10+ 压测后再确定正式并发指标。

### 6.3 上下文与记忆

角色提示词按以下顺序组装：

1. 角色定义（职责、边界、契约）。
2. 项目背景与组织位置（根到当前角色的汇报链）。
3. 角色记忆 `.spindle/roles/<id>/MEMORY.md`。
4. 项目 `.spindle/lessons.md` 的相关条目。
5. 当前任务、验收标准与依赖工件引用。

- 工件内容按需读取，不整篇塞进提示词。
- 长任务依赖 DeepAgents 自带的摘要与上下文卸载，不手工裁剪。
- 角色记忆每次运行前重新加载，只在记忆更新 run 中由角色自己写回。
- 记忆更新 run 使用独立的简短提示词：输入是已批准的候选与理由，输出是一次 `write_memory` 调用；不重新执行任务，不产生工件。

### 6.4 经验回流与上级复盘

- 检查角色在验收结论中给出失败原因与改进建议。
- 执行角色提交 `TaskReport` 时附带 `lesson_candidates`，不直接写记忆或项目教训。
- 任务进入终态后，总指挥逐条审核候选，调用 `decide_lesson` 给出 `role_memory` / `project_lesson` / `discard` 与理由。
- 记忆写入按决策分派：
  - `role_memory`：编排层排队一次该角色的记忆更新 run，由角色自己写 `MEMORY.md`；完成后记 `lesson.recorded`。
  - `project_lesson`：总指挥写 `.spindle/lessons.md`，记 `lesson.recorded`。
  - `discard`：记 `lesson.discarded`，保留候选原文备查。
- 角色无法完成或验收不通过时，上级不得只把任务退回；必须先复盘四项：
  1. 任务定义：目标、验收标准、边界是否清晰。
  2. 指派：人选、职责、负载是否匹配。
  3. 支持：上下文、技能、资源、依赖是否到位。
  4. 组织：汇报关系、契约、流程是否需要调整。
- 复盘结论先于返工意见下发；属于管理问题的，写入项目 `.spindle/lessons.md`，需要沉淀到上级角色记忆时走同一候选与记忆更新流程，并记录 `supervision.reviewed` 事件。
- 复盘后再决定：补上下文、拆任务、加技能、调组织或上报；不能默认是执行角色的问题。
- 角色可以提交经验候选，但不能自行修改 `role.yaml`，也不能自行改组织关系。
- 经验条目包含：场景、问题、有效做法、适用范围；避免流水账。
- 升级链：角色先自我调整；无法解决时提交上级，逐级到总指挥，再到人；全程不替换角色。

### 6.5 人工介入

- 最终验收是任务状态，不依赖 LLM 自觉。
- 敏感工具（越界写文件、执行命令、外部请求）通过 `interrupt_on` 暂停，UI 批准后恢复。
- 人可在关键节点驳回或终止；需要中止时由编排层停止当前 run。操作全部落事件。
- 人驳回触发 `supervising`，不允许直接返工。
- 总指挥发起的框架、角色、组织变更必须经人确认；人在审批页可以编辑提案内容，编辑后按新内容生成 diff 再确认。
- 工具级审批与变更审批分开：前者恢复暂停的 run，后者由编排层应用文件变更。

### 6.6 失败处理

| 情况 | 处理 |
| --- | --- |
| 模型调用失败 | 自动重试 2 次，仍失败则 `run.failed` |
| 供应商限流 | 令牌桶 + 指数退避；持续 429 时降低并发 |
| 角色超时 | 标记 `blocked`，保留现场与已产出工件 |
| 验收不通过 | 进入 `supervising`，复盘后回到 `rework`，原角色带检查意见与复盘结论重跑 |
| 人驳回 | 进入 `supervising`，复盘后再返工或调整交付 |
| 角色无法完成 | 上级复盘任务定义与指派后，决定补上下文、拆任务、加技能、调组织或上报人；不替换角色 |
| 并发写冲突 | 写路径锁排队；超时则标记 `blocked` 并通知上级 |
| 提案应用失败 | 保留原文件，提案标记 `failed`，记录 diff 与错误，允许重新提案 |
| 状态不一致 | 以事件流重建，提供一致性检查脚本 |

## 7. API 与前端

### 7.1 API 草案

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/projects` | 项目列表，含托管/接入与框架状态 |
| POST | `/api/projects` | 新建托管项目，只登记，不预写框架 |
| POST | `/api/projects/attach` | 接入现有目录 |
| POST | `/api/projects/{id}/relocate` | 重新定位不可用项目 |
| GET | `/api/fs/directories` | 浏览本机目录，仅限 127.0.0.1 |
| GET | `/api/projects/{id}/commander` | 获取或创建唯一总指挥会话 |
| GET | `/api/projects/{id}/framework` | 角色框架状态：missing / valid / invalid |
| GET | `/api/projects/{id}/organization` | 组织树，框架未创建时为空 |
| GET | `/api/projects/{id}/roles/{role_id}` | 角色详情 |
| GET | `/api/projects/{id}/proposals` | 变更提案列表 |
| GET | `/api/proposals/{id}` | 提案详情、diff 与审批状态 |
| POST | `/api/projects/{id}/framework/propose` | 触发总指挥一轮 bootstrap run，产出框架提案 |
| GET | `/api/settings/models` | 模型配置（provider、默认模型、是否已配 key；不回传 key） |
| PUT | `/api/settings/models` | 更新全局模型配置；项目与角色覆盖走框架提案 |
| PATCH | `/api/proposals/{id}` | 人编辑待审批提案，服务端重算 diff |
| POST | `/api/proposals/{id}/approve` | 人确认提案，编排层应用 |
| POST | `/api/proposals/{id}/reject` | 人驳回提案 |
| GET | `/api/projects/{id}/tasks` | 任务列表 |
| GET | `/api/tasks/{id}` | 任务详情与事件 |
| GET | `/api/projects/{id}/runs` | 运行列表、队列深度与并发状态 |
| POST | `/api/runs/{id}/cancel` | 中止运行 |
| POST | `/api/projects/{id}/chat` | 给总指挥发消息，返回 202，输出经 SSE 推送 |
| GET | `/api/projects/{id}/events` | SSE 事件流 |
| POST | `/api/tasks/{id}/accept` | 人确认验收 |
| POST | `/api/tasks/{id}/reject` | 人驳回，进入复盘 |
| POST | `/api/tasks/{id}/cancel` | 人取消任务，中止 run 并释放写路径锁 |
| POST | `/api/runs/{id}/resume` | 恢复暂停的工具调用 |

### 7.2 SSE 约定

- 事件帧包含 `id`、`type`、`data`，`data` 为事件 JSON。
- 支持 `Last-Event-ID` 断线重放。
- 前端按项目订阅，收到事件后失效对应的 Query 缓存。

### 7.3 页面

| 页面 | 内容 |
| --- | --- |
| 项目选择 | 新建项目、打开现有目录、最近项目、框架状态 |
| 项目设置 | 路径、Spindle 版本、框架状态与修复入口、重新定位、模型覆盖 |
| 全局设置 | provider、默认模型、密钥配置与连通性自检 |
| 组织 | 组织树、角色卡片、汇报关系、契约摘要 |
| 总指挥 | 每项目唯一的对话入口、框架检查与创建/修复提案、任务与审批 |
| 提案审批 | 提案类型、理由、文件 diff、编辑与确认/驳回 |
| 任务 | 按状态分组的列表或看板 |
| 任务详情 | 状态轨迹、事件时间线、工件、检查意见、上级复盘、经验候选与决策 |
| 角色详情 | 定义、记忆、负责范围内的项目工件、参与过的任务 |

MVP 不做拖拽编排；组织调整可通过 YAML 直接编辑（加载时校验），或由总指挥发起提案后审批。

## 8. 工程结构

```text
Spindle/
  backend/
    pyproject.toml
    spindle/
      api/          # 路由、SSE、依赖注入、本地鉴权
      core/         # 配置、数据库、事件总线
      domain/       # 项目、组织、任务、状态机、提案模型
      models/       # 模型配置分层解析、OpenAI 兼容客户端、厂商适配
      bootstrap/    # 框架 schema 校验、diff 生成、原子应用（只做确定性工作）
      orchestrator/ # 派单、验收、复核、人工确认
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
- `bootstrap` 只做确定性工作：schema 校验、diff 生成、原子写入；不调用模型，也不设计组织结构。
- `models` 是所有模型调用的唯一出口；换厂商只改配置与适配器，编排层与领域模型不变。
- 组织设计只来自总指挥 run，代码不提供任何默认组织结构模板。
- `scheduler` 只接收 run 请求并管理队列、限流与锁，不关心角色提示词。
- 前端不感知 DeepAgents，只消费 API 与事件。
- 工作区路径由 `SPINDLE_HOME` 覆盖，默认 `./workspace`。

### 8.1 M0 实现边界

| 模块 | M0 内容 | M1 起 |
| --- | --- | --- |
| 项目管理 | 新建、接入、重新定位、`projects.yaml`、路径校验 | 多项目切换优化 |
| 本地安全 | 随机 token、Origin/Host 校验、目录浏览仅目录名 | 保持 |
| 框架检查 | `missing` / `valid` / `invalid`，版本与组织校验 | 迁移与兼容处理 |
| 项目扫描 | 只读扫描目录、README、`AGENTS.md`、测试、Git 仓库标记；忽略规则与配额，作为总指挥的事实输入 | 扫描作为角色可调用工具 |
| 框架提案 | 内置总指挥（真实模型）自行设计组织树、角色定义、边界与 `artifact_roots` 并产出 diff；代码只校验与应用 | 框架修复与角色/组织变更走同一通道 |
| 审批应用 | 人确认后备份、临时文件、校验、按文件原子替换 | 保持 |
| 模型接入 | 三级模型配置解析、OpenAI 兼容客户端、默认 NVIDIA NIM | 多厂商、限流与重试 |
| 内置总指挥 | 内置默认定义 + bootstrap 模式（扫描、读 schema、提案工具） | 开放任务编排工具与对话流式输出 |
| 总指挥会话 | 每项目唯一；bootstrap 触发与 run 过程展示 | 对话输入、任务与审批 |
| 组织页 | 只读组织树与角色详情 | 变更提案入口 |

M0 的总指挥是内置默认定义下的真实角色：`.spindle` 缺失或无效时以 bootstrap 模式运行，只开放只读扫描与提案工具；组织由它按项目内容设计，人确认后由编排层原子应用。M1 在此基础上开放任务编排工具，API 与状态机不变。

## 9. MVP 功能清单

| 优先级 | 功能 | 里程碑 |
| --- | --- | --- |
| 必须 | 新建项目或接入现有目录，登记项目 | M0 |
| 必须 | 打开项目默认进入唯一总指挥会话 | M0 |
| 必须 | 框架状态检查与总指挥 bootstrap 提案：组织由总指挥按项目内容设计，代码只校验 | M0 |
| 必须 | 内置总指挥默认定义与 bootstrap 只读工具集 | M0 |
| 必须 | 模型三级配置（全局 → 项目 → 角色）与多厂商接入 | M0 |
| 必须 | 框架创建/修复前需人确认；现有目录只写 `.spindle/` 与必要 `.gitignore`，新建项目另按提案创建 artifact roots | M0 |
| 必须 | 组织页与角色详情只读展示 | M0 |
| 必须 | 接入目录重新定位与版本校验 | M0 |
| 必须 | 与总指挥对话，创建任务并指派 | M1 |
| 必须 | 执行角色按项目规范产出工件 | M1 |
| 必须 | 检查角色验收与返工循环 | M2 |
| 必须 | 上级复盘后再返工或上报 | M2 |
| 必须 | 运行队列、并发上限与写路径锁 | M2 |
| 必须 | 人工最终确认 | M2 |
| 必须 | 事件流与任务详情 | M1 |
| 必须 | 角色记忆与项目教训写回 | M2 |
| 必须 | 配置化模型接入与连通性自检 | M0 |
| 应该 | 多项目创建与切换 | M0 |
| 应该 | 运行失败重试与 `blocked` 处理 | M2 |
| 应该 | 队列深度与并发状态展示 | M2 |
| 可以 | 角色定义表单编辑 | M2 |
| 可以 | 工件 diff 查看 | M2 |
| 暂不 | 普通 Agent 会话、shell 执行、沙箱、向量记忆、权限系统、云端、PostgreSQL、分布式队列 | M3+ |

## 10. 里程碑

| 里程碑 | 交付 | 退出标准 |
| --- | --- | --- |
| M0 骨架 | FastAPI + React + SQLite + 项目管理 + 本地鉴权 + 只读扫描 + 内置总指挥 bootstrap + 模型三级配置 + 审批应用 + 组织页 | 能新建或接入项目，默认进入总指挥会话；无 `.spindle/` 时内置总指挥自行设计角色框架并生成提案，人确认后原子创建；模型可配置（默认 NVIDIA NIM），未配置时明确失败；组织页可打开 |
| M1 单角色闭环 | 任务编排工具、执行角色、运行队列、任务创建/执行/提交、SSE、对话流式输出 | 任务能从需求走到 `submitted`，工件落在项目规范路径，事件可重放 |
| M2 验收闭环 | 检查角色、上级复盘、返工、人确认、经验候选与记忆更新、写路径锁 | 完整闭环跑通，4 并发稳定，路径冲突可排队，记忆与教训按分派写入 |
| M3 扩展 | 10+ 并发压测、PostgreSQL、受限命令执行/沙箱、技能、组织调整 | 压测后确定并达到正式并发指标，代码类项目可运行测试，技能可加载 |

MVP 验收以 M2 为准。

## 11. 验收方式

后端：

- 状态机单测覆盖所有合法与非法迁移，重点验证 `supervising` 除取消外只能由 `supervision.reviewed` 离开。
- 会话测试：每项目总指挥会话唯一，重复打开复用；框架状态 `missing`/`valid`/`invalid` 判定正确。
- 项目管理测试：新建 ID 生成与冲突、现有目录接入、同路径去重、路径不可用与重新定位。
- 安全测试：无 token、错误 Origin、非本机 Host 的请求被拒绝；目录浏览不返回文件名与文件内容。
- 扫描测试：忽略 `.git`、`.env`、`node_modules`、构建目录、二进制与大文件；文件数与总大小超限时截断并记录。
- 提案测试：未确认不写入；确认后现有目录只写 `.spindle/` 与必要 `.gitignore`，新建项目按提案创建 artifact roots；修复先备份；应用失败保留原文件。
- 提案来源测试：代码中没有任何组织结构模板；同一项目两次 bootstrap 允许得到不同组织；提案必须通过 schema 校验才能进入审批。
- 模型配置测试：全局 → 项目 → 角色逐层覆盖与 `inherit` 语义；密钥不出现在接口响应与日志中。
- bootstrap 失败测试：模型未配置或调用失败时明确报错，不产生提案、不写任何文件。
- 组织校验测试：`organization.yaml` 唯一根、无环、角色齐全、`role.yaml` 含 `reports_to` 时判为 invalid。
- 记忆分派测试：三种决策分别落到角色记忆 run、项目教训或丢弃；候选不能绕过审核直接写文件。
- 调度器测试：队列顺序、并发上限、写路径锁、429 退避与锁超时。
- 用 fake model 驱动编排集成测试，跑通「创建 → 执行 → 验收不通过 → 上级复盘 → 返工 → 通过 → 人确认 → 记忆分派」。
- 事件重放测试：从事件流重建任务状态，与数据库一致。

前端：

- TypeScript 类型检查与生产构建通过。
- SSE 断线重连与 `Last-Event-ID` 重放测试。
- 提案审批、组织页、任务详情的关键组件测试。

端到端：

- 新建项目，打开后默认进入总指挥会话，提示创建角色框架。
- M0 下内置总指挥扫描项目后自行设计组织并生成提案，提案页展示它的理由、组织树与文件 diff；确认后 `.spindle/` 生成，交付目录不变，组织页可打开。
- 接入一个没有 `.spindle/` 的现有目录，打开后同样进入总指挥会话并提示创建；创建后原文件未被移动或覆盖。
- 接入已有 `.spindle/` 的项目，校验通过后直接进入；损坏时提示修复，原文件保留。
- 再次打开该目录，直接进入总指挥会话，不再提示创建。
- 多次刷新或重开项目，总指挥会话仍是同一个，不重复创建。
- 向总指挥提出一个文档需求。
- 观察执行角色在 `docs/` 产出、检查角色驳回、上级复盘、返工、通过。
- 人驳回一次，确认任务先进入 `supervising`，复盘后才返工。
- 确认工件不在 `.spindle/roles/` 下，角色详情能按写边界展示负责的工件。
- 人确认后检查经验候选已审核，角色 `MEMORY.md` 与 `.spindle/lessons.md` 按分派更新。
- 用 fake model 启动 4 个 run，确认并发不超上限、重叠写路径排队；10+ 并发压测放到 M3。
- 重启服务，任务、队列、提案与事件仍可查看。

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
| 总指挥直接改 `.spindle/` | 绕过人确认 | 写工具只创建提案；应用只在编排层，审批后执行 |
| 提案应用失败损坏框架 | 项目无法打开 | 临时文件 + 校验 + 按文件原子替换；修复前备份 |
| 记忆候选未经审核入库 | 错误经验长期污染 | 候选只入库不落文件；总指挥决策后才触发写入 |
| 模型产出的框架不合 schema | 提案无法应用 | 校验层拒绝并要求总指挥重试；人可在审批页编辑；bootstrap 工具只读 |
| 模型不可用或未配 key | 无法创建框架 | 明确报错并引导到全局设置配置；不用代码模板静默替代，保证组织决策唯一来源是总指挥 |
| 总指挥会话重复创建 | 多开或并发打开产生多个入口 | 数据库唯一约束 + 单例获取 |
| 多项目数据串扰 | 隔离失效 | 每项目独立 `.spindle/runtime/`；全局库迁移时补 `project_id` |
| 接入目录被移动/删除 | 项目无法打开 | 保存绝对路径，打开时校验；提供重新定位 |
| 已有 `.spindle/` 版本不兼容 | 创建或修复时覆盖 | 校验版本，备份后迁移，不静默覆盖 |
| 目录浏览 API 被滥用 | 本机文件泄露 | 仅绑定 127.0.0.1，随机 token，校验真实路径，拒绝符号链接逃逸 |
| 本地 token 泄露 | 本机其他程序调用 API | 启动时随机生成，不写入项目，不跨进程复用；Origin/Host 双重校验 |
| Windows 路径与编码 | 运行异常 | 内部统一 POSIX 虚拟路径，落盘用 `pathlib`，UTF-8 |
| 本地命令执行安全 | 破坏环境 | MVP 不开放；后续沙箱 + 白名单 + 工作区 jail |

## 13. 已确认决策与默认值

| 决策 | 结论 | 说明 |
| --- | --- | --- |
| 技术栈 | FastAPI + React/TS/Vite + SQLite | DeepAgents/LangGraph 作为 runtime |
| 编排权 | 确定性编排层拥有任务状态 | 角色是独立顶层 run，不复用临时子代理 |
| 组织真相源 | `organization.yaml` | 管组织树与 `reports_to`；`role.yaml` 不写汇报关系 |
| 框架变更 | 通用 `change_proposal` + 人确认 | 总指挥发起的变更只提案，编排层原子应用；人直接编辑 YAML 时加载校验 |
| 记忆分派 | 总指挥审核候选后决定去向 | 角色写 `MEMORY.md`，总指挥写 `lessons.md` |
| 记忆写入时机 | 任务结束后一次记忆更新 run | 由角色自己写，不直接由总指挥代写 |
| 复核状态 | `supervising` | 检查不通过、人驳回、执行失败都先复盘 |
| 项目接入 | 新建或选择现有目录 | 现有目录保持原位，只写 `.spindle/` 与必要 `.gitignore` |
| 总指挥会话 | 每项目唯一 | `(project_id, type=commander)` 唯一约束 |
| 普通 Agent 会话 | 暂不实现 | 后续单独设计 |
| 新项目 ID | ASCII slug | 冲突时拒绝或要求修改 |
| 新项目 Git | 不自动初始化 | 仅对已有 Git 仓库追加 `.gitignore` |
| 项目工作区 | `./workspace` | 可用 `SPINDLE_HOME` 覆盖；接入项目存绝对路径 |
| 扫描忽略 | `.git`、`.env`、`node_modules`、构建目录、二进制/大文件 | 限制文件数与总大小 |
| 本地安全 | 随机 token + Origin/Host 校验 | 只监听 127.0.0.1；目录浏览只返回目录名 |
| 本地 token 传递 | 启动 URL 带 `#token=` + HttpOnly cookie | hash 不进服务日志；换取 cookie 后 hash 从地址栏移除，30 天有效 |
| 中文项目名 slug | ASCII slug，纯中文回退 `project-xxxxxxxx` | 手动指定 ID 时按小写字母数字 `_`/`-` 校验 |
| 扫描配额 | 文件数 2000、单文件 128 KB、总量 512 KB | 超限截断并在扫描摘要标注 |
| M0 框架决策主体 | 内置总指挥（真实模型） | 组织由总指挥按项目内容设计；代码只做 schema 校验、diff 与原子应用，不提供组织结构模板 |
| 默认模型厂商 | NVIDIA NIM | `https://integrate.api.nvidia.com/v1`，OpenAI 兼容，注册即有免费额度；模型 id 可配置 |
| 模型配置层级 | 全局 → 项目 → 角色 | `workspace/settings.yaml` → `.spindle/project.yaml` → `role.yaml`；`inherit` 表示跟随上层 |
| 密钥存储 | 本机配置文件 + 环境变量引用 | `workspace/settings.yaml` 存 provider 与 key，`${ENV_VAR}` 引用优先；不进 Git、不明文外露 |
| 内置总指挥定义 | 三级来源 | 内置默认（随框架发布）→ `workspace/commander.yaml` → `.spindle/roles/commander/role.yaml`，逐级覆盖 |
| 模型不可用时 | 报错并引导配置 | 不回退模板；组织决策的唯一来源是总指挥 |
| 默认并发 | `max_parallel_runs=4` | 10+ 是目标场景，M3 压测后再定硬指标 |
| 运行态数据库 | 每项目 SQLite | 并发上量后切 PostgreSQL |
| 前端组件库 | Tailwind + 原生组件 | 需要时再引入 shadcn/ui |
| 代码执行 | M3 | MVP 用文档类项目验收 |
| 工件规范 | 项目根下按项目自身规范 | 由 `.spindle/project.yaml` 的 `artifact_roots` 声明 |

## 14. 待确认决策

| 决策 | 当前默认 | 说明 |
| --- | --- | --- |
| M1 总指挥 run 生命周期 | 待定 | 常驻会话如何挂起、恢复与计费 |
| 全局调度与每项目库 | 待定 | 多项目并发时的队列与连接边界 |
| 返工上限 | 待定 | 默认次数与配置位置都需确定，是否支持按任务覆盖 |
| 结构化报告 schema | 本文 4 节字段 | M1 定稿 JSON Schema |
| 角色工具清单 | 本文 4 节 | M1 按最小权限细化 |
| 孤儿 run 恢复 | 待定 | 进程重启后如何标记与重试 |
| 跨进程路径锁 | 待定 | 单进程内先实现，多进程再引入文件锁或集中锁 |

## 15. 下一步

1. 评审本文，确认第 14 节待定项。
2. 进入 M0 收尾：实现内置总指挥默认定义、模型三级配置与 NVIDIA NIM 接入、bootstrap 提案（组织由总指挥产出），替换现有模板提案；项目管理、校验、审批应用与组织页保持不变。
3. M0 验收通过后进入 M1：开放任务编排工具与对话流式输出，接入执行角色，跑通任务提交与 SSE。
