/** 后端接口的类型与调用；所有请求走 /api，开发时由 vite 代理到本机后端。 */

export type FrameworkStatus = 'missing' | 'valid' | 'invalid'

export interface Project {
  id: string
  name: string
  path: string
  managed: boolean
  available: boolean
  framework: FrameworkStatus
  /** 卡片聚合：后端算好返回，前端不自行拼装。 */
  role_count: number
  task_count: number
  last_activity: string | null
  /** 项目登记时间；旧登记可能为空字符串。 */
  created_at: string
}

export interface ProposalSummary {
  id: string
  project_id: string
  type: string
  reason: string
  status: 'pending' | 'approved' | 'rejected' | 'applied' | 'failed'
  diff: string
  created_by: string
  created_at: string
  edited_at: string | null
  decided_by: string | null
  decided_at: string | null
  error: string | null
  file_paths: string[]
}

export interface ProposalDetail extends ProposalSummary {
  files: { path: string; content: string }[]
  /** 经验处置提案才有：逐条可编辑的经验条目。 */
  entries: LessonEntry[]
}

/** 经验处置提案的一条经验：原文可改、去向可选。 */
export interface LessonEntry {
  candidate_id: string
  role_id: string
  task_id: string
  target: LessonTarget
  text: string
}

export interface RoleNode {
  id: string
  title: string
  reports_to: string | null
  subordinates: string[]
  type: string | null
  mission: string | null
  boundaries: { read?: string[]; write?: string[] }
}

export interface Organization {
  status: FrameworkStatus
  errors: string[]
  root: string | null
  roles: RoleNode[]
}

export interface RoleDetail {
  status: 'valid' | 'invalid' | 'missing'
  errors: string[]
  id?: string
  title?: string
  reports_to?: string | null
  subordinates?: string[]
  definition?: Record<string, unknown>
  memory?: string
}

export interface DirEntry {
  name: string
  path: string
  has_framework: boolean
  role_count: number
  empty: boolean
  entries: number
  registered: boolean
}

export interface DirListing {
  path: string
  parent: string | null
  entries: DirEntry[]
  truncated?: boolean
  error?: string
}

export interface ProviderView {
  name: string
  base_url: string
  models: string[]
  has_key: boolean
}

export interface ModelSettings {
  default: { provider: string; model: string }
  providers: ProviderView[]
}

/** 会话级模型设置：当前生效值、会话覆盖、全局可选清单（来自 settings.yaml）。 */
export interface SessionPrefs {
  session_type: string
  model: { provider: string; model: string; source: string }
  /** null = 厂商默认档位。 */
  reasoning_effort: string | null
  /** 会话级覆盖；null = 跟随角色级/项目级/全局级配置。 */
  override: { provider: string; model: string } | null
  models: { provider: string; model: string }[]
}

/** 思考档位探测结果：efforts 为空表示该模型不支持思考档位。 */
export interface EffortInfo {
  provider: string
  model: string
  efforts: string[]
  cached: boolean
}

/** PATCH 只改出现的字段；字段显式传 null 表示回默认。 */
export interface SessionPrefsPatch {
  provider?: string | null
  model?: string | null
  reasoning_effort?: string | null
}

export interface ModelTestResult {
  ok: boolean
  elapsed_ms?: number
  reply?: string
  error?: string
  provider?: string
  model?: string
  has_key?: boolean
}

export type TaskState =
  | 'created' | 'assigned' | 'running' | 'submitted' | 'reviewing'
  | 'supervising' | 'rework' | 'awaiting_human' | 'accepted'
  | 'escalated' | 'blocked' | 'cancelled'
// 与后端 DISPATCH_MODES 对齐：四档执行时机，别漏掉"记着"。
export type DispatchMode = 'now' | 'piggyback' | 'queued' | 'remember'

