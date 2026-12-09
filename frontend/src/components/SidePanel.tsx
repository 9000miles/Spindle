/** 工作台右侧面板：对话 / 任务 / 组织三个 tab；组织整棵树默认全展开。 */
import { useMemo, useState, type ReactNode } from 'react'
import {
  api,
  type ConversationSummary,
  type Organization,
  type RoleNode,
  type Task,
  type TaskState,
} from '../api'
import { useAsync } from './useAsync'
import { ErrorNote, StatusDot } from './ui'
import './sidepanel.css'

const STATE_FILTERS: { value: string; label: string }[] = [
  { value: '', label: '全部' },
  { value: 'created', label: '已创建' },
  { value: 'assigned', label: '已指派' },
  { value: 'running', label: '进行中' },
  { value: 'submitted', label: '已提交' },
  { value: 'escalated', label: '已上报' },
  { value: 'rework', label: '返工' },
  { value: 'blocked', label: '受阻' },
  { value: 'awaiting_human', label: '待人确认' },
]

const GROUPS: { label: string; states: TaskState[] }[] = [
  // blocked/escalated/rework 都还没结束，归"进行中"才能被人看见并继续处理。
  { label: '进行中', states: ['running', 'submitted', 'reviewing', 'supervising', 'awaiting_human', 'blocked', 'escalated', 'rework'] },
  { label: '待启动', states: ['created', 'assigned'] },
  { label: '已结束', states: ['accepted', 'cancelled'] },
]

export default function SidePanel({
  projectId,
  open,
  onToggle,
  roleFilter,
  onClearRoleFilter,
  onOpenTask,
  onOpenRole,
  onEnterRole,
  onEnterRoleById,
  onEnterGroup,
}: {
  projectId: string
  open: boolean
  onToggle: () => void
  roleFilter: string | null
  onClearRoleFilter: () => void
  onOpenTask: (task: Task) => void
  onOpenRole: (role: RoleNode) => void
  onEnterRole: (role: RoleNode) => void
  /** 对话块点击跳转：传角色 id，由上游决定从任务还是组织进入。 */
  onEnterRoleById: (roleId: string) => void
  /** 群聊对话块点击跳转：传完整 session_type（group:<id>）。 */
  onEnterGroup: (sessionType: string) => void
}) {
  const [tab, setTab] = useState<'conversations' | 'tasks' | 'org'>('conversations')

  if (!open) {
    return (
      <button className="panel-reveal" onClick={onToggle} aria-label="展开右侧面板">
        对话 / 任务 / 组织 ‹
      </button>
    )
  }

  return (
    <aside className="sidepanel" aria-label="对话、任务与组织">
      <header className="sidepanel-head">
        <div className="panel-tabs" role="tablist">
          <button
            role="tab"
            aria-selected={tab === 'conversations'}
            className={tab === 'conversations' ? 'on' : ''}
            onClick={() => setTab('conversations')}
          >
            对话
          </button>
          <button
            role="tab"
            aria-selected={tab === 'tasks'}
            className={tab === 'tasks' ? 'on' : ''}
            onClick={() => setTab('tasks')}
          >
            任务
          </button>
          <button
            role="tab"
            aria-selected={tab === 'org'}
            className={tab === 'org' ? 'on' : ''}
            onClick={() => setTab('org')}
          >
            组织
          </button>
        </div>
        <button className="panel-hide" onClick={onToggle} aria-label="收起右侧面板">
          ›
        </button>
      </header>
      {tab === 'conversations' ? (
        <ConversationsPanel
          projectId={projectId}
          onEnterRoleById={onEnterRoleById}
          onEnterGroup={onEnterGroup}
        />
      ) : tab === 'tasks' ? (
        <TasksPanel
          projectId={projectId}
          roleFilter={roleFilter}
          onClearRoleFilter={onClearRoleFilter}
          onOpenTask={onOpenTask}
        />
      ) : (
        <OrgPanel
          projectId={projectId}
          onOpenRole={onOpenRole}
          onEnterRole={onEnterRole}
        />
      )}
    </aside>
  )
}

