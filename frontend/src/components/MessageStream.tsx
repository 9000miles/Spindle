/** 消息流：靠位置区分角色（不写「我/总指挥」），思考与工具可折叠回看，右侧标记轨按真实位置定位我的消息。 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { ChatMessage } from '../api'
import type { Live, ToolStep, TraceStep } from './ChatSession'
import './stream.css'

/** 一条「我的消息」在对话里的真实位置（0~1 的内容比例），用来把标记钉在轨道对应高度。 */
interface Mark {
  id: string
  content: string
  ratio: number
}

interface Geometry {
  marks: Mark[]
  /** 当前视口在内容里的区间；内容一屏放得下时为 null（没有可滚动的部分）。 */
  view: { top: number; size: number } | null
  /** 视口上部最近的一条，作为「我正在看哪」的当前标记。 */
  current: string | null
}

const EMPTY_GEO: Geometry = { marks: [], view: null, current: null }

export function MessageStream({
  messages,
  live,
  running,
  loading,
  blank,
  bottom,
}: {
  messages: ChatMessage[]
  live: Live
  running: boolean
  loading: boolean
  blank: React.ReactNode
  bottom: React.RefObject<HTMLDivElement | null>
}) {
  // 只给真正的「我发的消息」打标记：通知类消息存成 user 但按系统样式渲染，没有锚点也不该占位。
  const mine = messages
    .filter((message) => message.kind === 'user' && !message.payload?.kind)
    .map((message) => ({ id: message.id, content: message.content }))

  const streamRef = useRef<HTMLDivElement | null>(null)
  const rows = useRef(new Map<string, HTMLElement>())
  const mineRef = useRef(mine)
  mineRef.current = mine
  const [geo, setGeo] = useState<Geometry>(EMPTY_GEO)
  const [peek, setPeek] = useState<string | null>(null)
  const frame = useRef(0)

  /** 按 DOM 真实位置量出每条消息与视口在内容里的比例；轨道与视口框共用同一坐标系。 */
  const measure = useCallback(() => {
    const stream = streamRef.current
    if (!stream) return
    const { scrollHeight, clientHeight, scrollTop } = stream
    if (!scrollHeight || !clientHeight) {
      setGeo(EMPTY_GEO)
      return
    }
    const streamTop = stream.getBoundingClientRect().top - scrollTop
    const marks: Mark[] = []
    for (const item of mineRef.current) {
      const el = rows.current.get(item.id)
      if (!el) continue
      // 用消息行的中心点：消息有高度，顶边会让相邻两条挤在一起、看着像等间距。
      const box = el.getBoundingClientRect()
      const offset = box.top + box.height / 2 - streamTop
      marks.push({ ...item, ratio: clamp01(offset / scrollHeight) })
    }
    // 当前标记取视口上方三分之一处最近的一条，比「最后一条」更贴近「我正在看这条」。
    const probe = scrollTop + clientHeight * 0.3
    let current: string | null = marks[0]?.id ?? null
    for (const mark of marks) {
      if (mark.ratio * scrollHeight <= probe) current = mark.id
    }
    const size = clientHeight / scrollHeight
    setGeo({
      marks,
      view: size >= 0.999 ? null : { top: scrollTop / scrollHeight, size },
      current,
    })
  }, [])

  const schedule = useCallback(() => {
    if (frame.current) return
    frame.current = requestAnimationFrame(() => {
      frame.current = 0
      measure()
    })
  }, [measure])

  // 滚动、尺寸变化、内容增减都要重算；流式输出时靠 messages/live 变化触发。
  useEffect(() => {
    const stream = streamRef.current
    if (!stream) return
    stream.addEventListener('scroll', schedule, { passive: true })
    // 展开/收起「思考」「过程」会改变内容高度，标记不重算就会漂移；toggle 不冒泡，用捕获接。
    stream.addEventListener('toggle', schedule, true)
    // 窗口变窄会让文字重新折行、内容整体变高，标记也要跟着重排。
    window.addEventListener('resize', schedule)
    const observer = new ResizeObserver(schedule)
    observer.observe(stream)
    return () => {
      stream.removeEventListener('scroll', schedule)
      stream.removeEventListener('toggle', schedule, true)
      window.removeEventListener('resize', schedule)
      observer.disconnect()
      if (frame.current) cancelAnimationFrame(frame.current)
      frame.current = 0
    }
  }, [schedule])

  useEffect(() => {
    schedule()
  }, [schedule, messages, live.text, live.thinking, live.tools.length, running, loading])

  const jump = (id: string) => {
    rows.current.get(id)?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }
  const peekMark = geo.marks.find((mark) => mark.id === peek) ?? null
  const trackRef = useRef<HTMLDivElement | null>(null)

  // 标记之间的间距可能只有几像素，逐个当点击目标会互相遮挡（点第 1 条落到第 2 条上）。
  // 所以整条轨道只接一次指针事件：按鼠标纵向位置找最近的标记。
  const nearest = (clientY: number): Mark | null => {
    const track = trackRef.current
    if (!track || !geo.marks.length) return null
    const box = track.getBoundingClientRect()
    const ratio = clamp01((clientY - box.top) / box.height)
    let best = geo.marks[0]
    for (const mark of geo.marks) {
      if (Math.abs(mark.ratio - ratio) < Math.abs(best.ratio - ratio)) best = mark
    }
    return best
  }

  // 键盘走轨道：几十个标记各占一个 tab 位没法用，整条轨道只占一个 tab 位，方向键逐条跳。
  const step = (delta: number) => {
    if (!geo.marks.length) return
    const at = geo.marks.findIndex((mark) => mark.id === (peek ?? geo.current))
    const next = geo.marks[Math.min(geo.marks.length - 1, Math.max(0, at + delta))]
    if (!next) return
    setPeek(next.id)
    jump(next.id)
  }

  return (
    <div className="workbench">
      <div className="stream" role="log" aria-label="对话记录" ref={streamRef}>
        {loading ? <p className="empty">载入中…</p> : null}
        {!loading && !messages.length && !live.text && !live.thinking && !live.tools.length ? blank : null}

        {messages.map((message) => (
          <MessageRow
            key={message.id}
            message={message}
            highlighted={message.kind === 'user' && peek === message.id}
            rowRef={(el) => {
              if (el) rows.current.set(message.id, el)
              else rows.current.delete(message.id)
            }}
          />
        ))}

        {/* 运行中即使还没有任何增量也要占位，否则人发完消息后页面毫无反馈。 */}
        {running || live.thinking || live.tools.length || live.text ? (
          <div className="msg msg-assistant msg-live">
            {live.thinking ? <ThinkingBlock text={live.thinking} live open={!live.text} /> : null}
            {live.tools.map((tool, index) => (
              <ToolBlock key={`${tool.name}-${index}`} step={tool} />
            ))}
            {live.text ? <div className="md"><ReactMarkdown remarkPlugins={[remarkGfm]}>{live.text}</ReactMarkdown></div> : null}
            {running && !live.text && !live.thinking ? <p className="msg-text typing">正在想…</p> : null}
          </div>
        ) : null}

        <div ref={bottom} />
      </div>

      {/* 轨道本身就是滚动条：在轨道上滚轮要滚对话，而不是滚一个独立的小列表。 */}
      <nav
        className="markrail"
        aria-label={
          geo.marks.length
            ? `我的消息定位，当前第 ${geo.marks.findIndex((mark) => mark.id === geo.current) + 1} 条，共 ${geo.marks.length} 条`
            : '我的消息定位'
        }
        tabIndex={0}
        onWheel={(event) => {
          const stream = streamRef.current
          if (stream) stream.scrollTop += event.deltaY
        }}
        onMouseLeave={() => setPeek(null)}
        onBlur={() => setPeek(null)}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault()
            step(event.key === 'ArrowDown' ? 1 : -1)
          } else if (event.key === 'Escape') {
            setPeek(null)
          }
        }}
      >
        <div
          className="markrail-track"
          ref={trackRef}
          onMouseMove={(event) => {
            const mark = nearest(event.clientY)
            if (mark && mark.id !== peek) setPeek(mark.id)
          }}
          onClick={(event) => {
            const mark = nearest(event.clientY)
            if (mark) jump(mark.id)
          }}
        >
          {geo.view ? (
            <div
              className="markrail-view"
              aria-hidden="true"
              style={{
                top: `${geo.view.top * 100}%`,
                height: `${Math.max(geo.view.size * 100, 3)}%`,
              }}
            />
          ) : null}
          {geo.marks.map((mark) => (
            // 刻度本身不接事件也不进无障碍树：交互与朗读都由轨道和预览承担。
            <span
              key={mark.id}
              aria-hidden="true"
              className={mark.id === geo.current ? 'mark active' : 'mark'}
              style={{ top: `${mark.ratio * 100}%` }}
            />
          ))}
          {peekMark ? (
            <div
              className="markrail-peek"
              role="tooltip"
              style={{ top: `${clampPeek(peekMark.ratio) * 100}%` }}
            >
              <span className="peek-no mono">第 {geo.marks.indexOf(peekMark) + 1} 条</span>
              <span className="peek-text">{peekMark.content}</span>
            </div>
          ) : null}
        </div>
      </nav>
    </div>
  )
}

