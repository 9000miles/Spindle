import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useOutletContext, useParams } from 'react-router-dom'
import { api, errorMessage, patchJson, postJson } from '../api'
import DiffView from '../components/DiffView'
import type { Proposal, ProposalFile, ProposalPayload } from '../types'
import type { ProjectContext } from './ProjectLayout'

function formatTime(value: string | null): string {
  if (!value) return '—'
  try {
    return new Date(value).toLocaleString('zh-CN', { hour12: false })
  } catch {
    return value
  }
}

const STATUS_LABELS: Record<string, string> = {
  pending: '待审批',
  applied: '已应用',
  rejected: '已驳回',
  failed: '应用失败',
}

export default function ProposalPage() {
  const { project } = useOutletContext<ProjectContext>()
  const { proposalId = '' } = useParams()
  const queryClient = useQueryClient()
  const [draft, setDraft] = useState<ProposalPayload | null>(null)
  const [activeFile, setActiveFile] = useState(0)
  const [reason, setReason] = useState('')
  const [message, setMessage] = useState('')

  const proposalQuery = useQuery({
    queryKey: ['proposal', proposalId],
    queryFn: () => api<Proposal>(`/proposals/${proposalId}`),
    enabled: Boolean(proposalId),
  })

  const payload = draft ?? proposalQuery.data?.effective_payload ?? null
  const pending = proposalQuery.data?.status === 'pending'

  const files = useMemo(() => payload?.files ?? [], [payload])
  const currentFile: ProposalFile | undefined = files[activeFile]

  const invalidate = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['proposal', proposalId] }),
      queryClient.invalidateQueries({ queryKey: ['proposals', project.id] }),
      queryClient.invalidateQueries({ queryKey: ['commander', project.id] }),
      queryClient.invalidateQueries({ queryKey: ['organization', project.id] }),
      queryClient.invalidateQueries({ queryKey: ['project', project.id] }),
      queryClient.invalidateQueries({ queryKey: ['events', project.id] }),
    ])
  }

  const saveMutation = useMutation({
    mutationFn: (next: ProposalPayload) =>
      patchJson<Proposal>(`/proposals/${proposalId}`, { payload: next }),
    onSuccess: async () => {
      setDraft(null)
      setMessage('修改已保存，diff 已刷新。')
      await invalidate()
    },
    onError: (error) => setMessage(errorMessage(error)),
  })

  const approveMutation = useMutation({
    mutationFn: () =>
      postJson<Proposal>(`/proposals/${proposalId}/approve`, { reason }),
    onSuccess: async (result) => {
      setMessage(
        result.status === 'applied'
          ? '提案已应用，框架校验通过。'
          : `应用失败：${result.reason ?? '未知错误'}`,
      )
      await invalidate()
    },
    onError: (error) => setMessage(errorMessage(error)),
  })

  const rejectMutation = useMutation({
    mutationFn: () =>
      postJson<Proposal>(`/proposals/${proposalId}/reject`, { reason }),
    onSuccess: async () => {
      setMessage('提案已驳回，未写入任何文件。')
      await invalidate()
    },
    onError: (error) => setMessage(errorMessage(error)),
  })

  if (proposalQuery.isPending) {
    return <p className="text-sm text-slate-500">正在读取提案…</p>
  }
  if (proposalQuery.isError) {
    return (
      <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700">
        <p>{errorMessage(proposalQuery.error)}</p>
        <Link className="mt-4 inline-block underline" to={`/projects/${project.id}`}>
          返回总指挥
        </Link>
      </div>
    )
  }

  const proposal = proposalQuery.data
  if (!proposal || !payload) return null

  const updateFileContent = (content: string) => {
    if (!currentFile) return
    const nextFiles = files.map((file, index) =>
      index === activeFile ? { ...file, content } : file,
    )
    setDraft({ ...payload, files: nextFiles })
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link to={`/projects/${project.id}`} className="text-xs text-slate-400 hover:text-slate-600">
            ← 返回总指挥
          </Link>
          <h2 className="mt-2 text-xl font-semibold text-slate-900">
            {proposal.type === 'framework_create' ? '框架创建提案' : '框架修复提案'}
          </h2>
          <p className="mt-1 font-mono text-xs text-slate-400">{proposal.id}</p>
        </div>
        <span className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-600">
          {STATUS_LABELS[proposal.status] ?? proposal.status}
        </span>
      </div>

      {message && (
        <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700">
          {message}
        </div>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <h3 className="text-base font-semibold text-slate-900">为什么这样改</h3>
        <p className="mt-2 text-sm leading-6 text-slate-600">{payload.rationale}</p>
        {payload.scan && (
          <div className="mt-4 rounded-xl bg-slate-50 p-4 text-xs leading-5 text-slate-600">
            <p>
              扫描类型：<span className="font-mono">{payload.scan.kind}</span>
              {payload.scan.files_scanned !== undefined && (
                <span className="ml-4">文本文件：{payload.scan.files_scanned}</span>
              )}
              {payload.scan.truncated && (
                <span className="ml-4 text-amber-600">结果已按配额截断</span>
              )}
            </p>
            <p className="mt-1">{payload.scan.summary}</p>
            {payload.scan.top_level && payload.scan.top_level.length > 0 && (
              <p className="mt-2 font-mono text-[11px] text-slate-500">
                {payload.scan.top_level.join(' · ')}
              </p>
            )}
          </div>
        )}
        <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-3">
          <div>
            <dt className="text-xs text-slate-400">工件根</dt>
            <dd className="mt-1 font-mono text-xs text-slate-700">
              {Object.entries(payload.artifact_roots)
                .map(([key, value]) => `${key}: ${value}`)
                .join('  ')}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-slate-400">写入范围</dt>
            <dd className="mt-1 font-mono text-xs text-slate-700">.spindle/</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-400">.gitignore</dt>
            <dd className="mt-1 font-mono text-xs text-slate-700">
              {payload.gitignore_entry}
            </dd>
          </div>
        </dl>
      </section>

      <section className="grid gap-6 lg:grid-cols-[16rem_minmax(0,1fr)]">
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <h3 className="px-2 text-sm font-semibold text-slate-900">文件</h3>
          <ul className="mt-2 space-y-1">
            {files.map((file, index) => (
              <li key={file.path}>
                <button
                  type="button"
                  className={`w-full truncate rounded-lg px-2 py-1.5 text-left font-mono text-xs ${
                    index === activeFile
                      ? 'bg-slate-900 text-white'
                      : 'text-slate-600 hover:bg-slate-100'
                  }`}
                  onClick={() => setActiveFile(index)}
                >
                  {file.path}
                </button>
              </li>
            ))}
          </ul>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3 px-2">
            <h3 className="font-mono text-xs text-slate-600">{currentFile?.path}</h3>
            {pending && draft && (
              <div className="flex gap-2">
                <button
                  type="button"
                  className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-50"
                  onClick={() => setDraft(null)}
                >
                  放弃修改
                </button>
                <button
                  type="button"
                  className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
                  disabled={saveMutation.isPending}
                  onClick={() => saveMutation.mutate(payload)}
                >
                  {saveMutation.isPending ? '正在校验…' : '保存并重新生成 diff'}
                </button>
              </div>
            )}
          </div>
          <textarea
            className="mt-3 min-h-[28rem] w-full resize-y rounded-xl border border-slate-200 bg-slate-950 p-4 font-mono text-xs leading-6 text-slate-200 outline-none focus:border-indigo-400"
            value={currentFile?.content ?? ''}
            onChange={(event) => updateFileContent(event.target.value)}
            readOnly={!pending}
            spellCheck={false}
          />
        </div>
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
        <h3 className="px-2 text-sm font-semibold text-slate-900">Diff</h3>
        <p className="mt-1 px-2 text-xs text-slate-500">
          以项目当前文件为基准。提案只能写 `.spindle/`，审批前不会落盘。
        </p>
        <div className="mt-3">
          <DiffView diff={proposal.diff} />
        </div>
      </section>

      {pending ? (
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="text-sm font-semibold text-slate-900">人工确认</h3>
          <p className="mt-1 text-xs text-slate-500">
            确认后由编排层按文件原子应用并再次校验；失败会回滚。
          </p>
          <textarea
            className="mt-4 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm outline-none focus:border-indigo-400"
            rows={2}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder="备注（可选）：说明确认或驳回的原因"
            maxLength={2000}
          />
          <div className="mt-4 flex flex-wrap gap-3">
            <button
              type="button"
              className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-40"
              disabled={approveMutation.isPending || rejectMutation.isPending}
              onClick={() => {
                setMessage('')
                approveMutation.mutate()
              }}
            >
              {approveMutation.isPending ? '正在应用…' : '确认并应用'}
            </button>
            <button
              type="button"
              className="rounded-xl border border-rose-300 px-4 py-2 text-sm font-medium text-rose-700 hover:bg-rose-50 disabled:opacity-40"
              disabled={approveMutation.isPending || rejectMutation.isPending}
              onClick={() => {
                setMessage('')
                rejectMutation.mutate()
              }}
            >
              {rejectMutation.isPending ? '正在驳回…' : '驳回提案'}
            </button>
          </div>
        </section>
      ) : (
        <section className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600 shadow-sm">
          <p>审批时间：{formatTime(proposal.decided_at)}</p>
          <p className="mt-1">应用时间：{formatTime(proposal.applied_at)}</p>
          {proposal.reason && <p className="mt-1">备注：{proposal.reason}</p>}
        </section>
      )}
    </div>
  )
}