/** 对话面板：每个角色一个对话块，显示最近往来，点击进入完整对话页。 */
function ConversationsPanel({
  projectId,
  onEnterRoleById,
  onEnterGroup,
}: {
  projectId: string
  onEnterRoleById: (roleId: string) => void
  onEnterGroup: (sessionType: string) => void
}) {
  const conversations = useAsync<{ conversations: ConversationSummary[] }>(
    () => api.listConversations(projectId),
    [projectId],
  )
  const org = useAsync<Organization>(() => api.getOrganization(projectId), [projectId])

  const titleById = useMemo(
    () => new Map((org.data?.roles ?? []).map((role) => [role.id, role.title])),
    [org.data],
  )

  const roleThreads = (conversations.data?.conversations ?? []).filter(
    (item) => item.session_type.startsWith('role:'),
  )
  const groupThreads = (conversations.data?.conversations ?? []).filter(
    (item) => item.session_type.startsWith('group:'),
  )
  const convBlock = (item: ConversationSummary, title: string, rid: string, onClick: () => void, group = false) => (
    <button key={item.session_type} className="convblock" onClick={onClick} aria-label={`进入${title}对话`}>
      <span className="top">
        <b>{title}</b>
        {group ? <span className="rid">群聊 · 总指挥主持</span> : <span className="rid mono">{rid}</span>}
      </span>
      <span className="prev">
        <em>{item.last_kind === 'user' ? '我：' : group ? '助手：' : `${title}：`}</em>
        {item.last_content}
      </span>
      <span className="foot">
        <span className="mono">{item.last_at.slice(0, 16).replace('T', ' ')}</span>
        <span className="go">进入对话 ›</span>
      </span>
    </button>
  )

  return (
    <div className="panel-content">
      <p className="conv-hint">每个角色一个对话块 · @ 多人建群聊（总指挥主持）· 显示最近往来，点击进入。</p>
      <ErrorNote error={conversations.error} />
      <div className="panel-scroll">
        {conversations.loading && !conversations.data ? <p className="empty">载入中…</p> : null}
        {!conversations.loading && !roleThreads.length && !groupThreads.length ? (
          <p className="empty">还没有和任何角色单独聊过。从「组织」页点角色即可开始。</p>
        ) : null}
        {groupThreads.map((item) => {
          const gid = item.session_type.slice('group:'.length)
          const autoName = (item.members ?? []).map((id) => titleById.get(id) ?? id).join(' · ')
          const label = item.name || autoName || `群聊 ${gid.slice(0, 6)}`
          return convBlock(item, label, gid, () => onEnterGroup(item.session_type), true)
        })}
        {roleThreads.map((item) => {
          const roleId = item.session_type.slice('role:'.length)
          const title = titleById.get(roleId) ?? roleId
          return convBlock(item, title, roleId, () => onEnterRoleById(roleId))
        })}
      </div>
    </div>
  )
}

/** 任务面板：搜索 + 状态筛选 + 分组；进角色对话后带「只看当前角色」过滤条。 */
function TasksPanel({
  projectId,
  roleFilter,
  onClearRoleFilter,
  onOpenTask,
}: {
  projectId: string
  roleFilter: string | null
  onClearRoleFilter: () => void
  onOpenTask: (task: Task) => void
}) {
  const tasks = useAsync(() => api.listTasks(projectId), [projectId])
  // 角色 id 是随机串，用组织名替换后再显示。
  const org = useAsync<Organization>(() => api.getOrganization(projectId), [projectId])
  const titleById = useMemo(
    () => new Map((org.data?.roles ?? []).map((role) => [role.id, role.title])),
    [org.data],
  )
  const [query, setQuery] = useState('')
  const [state, setState] = useState('')

  const items = useMemo(() => {
    const list = tasks.data?.tasks ?? []
    return list.filter((task) => {
      if (state && task.state !== state) return false
      if (roleFilter && task.assignee_role_id !== roleFilter) return false
      if (query && !`${task.title} ${task.id}`.toLowerCase().includes(query.toLowerCase())) {
        return false
      }
      return true
    })
  }, [tasks.data, query, state, roleFilter])

  return (
    <div className="panel-content">
      {roleFilter ? (
        <div className="role-note">
          <span>只看当前角色派到的任务</span>
          <button onClick={onClearRoleFilter}>清除</button>
        </div>
      ) : null}
      <input
        className="panel-search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="搜索任务…"
        aria-label="搜索任务"
      />
      <div className="chips" role="group" aria-label="按状态筛选">
        {STATE_FILTERS.map((filter) => (
          <button
            key={filter.value}
            className={state === filter.value ? 'on' : ''}
            onClick={() => setState(filter.value)}
          >
            {filter.label}
          </button>
        ))}
      </div>
      <ErrorNote error={tasks.error} />
      <div className="panel-scroll">
        {tasks.loading && !tasks.data ? <p className="empty">载入中…</p> : null}
        {!tasks.loading && !items.length ? <p className="empty">没有符合条件的任务。</p> : null}
        {GROUPS.map((group) => {
          const groupItems = items.filter((task) => group.states.includes(task.state))
          if (!groupItems.length) return null
          return (
            <details key={group.label} className="task-group" open>
              <summary>
                {group.label} <span className="label">{groupItems.length}</span>
              </summary>
              {groupItems.map((task) => (
                <button key={task.id} className="task-item" onClick={() => onOpenTask(task)}>
                  <span className="task-line">
                    <span>{task.title}</span>
                    <StatusDot status={task.state} />
                  </span>
                  <span className="task-meta mono" title={task.assignee_role_id ?? undefined}>
                    {task.assignee_role_id ? titleById.get(task.assignee_role_id) ?? task.assignee_role_id : '未指派'}
                  </span>
                </button>
              ))}
            </details>
          )
        })}
      </div>
    </div>
  )
}

