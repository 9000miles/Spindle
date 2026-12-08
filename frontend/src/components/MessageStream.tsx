/** 消息流：靠位置区分角色（不写「我/总指挥」），思考与工具默认折叠，右侧标记轨定位我的消息。 */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { ChatMessage } from '../api'
import type { Live, ToolStep } from './ChatSession'
import './stream.css'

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
  const mine = messages
    .map((message, index) => (message.kind === 'user' ? { id: message.id, index, content: message.content } : null))
    .filter((item): item is { id: string; index: number; content: string } => item !== null)
  // 未点过时默认最后一条实心，点击后切到点击的那条；悬浮某条时该条高亮预览。
  const [active, setActive] = useState<string | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const current = active ?? mine[mine.length - 1]?.id ?? null

  return (
    <div className="workbench">
      <div className="stream" role="log" aria-label="对话记录">
        {loading ? <p className="empty">载入中…</p> : null}
        {!loading && !messages.length && !live.text && !live.tools.length ? blank : null}

        {messages.map((message) => (
          <MessageRow
            key={message.id}
            message={message}
            highlighted={message.kind === 'user' && preview === message.id}
          />
        ))}

        {live.tools.length || live.text ? (
          <div className="msg msg-assistant">
            {live.tools.map((tool, index) => (
              <ToolBlock key={`${tool.name}-${index}`} step={tool} />
            ))}
            {live.text ? <div className="md"><ReactMarkdown remarkPlugins={[remarkGfm]}>{live.text}</ReactMarkdown></div> : null}
            {running && !live.text ? <p className="msg-text typing">正在想…</p> : null}
          </div>
        ) : null}

        <div ref={bottom} />
      </div>

      <nav
        className="markrail"
        aria-label="我的消息定位"
        onMouseLeave={() => setPreview(null)}
      >
        {/* 悬浮整条轨即一次总览所有我的消息，省去逐点悬浮。 */}
        <div className="markrail-overview" aria-label="我的消息总览">
          <div className="ov-title">我的消息 · {mine.length} 条</div>
          {mine.map((item, index) => (
            <button
              key={item.id}
              className={current === item.id ? 'ov-row active' : 'ov-row'}
              onMouseEnter={() => setPreview(item.id)}
              onClick={() => {
                setActive(item.id)
                document
                  .getElementById(`msg-${item.id}`)
                  ?.scrollIntoView({ block: 'center', behavior: 'smooth' })
              }}
            >
              <span className="ov-no mono">{index + 1}</span>
              <span className="ov-text" title={item.content}>{item.content}</span>
            </button>
          ))}
        </div>
        {mine.map((item, index) => {
          const state = current === item.id ? ' active' : preview === item.id ? ' preview' : ''
          return (
            <button
              key={item.id}
              className={`mark${state}`}
              aria-label={`跳到我的第 ${index + 1} 条消息`}
              aria-current={current === item.id ? 'true' : undefined}
              onMouseEnter={() => setPreview(item.id)}
              onFocus={() => setPreview(item.id)}
              onBlur={() => setPreview(null)}
              onClick={() => {
                setActive(item.id)
                document
                  .getElementById(`msg-${item.id}`)
                  ?.scrollIntoView({ block: 'center', behavior: 'smooth' })
              }}
            />
          )
        })}
      </nav>
    </div>
  )
}

function MessageRow({ message, highlighted = false }: { message: ChatMessage; highlighted?: boolean }) {
  if (message.kind === 'system') {
    return <p className="msg-system">{message.content}</p>
  }
  if (message.kind === 'user') {
    return (
      <div className={`msg msg-user${highlighted ? ' marked' : ''}`} id={`msg-${message.id}`}>
        <div className="msg-text"><ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown></div>
      </div>
    )
  }
  const failed = message.payload?.error
  const who = message.payload?.who_title ?? message.payload?.who
  return (
    <div className={failed ? 'msg msg-assistant failed' : 'msg msg-assistant'}>
      {who ? <div className="label msg-who">{who}</div> : null}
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
