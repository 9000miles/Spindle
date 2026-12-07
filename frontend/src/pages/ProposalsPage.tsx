/** 提案列表：待审批的排在最前，点进去看 diff。 */
import { Link, useOutletContext, useParams } from 'react-router-dom'
import { api, type Project } from '../api'
import { useAsync } from '../components/useAsync'
import { Empty, ErrorNote, StatusDot } from '../components/ui'
import './proposals.css'

const TYPE_TEXT: Record<string, string> = {
  framework_create: '创建框架',
  framework_repair: '修复框架',
  role_create: '新增角色',
  role_update: '更新角色',
  organization_update: '调整组织',
}

export default function ProposalsPage() {
  const project = useOutletContext<Project>()
  const { projectId = '' } = useParams()
  const { data, error, loading } = useAsync(
    () => api.listProposals(projectId),
    [projectId],
  )

  const proposals = data?.proposals ?? []
  const pending = proposals.filter((item) => item.status === 'pending')
  const decided = proposals.filter((item) => item.status !== 'pending')

  return (
    <>
      <header className="page-head">
        <div>
          <span className="label">项目 · 提案</span>
          <h1 className="page-title">{project.name}</h1>
        </div>
      </header>

      <ErrorNote error={error} />

      {loading && !data ? (
        <p className="empty">载入中…</p>
      ) : proposals.length === 0 ? (
        <Empty>还没有提案。总指挥设计组织时会产生第一份提案。</Empty>
      ) : (
        <>
          {pending.length ? (
            <section className="prop-group">
              <span className="label">待审批 · {pending.length}</span>
              <ul className="prop-list">
                {pending.map((item) => (
                  <ProposalRow key={item.id} item={item} projectId={projectId} />
                ))}
              </ul>
            </section>
          ) : null}

          {decided.length ? (
            <section className="prop-group">
              <span className="label">已处理 · {decided.length}</span>
              <ul className="prop-list">
                {decided.map((item) => (
                  <ProposalRow key={item.id} item={item} projectId={projectId} />
                ))}
              </ul>
            </section>
          ) : null}
        </>
      )}
    </>
  )
}

function ProposalRow({
  item,
  projectId,
}: {
  item: { id: string; type: string; reason: string; status: string; created_at: string; file_paths: string[] }
  projectId: string
}) {
  return (
    <li>
      <Link to={`/projects/${projectId}/proposals/${item.id}`} className="prop-row">
        <div className="prop-main">
          <span className="prop-type">{TYPE_TEXT[item.type] ?? item.type}</span>
          <span className="prop-reason">{item.reason}</span>
        </div>
        <div className="prop-meta">
          <span className="label">{item.file_paths.length} 个文件</span>
          <span className="label mono">{item.created_at.slice(0, 16).replace('T', ' ')}</span>
          <StatusDot status={item.status} />
        </div>
      </Link>
    </li>
  )
}
