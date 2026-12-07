/** 对话页：与项目总指挥的一条消息流。
 *
 * 不是左右分栏：总指挥靠左带竖线，我靠右气泡，系统事件居中细线。
 * 运行在后台线程，靠 SSE 跟进度；刷新页面用历史接口补齐。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useOutletContext, useParams } from 'react-router-dom'
import {
  api,
  type ChatEvent,
  type ChatMessage,
  type Project,
} from '../api'
import { Button, ErrorNote, StatusDot } from '../components/ui'
import './chat.css'

interface ToolStep {
  name: string
  arguments: Record<string, unknown>
  result?: string
}

interface Live {
  text: string
  tools: ToolStep[]
}

const EMPTY_LIVE: Live = { text: '', tools: [] }

export default function ChatPage() {
  const project = useOutletContext<Project>()
  const { projectId = '' } = useParams()

  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [live, setLive] = useState<Live>(EMPTY_LIVE)
  const [running, setRunning] = useState(false)
  const [draft, setDraft] = useState('')
  const [loading, setLoading] = useState(true)
  // 历史没载入前不接事件流，否则游标还是 0，会把旧事件全部重放一遍
  const [ready, setReady] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [model, setModel] = useState<string | null>(null)

  // 游标放 ref：它随事件推进，但不该触发重连
  const cursor = useRef(0)
  const bottom = useRef<HTMLDivElement | null>(null)

  const append = useCallback((message: ChatMessage) => {
    setMessages((current) =>
      current.some((item) => item.id === message.id) ? current : [...current, message],
    )
  }, [])

  /** 历史载入：同时拿到游标，事件流从游标之后接。 */
  const load = useCallback(async () => {
    try {
      const [history, run] = await Promise.all([
        api.getMessages(projectId),
        api.getRun(projectId),
      ])
      setMessages(history.messages)
      cursor.current = history.cursor
      setRunning(Boolean(run.run))
    } catch (cause) {
      setError(cause)
    } finally {
      setLoading(false)
      setReady(true)
    }
  }, [projectId])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    api
      .getProjectModel(projectId)
      .then((value) => setModel(value.configured === false ? null : `${value.provider} / ${value.model}`))
      .catch(() => setModel(null))
  }, [projectId])

  /** 事件流：断线由浏览器自己重连，重连时带 Last-Event-ID，不丢事件。 */
  useEffect(() => {
    if (!ready) return
    const source = new EventSource(api.streamUrl(projectId, cursor.current))

    source.onmessage = (event) => {
      const data = JSON.parse(event.data) as ChatEvent
      cursor.current = data.id
      handle(data)
    }

    function handle(event: ChatEvent) {
      const payload = event.payload
      if (event.type === 'chat.started') {
        setRunning(true)
        setLive(EMPTY_LIVE)
      } else if (event.type === 'chat.delta') {
        setLive((current) => ({ ...current, text: current.text + (payload.text ?? '') }))
      } else if (event.type === 'chat.tool') {
        setLive((current) => applyTool(current, payload))
      } else if (event.type === 'chat.finished') {
        append({
          id: String(payload.message_id ?? event.id),
          kind: 'assistant',
          content: String(payload.text ?? ''),
          run_id: event.run_id,
          payload: payload.proposal_id ? { proposal_id: String(payload.proposal_id) } : null,
          created_at: event.created_at,
        })
        setLive(EMPTY_LIVE)
        setRunning(false)
      } else if (event.type === 'chat.failed') {
        append({
          id: String(payload.message_id ?? event.id),
          kind: 'assistant',
          content: `这一轮没能完成：${payload.error ?? '未知原因'}`,
          run_id: event.run_id,
          payload: { error: String(payload.kind ?? 'run_failed') },
          created_at: event.created_at,
        })
        setLive(EMPTY_LIVE)
        setRunning(false)
      }
    }

    return () => source.close()
  }, [projectId, append, ready])

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'end' })
  }, [messages, live, running])

  async function send() {
    const content = draft.trim()
    if (!content || running) return
    setError(null)
    setDraft('')
    setRunning(true)
    setLive(EMPTY_LIVE)
    try {
      const result = await api.sendMessage(projectId, content)
      append({
        id: result.message.id,
        kind: result.message.kind,
        content: result.message.content,
        run_id: result.run.id,
        payload: null,
        created_at: new Date().toISOString(),
      })
    } catch (cause) {
      setRunning(false)
      setError(cause)
      setDraft(content)
    }
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      void send()
    }
  }

  const hasContent = useMemo(() => messages.length > 0 || live.text || live.tools.length, [
    messages,
    live,
  ])

  return (
    <div className="chat">
      <header className="chat-head">
        <div>
          <span className="label">总指挥 · 对话</span>
          <h1 className="chat-title">{project.name}</h1>
        </div>
        <div className="chat-meta">
          <span className="label mono">{model ?? '模型未配置'}</span>
          <span className={running ? 'run-state running' : 'run-state'} aria-live="polite">
            {running ? '运行中' : '空闲'}
          </span>
          <StatusDot status={project.framework} />
        </div>
      </header>

      <div className="stream" role="log" aria-label="对话记录">
        {loading ? <p className="empty">载入中…</p> : null}

        {!loading && !hasContent ? (
          <div className="chat-blank">
            <p>和总指挥说说你想做什么。</p>
            <p className="empty">
              {project.framework === 'missing'
                ? '它还没有组织这个项目——先让它看一遍项目内容，再设计角色框架。'
                : '它已经认识这个项目了，可以直接派活、调组织、改角色。'}
            </p>
          </div>
        ) : null}

        {messages.map((message) => (
          <MessageRow key={message.id} message={message} />
        ))}

        {live.tools.length || live.text ? (
          <div className="msg msg-assistant">
            <span className="label msg-who">总指挥</span>
            {live.tools.map((tool, index) => (
              <ToolBlock key={`${tool.name}-${index}`} step={tool} />
            ))}
            {live.text ? <p className="msg-text">{live.text}</p> : null}
            {running && !live.text ? <p className="msg-text typing">正在想…</p> : null}
          </div>
        ) : null}

        <div ref={bottom} />
      </div>

      <div className="composer">
        <ErrorNote error={error} />
        <textarea
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKeyDown}
          placeholder={running ? '上一轮还在跑…' : '说点什么（Enter 发送 · Shift+Enter 换行）'}
          rows={3}
          aria-label="给总指挥发消息"
        />
        <div className="composer-foot">
          <span className="label">
            {running ? '运行中 · 中断留给 M1' : 'Enter 发送 · Shift+Enter 换行'}
          </span>
          <Button variant="primary" onClick={() => void send()} disabled={running || !draft.trim()}>
            发送
          </Button>
        </div>
      </div>
    </div>
  )
}