/** 组织面板：按 reports_to / subordinates 构建整棵树，默认全展开；组织节点可折叠，搜索整树高亮。 */
function OrgPanel({
  projectId,
  onOpenRole,
  onEnterRole,
}: {
  projectId: string
  onOpenRole: (role: RoleNode) => void
  onEnterRole: (role: RoleNode) => void
}) {
  const org = useAsync<Organization>(() => api.getOrganization(projectId), [projectId])
  const [query, setQuery] = useState('')
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set())

  const roles = org.data?.roles ?? []
  const rootId = org.data?.root ?? null
  const byId = useMemo(() => new Map(roles.map((role) => [role.id, role])), [roles])
  const q = query.trim().toLowerCase()

  const toggle = (id: string) => {
    setCollapsed((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  // 递归渲染子树：组织节点折叠时隐藏其 children，搜索命中整行高亮但不隐藏节点。
  const renderNode = (id: string, depth: number): ReactNode => {
    const role = byId.get(id)
    if (!role) return null
    const isOrg = role.subordinates.length > 0
    const isCollapsed = collapsed.has(id)
    const hit = q && `${role.id} ${role.title}`.toLowerCase().includes(q)
    return (
      <div key={id} className="org-branch">
        <div
          className={`org-node${isOrg ? ' is-org' : ''}${hit ? ' org-hit' : ''}`}
          style={{ paddingLeft: 8 + depth * 14 }}
        >
          <button
            className="org-main"
            onClick={() => (isOrg ? toggle(id) : onEnterRole(role))}
            aria-label={isOrg ? `${role.title}，${isCollapsed ? '展开' : '折叠'}下级` : `进入${role.title}对话`}
          >
            <span className="org-tog">{isOrg ? (isCollapsed ? '▸' : '▾') : '·'}</span>
            <span className="org-name">{role.title}</span>
            <span className="label">
              {isOrg ? `${role.subordinates.length} 个下级` : '角色 · 对话 ›'}
            </span>
          </button>
          {!isOrg ? (
            <button className="org-detail" onClick={() => onOpenRole(role)} aria-label={`${role.title}详情`}>
              详情
            </button>
          ) : null}
        </div>
        {isOrg && !isCollapsed
          ? role.subordinates.map((childId) => renderNode(childId, depth + 1))
          : null}
      </div>
    )
  }

  // 根节点优先取 Framework.root，缺失时退回没有 reports_to 的角色，保证整棵树有入口。
  const roots = rootId && byId.has(rootId)
    ? [rootId]
    : roles.filter((r) => !r.reports_to).map((r) => r.id)

  return (
    <div className="panel-content">
      <input
        className="panel-search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="搜索组织或角色（整树高亮）…"
        aria-label="搜索组织或角色"
      />
      <ErrorNote error={org.error} />
      <div className="panel-scroll">
        {org.loading && !org.data ? <p className="empty">载入中…</p> : null}
        {!org.data && !org.loading ? <p className="empty">组织架构未建立。</p> : null}
        {org.data && !roles.length ? <p className="empty">组织里还没有角色。</p> : null}
        {roots.map((id) => renderNode(id, 0))}
      </div>
    </div>
  )
}
