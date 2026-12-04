import { useQuery } from '@tanstack/react-query'
import { Link, NavLink, Outlet, useParams } from 'react-router-dom'
import { api, errorMessage } from '../api'
import StatusBadge from '../components/StatusBadge'
import type { Project } from '../types'

export interface ProjectContext {
  project: Project
}

export default function ProjectLayout() {
  const { projectId = '' } = useParams()
  const projectQuery = useQuery({
    queryKey: ['project', projectId],
    queryFn: () => api<Project>(`/projects/${projectId}`),
    enabled: Boolean(projectId),
  })

  if (projectQuery.isPending) {
    return <p className="text-sm text-slate-500">正在读取项目…</p>
  }
  if (projectQuery.isError) {
    return (
      <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700">
        <p>{errorMessage(projectQuery.error)}</p>
        <Link className="mt-4 inline-block underline" to="/">
          返回项目列表
        </Link>
      </div>
    )
  }

  const project = projectQuery.data
  if (!project) return null

  const tabClass = ({ isActive }: { isActive: boolean }) =>
    `rounded-lg px-3 py-1.5 text-sm transition ${
      isActive
        ? 'bg-slate-900 text-white'
        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
    }`

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <Link to="/" className="text-xs text-slate-400 hover:text-slate-600">
            ← 项目列表
          </Link>
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <h1 className="truncate text-2xl font-semibold tracking-tight text-slate-900">
              {project.name}
            </h1>
            <StatusBadge status={project.framework_status} />
            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs text-slate-500">
              {project.managed ? '托管项目' : '接入项目'}
            </span>
          </div>
          <p className="mt-2 truncate font-mono text-xs text-slate-400">{project.path}</p>
        </div>
      </div>

      {project.errors.length > 0 && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          <p className="font-medium">框架校验问题</p>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            {project.errors.map((error) => (
              <li key={error}>{error}</li>
            ))}
          </ul>
        </div>
      )}

      <nav className="flex flex-wrap gap-1 border-b border-slate-200 pb-3">
        <NavLink end to={`/projects/${project.id}`} className={tabClass}>
          总指挥
        </NavLink>
        <NavLink to={`/projects/${project.id}/organization`} className={tabClass}>
          组织
        </NavLink>
        <NavLink to={`/projects/${project.id}/settings`} className={tabClass}>
          设置
        </NavLink>
      </nav>

      <Outlet context={{ project } satisfies ProjectContext} />
    </div>
  )
}
