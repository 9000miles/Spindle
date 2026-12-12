/** 任务详情：看验收标准、执行记录与产出；排队任务可放行，待确认任务可确认/驳回。 */
import { Link, useOutletContext, useParams } from 'react-router-dom'
import { api, type Organization, type Project, type ReviewDetail, type SupervisionDetail, type SupervisionDraft } from '../api'
import { useAsync } from '../components/useAsync'
import { Button, Crumb, ErrorNote, Panel, StatusDot } from '../components/ui'
import { useEffect, useMemo, useState } from 'react'
import './tasks.css'

const MODE_TEXT: Record<string, string> = {
  now: '插队',
  piggyback: '捎带',
  queued: '排队',
  remember: '记着',
}

/** 草案生成的超时上限：与后端短超时对齐，超时后按钮恢复并可重试。 */
const DRAFT_TIMEOUT_MS = 35_000

const DECISIONS: { value: SupervisionDraft['decision']; label: string }[] = [
  { value: 'rework', label: '返工' },
  { value: 'assigned', label: '换人' },
  { value: 'escalated', label: '上报' },
]

const SUPERVISION_FIELDS: { key: keyof SupervisionDraft; label: string }[] = [
  { key: 'task_definition', label: '任务定义' },
  { key: 'assignment', label: '指派' },
  { key: 'support', label: '支持' },
  { key: 'organization', label: '组织' },
]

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
  const task = data && 'task' in data ? data.task : null
  const awaiting = task?.state === 'awaiting_human'
  // 角色 id 是随机串，用组织名替换后再显示，原始 id 放 title 供核对。
  const org = useAsync<Organization>(() => api.getOrganization(projectId), [projectId])
  const titleById = useMemo(
    () => new Map((org.data?.roles ?? []).map((role) => [role.id, role.title])),
    [org.data],
  )
  const roleLabel = (id: string | null) =>
    id ? titleById.get(id) ?? id : '—'

  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<unknown>(null)
  const [actionNote, setActionNote] = useState<string | null>(null)
  const [rejecting, setRejecting] = useState(false)
  const [reason, setReason] = useState('')
  const [cancelling, setCancelling] = useState(false)
  const [cancelReason, setCancelReason] = useState('')
  const [review, setReview] = useState<ReviewDetail | null>(null)
  const supervising = task?.state === 'supervising'
  const [supervision, setSupervision] = useState<SupervisionDetail | null>(null)
  const [draft, setDraft] = useState<SupervisionDraft | null>(null)

  // 只有待确认状态才拉检查结论，避免每次进详情都多打一个接口。
  useEffect(() => {
    if (!awaiting) {
      setReview(null)
      return
    }
    let alive = true
    setActionError(null)
    api.getReview(projectId, taskId)
      .then((result) => {
        if (!alive) return
        if ('detail' in result) setReview(result.detail)
        else setActionError(new Error(result.error ?? '检查结论载入失败'))
      })
      .catch((cause) => {
        if (alive) setActionError(cause)
      })
    return () => {
      alive = false
    }
  }, [awaiting, projectId, taskId])

  // 复盘状态才拉检查意见与已确认记录，避免每次进详情多打接口。
  useEffect(() => {
    if (!supervising) {
      setSupervision(null)
      setDraft(null)
      return
    }
    let alive = true
    setActionError(null)
    api.getSupervision(projectId, taskId)
      .then((result) => {
        if (!alive) return
        if ('detail' in result) setSupervision(result.detail)
        else setActionError(new Error(result.error ?? '复盘结论载入失败'))
      })
      .catch((cause) => {
        if (alive) setActionError(cause)
      })
    return () => {
      alive = false
    }
  }, [supervising, projectId, taskId])

  async function draftSupervision() {
    setBusy(true)
    setActionError(null)
    // 后端复盘草案是一次同步模型调用，慢起来能拖两分钟；前端自己设上限，保证按钮一定恢复。
    const controller = new AbortController()
    const timer = window.setTimeout(() => controller.abort(), DRAFT_TIMEOUT_MS)
    try {
      const result = await api.draftSupervision(projectId, taskId, controller.signal)
      if ('error' in result) {
        setActionError(new Error(result.error))
      } else {
        setDraft(result.draft)
      }
    } catch (cause) {
      setActionError(cause)
    } finally {
      window.clearTimeout(timer)
      setBusy(false)
    }
  }

  async function confirmSupervision() {
    if (!draft) return
    setBusy(true)
    setActionError(null)
    try {
      const result = await api.confirmSupervision(projectId, taskId, draft)
      if ('error' in result) {
        setActionError(new Error(result.error))
      } else {
        setActionNote('复盘已确认，任务按决定流转。')
        reload()
      }
    } catch (cause) {
      setActionError(cause)
    } finally {
      setBusy(false)
    }
  }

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

  async function cancelTask() {
    setBusy(true)
    setActionError(null)
    setActionNote(null)
    try {
      const result = await api.cancelTask(projectId, taskId, cancelReason)
      if ('error' in result) {
        setActionError(new Error(result.error))
      } else {
        setActionNote('已取消，派单人已收到通知。')
        setCancelling(false)
        setCancelReason('')
        reload()
      }
    } catch (cause) {
      setActionError(cause)
    } finally {
      setBusy(false)
    }
  }

  async function decide(accept: boolean) {
    setBusy(true)
    setActionError(null)
    setActionNote(null)
    try {
      const result = accept
        ? await api.acceptTask(projectId, taskId)
        : await api.rejectTask(projectId, taskId, reason)
      if ('error' in result) {
        setActionError(new Error(result.error))
      } else {
        setActionNote(accept ? '已确认通过。' : '已驳回，进入上级复盘。')
        setRejecting(false)
        setReason('')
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
        {task && task.state !== 'accepted' && task.state !== 'cancelled' && task.state !== 'escalated' ? (
          <div className="page-actions">
            {task.state === 'assigned' ? (
              <Button variant="primary" onClick={start} disabled={busy}>
                {busy ? '放行中…' : '手动放行'}
              </Button>
            ) : null}
            <Button variant="danger" onClick={() => setCancelling(true)} disabled={busy || cancelling}>
              取消任务
            </Button>
          </div>
        ) : null}
      </header>

      <ErrorNote error={error ?? actionError ?? (data && 'error' in data ? new Error(data.error) : null)} />
      {actionNote ? <p className="note">{actionNote}</p> : null}
      {cancelling ? (
        <Panel title="取消任务">
          <label className="field">
            <span className="label">取消原因（可选，会发给派单人）</span>
            <textarea
              value={cancelReason}
              onChange={(event) => setCancelReason(event.target.value)}
              rows={3}
              placeholder="例如：方向变了，先别做这个"
            />
          </label>
          <div className="review-actions">
            <Button variant="danger" onClick={cancelTask} disabled={busy}>
              {busy ? '取消中…' : '确认取消'}
            </Button>
            <Button onClick={() => { setCancelling(false); setCancelReason('') }} disabled={busy}>
              返回
            </Button>
          </div>
        </Panel>
      ) : null}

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
              <div><span className="label">执行角色</span><span className="mono" title={task.assignee_role_id ?? undefined}>{roleLabel(task.assignee_role_id)}</span></div>
              <div><span className="label">审查角色</span><span className="mono" title={task.reviewer_role_id ?? undefined}>{roleLabel(task.reviewer_role_id)}</span></div>
              <div>
                <span className="label">当前处理层级</span>
                <span className="mono" title={task.dispatched_by === 'commander' ? undefined : task.dispatched_by}>
                  {task.dispatched_by === 'commander' ? '总指挥' : roleLabel(task.dispatched_by)}
                </span>
              </div>
              <div>
                <span className="label">尝试次数</span>
                <span>第 {task.attempt} 次{task.attempt > 1 ? '（失败后自动重试）' : ''}</span>
              </div>
              <div>
                <span className="label">前置依赖</span>
                {task.depends_on?.length ? (
                  <span className="mono">
                    {task.depends_on.map((dep, index) => (
                      <span key={dep}>
                        {index > 0 && '、'}
                        <Link to={`/projects/${projectId}/tasks/${dep}`}>{dep}</Link>
                      </span>
                    ))}
                  </span>
                ) : (
                  <span>—</span>
                )}
              </div>
              <div><span className="label">创建时间</span><span className="mono">{readableTime(task.created_at)}</span></div>
              <div><span className="label">更新时间</span><span className="mono">{readableTime(task.updated_at)}</span></div>
            </div>
          </Panel>

          {awaiting ? (
            <Panel title="人确认">
              {!review ? (
                <p className="empty">检查结论载入中…</p>
              ) : (
                <div className="review-block">
                  <div className="review-verdict">
                    <span className="label">检查结论</span>
                    <span className={review.review?.passed ? 'verdict-pass' : 'verdict-fail'}>
                      {review.review?.passed ? '通过' : '未通过'}
                    </span>
                    <span className="label mono" title={review.review?.reviewer_role_id ?? undefined}>{roleLabel(review.review?.reviewer_role_id ?? null)}</span>
                  </div>
                  <div>
                    <span className="label">检查意见</span>
                    <p className="pre-wrap">{review.review?.summary || '（检查角色未填写意见）'}</p>
                    {review.review?.issues?.length ? (
                      <ul className="review-issues">
                        {review.review.issues.map((issue, index) => <li key={index}>{issue}</li>)}
                      </ul>
                    ) : null}
                  </div>
                  <div>
                    <span className="label">执行摘要</span>
                    <p className="pre-wrap">{review.summary || '（无摘要）'}</p>
                  </div>
                  <div>
                    <span className="label">产出文件</span>
                    {review.artifact_paths.length === 0 ? (
                      <p className="empty">无产出文件。</p>
                    ) : (
                      <ul>
                        {review.artifact_paths.map((path) => <li key={path} className="mono">{path}</li>)}
                      </ul>
                    )}
                  </div>
                  <div className="review-actions">
                    <Button variant="primary" onClick={() => decide(true)} disabled={busy}>
                      {busy ? '处理中…' : '确认通过'}
                    </Button>
                    <Button variant="danger" onClick={() => setRejecting(true)} disabled={busy || rejecting}>
                      驳回
                    </Button>
                  </div>
                  {rejecting ? (
                    <div className="reject-form">
                      <label className="field">
                        <span className="label">驳回理由（进入上级复盘）</span>
                        <textarea
                          value={reason}
                          onChange={(event) => setReason(event.target.value)}
                          rows={3}
                          placeholder="说明哪里不达标，便于上级复盘"
                        />
                      </label>
                      <div className="review-actions">
                        <Button variant="danger" onClick={() => decide(false)} disabled={busy || !reason.trim()}>
                          {busy ? '驳回中…' : '确认驳回'}
                        </Button>
                        <Button onClick={() => { setRejecting(false); setReason('') }} disabled={busy}>
                          取消
                        </Button>
                      </div>
                    </div>
                  ) : null}
                </div>
              )}
            </Panel>
          ) : null}

          {supervising ? (
            <Panel title="上级复盘">
              {!supervision ? (
                <p className="empty">复盘依据载入中…</p>
              ) : (
                <>
                  <div className="review-block">
                    <div>
                      <span className="label">检查意见</span>
                      <p className="pre-wrap">{supervision.review?.summary || '（无意见）'}</p>
                      {supervision.review?.issues?.length ? (
                        <ul className="review-issues">
                          {supervision.review.issues.map((issue, index) => <li key={index}>{issue}</li>)}
                        </ul>
                      ) : null}
                    </div>
                    <div>
                      <span className="label">执行摘要</span>
                      <p className="pre-wrap">{supervision.summary || '（无摘要）'}</p>
                    </div>
                  </div>

                  {supervision.reviewed.length ? (
                    <div className="supervision-record">
                      <span className="label">已确认的复盘</span>
                      {supervision.reviewed.map((event) => (
                        <div key={event.id} className="supervision-record-item">
                          <span className="mono">{readableTime(event.created_at)}</span>
                          <p className="pre-wrap">{event.payload.conclusion || '（无结论）'}</p>
                        </div>
                      ))}
                    </div>
                  ) : null}

                  {!draft ? (
                    <div className="review-actions">
                      <Button onClick={draftSupervision} disabled={busy}>
                        {busy ? '生成中…' : '生成复盘草案'}
                      </Button>
                      <span className="label">由派单人出初稿（四项可选、结论必填），你可编辑后决定</span>
                    </div>
                  ) : (
                    <div className="supervision-form">
                      {SUPERVISION_FIELDS.map((field) => (
                        <label key={field.key} className="field">
                          <span className="label">{field.label}</span>
                          <textarea
                            value={draft[field.key] as string}
                            onChange={(event) => setDraft({ ...draft, [field.key]: event.target.value })}
                            rows={2}
                          />
                        </label>
                      ))}
                      <label className="field">
                        <span className="label">复盘结论（必填）</span>
                        <textarea
                          value={draft.conclusion}
                          onChange={(event) => setDraft({ ...draft, conclusion: event.target.value })}
                          rows={2}
                        />
                      </label>
                      <div className="field">
                        <span className="label">决定</span>
                        <div className="decision-options">
                          {DECISIONS.map((option) => (
                            <label key={option.value}>
                              <input
                                type="radio"
                                name="decision"
                                value={option.value}
                                checked={draft.decision === option.value}
                                onChange={() => setDraft({ ...draft, decision: option.value })}
                              />
                              {option.label}
                            </label>
                          ))}
                        </div>
                      </div>
                      <div className="review-actions">
                        <Button
                          variant="primary"
                          onClick={confirmSupervision}
                          disabled={busy || !draft.conclusion.trim()}
                        >
                          {busy ? '确认中…' : '确认复盘'}
                        </Button>
                        <Button onClick={() => setDraft(null)} disabled={busy}>放弃草案</Button>
                      </div>
                    </div>
                  )}
                </>
              )}
            </Panel>
          ) : null}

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
