/** 工作台：唯一主工作界面。默认与总指挥对话，从组织/任务钻入角色或群聊，面包屑返回。 */
import { useEffect, useRef, useState } from 'react'
import { useOutletContext, useParams } from 'react-router-dom'
import { api, type Organization, type Project, type RoleNode, type SessionPrefs, type Task } from '../api'
import { useChatSession } from '../components/ChatSession'
import { MessageStream } from '../components/MessageStream'
import SidePanel from '../components/SidePanel'
import UsageBar from '../components/UsageBar'
import { RoleDrawer, TaskDrawer } from '../components/DetailDrawer'
import { Button, ErrorNote, StatusDot } from '../components/ui'
import { useAsync } from '../components/useAsync'
import { useDismiss } from '../components/useDismiss'
import './chat.css'

/** 思考档位的中文名；null 是「默认」，即不显式指定、交给厂商。 */
const EFFORT_LABEL: Record<string, string> = { low: '低', medium: '中', high: '高', max: '最高' }
const effortLabel = (value: string | null) => (value ? EFFORT_LABEL[value] ?? value : '默认')

/** 进入对话的入口：角色来自组织/任务；群聊来自对话块（已建群）。 */
interface Target {
  role?: RoleNode
  groupId?: string
  members?: string[]
  from: 'org' | 'task' | 'group'
}

function groupId() {
  return `g${Date.now().toString(36)}`
}

