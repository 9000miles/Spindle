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
  /** 视口上部最近的一条，作为「我正在看哪」的当前标记。 */
  current: string | null
  /** 轨道像素高度（= 对话视口高度），用来把预览窗收进可视范围。 */
  height: number
}

const EMPTY_GEO: Geometry = { marks: [], current: null, height: 0 }

/** 悬浮预览窗一次列出的条数：光标那条居中，前 5 后 5。 */
const PEEK_ROWS = 10
/** 光标那条上面还有几条。 */
const PEEK_HALF = 5
/** 预览窗每行的固定字符数，超出截断加省略号，保证每行都是一行。 */
const PEEK_CHARS = 20
/** 行高与间距必须与 stream.css 的 .peek-row 一致：靠它把高亮行钉在鼠标高度上。 */
const PEEK_ROW_H = 24
const PEEK_GAP = 1
const PEEK_PAD = 4

export function MessageStream({
  messages,
  live,
  running,
  loading,
  blank,
}: {
  messages: ChatMessage[]
  live: Live
  running: boolean
  loading: boolean
  blank: React.ReactNode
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
  const [peek, setPeek] = useState<{ id: string; y: number } | null>(null)
  /** 预览窗里鼠标指着的那行；点它跳过去。和「轨道上最近的那条」分开，避免互相打架。 */
  const [hoverRow, setHoverRow] = useState<string | null>(null)
  const frame = useRef(0)
  /** 刚跳过去的那条：跳转后它就是「我正在看这条」，直到人自己滚动才交还给视口探测。 */
  const pin = useRef<string | null>(null)
  const pinnedLen = useRef(0)
  /** 是否跟随底部：流式输出时只有人没往上翻才自动滚，否则会被一直拽回去。 */
  const stick = useRef(true)
  /** 到底部的判定余量：底部 10px padding 让 scrollIntoView 停在离 max 十像素处。 */
  const BOTTOM_SLACK = 24
  /** 上一次「我发的消息」条数：只有它增加才说明是人主动发话，才恢复跟随底部。 */
  const lastUserCount = useRef(0)

  /** 按 DOM 真实位置量出每条消息在内容里的比例；轨道坐标与预览窗共用它。 */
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
    // 贴底时直接取最新那条：发完消息页面会自动回到底部，最新一条在视口最下方，
    // 30% 探测会停在上一条，看着像「高亮没跟上新消息」；这条规则也盖住「点了最后一条」。
    // 留 24px 余量：底部 10px padding 会让 scrollIntoView 停在离 max 十像素处。
    const probe = scrollTop + clientHeight * 0.3
    const atBottom = scrollTop + clientHeight >= scrollHeight - 24
    let current: string | null = marks[0]?.id ?? null
    if (atBottom) {
      current = marks[marks.length - 1]?.id ?? null
    } else {
      for (const mark of marks) {
        if (mark.ratio * scrollHeight <= probe) current = mark.id
      }
      // 刚点过某条时以它为准：中间的消息滚到顶部后，30% 探测会落到更下面一条。
      const pinned = pin.current
      if (pinned && marks.some((mark) => mark.id === pinned)) current = pinned
    }
    setGeo({ marks, current, height: clientHeight })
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
    // 跟随底部的前提是「人本来就停在底部」：往上翻看历史时，流式新内容不该把人拽回去。
    const track = () => {
      stick.current = stream.scrollTop + stream.clientHeight >= stream.scrollHeight - BOTTOM_SLACK
    }
    const onScroll = () => {
      track()
      schedule()
    }
    stream.addEventListener('scroll', onScroll, { passive: true })
    // 人自己滚（滚轮/触摸）就放弃跳转钉住的那条，交还视口探测；立刻重算一次，
    // 否则要等下一次滚动事件才更新高亮。不用 scroll 事件判断，否则 jump 自己的平滑滚动也会清掉钉子。
    const unpin = () => {
      if (!pin.current) return
      pin.current = null
      schedule()
    }
    stream.addEventListener('wheel', unpin, { passive: true })
    stream.addEventListener('touchstart', unpin, { passive: true })
    // 展开/收起「思考」「过程」会改变内容高度，标记不重算就会漂移；toggle 不冒泡，用捕获接。
    stream.addEventListener('toggle', schedule, true)
    // 窗口变窄会让文字重新折行、内容整体变高，标记也要跟着重排。
    window.addEventListener('resize', schedule)
    const observer = new ResizeObserver(schedule)
    observer.observe(stream)
    return () => {
      stream.removeEventListener('scroll', onScroll)
      stream.removeEventListener('wheel', unpin)
      stream.removeEventListener('touchstart', unpin)
      stream.removeEventListener('toggle', schedule, true)
      window.removeEventListener('resize', schedule)
      observer.disconnect()
      if (frame.current) cancelAnimationFrame(frame.current)
      frame.current = 0
    }
  }, [schedule])

  // 新消息或流式增量到达时贴住底部；人已经往上翻就不动他正在看的内容。
  // 只有「我自己发了消息」才恢复跟随：人主动发话说明他回到最新处了。
  // 助手回复完成同样会追加消息，但那不该把人从正在读的历史里拽走。
  useEffect(() => {
    const stream = streamRef.current
    if (!stream) return
    if (mine.length !== lastUserCount.current) {
      lastUserCount.current = mine.length
      stick.current = true
    }
    if (!stick.current) return
    stream.scrollTop = stream.scrollHeight
  }, [mine.length, messages, live.text, live.thinking, live.tools.length, running])

  useEffect(() => {
    // 来了新消息就交还视口探测：人已经被带到新内容上，当前标记不该还停在刚才点的那条。
    if (mine.length !== pinnedLen.current) {
      pinnedLen.current = mine.length
      pin.current = null
    }
    schedule()
  }, [schedule, mine.length, messages, live.text, live.thinking, live.tools.length, running, loading])

  // 跳过去时把那条消息顶到视口最上面，而不是居中：顶部有固定起点，
  // 眼睛不用重新找，也能立刻看出「就是这一条」。
  const jump = (id: string) => {
    const stream = streamRef.current
    const el = rows.current.get(id)
    if (!stream || !el) return
    const top = stream.scrollTop + el.getBoundingClientRect().top - stream.getBoundingClientRect().top
    pin.current = id
    // 立即把当前标记换过去：已经在底部时 scrollTo 会被夹到同一个位置、不产生 scroll 事件，
    // 靠下一次重算才更新的话，高亮会一直停在探测出来的倒数第二条上。
    setGeo((geo) => ({ ...geo, current: id }))
    stream.scrollTo({ top: Math.max(0, top - 6), behavior: 'smooth' })
  }
  const peekMark = geo.marks.find((mark) => mark.id === peek?.id) ?? null
  const trackRef = useRef<HTMLDivElement | null>(null)
  /** 轨道顶部在视口里的 y，预览窗按视口收边时要用。 */
  const [trackTop, setTrackTop] = useState(0)
  useEffect(() => {
    const update = () => setTrackTop(trackRef.current?.getBoundingClientRect().top ?? 0)
    update()
    window.addEventListener('resize', update)
    return () => window.removeEventListener('resize', update)
  }, [])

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

  // 预览窗固定列出鼠标附近 10 条：光标那条永远是第 5 行，前 5 后 5。
  // 只有贴近开头/结尾时窗口才整体收齐（前面不足 5 条就多显示后面的）。
  const peekStart = (mark: Mark | null): number => {
    if (!mark) return 0
    const at = geo.marks.findIndex((item) => item.id === mark.id)
    return clamp(at - PEEK_HALF, 0, Math.max(0, geo.marks.length - PEEK_ROWS))
  }

  const start = peekStart(peekMark)
  const windowRows = peekMark ? geo.marks.slice(start, start + PEEK_ROWS) : []
  /** 鼠标那条在预览窗里的行号：正常恒为 5，贴边时才变。 */
  const peekRow = peekMark ? geo.marks.findIndex((item) => item.id === peekMark.id) - start : 0
  /** 预览窗里正指着的那条；没有就退回鼠标在轨道上那条。两边高亮必须同步。 */
  const focusId = hoverRow ?? peek?.id ?? null

  // 键盘走轨道：几十个标记各占一个 tab 位没法用，整条轨道只占一个 tab 位，方向键逐条跳。
  const step = (delta: number) => {
    if (!geo.marks.length) return
    const at = geo.marks.findIndex((mark) => mark.id === (peek?.id ?? geo.current))
    const next = geo.marks[Math.min(geo.marks.length - 1, Math.max(0, at + delta))]
    if (!next) return
    setPeek({ id: next.id, y: next.ratio * geo.height })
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
            highlighted={message.kind === 'user' && focusId === message.id}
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
            if (!mark) return
            // 记下鼠标在轨道内的像素高度，预览窗靠它把高亮行钉在鼠标处。
            const box = event.currentTarget.getBoundingClientRect()
            const y = event.clientY - box.top
            if (mark.id !== peek?.id || y !== peek.y) setPeek({ id: mark.id, y })
          }}
          onClick={(event) => {
            const mark = nearest(event.clientY)
            if (mark) jump(mark.id)
          }}
        >
          {geo.marks.map((mark) => (
            // 刻度本身不接事件也不进无障碍树：交互与朗读都由轨道和预览承担。
            <span
              key={mark.id}
              aria-hidden="true"
              className={[
                'mark',
                mark.id === geo.current ? 'active' : '',
                // 悬浮预览窗某一行时，轨道上对应那条同步高亮，两边指同一件事。
                mark.id === (hoverRow ?? peek?.id) ? 'linked' : '',
              ].filter(Boolean).join(' ')}
              style={{ top: `${mark.ratio * 100}%` }}
            />
          ))}
        </div>

        {peekMark ? (
          // 预览窗是「鼠标附近这 10 条」的缩略列表：点任意一行直接跳过去。
          // 它是轨道的兄弟节点而不是子节点，鼠标移进窗内不会再触发轨道的最近标记计算。
          <div
            className="markrail-peek"
            role="listbox"
            aria-label="附近消息"
            style={{ top: `${peekTop(peek?.y ?? 0, peekRow, trackTop)}px` }}
            onMouseLeave={() => setHoverRow(null)}
          >
            {windowRows.map((mark) => (
              <div
                key={mark.id}
                role="option"
                aria-selected={mark.id === focusId}
                className={mark.id === focusId ? 'peek-row on' : 'peek-row'}
                title={mark.content}
                onMouseEnter={() => setHoverRow(mark.id)}
                onClick={() => {
                  jump(mark.id)
                  setPeek(null)
                  setHoverRow(null)
                }}
              >
                {clip(mark.content)}
              </div>
            ))}
          </div>
        ) : null}
      </nav>
    </div>
  )
}

