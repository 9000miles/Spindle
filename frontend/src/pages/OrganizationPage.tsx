/** 组织页：把 organization.yaml 画成可读的树，并给出提案入口。 */
import { useState } from 'react'
import { Link, useOutletContext, useParams } from 'react-router-dom'
import { api, type Project, type RoleNode } from '../api'
import { useAsync } from '../components/useAsync'
import { Button, Empty, ErrorNote, Panel, StatusDot } from '../components/ui'
import './organization.css'

export default function OrganizationPage() {
  const project = useOutletContext<Project>()
  const { projectId = '' } = useParams()
  const { data, error, loading, reload } = useAsync(
    () => api.getOrganization(projectId),
    [projectId],
  )
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const [actionError, setActionError] = useState<unknown>(null)

  const roles = data?.roles ?? []
  const byId = new Map(roles.map((role) => [role.id, role]))
  const roots = roles.filter((role) => !role.reports_to)

  async function propose() {
    setBusy(true)
    setActionError(null)
    setNote(null)
    try {
      const result = await api.proposeFramework(projectId)
      setNote(result.proposal_id ? '提案已生成，去提案页审阅。' : result.text || '总指挥没有产出提案。')
      reload()
    } catch (cause) {
      setActionError(cause)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <header className="page-head">
        <div>
          <span className="label">项目 · 组织</span>
          <h1 className="page-title">{project.name}</h1>
        </div>
        <div className="page-actions">
          <Link to={`/projects/${projectId}/proposals`}>
            <Button>提案</Button>
          </Link>
          {data?.status === 'valid' ? null : (
            <Button variant="primary" onClick={propose} disabled={busy}>
              {busy ? '总指挥设计中…' : data?.status === 'missing' ? '生成组织提案' : '修复框架'}
            </Button>
          )}
        </div>
      </header>

      <ErrorNote error={error ?? actionError} />
      {note ? <p className="note">{note}</p> : null}

      {loading && !data ? (
        <p className="empty">载入中…</p>
      ) : data?.status === 'missing' ? (
        <div className="blank">
          <p>这个项目还没有组织。</p>
          <p className="empty">点「生成组织提案」，总指挥会先扫描项目内容，再据此设计角色。</p>
        </div>
      ) : data?.status === 'invalid' ? (
        <Panel title="校验失败">
          <ul className="errors">
            {data.errors.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </Panel>
      ) : roots.length === 0 ? (
        <Empty>没有读到任何角色。</Empty>
      ) : (
        <div className="org">
          {roots.map((role) => (
            <RoleTree key={role.id} role={role} byId={byId} projectId={projectId} depth={0} />
          ))}
        </div>
      )}

      {data && roles.length > 0 ? (
        <p className="org-foot">
          <span className="label">{roles.length} 个角色</span>
          <StatusDot status={data.status} />
        </p>
      ) : null}
    </>
  )
}

function RoleTree({
  role,
  byId,
  projectId,
  depth,
}: {
  role: RoleNode
  byId: Map<string, RoleNode>
  projectId: string
  depth: number
}) {
  const children = role.subordinates.map((id) => byId.get(id)).filter(Boolean) as RoleNode[]
  return (
    <div className="node" style={{ marginLeft: depth === 0 ? 0 : 18 }}>
      <Link to={`/projects/${projectId}/roles/${role.id}`} className="node-card">
        <div className="node-main">
          <span className="node-title">{role.title}</span>
          <span className="node-id mono">{role.id}</span>
        </div>
        {role.mission ? <p className="node-mission">{role.mission}</p> : null}
        <div className="node-tags">
          {role.type ? <span className="label">{role.type}</span> : null}
          <span className="label">{role.boundaries?.write?.length ?? 0} 条写边界</span>
        </div>
      </Link>
      {children.length ? (
        <div className="node-children">
          {children.map((child) => (
            <RoleTree key={child.id} role={child} byId={byId} projectId={projectId} depth={depth + 1} />
          ))}
        </div>
      ) : null}
    </div>
  )
}
