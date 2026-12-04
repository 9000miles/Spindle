import type { FrameworkStatus } from '../types'

const STYLES: Record<FrameworkStatus, string> = {
  missing: 'border-amber-200 bg-amber-50 text-amber-700',
  valid: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  invalid: 'border-rose-200 bg-rose-50 text-rose-700',
  unavailable: 'border-slate-200 bg-slate-100 text-slate-600',
}

const LABELS: Record<FrameworkStatus, string> = {
  missing: '框架未创建',
  valid: '框架有效',
  invalid: '框架待修复',
  unavailable: '项目不可用',
}

export default function StatusBadge({ status }: { status: FrameworkStatus }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${STYLES[status]}`}
    >
      {LABELS[status]}
    </span>
  )
}
