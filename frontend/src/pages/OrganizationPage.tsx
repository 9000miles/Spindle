import { useQuery } from '@tanstack/react-query'
import { Link, useOutletContext } from 'react-router-dom'
import { api, errorMessage } from '../api'
import type { FrameworkResult, RoleSummary } from '../types'
import type { ProjectContext } from './ProjectLayout'

interface TreeNode {
  role: RoleSummary
  children: TreeNode[]
}

function buildTree(roles: RoleSummary[]): TreeNode[] {
  const byId = new Map(roles.map((role) => [role.id, { role, children: [] as TreeNode[] }]))
  const roots: TreeNode[] = []
  for (const node of byId.values()) {
    const parent = node.role.reports_to ? byId.get(node.role.reports_to) : undefined
    if (parent) parent.children.push(node)
    else roots.push(node)
  }
  return roots
}

function TreeView({ nodes, depth = 0 }: { nodes: TreeNode[]; depth?: number }) {
  return (
    <ul className={depth === 0 ? 'space-y-3' : 'mt-3 space-y-3 border-l border-slate-200 pl-5'}>
      {nodes.map((node) => (
        <li key={node.role.id}>
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="text-sm font-semibold text-slate-900">{node.role.title}</p>
                <p className="mt-0.5 font-mono text-xs text-slate-400">
                  {node.role.id} · {node.role.type}
                </p>
              </div>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] text-slate-500">
                只读
              </span>
            </div>
            <p className="mt-2 text-sm leading-6 text-slate-600">{node.role.mission}</p>
            <div className="mt-3 flex flex-wrap gap-3 text-[11px] text-slate-500">
              <span className="rounded bg-slate-100 px-2 py-0.5">
                汇报给 {node.role.reports_to ?? '—'}
              </span>
              {(node.role.boundaries.write ?? []).map((path) => (
                <span key={path} className="rounded bg-indigo-50 px-2 py-0.5 font-mono text-indigo-700">
                  {path}
                </span>
              ))}
            </div>
          </div>
          {node.children.length > 0 && <TreeView nodes={node.children} depth={depth + 1} />}
        </li>
      ))}
    </ul>
  )
}

export default function OrganizationPage() {
  const { project } = useOutletContext<ProjectContext>()
  const organizationQuery = useQuery({
    queryKey: ['organization', project.id],
    queryFn: () => api<FrameworkResult>(`/projects/${project.id}/organization`),
  })

  if (organizationQuery.isPending) {
    return <p className="text-sm text-slate-500">正在读取组织…</p>
  }
  if (organizationQuery.isError) {
    return (
      <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700">
        {errorMessage(organizationQuery.error)}
      </div>
    )
  }

  const data = organizationQuery.data
  if (!data) return null

  if (data.status !== 'valid') {
    return (
      <div className="space-y-4">
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-6 text-sm text-amber-800">
          <p className="font-medium">组织尚不可用</p>
          <p className="mt-1">
            当前框架状态为 {data.status}。创建或修复框架后，这里会显示组织树。
          </p>
          {data.errors.length > 0 && (
            <ul className="mt-3 list-disc space-y-1 pl-5 text-xs">
              {data.errors.map((error) => (
                <li key={error}>{error}</li>
              ))}
            </ul>
          )}
        </div>
        <Link
          to={`/projects/${project.id}`}
          className="inline-block rounded-xl bg-slate-900 px-4 py-2 text-sm text-white hover:bg-slate-700"
        >
          回到总指挥
        </Link>
      </div>
    )
  }

  const tree = buildTree(data.roles)
  const roots = data.organization?.roles.filter((role) => role.reports_to === null) ?? []

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-xl font-semibold text-slate-900">组织</h2>
            <p className="mt-1 text-sm text-slate-500">
              `organization.yaml` 是汇报关系的唯一真相源；角色文件不写 `reports_to`。
            </p>
          </div>
          <div className="flex gap-2 text-xs text-slate-500">
            <span className="rounded-full bg-slate-100 px-3 py-1">版本 {data.organization?.version}</span>
            <span className="rounded-full bg-slate-100 px-3 py-1">根 {data.organization?.root}</span>
            <span className="rounded-full bg-slate-100 px-3 py-1">
              {data.roles.length} 个角色
            </span>
          </div>
        </div>
        <p className="mt-4 text-xs text-slate-400">
          组织变更由总指挥提案、人工确认后原子应用。当前 M0 组织页只读。
        </p>
      </section>

      <section className="rounded-2xl border border-slate-200 bg-slate-50 p-5">
        <TreeView nodes={tree} />
        {roots.length === 0 && (
          <p className="text-sm text-slate-500">没有可显示的组织根。</p>
        )}
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <h3 className="text-sm font-semibold text-slate-900">角色清单</h3>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-xs text-slate-400">
                <th className="py-2 pr-4 font-medium">ID</th>
                <th className="py-2 pr-4 font-medium">名称</th>
                <th className="py-2 pr-4 font-medium">类型</th>
                <th className="py-2 pr-4 font-medium">汇报给</th>
                <th className="py-2 font-medium">写边界</th>
              </tr>
            </thead>
            <tbody>
              {data.roles.map((role) => (
                <tr key={role.id} className="border-b border-slate-100 last:border-0">
                  <td className="py-2 pr-4 font-mono text-xs text-slate-600">{role.id}</td>
                  <td className="py-2 pr-4 text-slate-800">{role.title}</td>
                  <td className="py-2 pr-4 font-mono text-xs text-slate-500">{role.type}</td>
                  <td className="py-2 pr-4 font-mono text-xs text-slate-500">
                    {role.reports_to ?? '—'}
                  </td>
                  <td className="py-2 font-mono text-xs text-slate-500">
                    {(role.boundaries.write ?? []).join(', ') || '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