function clamp01(value: number) {
  return Math.min(1, Math.max(0, value))
}

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value))
}

/** 预览窗固定 10 行、行高固定：把光标那条摆在第 5 行，正好落在鼠标高度上。
    只按视口收边、不按轨道收边——按轨道收边时上下两端的高亮行会被顶开几十像素，
    看起来像「选中了上一条」或「列表不跟着鼠标走」。 */
function peekTop(y: number, rowIndex: number, railTop: number) {
  const windowH = PEEK_ROWS * PEEK_ROW_H + (PEEK_ROWS - 1) * PEEK_GAP + PEEK_PAD * 2 + 2
  const rowCenter = PEEK_PAD + Math.max(0, rowIndex) * (PEEK_ROW_H + PEEK_GAP) + PEEK_ROW_H / 2
  // 窗 top 相对轨道；换算成「窗顶不越过视口顶 / 底」的上下界。
  const min = -railTop
  const max = window.innerHeight - railTop - windowH
  return Math.round(clamp(y - rowCenter, min, Math.max(min, max)))
}

/** 一行一条：固定字符数截断，超出加省略号，换行符压成空格，保证真的是「一行」。 */
function clip(text: string) {
  const flat = text.replace(/\s+/g, ' ').trim()
  return flat.length > PEEK_CHARS ? `${flat.slice(0, PEEK_CHARS)}…` : flat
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
  if (message.payload?.kind === 'context_fold') {
    // 调试卡片只展示摘要与节省量：原文不进前端消息流，刷新即消失
    const saved = Number((message.payload as Record<string, unknown> | null)?.tokens_saved ?? 0)
    return (
      <div className="context-fold-card">
        <div className="label">上下文已压缩</div>
        <p className="context-fold-summary">{message.content}</p>
        <div className="context-fold-meta">节省 {saved} token</div>
      </div>
    )
  }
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
      {(() => {
        const ids = message.payload?.proposal_ids?.length
          ? message.payload.proposal_ids
          : message.payload?.proposal_id
            ? [message.payload.proposal_id]
            : []
        if (ids.length === 0) return null
        if (ids.length === 1) {
          return (
            <p className="msg-proposal">
              <span className="label">提案</span>
              <Link className="mono" to={`proposals/${ids[0]}`}>
                {ids[0]} · 查看变更 →
              </Link>
            </p>
          )
        }
        // 一轮多份提案：逐个给入口，别只挂最后一份（Issue #10）。
        return (
          <div className="msg-proposal msg-proposal-multi">
            <span className="label">本轮共 {ids.length} 份提案</span>
            {ids.map((id) => (
              <Link key={id} className="mono" to={`proposals/${id}`}>
                {id} · 查看变更 →
              </Link>
            ))}
          </div>
        )
      })()}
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
