/** 工作台右侧面板：任务与组织两个 tab，内容可筛选搜索；角色只在组织里逐层下钻。 */
import { useMemo, useState } from 'react'
import { api, type Organization, type RoleNode, type Task, type TaskState } from '../api'
import { useAsync } from './useAsync'
import { ErrorNote, StatusDot } from './ui'
import './sidepanel.css'

const STATE_FILTERS: { value: string; label: string }[] = [
  { value: '', label: '全部' },
  { value: 'created', label: '已创建' },
  { value: 'assigned', label: '已指派' },
  { value: 'running', label: '进行中' },
  { value: 'submitted', label: '已提交' },
  { value: 'blocked', label: '受阻' },
  { value: 'awaiting_human', label: '待人确认' },
]

const GROUPS: { label: string; states: TaskState[] }[] = [
  { label: '进行中', states: ['running', 'submitted', 'reviewing', 'supervising', 'awaiting_human'] },
  { label: '待启动', states: ['created', 'assigned'] },
  { label: '已结束', states: ['accepted', 'blocked', 'cancelled', 'rework'] },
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
}: {
  projectId: string
  open: boolean
  onToggle: () => void
  roleFilter: string | null
  onClearRoleFilter: () => void
  onOpenTask: (task: Task) => void
  onOpenRole: (role: RoleNode) => void
  onEnterRole: (role: RoleNode) => void
}) {
  const [tab, setTab] = useState<'tasks' | 'org'>('tasks')

  if (!open) {
    return (
      <button className="panel-reveal" onClick={onToggle} aria-label="展开右侧面板">
        任务 / 组织 ‹
      </button>
    )
  }

  return (
    <aside className="sidepanel" aria-label="任务与组织">
      <header className="sidepanel-head">
        <div className="panel-tabs" role="tablist">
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
      {tab === 'tasks' ? (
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
                  <span className="task-meta mono">
                    {task.id} · {task.assignee_role_id ?? '未指派'}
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

/** 组织面板：只显示当前节点的直接下级，逐层下钻，面包屑可返回。 */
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
  const [here, setHere] = useState<string | null>(null)
  const [query, setQuery] = useState('')

  const rootId = org.data?.root ?? null
  // here=null 表示在根层：显示 root 的直接下级，而不是 root 自己。
  const hereId = here ?? rootId
  const nodes = useMemo(() => {
    const roles = org.data?.roles ?? []
    const children = roles.filter((role) => role.reports_to === hereId)
    if (!query) return children
    return roles.filter((role) => `${role.id} ${role.title}`.toLowerCase().includes(query.toLowerCase()))
  }, [org.data, hereId, query])

  const current = org.data?.roles.find((role) => role.id === here)

  return (
    <div className="panel-content">
      <input
        className="panel-search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="搜索角色…"
        aria-label="搜索角色"
      />
      <div className="org-crumb">
        <button className={!query && !here ? 'on' : ''} onClick={() => { setHere(null); setQuery('') }}>
          {current && here ? '总指挥' : (org.data?.roles.find((r) => r.id === rootId)?.title ?? '总指挥')}
        </button>
        {here && !query ? (
          <>
            <span>/</span>
            <button className="on" onClick={() => setHere(current?.reports_to ?? null)}>{current?.title ?? here}</button>
          </>
        ) : null}
      </div>
      <ErrorNote error={org.error} />
      <div className="panel-scroll">
        {org.loading && !org.data ? <p className="empty">载入中…</p> : null}
        {!nodes.length ? <p className="empty">这一层没有角色。</p> : null}
        {nodes.map((role) => (
          <div key={role.id} className="org-node">
            <button
              className="org-main"
              onClick={() =>
                role.subordinates.length ? setHere(role.id) : onEnterRole(role)
              }
            >
              <span>{role.title}</span>
              <span className="label">
                {role.subordinates.length ? `${role.subordinates.length} 个下级 ›` : '角色 · 对话 ›'}
              </span>
            </button>
            <button className="org-detail" onClick={() => onOpenRole(role)} aria-label={`${role.title}详情`}>
              详情
            </button>
          </div>
        ))}
      </div>
    </div>
  )
}
