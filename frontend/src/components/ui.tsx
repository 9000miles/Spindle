/** 通用 UI 原语：按钮、输入、面板、状态点、空态。样式只在这里定义一次。 */
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import './ui.css'

export function Button({
  children,
  onClick,
  variant = 'default',
  disabled,
  type = 'button',
  title,
}: {
  children: ReactNode
  onClick?: () => void
  variant?: 'default' | 'primary' | 'ghost' | 'danger'
  disabled?: boolean
  type?: 'button' | 'submit'
  title?: string
}) {
  return (
    <button
      type={type}
      className={`btn btn-${variant}`}
      onClick={onClick}
      disabled={disabled}
      title={title}
    >
      {children}
    </button>
  )
}

export function Field({
  label,
  hint,
  error,
  children,
}: {
  label: string
  hint?: string
  error?: string | null
  children: ReactNode
}) {
  return (
    <label className="field">
      <span className="label">{label}</span>
      {children}
      {error ? <span className="field-error">{error}</span> : hint ? <span className="field-hint">{hint}</span> : null}
    </label>
  )
}

export function Panel({
  title,
  aside,
  children,
  flush,
}: {
  title?: string
  aside?: ReactNode
  children: ReactNode
  flush?: boolean
}) {
  return (
    <section className="panel">
      {title ? (
        <header className="panel-head">
          <span className="label">{title}</span>
          {aside}
        </header>
      ) : null}
      <div className={flush ? 'panel-body flush' : 'panel-body'}>{children}</div>
    </section>
  )
}

const STATUS_TEXT: Record<string, string> = {
  missing: '未初始化',
  valid: '已就绪',
  invalid: '校验失败',
  pending: '待审批',
  approved: '已批准',
  rejected: '已驳回',
  applied: '已应用',
  failed: '应用失败',
  created: '已创建',
  assigned: '已指派',
  running: '进行中',
  submitted: '已提交',
  reviewing: '审查中',
  supervising: '复盘中',
  rework: '返工',
  awaiting_human: '待人确认',
  accepted: '已验收',
  escalated: '已上报',
  blocked: '受阻',
  cancelled: '已取消',
}

// 任务状态用不同字形区分，色盲用户也能靠形状分辨，不只靠颜色。
const STATUS_GLYPH: Record<string, string> = {
  created: '○', assigned: '◔', running: '◑', submitted: '◕', reviewing: '◉',
  supervising: '◇', rework: '◈', awaiting_human: '★', accepted: '✓',
  escalated: '!', blocked: '✕', cancelled: '—',
}

export function StatusDot({ status }: { status: string }) {
  return (
    <span className={`status status-${status}`} title={STATUS_TEXT[status] ?? status}>
      <i aria-hidden="true">{STATUS_GLYPH[status] ?? '·'}</i>
      {STATUS_TEXT[status] ?? status}
    </span>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  const message = error instanceof Error ? error.message : String(error)
  const errors = (error as { errors?: string[] }).errors
  return (
    <div className="note note-bad" role="alert">
      <div>{message}</div>
      {errors?.length ? (
        <ul>
          {errors.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}

export function Crumb({ items }: { items: { label: string; to?: string }[] }) {
  return (
    <nav className="crumb" aria-label="面包屑">
      {items.map((item, index) => (
        <span key={`${item.label}-${index}`}>
          {index > 0 ? <i aria-hidden="true">/</i> : null}
          {item.to ? <Link to={item.to}>{item.label}</Link> : <b>{item.label}</b>}
        </span>
      ))}
    </nav>
  )
}
