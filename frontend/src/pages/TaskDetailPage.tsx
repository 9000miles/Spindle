/** 任务详情：看验收标准、执行记录与产出；排队任务可在这里放行。 */
import { useOutletContext, useParams } from 'react-router-dom'
import { api, type Project } from '../api'
import { useAsync } from '../components/useAsync'
import { Button, Crumb, ErrorNote, Panel, StatusDot } from '../components/ui'
import { useState } from 'react'
import './tasks.css'

const MODE_TEXT: Record<string, string> = {
  now: '马上干',
  piggyback: '捎带干',
  queued: '排队',
}

/** ISO 时间串转本地可读格式；空值给占位。 */
function readableTime(iso: string): string {
  if (!iso) return '—'
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString('zh-CN')
}

export default function TaskDetailPage() {
  const project = useOutletContext<Project>()
  const { projectId = '', taskId = '' } = useParams()
  const { data, error, loading, reload } = useAsync(
    () => api.getTask(projectId, taskId),
    [projectId, taskId],
  )
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<unknown>(null)
  const [actionNote, setActionNote] = useState<string | null>(null)

  const task = data && 'task' in data ? data.task : null

  async function start() {
    setBusy(true)
    setActionError(null)
    setActionNote(null)
    try {
      const result = await api.startTask(projectId, taskId)
      if ('error' in result) {
        setActionError(new Error(result.error))
      } else if (!result.started) {
        setActionNote('任务已启动或状态已变化，请刷新查看。')
        reload()
      } else {
        reload()
      }
    } catch (cause) {
      setActionError(cause)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Crumb items={[
        { label: '项目', to: '/' },
        { label: project.name, to: `/projects/${projectId}` },
        { label: '任务', to: `/projects/${projectId}/tasks` },
        { label: taskId },
      ]} />
      <header className="page-head">
        <div>
          <span className="label">任务详情</span>
          <h1 className="page-title">{task?.title ?? taskId}</h1>
        </div>
        {task && task.state === 'assigned' ? (
          <div className="page-actions">
            <Button variant="primary" onClick={start} disabled={busy}>
              {busy ? '放行中…' : '手动放行'}
            </Button>
          </div>
        ) : null}
      </header>

      <ErrorNote error={error ?? actionError ?? (data && 'error' in data ? new Error(data.error) : null)} />
      {actionNote ? <p className="note">{actionNote}</p> : null}

      {loading && !data ? (
        <p className="empty">载入中…</p>
      ) : !task ? (
        <p className="empty">任务不存在。</p>
      ) : (
        <div className="task-detail">
          <Panel title="状态">
            <div className="task-facts">
              <div><span className="label">当前状态</span><StatusDot status={task.state} /></div>
              <div><span className="label">执行时机</span><span>{MODE_TEXT[task.dispatch_mode] ?? task.dispatch_mode}</span></div>
              <div><span className="label">执行角色</span><span className="mono">{task.assignee_role_id ?? '—'}</span></div>
              <div><span className="label">审查角色</span><span className="mono">{task.reviewer_role_id ?? '—'}</span></div>
              <div><span className="label">创建时间</span><span className="mono">{readableTime(task.created_at)}</span></div>
              <div><span className="label">更新时间</span><span className="mono">{readableTime(task.updated_at)}</span></div>
            </div>
          </Panel>
          <Panel title="验收标准">
            <p className="pre-wrap">{task.acceptance_criteria}</p>
          </Panel>
          <Panel title="执行摘要">
            <p className="pre-wrap">{task.summary || '尚无摘要。'}</p>
          </Panel>
          <Panel title="产出文件">
            {task.artifact_paths.length === 0 ? (
              <p className="empty">尚无产出。</p>
            ) : (
              <ul>
                {task.artifact_paths.map((path) => <li key={path} className="mono">{path}</li>)}
              </ul>
            )}
          </Panel>
        </div>
      )}
    </>
  )
}
