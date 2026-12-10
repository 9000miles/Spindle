/** 对话页头部用量条：显示上下文用量四项分项与占用率，临近窗口变色提醒压缩。 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type UsageSnapshot } from '../api'
import { useDismiss } from './useDismiss'

const EMPTY: UsageSnapshot = {
  token_in: 0,
  token_out: 0,
  cache_read_tokens: 0,
  cache_write_tokens: 0,
  total: 0,
  window_limit: 0,
  utilization_pct: 0,
  level: 'normal',
  by_role: {},
  by_session: {},
  captured_at: null,
}

/** 把 token 数缩成 1.2k / 3.4M，用量条一行放得下。 */
function short(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}k`
  return String(value)
}

interface Props {
  projectId: string
  sessionId: string | null
  /** 每轮对话结束 +1，用它触发重拉；用量只有跑完一轮才会变。 */
  revision: number
}

export default function UsageBar({ projectId, sessionId, revision }: Props) {
  const [usage, setUsage] = useState<UsageSnapshot>(EMPTY)
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)

  // 弹层浮在对话流上，点别处或按 Esc 就该收起，否则会一直挡着。
  useDismiss(() => setOpen(false), { active: open, root: rootRef })

  const refresh = useCallback(async () => {
    try {
      setUsage(await api.getUsage(projectId, sessionId))
    } catch {
      // 用量是辅助信息，取不到不该打扰主流程
    }
  }, [projectId, sessionId])

  useEffect(() => {
    void refresh()
  }, [refresh, revision])

  const pct = Math.min(100, Math.max(0, usage.utilization_pct))
  const label = usage.level === 'critical' ? '建议压缩' : usage.level === 'warning' ? '偏满' : ''
  const hint =
    usage.level === 'critical'
      ? '上下文快满了，建议压缩或开新会话'
      : usage.level === 'warning'
        ? '上下文用了大半，留意后续轮次'
        : '上下文用量'

  return (
    <div className={`usage-bar ${usage.level}`} title={hint} ref={rootRef}>
      <span className="usage-track" aria-hidden="true">
        <span className="usage-fill" style={{ width: `${pct}%` }} />
      </span>
      <button
        className="usage-nums mono"
        aria-label="查看用量分项"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        {short(usage.total)} / {short(usage.window_limit)} · {pct}%
        {label ? <span className="usage-tag">{label}</span> : null}
      </button>
      {open ? (
        <div className="usage-pop" role="dialog" aria-label="用量分项">
          <div className="usage-row"><span>输入</span><span className="mono">{usage.token_in.toLocaleString()}</span></div>
          <div className="usage-row"><span>输出</span><span className="mono">{usage.token_out.toLocaleString()}</span></div>
          <div className="usage-row"><span>缓存读</span><span className="mono">{usage.cache_read_tokens.toLocaleString()}</span></div>
          <div className="usage-row"><span>缓存写</span><span className="mono">{usage.cache_write_tokens.toLocaleString()}</span></div>
          <div className="usage-foot">
            {sessionId ? '本会话' : '本项目'}累计 · 上限 {usage.window_limit.toLocaleString()}
          </div>
        </div>
      ) : null}
    </div>
  )
}