export default function ChatPage() {
  const project = useOutletContext<Project>()
  const { projectId = '' } = useParams()

  const [target, setTarget] = useState<Target | null>(null)
  const [panelOpen, setPanelOpen] = useState(false)
  const [drawer, setDrawer] = useState<{ kind: 'task'; task: Task } | { kind: 'role'; role: RoleNode } | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const [mentionOpen, setMentionOpen] = useState(false)
  const [groupCreated, setGroupCreated] = useState(false)
  const [mentionQuery, setMentionQuery] = useState('')
  const [renaming, setRenaming] = useState(false)
  const [nameDraft, setNameDraft] = useState('')
  const [nameError, setNameError] = useState('')
  // 输入框下方的两个常驻选择器：模型、思考档位。
  const [modelOpen, setModelOpen] = useState(false)
  const [effortOpen, setEffortOpen] = useState(false)
  const [prefError, setPrefError] = useState('')
  const modelRef = useRef<HTMLDivElement>(null)
  const effortRef = useRef<HTMLDivElement>(null)
  const composerRef = useRef<HTMLDivElement>(null)

  const org = useAsync<Organization>(() => api.getOrganization(projectId), [projectId])
  const roles = (org.data?.roles ?? []).filter((role) => role.type !== 'commander')
  const titleById = new Map((org.data?.roles ?? []).map((role) => [role.id, role.title]))

  const sessionType = target?.groupId
    ? `group:${target.groupId}`
    : target?.role
      ? `role:${target.role.id}`
      : 'commander'
  // 首轮群聊把被 @ 的成员传给后端落库；后续轮次后端从首条消息读，不再重复传。
  const sendMembers = target?.groupId && !groupCreated ? target.members ?? [] : []
  const session = useChatSession(projectId, sessionType, sendMembers)

  // 浮层统一点外面或按 Esc 收起；用各自的 root 判断「点在外面」。
  useDismiss(() => setModelOpen(false), { active: modelOpen, root: modelRef })
  useDismiss(() => setEffortOpen(false), { active: effortOpen, root: effortRef })
  // @ 成员列表的 root 取整个输入区而非弹层本身：点输入框是在改 @ 后的筛选词，不该误收起。
  useDismiss(() => setMentionOpen(false), { active: mentionOpen, root: composerRef })

  const prefs: SessionPrefs | null = session.prefs
  // 全局可选清单按 provider 分组，弹层按组渲染。
  const modelsByProvider = new Map<string, string[]>()
  for (const item of prefs?.models ?? []) {
    const list = modelsByProvider.get(item.provider) ?? []
    list.push(item.model)
    modelsByProvider.set(item.provider, list)
  }
  const currentModel = prefs?.model.model ?? null
  const currentProvider = prefs?.model.provider ?? null

  const pickModel = async (provider: string, model: string) => {
    setModelOpen(false)
    if (provider === currentProvider && model === currentModel) return
    try {
      setPrefError('')
      await session.savePrefs({ provider, model })
    } catch (cause) {
      setPrefError(cause instanceof Error ? cause.message : '切换模型失败')
    }
  }

  const pickEffort = async (value: string | null) => {
    setEffortOpen(false)
    if (value === (prefs?.reasoning_effort ?? null)) return
    try {
      setPrefError('')
      await session.savePrefs({ reasoning_effort: value })
    } catch (cause) {
      setPrefError(cause instanceof Error ? cause.message : '切换思考档位失败')
    }
  }

  const toggleEffort = () => {
    const next = !effortOpen
    setEffortOpen(next)
    setModelOpen(false)
    // 首次打开才探测，避免进页面就等 2~5 秒。
    if (next) void session.loadEfforts()
  }

  const toggleModel = () => {
    setModelOpen((value) => !value)
    setEffortOpen(false)
  }

  // 建群那一轮 target 尚未生效，不能直接 send（会发到旧会话）；记下内容与目标会话，等新会话加载完成后补发。
  const pendingSend = useRef<{ type: string; text: string } | null>(null)
  useEffect(() => {
    const pending = pendingSend.current
    if (
      pending &&
      pending.type === sessionType &&
      session.loadedType === sessionType &&
      !session.running
    ) {
      pendingSend.current = null
      void session.send(pending.text)
    }
  }, [sessionType, session.loadedType, session.running, session.send])

  // 切会话时收起两个弹层，避免停留在上一会话的模型/档位列表上。
  useEffect(() => {
    setModelOpen(false)
    setEffortOpen(false)
    setPrefError('')
  }, [sessionType])

  const enterRole = (role: RoleNode, from: 'org' | 'task' = 'org') => {
    setDrawer(null)
    setTarget({ role, from })
    setPanelOpen(false)
    setPicked([])
    setMentionOpen(false)
    setMentionQuery('')
    setGroupCreated(false)
    setRenaming(false)
    setNameError('')
  }
  const enterRoleById = (roleId: string) => {
    enterRole(
      { id: roleId, title: roleId, reports_to: null, subordinates: [], type: null, mission: null, boundaries: {} },
      'task',
    )
  }
  const enterGroup = (session: string) => {
    const gid = session.slice('group:'.length)
    setDrawer(null)
    setTarget({ groupId: gid, from: 'group' })
    setPanelOpen(false)
    setMentionOpen(false)
    setRenaming(false)
    setNameError('')
    // 已存在的群，成员已在后端首条消息里，无需重传。
    setGroupCreated(true)
  }
  const backToCommander = () => {
    setTarget(null)
    setPicked([])
    setMentionOpen(false)
    setMentionQuery('')
    setGroupCreated(false)
    setRenaming(false)
    setNameError('')
  }

  const togglePick = (id: string) => {
    setPicked((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id],
    )
  }

  // 输入 @ 即弹角色列表；@ 后面的字作为筛选词，方便在多角色项目里找人。
  const onDraftChange = (value: string) => {
    session.setDraft(value)
    const at = value.lastIndexOf('@')
    if (at >= 0 && !value.slice(at + 1).includes(' ')) {
      setMentionQuery(value.slice(at + 1))
      setMentionOpen(true)
    } else {
      setMentionQuery('')
    }
  }
  const filteredRoles = roles.filter((role) =>
    `${role.title} ${role.id}`.toLowerCase().includes(mentionQuery.toLowerCase()),
  )

  // 群聊标题：手动名优先，否则用成员名自动拼，最后才退回随机 id 前缀。
  const memberIds = target?.groupId ? target.members ?? session.groupMembers : []
  const autoName = memberIds.length
    ? memberIds.map((id) => titleById.get(id) ?? id).join(' · ')
    : ''
  const groupTitle = target?.groupId
    ? session.sessionName || autoName || `群聊 ${target.groupId.slice(0, 6)}`
    : ''

  const commitRename = async () => {
    const name = nameDraft.trim()
    if (!name || !target?.groupId) {
      setRenaming(false)
      setNameError('')
      return
    }
    try {
      await api.renameSession(projectId, `group:${target.groupId}`, name)
      session.setSessionName(name)
      setRenaming(false)
      setNameError('')
    } catch (cause) {
      setNameError(cause instanceof Error ? cause.message : '改名失败')
    }
  }

  const sendWithGroup = async () => {
    if (target?.groupId) {
      setGroupCreated(true)
    } else if (picked.length) {
      // 总指挥页 @ 了多人：新建群聊并带着成员首发。
      const text = session.draft
      const gid = groupId()
      setTarget({ groupId: gid, members: picked, from: 'group' })
      setGroupCreated(false)
      setPicked([])
      setMentionOpen(false)
      setMentionQuery('')
      // 建群后清掉输入框里的 @ 筛选词残留（正文已存进 pending）
      pendingSend.current = { type: `group:${gid}`, text }
      return
    }
    await session.send()
  }

  const title = target?.groupId
    ? groupTitle
    : target?.role
      ? target.role.title
      : '总指挥'
  const intro = target?.groupId
    ? `${memberIds.length || '多'} 个角色 · 总指挥主持，各角色按人格回复`
    : target?.role
      ? '点名对话 · 消息先经总指挥编排，回复由该角色按自身人格撰写'
      : '总指挥是唯一入口 · 所有消息先到这里编排，再决定谁回复、派什么任务'

  const blank = (
    <div className="chat-blank">
      <p>{target?.groupId ? '用 @ 选几个角色，一起聊聊。' : target ? `和${target.role?.title}说说具体要做什么。` : '和总指挥说说你想做什么。'}</p>
      <p className="empty">
        {project.framework === 'missing'
          ? '它还没有组织这个项目——先让它看一遍项目内容，再设计角色框架。'
          : '右侧面板可以看任务和组织；@ 多人可开群聊，总指挥主持。'}
      </p>
    </div>
  )

  return (
    <div className="chat-shell">
      <header className="workbench-head">
        <div className="head-main">
          <span className="label">对话工作台</span>
          <nav className="target-crumb" aria-label="对话对象">
            <button className={!target ? 'on' : ''} onClick={backToCommander}>总指挥</button>
            {target ? (
              <>
                <span>/</span>
                {target.groupId && renaming ? (
                  <input
                    className="rename-input"
                    value={nameDraft}
                    autoFocus
                    aria-label="群聊名字"
                    onChange={(e) => setNameDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') void commitRename()
                      if (e.key === 'Escape') { setRenaming(false); setNameError('') }
                    }}
                    onBlur={() => void commitRename()}
                  />
                ) : (
                  <button
                    className="on"
                    title={target.groupId ? '点一下改群聊名字' : undefined}
                    onClick={() => {
                      if (target.groupId) {
                        setNameDraft(session.sessionName || autoName)
                        setRenaming(true)
                      } else {
                        backToCommander()
                      }
                    }}
                  >
                    {title}
                  </button>
                )}
              </>
            ) : null}
          </nav>
        </div>
        <div className="chat-meta">
          <UsageBar projectId={projectId} sessionId={session.sessionId} revision={session.usageRevision} />
          <span className={session.running ? 'run-state running' : 'run-state'} aria-live="polite">
            {session.running ? '运行中' : '空闲'}
          </span>
          {!session.connected ? <span className="run-state disconnected" title="与服务器的实时连接已断开，正在重试">连接中断</span> : null}
          <StatusDot status={project.framework} />
        </div>
      </header>

      <div className="orch-bar">
        <span className="gate">◇</span>
        <span>{intro}</span>
        {target?.groupId ? (
          <span className="orch-members mono">成员：{memberIds.length ? memberIds.map((id) => titleById.get(id) ?? id).join('、') : '见对话记录'}</span>
        ) : null}
        {nameError ? <span className="rename-error">{nameError}</span> : null}
      </div>

      <div className="chat-body">
        <div className="chat-main">
          <MessageStream
            key={sessionType}
            messages={session.messages}
            live={session.live}
            running={session.running}
            loading={session.loading}
            blank={blank}
          />
          <div className="composer" ref={composerRef}>
            <ErrorNote error={session.error} />
            <textarea
              value={session.draft}
              onChange={(event) => onDraftChange(event.target.value)}
              onKeyDown={session.onKeyDown}
              placeholder={session.running ? '上一轮还在跑…' : '说点什么（输入 @ 选角色开群聊 · Enter 发送）'}
              rows={3}
              aria-label="发消息"
            />
            {mentionOpen ? (
              <div className="mention-pop" role="listbox" aria-label="选择群聊角色">
                {roles.length ? (
                  <>
                    <div className="mention-title">@ 选角色（多选，回车建群）{mentionQuery ? ` · 筛选「${mentionQuery}」` : ''}</div>
                    {filteredRoles.map((role) => (
                      <button
                        key={role.id}
                        role="option"
                        aria-selected={picked.includes(role.id)}
                        className={picked.includes(role.id) ? 'opt picked' : 'opt'}
                        onClick={() => togglePick(role.id)}
                      >
                        <span>{role.title}</span>
                        <span className="mono">{role.id}</span>
                      </button>
                    ))}
                    <div className="mention-foot">
                      <Button variant="primary" disabled={!picked.length} onClick={() => void sendWithGroup()}>
                        建群并发送（{picked.length}）
                      </Button>
                      <Button variant="ghost" onClick={() => setMentionOpen(false)}>取消</Button>
                    </div>
                  </>
                ) : (
                  <div className="mention-empty">
                    这个项目还没有角色。先和总指挥聊聊，让它设计好组织框架，之后就能 @ 角色开群聊了。
                  </div>
                )}
              </div>
            ) : null}
            <div className="composer-foot">
              <div className="composer-tools">
                <button className="at-btn" onClick={() => setMentionOpen((value) => !value)} aria-label="选择角色开群聊">@</button>
                <div className="pref-pick" ref={modelRef}>
                  <button
                    className="pref-btn mono"
                    aria-label="选择模型"
                    aria-expanded={modelOpen}
                    aria-haspopup="listbox"
                    onClick={toggleModel}
                  >
                    {currentModel ?? '模型未配置'}
                  </button>
                  {modelOpen ? (
                    <div className="mention-pop pref-pop" role="listbox" aria-label="选择模型">
                      <div className="mention-title">模型（按供应商分组）</div>
                      {[...modelsByProvider].map(([provider, models]) => (
                        <div className="pref-grp" key={provider}>
                          <div className="pref-group">{provider}</div>
                          {models.map((model) => (
                            <button
                              key={`${provider}/${model}`}
                              role="option"
                              aria-selected={provider === currentProvider && model === currentModel}
                              className={
                                provider === currentProvider && model === currentModel ? 'opt picked' : 'opt'
                              }
                              onClick={() => void pickModel(provider, model)}
                            >
                              <span>{model}</span>
                              <span className="mono">
                                {provider === currentProvider && model === currentModel ? '✓ 当前' : ''}
                              </span>
                            </button>
                          ))}
                        </div>
                      ))}
                      {modelsByProvider.size === 0 ? <div className="pref-note">没有可选模型</div> : null}
                    </div>
                  ) : null}
                </div>
                <div className="pref-pick" ref={effortRef}>
                  <button
                    className="pref-btn mono"
                    aria-label="选择思考档位"
                    title="思考档位"
                    aria-expanded={effortOpen}
                    aria-haspopup="listbox"
                    onClick={toggleEffort}
                  >
                    {effortLabel(prefs?.reasoning_effort ?? null)}
                  </button>
                  {effortOpen ? (
                    <div className="mention-pop pref-pop" role="listbox" aria-label="选择思考档位">
                      <div className="mention-title">思考档位</div>
                      {session.effortsLoading ? <div className="pref-note">正在探测该模型支持的档位…</div> : null}
                      <button
                        role="option"
                        aria-selected={!prefs?.reasoning_effort}
                        className={!prefs?.reasoning_effort ? 'opt picked' : 'opt'}
                        onClick={() => void pickEffort(null)}
                      >
                        <span>默认</span>
                        <span className="mono">交给厂商</span>
                      </button>
                      {session.efforts?.map((effort) => (
                        <button
                          key={effort}
                          role="option"
                          aria-selected={prefs?.reasoning_effort === effort}
                          className={prefs?.reasoning_effort === effort ? 'opt picked' : 'opt'}
                          onClick={() => void pickEffort(effort)}
                        >
                          <span>{effortLabel(effort)}</span>
                          <span className="mono">{effort}</span>
                        </button>
                      ))}
                      {!session.effortsLoading && !session.effortsFailed && session.efforts?.length === 0 ? (
                        <div className="pref-note">该模型不支持思考档位</div>
                      ) : null}
                    </div>
                  ) : null}
                </div>
                {prefError ? <span className="rename-error">{prefError}</span> : null}
                <span className="label">
                  {picked.length ? `已选 ${picked.length} 个角色 · ` : ''}
                  Enter 发送 · Shift+Enter 换行 · 中断 / 附件（即将支持）
                </span>
              </div>
              <Button variant="primary" onClick={() => void sendWithGroup()} disabled={session.running || !session.draft.trim()}>
                发送
              </Button>
            </div>
          </div>
        </div>

        <SidePanel
          projectId={projectId}
          open={panelOpen}
          onToggle={() => setPanelOpen((value) => !value)}
          roleFilter={target?.from === 'task' ? target.role?.id ?? null : null}
          onClearRoleFilter={backToCommander}
          onOpenTask={(task) => setDrawer({ kind: 'task', task })}
          onOpenRole={(role) => setDrawer({ kind: 'role', role })}
          onEnterRole={(role) => enterRole(role, 'org')}
          onEnterRoleById={enterRoleById}
          onEnterGroup={enterGroup}
        />
      </div>

      {drawer?.kind === 'task' ? (
        <TaskDrawer task={drawer.task} onClose={() => setDrawer(null)} onEnterRole={enterRoleById} />
      ) : null}
      {drawer?.kind === 'role' ? (
        <RoleDrawer
          projectId={projectId}
          role={drawer.role}
          onClose={() => setDrawer(null)}
          onEnterRole={enterRoleById}
        />
      ) : null}
    </div>
  )
}