function clamp01(value: number) {
  return Math.min(1, Math.max(0, value))
}

/** 预览框高约 90px，贴顶/贴底时把位置往里收，避免超出轨道被视口切掉。 */
function clampPeek(ratio: number) {
  return Math.min(0.94, Math.max(0.06, ratio))
}

function MessageRow({
  message,
  highlighted = false,
  rowRef,
}: {
  message: ChatMessage
  highlighted?: boolean
  rowRef?: (el: HTMLDivElement | null) => void
}) {
  if (message.kind === 'system') {
    return <p className="msg-system">{message.content}</p>
  }
  if (message.kind === 'user') {
    // 通知类消息（如任务被取消）存成 user 才能进模型上下文，展示上不能冒充用户发言
    if (message.payload?.kind) {
      return <p className="msg-system">{message.content}</p>
    }
    return (
      <div
        className={`msg msg-user${highlighted ? ' marked' : ''}`}
        id={`msg-${message.id}`}
        ref={rowRef}
      >
        <div className="msg-text"><ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown></div>
      </div>
    )
  }
  const failed = message.payload?.error
  const who = message.payload?.who_title ?? message.payload?.who
  const trace = message.payload?.trace?.steps ?? []
  return (
    <div className={failed ? 'msg msg-assistant failed' : 'msg msg-assistant'}>
      {who ? <div className="label msg-who">{who}</div> : null}
      {trace.length ? <TraceBlock steps={trace} /> : null}
      <div className="msg-text"><ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown></div>
      {message.payload?.proposal_id ? (
        <p className="msg-proposal">
          <span className="label">提案</span>
          <Link className="mono" to={`proposals/${message.payload.proposal_id}`}>
            {message.payload.proposal_id} · 查看变更 →
          </Link>
        </p>
      ) : null}
    </div>
  )
}

