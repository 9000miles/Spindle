/** 角色详情：定义、汇报关系、写边界与记忆。M0 只读。 */
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { useAsync } from '../components/useAsync'
import { Crumb, ErrorNote, Panel } from '../components/ui'
import './role.css'

export default function RolePage() {
  const { projectId = '', roleId = '' } = useParams()
  const { data, error, loading } = useAsync(
    () => api.getRole(projectId, roleId),
    [projectId, roleId],
  )

  return (
    <>
      <Crumb
        items={[
          { label: '组织', to: `/projects/${projectId}/organization` },
          { label: roleId },
        ]}
      />

      <header className="page-head">
        <div>
          <span className="label">角色</span>
          <h1 className="page-title">{data?.title ?? roleId}</h1>
        </div>
        {data?.reports_to ? (
          <Link
            className="label role-up"
            to={`/projects/${projectId}/roles/${data.reports_to}`}
          >
            上级 {data.reports_to} ↗
          </Link>
        ) : (
          <span className="label">根角色</span>
        )}
      </header>

      <ErrorNote error={error ?? (data?.status === 'invalid' ? data.errors.join('；') : null)} />

      {loading && !data ? (
        <p className="empty">载入中…</p>
      ) : !data || data.status === 'missing' ? (
        <p className="empty">没有这个角色。</p>
      ) : (
        <div className="role-grid">
          <Panel title="定义">
            <pre className="yaml mono">{toYaml(data.definition ?? {})}</pre>
          </Panel>

          <div className="role-side">
            <Panel title="汇报关系">
              <dl className="kv">
                <dt className="label">上级</dt>
                <dd className="mono">{data.reports_to ?? '—'}</dd>
                <dt className="label">下级</dt>
                <dd className="mono">
                  {data.subordinates?.length ? data.subordinates.join(', ') : '—'}
                </dd>
              </dl>
            </Panel>

            <Panel title="记忆">
              {data.memory ? (
                <pre className="memory">{data.memory}</pre>
              ) : (
                <p className="empty">还没有记忆。角色在运行中积累经验后写在这里。</p>
              )}
            </Panel>
          </div>
        </div>
      )}
    </>
  )
}

/** 只做展示用的 YAML 序列化：嵌套两层够覆盖 role.yaml 的结构。 */
function toYaml(value: unknown, indent = 0): string {
  const pad = ' '.repeat(indent)
  if (value === null || value === undefined) return 'null'
  if (Array.isArray(value)) {
    if (value.length === 0) return '[]'
    return value
      .map((item) =>
        typeof item === 'object' && item !== null
          ? `${pad}-\n${toYaml(item, indent + 2)}`
          : `${pad}- ${String(item)}`,
      )
      .join('\n')
  }
  if (typeof value === 'object') {
    return Object.entries(value as Record<string, unknown>)
      .map(([key, item]) =>
        typeof item === 'object' && item !== null && !Array.isArray(item)
          ? `${pad}${key}:\n${toYaml(item, indent + 2)}`
          : `${pad}${key}: ${
              Array.isArray(item) ? `\n${toYaml(item, indent + 2)}` : String(item)
            }`,
      )
      .join('\n')
  }
  return `${pad}${String(value)}`
}