/** 经验候选与审核决定：运行提交候选，人审后定去向。 */
export interface LessonCandidate {
  id: string
  project_id: string
  task_id: string
  run_id: string
  role_id: string
  content: string
  suggested_target: string
  status: 'proposed' | 'decided' | 'recorded' | 'discarded'
  created_at: string
  decision: {
    target: LessonTarget
    reason: string
    decided_by: string
    applied_run_id: string | null
  } | null
}

export type LessonTarget = 'role_memory' | 'project_lesson' | 'discard'

export interface Task {
  id: string
  title: string
  state: TaskState
  assignee_role_id: string | null
  reviewer_role_id: string | null
  dispatch_mode: DispatchMode
  acceptance_criteria: string
  /** 总指挥派单时留下的完整原文，任务详情展示给人看。 */
  dispatch_text: string
  summary: string
  artifact_paths: string[]
  /** 前置任务 id；全部验收通过后本任务才起跑。 */
  depends_on: string[]
  /** 派单人：总指挥或角色 id，取消任务时按它通知。 */
  dispatched_by: string
  /** 已尝试次数，从 1 起；失败自动重试会加一，用完才上报派单人。 */
  attempt: number
  created_at: string
  updated_at: string
}

/** 人确认页：检查角色给出的结构化结论，随任务详情一起读。 */
export interface ReviewDetail {
  review: {
    passed: boolean
    summary: string
    issues: string[]
    checked_artifacts: string[]
    reviewer_role_id: string | null
    created_at: string
  } | null
  summary: string
  artifact_paths: string[]
  acceptance_criteria: string
}

/** 复盘页：检查意见、摘要与已确认的复盘记录。 */
export interface SupervisionDetail {
  review: {
    passed: boolean
    summary: string
    issues: string[]
    reviewer_role_id: string | null
    created_at: string
  } | null
  summary: string
  acceptance_criteria: string
  reviewed: {
    id: number
    payload: Record<string, string>
    created_at: string
  }[]
}

/** 四项复盘草案；人可编辑后确认。 */
export interface SupervisionDraft {
  task_definition: string
  assignment: string
  support: string
  organization: string
  conclusion: string
  decision: 'rework' | 'assigned' | 'escalated'
}

export type MessageKind = 'user' | 'assistant' | 'system'

/** 一轮运行的过程记录：思维链与工具调用按发生顺序排。 */
export type TraceStep =
  | { kind: 'thinking'; text: string }
  | { kind: 'tool'; name: string; arguments: Record<string, unknown>; result?: string }

export interface ChatMessage {
  id: string
  kind: MessageKind
  content: string
  run_id: string | null
  /** who/who_title 供群聊逐条回复显示角色名；kind 标记主持消息；trace 是这一轮的过程记录。 */
  payload: {
    proposal_id?: string
    /** 一轮多份提案时逐个给入口；单份时只有 proposal_id。 */
    proposal_ids?: string[]
    error?: string
    who?: string
    who_title?: string
    kind?: string
    role_id?: string
    task_title?: string
    trace?: { steps: TraceStep[] }
  } | null
  created_at: string
}

export interface ChatHistory {
  session_id: string | null
  /** 事件游标：接事件流时用它，避免把历史事件当成正在发生。 */
  cursor: number
  /** 会话显示名与群成员：进入已有群聊时带出，避免显示随机 id。 */
  session_name: string | null
  members: string[]
  messages: ChatMessage[]
}

export interface ChatRun {
  id: string
  status: string
}

/** 用量快照：对话页头部用量条的读数，四元组口径与落库一致。 */
export interface UsageSnapshot {
  token_in: number
  token_out: number
  cache_read_tokens: number
  cache_write_tokens: number
  total: number
  window_limit: number
  utilization_pct: number
  /** normal 绿 / warning 黄 / critical 红，到线提醒压缩。 */
  level: 'normal' | 'warning' | 'critical'
  by_role: Record<string, number>
  by_session: Record<string, number>
  captured_at: string | null
}

/** 对话块：每个会话最近一条往来，供总指挥页一屏总览。 */
export interface ConversationSummary {
  session_type: string
  name: string | null
  members?: string[]
  last_kind: MessageKind
  last_content: string
  last_at: string
  last_active_at: string
}

