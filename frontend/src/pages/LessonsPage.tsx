/** 经验审核页：执行角色提交的经验候选由人定去向（角色记忆 / 项目教训 / 丢弃）。 */
import { useState } from 'react'
import { Link, useOutletContext, useParams } from 'react-router-dom'
import { api, type LessonCandidate, type LessonTarget, type Project } from '../api'
import { useAsync } from '../components/useAsync'
import { Button, ErrorNote, Panel } from '../components/ui'
import './tasks.css'

const TARGET_TEXT: Record<LessonTarget, string> = {
  role_memory: '写入角色记忆',
  project_lesson: '写入项目教训',
  discard: '丢弃',
}

const STATUS_TEXT: Record<LessonCandidate['status'], string> = {
  proposed: '待审核',
  decided: '已审核',
  recorded: '已写入',
  discarded: '已丢弃',
}

/** 单条候选的审核行：待审核时可编辑去向与理由，审核后只读显示结果。 */
function LessonRow({
  item,
  projectId,
  onDecided,
}: {
  item: LessonCandidate
  projectId: string
  onDecided: () => void
}) {
  const [target, setTarget] = useState<LessonTarget>(
    item.suggested_target === 'role_memory' || item.suggested_target === 'project_lesson'
      ? item.suggested_target
      : 'discard',
  )
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  async function submit() {
    setBusy(true)
    setError(null)
    try {
      const result = await api.decideLesson(projectId, item.id, target, reason)
      if ('error' in result && result.error) {
        setError(new Error(result.error))
      } else {
        onDecided()
      }
    } catch (cause) {
      setError(cause)
    } finally {
      setBusy(false)
    }
  }

  return (
    <li className="task-row">
      <div className="task-main">
        <span className="pre-wrap">{item.content}</span>
        <span className="task-id mono">
          {item.role_id} · {new Date(item.created_at).toLocaleString('zh-CN')}
        </span>
      </div>
      <div className="task-meta"><span className="label">{STATUS_TEXT[item.status]}</span></div>
      <ErrorNote error={error} />
      {item.decision ? (
        <div>
          <span className="label">审核结果：{TARGET_TEXT[item.decision.target]}</span>
          <p className="pre-wrap">{item.decision.reason || '（无理由）'}</p>
        </div>
      ) : (
        <div>
          <label className="field">
            <span className="label">去向</span>
            <select value={target} onChange={(event) => setTarget(event.target.value as LessonTarget)}>
              {(Object.keys(TARGET_TEXT) as LessonTarget[]).map((value) => (
                <option key={value} value={value}>{TARGET_TEXT[value]}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="label">理由（必填）</span>
            <textarea value={reason} onChange={(event) => setReason(event.target.value)} rows={2} />
          </label>
          <Button variant="primary" onClick={submit} disabled={busy || !reason.trim()}>
            {busy ? '提交中…' : '确认审核'}
          </Button>
        </div>
      )}
    </li>
  )
}

export default function LessonsPage() {
  const project = useOutletContext<Project>()
  const { projectId = '' } = useParams()
  const { data, error, loading, reload } = useAsync(() => api.listLessons(projectId), [projectId])

  return (
    <>
      <header className="page-head">
        <div>
          <span className="label">项目 · 经验</span>
          <h1 className="page-title">{project.name}</h1>
        </div>
        <div className="page-actions">
          <Link to={`/projects/${projectId}/tasks`}><Button>任务</Button></Link>
          <Link to={`/projects/${projectId}`}><Button>回对话</Button></Link>
        </div>
      </header>

      <ErrorNote error={error} />
      {loading && !data ? (
        <p className="empty">载入中…</p>
      ) : (
        <Panel title={`${data && 'candidates' in data ? data.candidates.length : 0} 条经验候选`} flush>
          {!data || 'error' in data ? (
            <p className="empty">载入失败。</p>
          ) : data.candidates.length === 0 ? (
            <p className="empty">
              还没有经验候选。任务提交时执行角色写下的经验会先到这里，由人决定去角色记忆、项目教训还是丢弃。
            </p>
          ) : (
            <ul className="task-list">
              {data.candidates.map((item) => (
                <LessonRow key={item.id} item={item} projectId={projectId} onDecided={reload} />
              ))}
            </ul>
          )}
        </Panel>
      )}
    </>
  )
}