/** 已落库的一轮过程：思考与工具按原顺序展开，默认折叠，点开能看到完整内容。 */
function TraceBlock({ steps }: { steps: TraceStep[] }) {
  const tools = steps.filter((step) => step.kind === 'tool').length
  return (
    <details className="trace">
      <summary>
        <span className="label">过程</span>
        <span className="trace-meta">
          {steps.some((step) => step.kind === 'thinking') ? '有思考' : '无思考'}
          {tools ? ` · ${tools} 次工具调用` : ''}
        </span>
      </summary>
      <div className="trace-body">
        {steps.map((step, index) =>
          step.kind === 'thinking' ? (
            <div key={`t-${index}`} className="trace-think">{step.text}</div>
          ) : (
            <ToolBlock key={`c-${index}`} step={{ name: step.name, arguments: step.arguments, result: step.result }} />
          ),
        )}
      </div>
    </details>
  )
}

/** 流式思考：运行中实时增长；正文开始输出后自动收起，但保留入口可再展开。 */
function ThinkingBlock({ text, live = false, open = false }: { text: string; live?: boolean; open?: boolean }) {
  return (
    <details className={live ? 'think live' : 'think'} open={open}>
      <summary>
        <span className="label">思考中</span>
        <span className="trace-meta">{live ? '实时' : ''}</span>
      </summary>
      <div className="trace-think">{text}</div>
    </details>
  )
}

function ToolBlock({ step }: { step: ToolStep }) {
  const args = Object.keys(step.arguments).length ? JSON.stringify(step.arguments, null, 2) : ''
  return (
    <details className="tool">
      <summary>
        <span className="tool-name mono">{step.name}</span>
        <span className="label">{step.result === undefined ? '调用中…' : '已完成'}</span>
      </summary>
      {args ? <pre className="tool-body mono">{args}</pre> : null}
      {step.result ? <pre className="tool-body mono">{step.result}</pre> : null}
    </details>
  )
}