export interface ChatEvent {
  id: number
  type: string
  project_id: string
  /** 事件归属会话；后端按它过滤，前端据此接流，不再靠 run_id 反推。 */
  session_id: string | null
  run_id: string | null
  payload: Record<string, any>
  created_at: string
}

/** 后端连不上时给人看的统一提示（浏览器 TypeError 与代理 500 共用）。 */
const OFFLINE_HINT = '连不上服务，请确认后端已启动，或稍后重试'

/** 后端返回的错误体：detail 一定是给人看的中文。 */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string,
    readonly errors?: string[],
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, {
      ...init,
      headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    })
  } catch (cause) {
    // 主动 abort（如请求超时）抛 AbortError，给人话，别把英文原文丢到界面上。
    if ((cause as Error)?.name === 'AbortError') {
      throw new ApiError('请求超时，请稍后重试', 0)
    }
    // fetch 只在网络层失败（连不上/被中断）时抛 TypeError；HTTP 错误走下面 ok 分支。
    if (cause instanceof TypeError) {
      throw new ApiError(OFFLINE_HINT, 0)
    }
    throw cause
  }
  const text = await response.text()
  let body: any = null
  if (text) {
    try {
      body = JSON.parse(text)
    } catch {
      // 后端没启动时代理可能吐 HTML/text 而非 JSON；5xx 一律当「连不上」，别暴露原始响应。
      if (response.status >= 500) {
        throw new ApiError(OFFLINE_HINT, response.status)
      }
      // 4xx 的非 JSON 响应保留原文，裸抛 SyntaxError 会让上层看不出是请求失败。
      throw new ApiError(
        `请求失败（${response.status}），响应不是 JSON：${text.slice(0, 120)}`,
        response.status,
      )
    }
  }
  if (!response.ok) {
    // 后端没启动时代理返回 5xx（text/plain 或空 body），没有真实 detail：这属于「连不上」，不是业务错误。
    const detail = typeof body?.detail === 'string' && body.detail.trim() ? body.detail : null
    if (!detail && response.status >= 500) {
      throw new ApiError(OFFLINE_HINT, response.status)
    }
    throw new ApiError(
      detail ?? `请求失败（${response.status}）`,
      response.status,
      body?.code,
      body?.errors,
    )
  }
  return body as T
}

const json = (value: unknown): RequestInit => ({ body: JSON.stringify(value) })

