/** 提案详情：框架类看 diff；经验处置类逐条编辑原文与去向。批准后由确定性代码落盘。 */
import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, type LessonEntry, type LessonTarget } from '../api'
import { useAsync } from '../components/useAsync'
import { Button, Crumb, ErrorNote, Panel, StatusDot } from '../components/ui'
import './proposal.css'

const TARGET_TEXT: Record<LessonTarget, string> = {
  role_memory: '存角色记忆',
  project_lesson: '存项目教训',
  discard: '丢弃',
}

export default function ProposalPage() {
  const { projectId = '', proposalId = '' } = useParams()
  const navigate = useNavigate()
  const { data, error, loading, reload } = useAsync(
    () => api.getProposal(proposalId),
    [proposalId],
  )
  // action 记录进行中的操作，避免批准/驳回共享 busy 导致按钮文案串味
  const [action, setAction] = useState<'approve' | 'reject' | 'edit-apply' | null>(null)
  const [decided, setDecided] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const [actionError, setActionError] = useState<unknown>(null)
  // 编辑态：按 path 保存人改过的内容；未打开编辑时为 null。
  const [editing, setEditing] = useState<Record<string, string> | null>(null)
  // 经验处置提案的逐条编辑态：一进入就带出原文与去向，人可改后可选项。
  const [entryEdits, setEntryEdits] = useState<LessonEntry[] | null>(null)

  // 同一路由组件在 proposalId 变化时复用实例，必须手动清掉上一个提案的处理状态。
  useEffect(() => {
    setAction(null)
    setDecided(false)
    setNote(null)
    setActionError(null)
    setEditing(null)
    setEntryEdits(null)
  }, [proposalId])

  // 数据到达后初始化经验条目编辑态；只在当前提案首次加载时做一次。
  useEffect(() => {
    if (data?.type === 'lesson_disposal' && entryEdits === null) {
      setEntryEdits(data.entries.map((entry) => ({ ...entry })))
    }
  }, [data, entryEdits])

  async function decide(approve: boolean) {
    setAction(approve ? 'approve' : 'reject')
    setActionError(null)
    setNote(null)
    try {
      if (approve) await api.approveProposal(proposalId)
      else await api.rejectProposal(proposalId)
      // reload 期间旧 data 仍是 pending，先本地标记终态防止重复提交
      setDecided(true)
      setNote(approve ? '已批准并应用' : '已驳回')
      reload()
    } catch (cause) {
      setActionError(cause)
    } finally {
      setAction(null)
    }
  }

  /** 人编辑后直接确认：先保存编辑内容，再批准落盘；中间不弹重新生成的 diff。 */
  async function editAndApply() {
    if (!data || !editing) return
    setAction('edit-apply')
    setActionError(null)
    setNote(null)
    try {
      const files = data.files.map((file) => ({ path: file.path, content: editing[file.path] ?? file.content }))
      await api.editProposal(proposalId, files)
      await api.approveProposal(proposalId)
      setDecided(true)
      setNote('已保存修改并应用')
      setEditing(null)
      reload()
    } catch (cause) {
      setActionError(cause)
    } finally {
      setAction(null)
    }
  }

  /** 经验处置提案：先保存逐条编辑，再批准落盘。 */
  async function saveEntriesAndApply() {
    if (!entryEdits) return
    setAction('edit-apply')
    setActionError(null)
    setNote(null)
    try {
      await api.editProposalEntries(proposalId, entryEdits)
      await api.approveProposal(proposalId)
      setDecided(true)
      setNote('已保存修改并应用')
      reload()
    } catch (cause) {
      setActionError(cause)
    } finally {
      setAction(null)
    }
  }

  function openEditor() {
    if (!data) return
    setNote(null)
    setActionError(null)
    setEditing(Object.fromEntries(data.files.map((file) => [file.path, file.content])))
  }

  const isLesson = data?.type === 'lesson_disposal'
  const pending = data?.status === 'pending'
  // 后端把校验错误用「；」拼成一条；拆开并保序去重，逐条展示才看得清哪个角色出错。
  const detailErrors = data?.error
    ? [...new Set(data.error.split('；').map((item) => item.trim()).filter(Boolean))]
    : []
  // 应用失败时框架没落盘，组织页仍是空的，不能把人往那里带。
  const failed = data?.status === 'failed'
  const busy = action !== null
  // 经验处置提案有未保存的改动时，「保存并应用」优先；未进入编辑态则直接批准。
  const entriesDirty = entryEdits !== null && data?.entries !== undefined &&
    entryEdits.some((entry, index) => {
      const original = data.entries[index]
      return !original || entry.text !== original.text || entry.target !== original.target
    })

  return (
    <>
      <Crumb
        items={[
          { label: '提案', to: `/projects/${projectId}/proposals` },
          { label: data ? data.reason.slice(0, 24) : proposalId },
        ]}
      />

      <header className="page-head">
        <div>
          <span className="label">提案</span>
          <h1 className="page-title">{data?.reason ?? '载入中…'}</h1>
        </div>
        <div className="page-actions">
          {data ? <StatusDot status={data.status} /> : null}
          {isLesson && pending ? (
            <>
              <Button
                variant="danger"
                disabled={busy || decided}
                onClick={() => decide(false)}
              >
                {action === 'reject' ? '驳回中…' : decided ? '已处理' : '驳回'}
              </Button>
              {entriesDirty ? (
                <Button variant="primary" disabled={busy} onClick={saveEntriesAndApply}>
                  {action === 'edit-apply' ? '保存并应用中…' : '保存并应用'}
                </Button>
              ) : (
                <Button
                  variant="primary"
                  disabled={busy || decided}
                  onClick={() => decide(true)}
                >
                  {action === 'approve' ? '应用中…' : decided ? '已处理' : '批准并应用'}
                </Button>
              )}
            </>
          ) : pending && editing ? (
            <>
              <Button disabled={busy} onClick={() => setEditing(null)}>
                放弃编辑
              </Button>
              <Button variant="primary" disabled={busy} onClick={editAndApply}>
                {action === 'edit-apply' ? '保存并应用中…' : '保存并应用'}
              </Button>
            </>
          ) : pending ? (
            <>
              <Button
                variant="danger"
                disabled={busy || decided}
                onClick={() => decide(false)}
              >
                {action === 'reject' ? '驳回中…' : decided ? '已处理' : '驳回'}
              </Button>
              <Button disabled={busy || decided} onClick={openEditor}>
                编辑
              </Button>
              <Button
                variant="primary"
                disabled={busy || decided}
                onClick={() => decide(true)}
              >
                {action === 'approve' ? '应用中…' : decided ? '已处理' : '批准并应用'}
              </Button>
            </>
          ) : failed ? (
            <Button onClick={() => navigate(`/projects/${projectId}/proposals`)}>
              返回提案列表
            </Button>
          ) : (
            <Button onClick={() => navigate(`/projects/${projectId}/organization`)}>
              去组织页
            </Button>
          )}
        </div>
      </header>

      <ErrorNote error={error ?? actionError} />
      {detailErrors.length ? (
        <ErrorNote
          error={Object.assign(new Error('应用失败，具体问题如下：'), { errors: detailErrors })}
        />
      ) : null}
      {failed ? (
        <p className="note">应用失败，框架仍未生效。请返回提案列表重新生成并确认。</p>
      ) : null}
      {note ? <p className="note">{note}</p> : null}

      {loading && !data ? (
        <p className="empty">载入中…</p>
      ) : !data ? (
        <p className="empty">提案不存在或已被删除</p>
      ) : isLesson ? (
        <>
          <div className="prop-info">
            <span className="label">经验处置</span>
            <span className="label mono">{data.created_at.slice(0, 19).replace('T', ' ')}</span>
            <span className="label mono">{data.created_by}</span>
            <span className="label">{data.entries.length} 条经验</span>
          </div>

          <Panel title="逐条处置">
            <p className="prop-hint">逐条修改经验文字并选择去向；点「保存并应用」后落盘。</p>
            {entryEdits?.map((entry, index) => (
              <div key={`${entry.candidate_id}-${index}`} className="lesson-entry">
                <div className="lesson-entry-head">
                  <span className="label mono">#{index + 1} · {entry.role_id}</span>
                  <span className="label mono">任务 {entry.task_id}</span>
                </div>
                <textarea
                  aria-label={`经验 ${index + 1} 原文`}
                  className="file-edit"
                  value={entry.text}
                  onChange={(event) =>
                    setEntryEdits((current) =>
                      current ? current.map((item, i) =>
                        i === index ? { ...item, text: event.target.value } : item) : current,
                    )
                  }
                  spellCheck={false}
                  rows={5}
                  disabled={!pending}
                />
                <label className="lesson-target">
                  <span className="label">去向</span>
                  <select
                    aria-label={`经验 ${index + 1} 去向`}
                    value={entry.target}
                    onChange={(event) =>
                      setEntryEdits((current) =>
                        current ? current.map((item, i) =>
                          i === index ? { ...item, target: event.target.value as LessonTarget } : item) : current,
                      )
                    }
                    disabled={!pending}
                  >
                    {(Object.keys(TARGET_TEXT) as LessonTarget[]).map((value) => (
                      <option key={value} value={value}>{TARGET_TEXT[value]}</option>
                    ))}
                  </select>
                </label>
              </div>
            ))}
          </Panel>
        </>
      ) : (
        <>
          <div className="prop-info">
            <span className="label">{data.type}</span>
            <span className="label mono">{data.created_at.slice(0, 19).replace('T', ' ')}</span>
            <span className="label mono">{data.created_by}</span>
            <span className="label">{data.file_paths.length} 个文件</span>
          </div>

          <Panel title={editing ? '编辑文件内容' : '变更内容'}>
            {editing ? (
              <>
                <p className="prop-hint">直接修改文件内容，点「保存并应用」后落盘，不再重新展示 diff。</p>
                {data.files.map((file) => (
                  <div key={file.path} className="file">
                    <span className="label mono">{file.path}</span>
                    <textarea
                      className="file-edit mono"
                      value={editing[file.path] ?? file.content}
                      onChange={(event) =>
                        setEditing((current) =>
                          current ? { ...current, [file.path]: event.target.value } : current,
                        )
                      }
                      spellCheck={false}
                      rows={12}
                    />
                  </div>
                ))}
              </>
            ) : data.diff ? (
              <pre className="diff mono">
                {data.diff.split('\n').map((line, index) => (
                  <span
                    key={index}
                    className={
                      line.startsWith('+') ? 'diff-add'
                      : line.startsWith('-') ? 'diff-del'
                      : undefined
                    }
                  >
                    {line}{'\n'}
                  </span>
                ))}
              </pre>
            ) : (
              <pre className="diff mono">（无差异）</pre>
            )}
          </Panel>

          {!editing ? (
            <details className="files">
              <summary className="label">完整文件内容</summary>
              {data.files.map((file) => (
                <div key={file.path} className="file">
                  <span className="label mono">{file.path}</span>
                  <pre className="mono">{file.content}</pre>
                </div>
              ))}
            </details>
          ) : null}
        </>
      )}
    </>
  )
}
