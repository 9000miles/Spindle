/** 一条对话会话的状态：历史、SSE 增量、发送。总指挥与角色共用，仅 sessionType 不同。 */
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  api,
  type ChatEvent,
  type ChatMessage,
  type SessionPrefs,
  type SessionPrefsPatch,
  type TraceStep,
} from '../api'
import { useDebug } from './useDebug'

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
  // 会话级模型设置：模型与档位的唯一真相源，选择器与发送都从它派生。
  const [prefs, setPrefs] = useState<SessionPrefs | null>(null)
  // 思考档位探测结果：null = 还没探过；failed = 探测失败（只能显示「默认」）。
  const [efforts, setEfforts] = useState<string[] | null>(null)
  const [effortsLoading, setEffortsLoading] = useState(false)
  const [effortsFailed, setEffortsFailed] = useState(false)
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
  const { debug } = useDebug()

  const cursor = useRef(0)
  const membersRef = useRef(members)
  membersRef.current = members
  // 当前请求的会话标识；快速切换时旧请求回来必须丢弃，否则消息和游标串到新会话
  const loadKey = useRef('')
  // 档位探测的代号：换会话或换模型就 +1，迟到的旧响应直接丢弃。
  const effortGen = useRef(0)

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
    // 切会话时档位清单必须重探：不同会话可能用不同模型。
    effortGen.current += 1
    setEfforts(null)
    setEffortsLoading(false)
    setEffortsFailed(false)
    const stale = () => loadKey.current !== key
    try {
      const [history, run, prefsResult] = await Promise.all([
        api.getMessages(projectId, sessionType),
        api.getRun(projectId, sessionType),
        // 设置拉取失败不该拖垮对话主流程，单独兜底。
        api.getSessionPrefs(projectId, sessionType).catch(() => null),
      ])
      if (stale()) return
      setMessages(history.messages)
      setSessionName(history.session_name ?? null)
      setGroupMembers(history.members ?? [])
      setSessionId(history.session_id)
      cursor.current = history.cursor
      setRunning(Boolean(run.run))
      setPrefs(prefsResult)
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

  /** 保存会话级设置：后端返回改后的完整设置，直接替换 state。 */
  const savePrefs = useCallback(
    async (patch: SessionPrefsPatch) => {
      const next = await api.updateSessionPrefs(projectId, sessionType, patch)
      setPrefs(next)
      // 换模型后档位清单必须重探，旧清单可能不适用。
      if ('provider' in patch || 'model' in patch) {
        effortGen.current += 1
        setEfforts(null)
        setEffortsLoading(false)
        setEffortsFailed(false)
      }
      return next
    },
    [projectId, sessionType],
  )

  /** 懒加载思考档位：同一会话只探一次；探测失败只当「不支持」，不打扰主流程。 */
  const loadEfforts = useCallback(async () => {
    if (efforts !== null || effortsLoading) return
    const gen = effortGen.current
    setEffortsLoading(true)
    try {
      const info = await api.getSessionEfforts(projectId, sessionType)
      if (gen !== effortGen.current) return
      setEfforts(info.efforts)
    } catch {
      if (gen !== effortGen.current) return
      setEfforts([])
      setEffortsFailed(true)
    } finally {
      if (gen === effortGen.current) setEffortsLoading(false)
    }
  }, [efforts, effortsLoading, projectId, sessionType])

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
      } else if (event.type === 'context.folded') {
        // 调试卡片是实时提示，只在调试模式打开时进消息流；刷新后随历史重载自然消失
        if (debug) {
          append({
            id: `fold-${event.id}`,
            kind: 'system',
            content: String(payload.summary ?? ''),
            run_id: event.run_id,
            payload: {
              kind: 'context_fold',
              tokens_saved: payload.tokens_saved as number,
            } as unknown as ChatMessage['payload'],
            created_at: event.created_at,
          })
        }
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
              ...(Array.isArray(payload.proposal_ids) && payload.proposal_ids.length
                ? { proposal_ids: payload.proposal_ids.map(String) }
                : {}),
              ...(trace?.steps?.length ? { trace } : {}),
              ...(payload.error ? { error: String(payload.error) } : {}),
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
  }, [projectId, ready, append, sessionType, sessionId, debug])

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
    messages, live, running, draft, setDraft, loading, ready, error, connected, loadedType,
    sessionName, setSessionName, groupMembers, sessionId, usageRevision,
    prefs, setPrefs, savePrefs, efforts, effortsLoading, effortsFailed, loadEfforts,
    send, onKeyDown,
  }
}
