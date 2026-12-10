/** 一条对话会话的状态：历史、SSE 增量、发送。总指挥与角色共用，仅 sessionType 不同。 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type ChatEvent, type ChatMessage, type TraceStep } from '../api'

export interface ToolStep {
  name: string
  arguments: Record<string, unknown>
  result?: string
}
export type { TraceStep }
export interface Live {
  text: string
  thinking: string
  tools: ToolStep[]
}
const EMPTY: Live = { text: '', thinking: '', tools: [] }

/** 结果事件回落到最后一个同名未完成的工具调用上。 */
function applyTool(current: Live, payload: Record<string, any>): Live {
  const name = String(payload.tool ?? '工具')
  if (payload.arguments !== undefined) {
    return { ...current, tools: [...current.tools, { name, arguments: payload.arguments ?? {} }] }
  }
  const tools = [...current.tools]
  for (let i = tools.length - 1; i >= 0; i -= 1) {
    if (tools[i].name === name && tools[i].result === undefined) {
      tools[i] = { ...tools[i], result: String(payload.result ?? '') }
      break
    }
  }
  return { ...current, tools }
}

export function useChatSession(projectId: string, sessionType: string, members: string[] = []) {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [live, setLive] = useState<Live>(EMPTY)
  const [running, setRunning] = useState(false)
  const [draft, setDraft] = useState('')
  const [loading, setLoading] = useState(true)
  const [ready, setReady] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [model, setModel] = useState<string | null>(null)
  const [connected, setConnected] = useState(true)
  // load 完成时对应的会话类型；建群补发要靠它确认新会话已就绪，避免发到旧会话
  const [loadedType, setLoadedType] = useState<string | null>(null)
  // 会话显示名与群成员：进入已有群聊时由后端带出，前端据此自动生成标题。
  const [sessionName, setSessionName] = useState<string | null>(null)
  const [groupMembers, setGroupMembers] = useState<string[]>([])
  // 当前会话 id：进入已有会话从历史带出，首条消息后从发送结果带出；SSE 用它做归属过滤。
  const [sessionId, setSessionId] = useState<string | null>(null)
  // 每跑完一轮 +1：用量条据此重拉快照（用量只有本轮结束才会变）。
  const [usageRevision, setUsageRevision] = useState(0)

  const cursor = useRef(0)
  const bottom = useRef<HTMLDivElement | null>(null)
  const membersRef = useRef(members)
  membersRef.current = members
  // 当前请求的会话标识；快速切换时旧请求回来必须丢弃，否则消息和游标串到新会话
  const loadKey = useRef('')

  const append = useCallback((message: ChatMessage) => {
    setMessages((current) =>
      current.some((item) => item.id === message.id) ? current : [...current, message],
    )
  }, [])

  const load = useCallback(async () => {
    const key = `${projectId}|${sessionType}`
    loadKey.current = key
    setLoading(true)
    setReady(false)
    // 切换会话时清掉上一会话的运行态，避免草稿/报错/标记轨串台
    setLive(EMPTY)
    setRunning(false)
    setError(null)
    setSessionId(null)
    const stale = () => loadKey.current !== key
    try {
      const [history, run] = await Promise.all([
        api.getMessages(projectId, sessionType),
        api.getRun(projectId, sessionType),
      ])
      if (stale()) return
      setMessages(history.messages)
      setSessionName(history.session_name ?? null)
      setGroupMembers(history.members ?? [])
      setSessionId(history.session_id)
      cursor.current = history.cursor
      setRunning(Boolean(run.run))
    } catch (cause) {
      if (!stale()) setError(cause)
    } finally {
      if (stale()) return
      setLoading(false)
      setReady(true)
      setLoadedType(sessionType)
    }
  }, [projectId, sessionType])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    api
      .getProjectModel(projectId)
      .then((value) =>
        setModel(value.configured === false ? null : `${value.provider} / ${value.model}`),
      )
      .catch(() => setModel(null))
  }, [projectId])

  useEffect(() => {
    if (!ready) return
    // 后端按 session_id 挡掉别的会话事件；首条消息前 sessionId 为空，此时流里只有本会话事件。
    const source = new EventSource(api.streamUrl(projectId, cursor.current, sessionId))

    source.onopen = () => setConnected(true)
    source.onerror = () => setConnected(false)

    source.onmessage = (event) => {
      const data = JSON.parse(event.data) as ChatEvent
      cursor.current = data.id
      // 同步提示带的是角色 run_id，但归属总指挥会话；后端已按 session_id 过滤，这里只挡重复。
      if (data.type === 'chat.sync' && sessionType !== 'commander') return
      handle(data)
    }

    function handle(event: ChatEvent) {
      const payload = event.payload
      if (event.type === 'chat.started') {
        setRunning(true)
        setLive(EMPTY)
      } else if (event.type === 'chat.delta') {
        setLive((current) => ({ ...current, text: current.text + (payload.text ?? '') }))
      } else if (event.type === 'chat.thinking') {
        setLive((current) => ({ ...current, thinking: current.thinking + (payload.text ?? '') }))
      } else if (event.type === 'chat.tool') {
        setLive((current) => applyTool(current, payload))
      } else if (event.type === 'chat.sync') {
        // 总指挥页只显示同步提示，不含角色正文（正文留在角色会话里）。
        append({
          id: String(payload.message_id ?? event.id),
          kind: 'system',
          content: String(payload.text ?? ''),
          run_id: event.run_id,
          payload: { role_id: String(payload.role_id ?? '') },
          created_at: event.created_at,
        })
      } else if (event.type === 'chat.turn') {
        // 群聊逐条推送：主持消息与各角色回复已各自落库，按 message_id 去重追加。
        append({
          id: String(payload.message_id ?? event.id),
          kind: payload.kind === 'system' ? 'system' : 'assistant',
          content: String(payload.content ?? ''),
          run_id: event.run_id,
          payload: (payload.payload as ChatMessage['payload']) ?? null,
          created_at: String(payload.created_at ?? event.created_at),
        })
      } else if (event.type === 'chat.finished') {
        // 群聊正文已由 chat.turn 逐条推送，finished 只关灯，不追加空消息。
        if (payload.message_id || payload.text) {
          const trace = payload.trace as { steps: TraceStep[] } | undefined
          append({
            id: String(payload.message_id ?? event.id),
            kind: 'assistant',
            content: String(payload.text ?? ''),
            run_id: event.run_id,
            payload: {
              ...(payload.proposal_id ? { proposal_id: String(payload.proposal_id) } : {}),
              ...(trace?.steps?.length ? { trace } : {}),
            },
            created_at: event.created_at,
          })
        }
        setLive(EMPTY)
        setRunning(false)
        setUsageRevision((value) => value + 1)
      } else if (event.type === 'chat.failed') {
        append({
          id: String(payload.message_id ?? event.id),
          kind: 'assistant',
          content: `这一轮没能完成：${payload.error ?? '未知原因'}`,
          run_id: event.run_id,
          payload: { error: String(payload.kind ?? 'run_failed') },
          created_at: event.created_at,
        })
        setLive(EMPTY)
        setRunning(false)
        setUsageRevision((value) => value + 1)
      }
    }

    return () => source.close()
  }, [projectId, ready, append, sessionType, sessionId])

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'end' })
  }, [messages, live, running])

  const send = useCallback(async (overrideText?: string) => {
    // 建群补发时正文已存进 pending，不走 draft；其余情况照常用输入框内容
    const content = (overrideText ?? draft).trim()
    if (!content || running) return
    setError(null)
    setDraft('')
    setRunning(true)
    setLive(EMPTY)
    try {
      const result = await api.sendMessage(projectId, content, sessionType, membersRef.current)
      setSessionId(result.session_id)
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
  }, [draft, running, projectId, sessionType, append])

  const onKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      void send()
    }
  }

  return {
    messages, live, running, draft, setDraft, loading, ready, error, model, connected, loadedType,
    sessionName, setSessionName, groupMembers, sessionId, usageRevision,
    send, onKeyDown, bottom,
  }
}
