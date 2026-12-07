/** 提案详情：看 diff，批准或驳回。批准后由确定性代码落盘。 */
import { useState } from 'react'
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
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<unknown>(null)

  async function decide(approve: boolean) {
    setBusy(true)
    setActionError(null)
    try {
      if (approve) await api.approveProposal(proposalId)
      else await api.rejectProposal(proposalId)
      reload()
    } catch (cause) {
      setActionError(cause)
    } finally {
      setBusy(false)
    }
  }

  const pending = data?.status === 'pending'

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
              <Button variant="danger" disabled={busy} onClick={() => decide(false)}>
                驳回
              </Button>
              <Button variant="primary" disabled={busy} onClick={() => decide(true)}>
                {busy ? '应用中…' : '批准并应用'}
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

      {loading && !data ? (
        <p className="empty">载入中…</p>
      ) : data ? (
        <>
          <div className="prop-info">
            <span className="label">{data.type}</span>
            <span className="label mono">{data.created_at.slice(0, 19).replace('T', ' ')}</span>
            <span className="label mono">{data.created_by}</span>
            <span className="label">{data.file_paths.length} 个文件</span>
          </div>

          <Panel title="变更内容">
            <pre className="diff mono">{data.diff || '（无差异）'}</pre>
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
      ) : null}
    </>
  )
}
