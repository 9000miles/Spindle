/** 任务页：看得到状态、执行时机和产出；排队任务可在这里手动放行。 */
import { useMemo, useState } from 'react'
import { Link, useOutletContext, useParams } from 'react-router-dom'
import { api, type Project, type Task, type TaskState } from '../api'
import { useAsync } from '../components/useAsync'
import { Button, Empty, ErrorNote, Panel, StatusDot } from '../components/ui'
import './tasks.css'

const STATE_TEXT: Record<TaskState, string> = {
  created: '已创建',
  assigned: '已指派',
  running: '进行中',
  submitted: '已提交',
  reviewing: '审查中',
  supervising: '复盘中',
  rework: '返工',
  awaiting_human: '待人确认',
  accepted: '已验收',
  escalated: '已上报',
  blocked: '受阻',
  cancelled: '已取消',
}

const MODE_TEXT: Record<string, string> = {
  now: '插队',
  piggyback: '捎带',
  queued: '排队',
  remember: '记着',
}

// 默认隐藏已验收/已取消；escalated 是待处理异常，保留在列表里。
const DEFAULT_HIDDEN: TaskState[] = ['accepted', 'cancelled']
// 后端 start_queued 只接受 assigned；running 任务点「放行」必报错。
const RELEASABLE_STATES: TaskState[] = ['assigned']

export default function TasksPage() {
  const project = useOutletContext<Project>()
  const { projectId = '' } = useParams()
  const { data, error, loading, reload } = useAsync(
    () => api.listTasks(projectId),
    [projectId],
  )
  // 角色 id 是随机串，用组织名替换后再显示。
  const org = useAsync(() => api.getOrganization(projectId), [projectId])
  const titleById = useMemo(
    () => new Map((org.data?.roles ?? []).map((role) => [role.id, role.title])),
    [org.data],
  )
  const [stateFilter, setStateFilter] = useState<string>('')
  const [showDone, setShowDone] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [actionError, setActionError] = useState<unknown>(null)
  const [actionNote, setActionNote] = useState<string | null>(null)

  const tasks = (data?.tasks ?? []).filter(
    (task) =>
      (!stateFilter || task.state === stateFilter) &&
      // 显式筛选某状态时，不再叠加「显示已完成」把它藏掉。
      (showDone || !DEFAULT_HIDDEN.includes(task.state) || task.state === stateFilter),
  )

  async function start(task: Task) {
    setBusy(task.id)
    setActionError(null)
    setActionNote(null)
    try {
      const result = await api.startTask(projectId, task.id)
      if ('error' in result) {
        setActionError(new Error(result.error))
      } else if (!result.started) {
        // 后端拒绝重复放行时不静默：说明任务已启动或状态已变。
        setActionNote('任务已启动或状态已变化，请刷新查看。')
        reload()
      } else {
        reload()
      }
    } catch (cause) {
      setActionError(cause)
    } finally {
      setBusy(null)
    }
  }

  return (
    <>
      <header className="page-head">
        <div>
          <span className="label">项目 · 任务</span>
          <h1 className="page-title">{project.name}</h1>
        </div>
        <div className="page-actions">
          <select value={stateFilter} onChange={(event) => setStateFilter(event.target.value)} aria-label="按状态筛选">
            <option value="">全部状态</option>
            {Object.entries(STATE_TEXT).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
          <Button onClick={() => setShowDone((value) => !value)} aria-pressed={showDone}>
            {showDone ? '隐藏已完成' : '显示已完成'}
          </Button>
          <Link to={`/projects/${projectId}/proposals`}><Button>经验审核</Button></Link>
          <Link to={`/projects/${projectId}`}><Button>回对话</Button></Link>
        </div>
      </header>

      <ErrorNote error={error ?? actionError} />
      {actionNote ? <p className="note">{actionNote}</p> : null}

      {loading && !data ? (
        <p className="empty">载入中…</p>
      ) : tasks.length === 0 ? (
        <Empty>还没有任务。在项目对话里让总指挥派活。</Empty>
      ) : (
        <Panel title={`${tasks.length} 条任务`} flush>
          <ul className="task-list">
            {tasks.map((task) => (
              <li key={task.id} className="task-row">
                <div className="task-main">
                  <Link to={`/projects/${projectId}/tasks/${task.id}`} className="task-title">{task.title}</Link>
                </div>
                <div className="task-meta">
                  <StatusDot status={task.state} />
                  <span className="label">{MODE_TEXT[task.dispatch_mode] ?? task.dispatch_mode}</span>
                  {task.assignee_role_id ? (
                    <span className="label">{titleById.get(task.assignee_role_id) ?? task.assignee_role_id}</span>
                  ) : null}
                  {task.attempt > 1 ? (
                    <span className="label" title="失败后自动重试的次数">第 {task.attempt} 次尝试</span>
                  ) : null}
                </div>
                {RELEASABLE_STATES.includes(task.state) ? (
                  <Button onClick={() => start(task)} disabled={busy === task.id} title="手动放行这个任务">
                    {busy === task.id ? '放行中…' : '放行'}
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </>
  )
}