export const api = {
  listProjects: () => request<{ projects: Project[] }>('/api/projects'),

  createProject: (name: string, id?: string) =>
    request<Project>('/api/projects', { method: 'POST', ...json({ name, id: id || null }) }),

  attachProject: (path: string, name?: string) =>
    request<Project>('/api/projects/attach', { method: 'POST', ...json({ path, name: name ?? null }) }),

  getProject: (id: string) => request<Project>(`/api/projects/${id}`),

  relocateProject: (id: string, path: string) =>
    request<Project>(`/api/projects/${id}/relocate`, { method: 'POST', ...json({ path }) }),

  listDirectories: (path: string, registeredPaths: string[]) =>
    request<DirListing>(
      `/api/fs/directories?path=${encodeURIComponent(path)}&registered_paths=${encodeURIComponent(
        registeredPaths.join(','),
      )}`,
    ),

  getOrganization: (projectId: string) =>
    request<Organization>(`/api/projects/${projectId}/organization`),

  getRole: (projectId: string, roleId: string) =>
    request<RoleDetail>(`/api/projects/${projectId}/roles/${roleId}`),

  listProposals: (projectId: string, status?: string) =>
    request<{ proposals: ProposalSummary[] }>(
      `/api/projects/${projectId}/proposals${status ? `?status=${status}` : ''}`,
    ),

  getProposal: (id: string) => request<ProposalDetail>(`/api/proposals/${id}`),

  editProposal: (id: string, files: { path: string; content: string }[]) =>
    request<ProposalDetail>(`/api/proposals/${id}`, {
      method: 'PATCH',
      ...json({ files }),
    }),

  /** 经验处置提案：保存人对每条经验原文与去向的编辑。 */
  editProposalEntries: (id: string, entries: LessonEntry[]) =>
    request<ProposalDetail>(`/api/proposals/${id}/entries`, {
      method: 'PATCH',
      ...json({ entries }),
    }),

  approveProposal: (id: string) =>
    request<ProposalDetail>(`/api/proposals/${id}/approve`, { method: 'POST', ...json({ decided_by: 'human' }) }),

  rejectProposal: (id: string, reason?: string) =>
    request<ProposalDetail>(`/api/proposals/${id}/reject`, {
      method: 'POST',
      ...json({ decided_by: 'human', reason: reason ?? null }),
    }),

  proposeFramework: (projectId: string) =>
    request<{ text: string; proposal_id: string | null; steps: number }>(
      `/api/projects/${projectId}/framework/propose`,
      { method: 'POST' },
    ),

  getModels: () => request<ModelSettings>('/api/settings/models'),

  // 切换全局默认模型：只改 default，不碰供应商与密钥。
  updateDefaultModel: (provider: string, model: string) =>
    request<ModelSettings>('/api/settings/models', {
      method: 'PUT',
      body: JSON.stringify({ default: { provider, model } }),
    }),

  testModel: () => request<ModelTestResult>('/api/settings/models/test', { method: 'POST' }),

  testProjectModel: (projectId: string) =>
    request<ModelTestResult>(`/api/projects/${projectId}/model/test`, { method: 'POST' }),

  getProjectModel: (projectId: string) =>
    request<{
      configured?: boolean
      provider?: string
      model?: string
      source?: string
      has_key?: boolean
      error?: string
    }>(`/api/projects/${projectId}/model`),

  listTasks: (projectId: string, state?: string) =>
    request<{ tasks: Task[] }>(
      `/api/projects/${projectId}/tasks${state ? `?state=${state}` : ''}`,
    ),

  getTask: (projectId: string, taskId: string) =>
    request<{ task: Task } | { error: string }>(`/api/projects/${projectId}/tasks/${taskId}`),

  startTask: (projectId: string, taskId: string) =>
    request<{ task_id: string; started: boolean } | { error: string }>(
      `/api/projects/${projectId}/tasks/${taskId}/start`,
      { method: 'POST' },
    ),

  getReview: (projectId: string, taskId: string) =>
    request<{ detail: ReviewDetail } | { error: string }>(
      `/api/projects/${projectId}/tasks/${taskId}/review`,
    ),

  acceptTask: (projectId: string, taskId: string) =>
    request<{ task_id: string; state: string } | { error: string }>(
      `/api/projects/${projectId}/tasks/${taskId}/accept`,
      { method: 'POST' },
    ),

  rejectTask: (projectId: string, taskId: string, reason: string) =>
    request<{ task_id: string; state: string } | { error: string }>(
      `/api/projects/${projectId}/tasks/${taskId}/reject`,
      { method: 'POST', ...json({ reason }) },
    ),

  cancelTask: (projectId: string, taskId: string, reason = '') =>
    request<{ task_id: string; state: string } | { error: string }>(
      `/api/projects/${projectId}/tasks/${taskId}/cancel?reason=${encodeURIComponent(reason)}`,
      { method: 'POST' },
    ),

  getSupervision: (projectId: string, taskId: string) =>
    request<{ detail: SupervisionDetail } | { error: string }>(
      `/api/projects/${projectId}/tasks/${taskId}/supervision`,
    ),

  draftSupervision: (projectId: string, taskId: string, signal?: AbortSignal) =>
    request<{ draft: SupervisionDraft } | { error: string }>(
      `/api/projects/${projectId}/tasks/${taskId}/supervision/draft`,
      { method: 'POST', signal },
    ),

  confirmSupervision: (projectId: string, taskId: string, draft: SupervisionDraft) =>
    request<{ task_id: string; state: string } | { error: string }>(
      `/api/projects/${projectId}/tasks/${taskId}/supervision/confirm`,
      { method: 'POST', ...json(draft) },
    ),

  listLessons: (projectId: string, status?: string) =>
    request<{ candidates: LessonCandidate[] } | { error: string }>(
      `/api/projects/${projectId}/lessons${status ? `?status=${encodeURIComponent(status)}` : ''}`,
    ),

  listTaskLessons: (projectId: string, taskId: string) =>
    request<{ candidates: LessonCandidate[] } | { error: string }>(
      `/api/projects/${projectId}/tasks/${taskId}/lessons`,
    ),

  decideLesson: (projectId: string, candidateId: string, target: LessonTarget, reason: string) =>
    request<{ error?: string }>(
      `/api/projects/${projectId}/lessons/${candidateId}/decide`,
      { method: 'POST', ...json({ target, reason }) },
    ),

  getMessages: (projectId: string, sessionType?: string) =>
    request<ChatHistory>(
      `/api/projects/${projectId}/messages${sessionType ? `?session_type=${encodeURIComponent(sessionType)}` : ''}`,
    ),

  getRun: (projectId: string, sessionType?: string) =>
    request<{ run: ChatRun | null }>(
      `/api/projects/${projectId}/chat${sessionType ? `?session_type=${encodeURIComponent(sessionType)}` : ''}`,
    ),

  listConversations: (projectId: string) =>
    request<{ conversations: ConversationSummary[] }>(
      `/api/projects/${projectId}/conversations`,
    ),

  /** 会话级模型设置：当前生效模型、思考档位与会话覆盖。 */
  getSessionPrefs: (projectId: string, sessionType: string) =>
    request<SessionPrefs>(
      `/api/projects/${projectId}/chat/settings?session_type=${encodeURIComponent(sessionType)}`,
    ),

  /** 改会话级模型设置；只传要改的字段，null 表示回默认。返回改后的完整设置。 */
  updateSessionPrefs: (projectId: string, sessionType: string, patch: SessionPrefsPatch) =>
    request<SessionPrefs>(
      `/api/projects/${projectId}/chat/settings?session_type=${encodeURIComponent(sessionType)}`,
      { method: 'PATCH', ...json(patch) },
    ),

  /** 该模型支持的思考档位；首次探测较慢（2~5 秒），前端要给 loading。 */
  getSessionEfforts: (projectId: string, sessionType: string) =>
    request<EffortInfo>(
      `/api/projects/${projectId}/chat/settings/efforts?session_type=${encodeURIComponent(sessionType)}`,
    ),

  /** 当前用量快照；带 sessionId 时只看该会话。 */
  getUsage: (projectId: string, sessionId?: string | null) =>
    request<UsageSnapshot>(
      `/api/projects/${projectId}/usage${sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''}`,
    ),

  sendMessage: (
    projectId: string,
    content: string,
    sessionType?: string,
    members?: string[],
  ) =>
    request<{ run: ChatRun; session_id: string; message: { id: string; kind: MessageKind; content: string } }>(
      `/api/projects/${projectId}/chat${sessionType ? `?session_type=${encodeURIComponent(sessionType)}` : ''}`,
      { method: 'POST', ...json(members?.length ? { content, members } : { content }) },
    ),

  /** 群聊改名：手动名覆盖自动名；session_type 形如 group:<id>。 */
  renameSession: (projectId: string, sessionType: string, name: string) =>
    request<{ session_type: string; name: string }>(
      `/api/projects/${projectId}/chat/name?session_type=${encodeURIComponent(sessionType)}`,
      { method: 'PUT', ...json({ name }) },
    ),

  /** 事件流地址；浏览器自带断线重连，游标走标准 Last-Event-ID 头。 */

  streamUrl: (projectId: string, cursor: number, sessionId?: string | null) =>
    `/api/projects/${projectId}/events/stream?after=${cursor}${sessionId ? `&session_id=${encodeURIComponent(sessionId)}` : ''}`,
}
