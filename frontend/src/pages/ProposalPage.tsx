/** 提案详情：看 diff，批准或驳回。批准后由确定性代码落盘。 */
import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { useAsync } from '../components/useAsync'
import { Button, Crumb, ErrorNote, Panel, StatusDot } from '../components/ui'
import './proposal.css'

export default function ProposalPage() {
  const { projectId = '', proposalId = '' } = useParams()
  const navigate = useNavigate()
  const { data, error, loading, reload } = useAsync(
    () => api.getProposal(proposalId),
    [proposalId],
  )
  // action 记录进行中的操作，避免批准/驳回共享 busy 导致按钮文案串味
  const [action, setAction] = useState<'approve' | 'reject' | null>(null)
  const [decided, setDecided] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const [actionError, setActionError] = useState<unknown>(null)

  // 同一路由组件在 proposalId 变化时复用实例，必须手动清掉上一个提案的处理状态。
  useEffect(() => {
    setAction(null)
    setDecided(false)
    setNote(null)
    setActionError(null)
  }, [proposalId])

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

  const pending = data?.status === 'pending'
  const busy = action !== null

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
          {pending ? (
            <>
              <Button
                variant="danger"
                disabled={busy || decided}
                onClick={() => decide(false)}
              >
                {action === 'reject' ? '驳回中…' : decided ? '已处理' : '驳回'}
              </Button>
              <Button
                variant="primary"
                disabled={busy || decided}
                onClick={() => decide(true)}
              >
                {action === 'approve' ? '应用中…' : decided ? '已处理' : '批准并应用'}
              </Button>
            </>
          ) : (
            <Button onClick={() => navigate(`/projects/${projectId}/organization`)}>
              去组织页
            </Button>
          )}
        </div>
      </header>

      <ErrorNote error={error ?? actionError} />
      {data?.error ? <ErrorNote error={new Error(data.error)} /> : null}
      {note ? <p className="note">{note}</p> : null}

      {loading && !data ? (
        <p className="empty">载入中…</p>
      ) : !data ? (
        <p className="empty">提案不存在或已被删除</p>
      ) : (
        <>
          <div className="prop-info">
            <span className="label">{data.type}</span>
            <span className="label mono">{data.created_at.slice(0, 19).replace('T', ' ')}</span>
            <span className="label mono">{data.created_by}</span>
            <span className="label">{data.file_paths.length} 个文件</span>
          </div>

          <Panel title="变更内容">
            {data.diff ? (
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

          <details className="files">
            <summary className="label">完整文件内容</summary>
            {data.files.map((file) => (
              <div key={file.path} className="file">
                <span className="label mono">{file.path}</span>
                <pre className="mono">{file.content}</pre>
              </div>
            ))}
          </details>
        </>
      )}
    </>
  )
}
