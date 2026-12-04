import { useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useOutletContext } from 'react-router-dom'
import { api, errorMessage, postJson } from '../api'
import type { CommanderResponse, EventRecord, Proposal } from '../types'
import type { ProjectContext } from './ProjectLayout'

function formatTime(value: string): string {
  try {
    return new Date(value).toLocaleString('zh-CN', { hour12: false })
  } catch {
    return value
  }
}

const PROPOSAL_STATUS: Record<string, string> = {
  pending: '待审批',
  applied: '已应用',
  rejected: '已驳回',
  failed: '失败',
}

export default function CommanderPage() {
  const { project } = useOutletContext<ProjectContext>()
  const queryClient = useQueryClient()
  const autoTried = useRef<string | null>(null)

  const commanderQuery = useQuery({
    queryKey: ['commander', project.id],
    queryFn: () => api<CommanderResponse>(`/projects/${project.id}/commander`),
  })
  const proposalsQuery = useQuery({
    queryKey: ['proposals', project.id],
    queryFn: () => api<Proposal[]>(`/projects/${project.id}/proposals`),
  })
  const eventsQuery = useQuery({
    queryKey: ['events', project.id],
    queryFn: () => api<EventRecord[]>(`/projects/${project.id}/events?limit=8`),
  })

  const proposeMutation = useMutation({
    mutationFn: () => postJson<Proposal>(`/projects/${project.id}/framework/propose`),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['commander', project.id] }),
        queryClient.invalidateQueries({ queryKey: ['proposals', project.id] }),
        queryClient.invalidateQueries({ queryKey: ['project', project.id] }),
        queryClient.invalidateQueries({ queryKey: ['events', project.id] }),
      ])
    },
  })

  const data = commanderQuery.data
  const pending = data?.pending_proposal ?? proposalsQuery.data?.find((item) => item.status === 'pending')

  useEffect(() => {
    if (!data || proposalsQuery.isPending) return
    const status = data.framework.status
    if (status !== 'missing' && status !== 'invalid') return
    if (data.pending_proposal) return
    if (proposalsQuery.data?.[0]?.status === 'rejected') return
    const key = `${project.id}:${status}`
    if (autoTried.current === key) return
    autoTried.current = key
    proposeMutation.mutate()
  }, [data, project.id, proposalsQuery.data, proposalsQuery.isPending, proposeMutation])

  if (commanderQuery.isPending) {
    return <p className="text-sm text-slate-500">正在建立总指挥会话…</p>
  }
  if (commanderQuery.isError) {
    return (
      <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700">
        {errorMessage(commanderQuery.error)}
      </div>
    )
  }
  if (!data) return null

  const status = data.framework.status
  const frameworkReady = status === 'valid'

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="space-y-6">
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <p className="text-xs font-medium uppercase tracking-[0.18em] text-indigo-500">
                Commander session
              </p>
              <h2 className="mt-2 text-xl font-semibold text-slate-900">
                {frameworkReady
                  ? '总指挥已就绪'
                  : status === 'missing'
                    ? '等待创建角色框架'
                    : status === 'invalid'
                      ? '框架需要修复'
                      : '项目路径不可用'}
              </h2>
              <p className="mt-2 max-w-xl text-sm leading-6 text-slate-600">
                {frameworkReady
                  ? '组织与角色已加载。M0 暂不接入真实模型对话，任务编排将在 M1 开放。'
                  : status === 'unavailable'
                    ? '请到设置中重新定位项目路径，然后再生成或修复框架。'
                    : 'M0 使用确定性扫描与模板提案。确认提案后，编排层才会写入 `.spindle/`。'}
              </p>
            </div>
            <span className="rounded-full bg-slate-100 px-3 py-1 font-mono text-xs text-slate-500">
              {data.session.id}
            </span>
          </div>

          {!frameworkReady && (
            <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50 p-4">
              {status === 'unavailable' ? (
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-sm font-medium text-slate-900">项目路径不可用</p>
                    <p className="mt-1 text-xs text-slate-500">
                      目录可能已被移动或删除；重新定位后再生成框架提案。
                    </p>
                  </div>
                  <Link
                    to={`/projects/${project.id}/settings`}
                    className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700"
                  >
                    打开设置
                  </Link>
                </div>
              ) : pending ? (
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="text-sm font-medium text-slate-900">
                        {pending.type === 'framework_create' ? '框架创建提案' : '框架修复提案'}
                      </p>
                      <p className="mt-1 text-xs text-slate-500">
                        创建于 {formatTime(pending.created_at)}
                      </p>
                    </div>
                    <Link
                      to={`/projects/${project.id}/proposals/${pending.id}`}
                      className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
                    >
                      查看并审批
                    </Link>
                  </div>
                  <p className="mt-3 text-sm leading-6 text-slate-600">
                    {pending.effective_payload.rationale}
                  </p>
                </div>
              ) : proposeMutation.isPending ? (
                <p className="text-sm text-slate-600">正在扫描项目并生成框架提案…</p>
              ) : (
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-sm font-medium text-slate-900">还没有待审批提案</p>
                    <p className="mt-1 text-xs text-slate-500">
                      扫描只读取项目结构与规则文件，不执行项目命令。
                    </p>
                  </div>
                  <button
                    type="button"
                    className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700"
                    onClick={() => proposeMutation.mutate()}
                  >
                    生成框架提案
                  </button>
                </div>
              )}
              {proposeMutation.isError && (
                <p className="mt-3 text-sm text-rose-600">{errorMessage(proposeMutation.error)}</p>
              )}
            </div>
          )}

          {frameworkReady && (
            <div className="mt-5 grid gap-3 sm:grid-cols-3">
              <div className="rounded-xl bg-emerald-50 p-4">
                <p className="text-xs text-emerald-600">组织角色</p>
                <p className="mt-1 text-2xl font-semibold text-emerald-800">
                  {data.framework.roles.length}
                </p>
              </div>
              <div className="rounded-xl bg-slate-50 p-4">
                <p className="text-xs text-slate-500">组织根</p>
                <p className="mt-1 font-mono text-sm text-slate-800">
                  {data.framework.organization?.root ?? '—'}
                </p>
              </div>
              <div className="rounded-xl bg-slate-50 p-4">
                <p className="text-xs text-slate-500">工件根</p>
                <p className="mt-1 truncate font-mono text-sm text-slate-800">
                  {Object.values(data.framework.project?.artifact_roots ?? {}).join(', ') || '—'}
                </p>
              </div>
            </div>
          )}
        </section>

        {frameworkReady && (
          <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-base font-semibold text-slate-900">下一步</h3>
                <p className="mt-1 text-sm text-slate-500">
                  查看组织树，或在设置中确认框架状态与项目路径。
                </p>
              </div>
              <div className="flex gap-2">
                <Link
                  to={`/projects/${project.id}/organization`}
                  className="rounded-xl border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50"
                >
                  打开组织
                </Link>
                <Link
                  to={`/projects/${project.id}/settings`}
                  className="rounded-xl bg-slate-900 px-4 py-2 text-sm text-white hover:bg-slate-700"
                >
                  项目设置
                </Link>
              </div>
            </div>
          </section>
        )}

        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="text-base font-semibold text-slate-900">提案记录</h3>
          <p className="mt-1 text-sm text-slate-500">所有框架变更都保留原文、diff 与审批结果。</p>
          <div className="mt-4 space-y-2">
            {proposalsQuery.isPending && <p className="text-sm text-slate-500">正在读取提案…</p>}
            {proposalsQuery.data?.length === 0 && (
              <p className="text-sm text-slate-500">还没有提案。</p>
            )}
            {proposalsQuery.data?.map((proposal) => (
              <Link
                key={proposal.id}
                to={`/projects/${project.id}/proposals/${proposal.id}`}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 px-4 py-3 text-sm hover:bg-slate-50"
              >
                <div>
                  <span className="font-medium text-slate-800">
                    {proposal.type === 'framework_create' ? '创建框架' : '修复框架'}
                  </span>
                  <span className="ml-3 text-xs text-slate-400">{formatTime(proposal.created_at)}</span>
                </div>
                <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs text-slate-600">
                  {PROPOSAL_STATUS[proposal.status] ?? proposal.status}
                </span>
              </Link>
            ))}
          </div>
        </section>
      </div>

      <aside className="space-y-6">
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <h3 className="text-sm font-semibold text-slate-900">M0 边界</h3>
          <ul className="mt-3 space-y-2 text-xs leading-5 text-slate-500">
            <li>确定性扫描 + 模板提案，不调用模型。</li>
            <li>审批前不写入 `.spindle/`。</li>
            <li>组织页只读；组织调整走 YAML 或后续提案。</li>
            <li>真实总指挥对话与任务编排在 M1 接入。</li>
          </ul>
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <h3 className="text-sm font-semibold text-slate-900">最近事件</h3>
          <div className="mt-3 space-y-2">
            {eventsQuery.data?.length === 0 && (
              <p className="text-xs text-slate-500">还没有事件。</p>
            )}
            {eventsQuery.data?.map((event) => (
              <div key={event.id} className="rounded-lg bg-slate-50 px-3 py-2">
                <p className="font-mono text-[11px] text-slate-600">{event.type}</p>
                <p className="mt-0.5 text-[11px] text-slate-400">{formatTime(event.created_at)}</p>
              </div>
            ))}
          </div>
        </section>
      </aside>
    </div>
  )
}
