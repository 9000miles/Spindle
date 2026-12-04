import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { api, errorMessage, postJson } from '../api'
import DirectoryPicker from '../components/DirectoryPicker'
import StatusBadge from '../components/StatusBadge'
import type { Project } from '../types'

export default function ProjectsPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [name, setName] = useState('')
  const [customId, setCustomId] = useState('')
  const [attachOpen, setAttachOpen] = useState(false)
  const [attachPath, setAttachPath] = useState('')
  const [attachId, setAttachId] = useState('')
  const [formError, setFormError] = useState('')

  const projectsQuery = useQuery({
    queryKey: ['projects'],
    queryFn: () => api<Project[]>('/projects'),
  })

  const createMutation = useMutation({
    mutationFn: () =>
      postJson<Project>('/projects', {
        name,
        id: customId.trim() || null,
      }),
    onSuccess: async (project) => {
      setName('')
      setCustomId('')
      setFormError('')
      await queryClient.invalidateQueries({ queryKey: ['projects'] })
      navigate(`/projects/${project.id}`)
    },
    onError: (error) => setFormError(errorMessage(error)),
  })

  const attachMutation = useMutation({
    mutationFn: () =>
      postJson<Project>('/projects/attach', {
        path: attachPath,
        id: attachId.trim() || null,
      }),
    onSuccess: async (project) => {
      setAttachPath('')
      setAttachId('')
      setFormError('')
      await queryClient.invalidateQueries({ queryKey: ['projects'] })
      navigate(`/projects/${project.id}`)
    },
    onError: (error) => setFormError(errorMessage(error)),
  })

  return (
    <div className="space-y-10">
      <section className="rounded-3xl border border-slate-200 bg-white p-8 shadow-sm">
        <p className="text-xs font-medium uppercase tracking-[0.2em] text-indigo-500">Local workspace</p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight text-slate-900">
          让一个项目，长出自己的组织
        </h1>
        <p className="mt-3 max-w-2xl text-sm leading-6 text-slate-600">
          新建项目，或接入本机已有目录。打开项目后默认进入唯一的总指挥会话，
          由框架检查与变更提案开始，而不是直接改项目文件。
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          <a
            href="#new-project"
            className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700"
          >
            新建项目
          </a>
          <button
            type="button"
            className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            onClick={() => {
              setFormError('')
              setAttachOpen(true)
            }}
          >
            接入现有目录
          </button>
        </div>
      </section>

      {formError && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          {formError}
        </div>
      )}

      <section id="new-project" className="grid gap-6 lg:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h2 className="text-lg font-semibold text-slate-900">新建托管项目</h2>
          <p className="mt-1 text-sm text-slate-500">
            在 workspace 下创建空目录并登记；角色框架会先提案，确认后再写入。
          </p>
          <form
            className="mt-5 space-y-4"
            onSubmit={(event) => {
              event.preventDefault()
              setFormError('')
              createMutation.mutate()
            }}
          >
            <label className="block">
              <span className="text-sm font-medium text-slate-700">项目名称</span>
              <input
                className="mt-1.5 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-100"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="例如：产品说明"
                maxLength={80}
                required
              />
            </label>
            <label className="block">
              <span className="text-sm font-medium text-slate-700">项目 ID（可选）</span>
              <input
                className="mt-1.5 w-full rounded-xl border border-slate-300 px-3 py-2 font-mono text-sm outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-100"
                value={customId}
                onChange={(event) => setCustomId(event.target.value)}
                placeholder="demo-docs"
                pattern="[a-z0-9][a-z0-9_\-]*"
                maxLength={64}
              />
              <span className="mt-1 block text-xs text-slate-400">
                留空时由名称生成 ASCII slug；中文名称会回退为 project-xxxxxxxx。
              </span>
            </label>
            <button
              type="submit"
              disabled={createMutation.isPending || !name.trim()}
              className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
            >
              {createMutation.isPending ? '正在创建…' : '创建并打开'}
            </button>
          </form>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h2 className="text-lg font-semibold text-slate-900">接入现有目录</h2>
          <p className="mt-1 text-sm text-slate-500">
            项目保持原位，只登记路径；初始化只会在确认提案后写入 `.spindle/` 和必要的 `.gitignore`。
          </p>
          <div className="mt-5 space-y-4">
            <div>
              <span className="text-sm font-medium text-slate-700">目录</span>
              <div className="mt-1.5 flex gap-2">
                <input
                  className="min-w-0 flex-1 rounded-xl border border-slate-300 px-3 py-2 font-mono text-xs text-slate-600 outline-none focus:border-indigo-400"
                  value={attachPath}
                  onChange={(event) => setAttachPath(event.target.value)}
                  placeholder="选择或粘贴本机目录路径"
                />
                <button
                  type="button"
                  className="rounded-xl border border-slate-300 px-3 py-2 text-sm text-slate-700 hover:bg-slate-50"
                  onClick={() => setAttachOpen(true)}
                >
                  浏览
                </button>
              </div>
            </div>
            <label className="block">
              <span className="text-sm font-medium text-slate-700">项目 ID（可选）</span>
              <input
                className="mt-1.5 w-full rounded-xl border border-slate-300 px-3 py-2 font-mono text-sm outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-100"
                value={attachId}
                onChange={(event) => setAttachId(event.target.value)}
                placeholder="已有 .spindle 时以其中的 ID 为准"
                pattern="[a-z0-9][a-z0-9_\-]*"
                maxLength={64}
              />
            </label>
            <button
              type="button"
              disabled={attachMutation.isPending || !attachPath.trim()}
              className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-40"
              onClick={() => {
                setFormError('')
                attachMutation.mutate()
              }}
            >
              {attachMutation.isPending ? '正在接入…' : '接入目录'}
            </button>
          </div>
        </div>
      </section>

      <section>
        <div className="flex items-end justify-between">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">最近项目</h2>
            <p className="mt-1 text-sm text-slate-500">每个项目只有一个总指挥会话。</p>
          </div>
          <button
            type="button"
            className="text-sm text-slate-500 hover:text-slate-800"
            onClick={() => void projectsQuery.refetch()}
          >
            刷新
          </button>
        </div>

        {projectsQuery.isPending && <p className="mt-4 text-sm text-slate-500">正在读取项目…</p>}
        {projectsQuery.isError && (
          <p className="mt-4 text-sm text-rose-600">{errorMessage(projectsQuery.error)}</p>
        )}
        {projectsQuery.data && projectsQuery.data.length === 0 && (
          <div className="mt-4 rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
            还没有项目。先新建一个，或接入本机已有目录。
          </div>
        )}

        <div className="mt-4 grid gap-4 md:grid-cols-2">
          {projectsQuery.data?.map((project) => (
            <Link
              key={project.id}
              to={`/projects/${project.id}`}
              className="group rounded-2xl border border-slate-200 bg-white p-5 shadow-sm transition hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-md"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <h3 className="truncate text-base font-semibold text-slate-900 group-hover:text-indigo-700">
                    {project.name}
                  </h3>
                  <p className="mt-1 font-mono text-xs text-slate-400">{project.id}</p>
                </div>
                <StatusBadge status={project.framework_status} />
              </div>
              <p className="mt-3 truncate font-mono text-xs text-slate-500">{project.path}</p>
              <div className="mt-4 flex items-center justify-between text-xs text-slate-400">
                <span>{project.managed ? '托管项目' : '接入项目'}</span>
                {project.errors.length > 0 && (
                  <span className="text-rose-500">{project.errors.length} 个校验问题</span>
                )}
              </div>
            </Link>
          ))}
        </div>
      </section>

      {attachOpen && (
        <DirectoryPicker
          title="选择要接入的目录"
          onClose={() => setAttachOpen(false)}
          onSelect={(path) => {
            setAttachPath(path)
            setAttachOpen(false)
          }}
        />
      )}
    </div>
  )
}
