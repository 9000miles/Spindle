import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useOutletContext } from 'react-router-dom'
import { api, errorMessage, postJson } from '../api'
import DirectoryPicker from '../components/DirectoryPicker'
import StatusBadge from '../components/StatusBadge'
import type { EventRecord, FrameworkResult, Project } from '../types'
import type { ProjectContext } from './ProjectLayout'

export default function SettingsPage() {
  const { project } = useOutletContext<ProjectContext>()
  const queryClient = useQueryClient()
  const [pickerOpen, setPickerOpen] = useState(false)
  const [message, setMessage] = useState('')

  const frameworkQuery = useQuery({
    queryKey: ['framework', project.id],
    queryFn: () => api<FrameworkResult>(`/projects/${project.id}/framework`),
  })
  const eventsQuery = useQuery({
    queryKey: ['events', project.id],
    queryFn: () => api<EventRecord[]>(`/projects/${project.id}/events?limit=30`),
  })

  const relocateMutation = useMutation({
    mutationFn: (path: string) =>
      postJson<Project>(`/projects/${project.id}/relocate`, { path }),
    onSuccess: async () => {
      setPickerOpen(false)
      setMessage('项目路径已更新。')
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['project', project.id] }),
        queryClient.invalidateQueries({ queryKey: ['projects'] }),
        queryClient.invalidateQueries({ queryKey: ['commander', project.id] }),
        queryClient.invalidateQueries({ queryKey: ['framework', project.id] }),
        queryClient.invalidateQueries({ queryKey: ['organization', project.id] }),
        queryClient.invalidateQueries({ queryKey: ['events', project.id] }),
      ])
    },
    onError: (error) => setMessage(errorMessage(error)),
  })

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="space-y-6">
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h2 className="text-lg font-semibold text-slate-900">项目信息</h2>
          <dl className="mt-4 grid gap-4 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-xs text-slate-400">项目名称</dt>
              <dd className="mt-1 text-slate-800">{project.name}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-400">项目 ID</dt>
              <dd className="mt-1 font-mono text-xs text-slate-700">{project.id}</dd>
            </div>
            <div className="sm:col-span-2">
              <dt className="text-xs text-slate-400">项目路径</dt>
              <dd className="mt-1 break-all font-mono text-xs text-slate-700">{project.path}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-400">来源</dt>
              <dd className="mt-1 text-slate-700">
                {project.managed ? '新建托管项目' : '接入的现有目录'}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-400">框架状态</dt>
              <dd className="mt-1">
                <StatusBadge status={project.framework_status} />
              </dd>
            </div>
          </dl>

          <div className="mt-5 border-t border-slate-100 pt-5">
            <h3 className="text-sm font-semibold text-slate-900">重新定位项目</h3>
            <p className="mt-1 text-xs leading-5 text-slate-500">
              目录被移动后，可以把它指回原位。不会移动、复制或删除任何项目文件；
              若目录内已有 `.spindle`，其中的项目 ID 必须与当前项目一致。
            </p>
            <button
              type="button"
              className="mt-3 rounded-xl border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50"
              onClick={() => {
                setMessage('')
                setPickerOpen(true)
              }}
            >
              选择新路径
            </button>
            {message && <p className="mt-3 text-sm text-slate-600">{message}</p>}
          </div>
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="text-base font-semibold text-slate-900">框架校验</h3>
          {frameworkQuery.isPending && (
            <p className="mt-2 text-sm text-slate-500">正在校验…</p>
          )}
          {frameworkQuery.data && (
            <div className="mt-3 space-y-3 text-sm">
              <p className="text-slate-600">
                状态：<span className="font-mono">{frameworkQuery.data.status}</span>
              </p>
              {frameworkQuery.data.errors.length === 0 ? (
                <p className="text-emerald-700">没有发现校验问题。</p>
              ) : (
                <ul className="list-disc space-y-1 pl-5 text-rose-700">
                  {frameworkQuery.data.errors.map((error) => (
                    <li key={error}>{error}</li>
                  ))}
                </ul>
              )}
              {frameworkQuery.data.project && (
                <div className="rounded-xl bg-slate-50 p-3 font-mono text-xs text-slate-600">
                  <p>spindle_version: {frameworkQuery.data.project.spindle_version}</p>
                  <p>artifact_roots:</p>
                  <ul className="mt-1 space-y-0.5 pl-4">
                    {Object.entries(frameworkQuery.data.project.artifact_roots).map(
                      ([key, value]) => (
                        <li key={key}>
                          {key}: {value}
                        </li>
                      ),
                    )}
                  </ul>
                </div>
              )}
            </div>
          )}
        </section>
      </div>

      <aside className="space-y-6">
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <h3 className="text-sm font-semibold text-slate-900">审计事件</h3>
          <p className="mt-1 text-xs text-slate-500">最近 30 条，只读。</p>
          <div className="mt-3 space-y-2">
            {eventsQuery.data?.length === 0 && (
              <p className="text-xs text-slate-500">还没有事件。</p>
            )}
            {eventsQuery.data?.map((event) => (
              <div key={event.id} className="rounded-lg bg-slate-50 px-3 py-2">
                <p className="font-mono text-[11px] text-slate-700">{event.type}</p>
                <p className="mt-0.5 text-[11px] text-slate-400">
                  {new Date(event.created_at).toLocaleString('zh-CN', { hour12: false })}
                </p>
              </div>
            ))}
          </div>
        </section>
      </aside>

      {pickerOpen && (
        <DirectoryPicker
          title="选择项目的新位置"
          onClose={() => setPickerOpen(false)}
          onSelect={(path) => relocateMutation.mutate(path)}
        />
      )}
    </div>
  )
}
