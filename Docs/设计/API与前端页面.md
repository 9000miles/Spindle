# API 与前端页面

> 定位：定义 REST/SSE 接口草案与前端页面结构，是前后端契约的基线。
>
> 返回 [设计文档索引](MVP与总体架构.md)。

## 1. API 草案

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/projects` | 项目列表，含托管/接入与框架状态 |
| POST | `/api/projects` | 新建托管项目，只登记，不预写框架 |
| POST | `/api/projects/attach` | 接入现有目录 |
| POST | `/api/projects/{id}/relocate` | 重新定位不可用项目 |
| GET | `/api/fs/directories` | 浏览本机目录，仅限 127.0.0.1；返回目录名、是否含 `.spindle` 及角色数、是否为空、条目数、是否已登记（`registered`）；超过 500 项时带 `truncated` |
| GET | `/api/projects/{id}/framework` | 角色框架状态：missing / valid / invalid |
| GET | `/api/projects/{id}/organization` | 组织树，框架未创建时为空 |
| GET | `/api/projects/{id}/roles/{role_id}` | 角色详情 |
| GET | `/api/projects/{id}/proposals` | 变更提案列表 |
| GET | `/api/proposals/{id}` | 提案详情、diff 与审批状态 |
| POST | `/api/projects/{id}/framework/propose` | 触发总指挥一轮 bootstrap run，产出框架提案 |
| GET | `/api/settings/models` | 模型配置（provider、默认模型、是否已配 key；不回传 key） |
| PUT | `/api/settings/models` | 更新全局模型配置；项目与角色的模型覆盖通过框架提案（`role_update`）写入 `role.yaml` 与 `project.yaml` |
| POST | `/api/settings/models/test` | 按全局配置试连一次；返回 `ok/provider/model/source/elapsed_ms` |
| POST | `/api/projects/{id}/model/test` | 按该项目三级配置（角色 > `.spindle/project.yaml` > 全局）试连，返回生效来源 |
| PATCH | `/api/proposals/{id}` | 人编辑待审批提案，直接确认（编辑后不重新生成 diff） |
| POST | `/api/proposals/{id}/approve` | 人确认提案，编排层应用 |
| POST | `/api/proposals/{id}/reject` | 人驳回提案 |
| GET | `/api/projects/{id}/tasks` | 任务列表 |
| GET | `/api/tasks/{id}` | 任务详情与事件 |
| GET | `/api/projects/{id}/runs` | 运行列表、队列深度与并发状态 |
| POST | `/api/runs/{id}/cancel` | 中止运行 |
| POST | `/api/projects/{id}/chat` | 给总指挥发消息，返回 202 与 `{run, message}`；输出经 SSE 推送 |
| GET | `/api/projects/{id}/chat` | 查该项目当前是否有正在跑的对话，返回 `{run}` 或 `{run: null}` |
| GET | `/api/projects/{id}/messages` | 总指挥会话历史，含事件游标 `cursor`；会话未建立时为空列表 |
| GET | `/api/projects/{id}/events/stream` | SSE 事件流，支持 `after` 与 `Last-Event-ID` 断线重放 |
| POST | `/api/tasks/{id}/accept` | 人确认验收 |
| POST | `/api/tasks/{id}/reject` | 人驳回，进入复盘 |
| POST | `/api/tasks/{id}/cancel` | 人取消任务，中止 run 并释放写路径锁 |
| POST | `/api/runs/{id}/resume` | 恢复暂停的工具调用 |

## 2. 对话与 SSE 约定

### 2.1 一轮对话

1. `POST /api/projects/{id}/chat`，body `{"content": "..."}`；成功返回 202：

   ```json
   {
     "run": {"id": "chat_...", "status": "running"},
     "message": {"id": "8", "kind": "user", "content": "...", "created_at": "..."}
   }
   ```

2. 前端用 `GET /api/projects/{id}/messages` 拿历史，同时拿到事件游标 `cursor`，再以 `cursor` 作 `after` 订阅事件流；否则会把历史事件当成正在发生。
3. 本轮结束由 `chat.finished` / `chat.failed` 事件告知，前端收到后收流。
4. 模型未配置、项目路径不可用、上一轮仍在运行时，`POST` 直接返回 400 与中文 `detail`，不启动运行。
5. 消息 `id` 统一以字符串返回，前端可直接用作 React key。

### 2.2 事件帧

- 帧里只有 `id:` 与 `data:`，事件类型放在 `data` 的 JSON 里（前端统一走 `onmessage`，不必为每种事件注册监听）。
- 帧示例：

  ```
  id: 73
  data: {"id": 73, "type": "chat.delta", "project_id": "project-...", "payload": {"run_id": "chat_...", "text": "作为总指"}, "created_at": "..."}
  ```

- 支持 `?after=<事件 id>` 与 `Last-Event-ID` 头做断线重放；`?run_id=<id>` 让服务端在本轮终态事件后收流。
- 空闲时每 15 秒发一行 `: keep-alive`；单次订阅不设时长上限（本地单用户，断了重连即可）。
- 与对话相关的事件类型：

  | 类型 | payload 要点 |
  | --- | --- |
  | `chat.queued` | `run_id`、`session_id`、`message_id` |
  | `chat.started` | `run_id`、`model`（provider/model/source，不含 key） |
  | `chat.delta` | `run_id`、`text`（模型逐段输出，原文透传） |
  | `chat.tool` | `run_id`、`tool`、`arguments`（调用）或 `result`（结果，截断 4000 字） |
  | `chat.finished` | `run_id`、`message_id`、`proposal_id`、`text`、`framework_status` |
  | `chat.failed` | `run_id`、`error`、`kind`、`message_id` |

- 结束事件先入库再翻运行状态，因此轮询到空闲时事件一定可重放。

## 3. 页面

页面清单、路由、每页元素与交互以 [前端界面设计](前端界面设计.md) 为准，本节只保留与接口对应的能力映射。

| 页面 | 依赖接口 | 说明 |
| --- | --- | --- |
| 项目列表 | `GET /api/projects` | 卡片需后端聚合「当前在做什么」与在忙计数 |
| 同屏多聊 | `GET /api/projects?activity=working` | 只取正在工作的项目 |
| 对话 | `POST /chat`、`GET /chat`、`GET /messages`、`GET /events/stream` | 已接通真实模型与流式输出；中断留 M1 |
| 工位 | `GET /api/projects/{id}/runs`、`GET /events` | 角色运行态与进度 |
| 组织 | `GET /api/projects/{id}/organization` | 只读展示，改动走对话与提案 |
| 角色详情 | `GET /api/projects/{id}/roles/{role_id}` | 需补按 run 拉取步骤与工具轨迹的接口 |
| 任务列表 | `GET /api/projects/{id}/tasks` | 支持按状态筛选 |
| 任务详情 | `GET /api/tasks/{id}` | 事件时间线、检查意见、复盘与经验候选 |
| 提案 diff | `GET /api/proposals/{id}`、`PATCH`、`approve`、`reject` | 批准前必须可见 diff |
| 项目设置 | `GET/PUT /api/settings/models`、`POST /api/projects/{id}/model/test` | 三级继承，可现场试连 |
| 全局设置 | `GET/PUT /api/settings/models` | 不回传密钥明文 |
| 打开目录 | `GET /api/fs/directories` | 一个入口覆盖新建 / 载入 / 接入 |

MVP 不做拖拽编排；组织调整可通过 YAML 直接编辑（加载时校验），或由总指挥发起提案后审批。