function applyTool(current: Live, payload: Record<string, any>): Live {
  const name = String(payload.tool ?? '工具')
  if (payload.arguments !== undefined) {
    return { ...current, tools: [...current.tools, { name, arguments: payload.arguments ?? {} }] }
  }
  // 结果事件落在最后一个同名工具上
  const tools = [...current.tools]
  for (let index = tools.length - 1; index >= 0; index -= 1) {
    if (tools[index].name === name && tools[index].result === undefined) {
      tools[index] = { ...tools[index], result: String(payload.result ?? '') }
      break
    }
  }
  return { ...current, tools }
}

function MessageRow({ message }: { message: ChatMessage }) {
  if (message.kind === 'system') {
    return <p className="msg-system">{message.content}</p>
  }
  if (message.kind === 'user') {
    return (
      <div className="msg msg-user">
        <span className="label msg-who">我</span>
        <p className="msg-text">{message.content}</p>
      </div>
    )
  }
  const failed = message.payload?.error
  return (
    <div className={failed ? 'msg msg-assistant failed' : 'msg msg-assistant'}>
      <span className="label msg-who">总指挥</span>
      <p className="msg-text">{message.content}</p>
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
  const args = Object.keys(step.arguments).length ? JSON.stringify(step.arguments) : ''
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
