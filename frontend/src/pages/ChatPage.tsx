/** 工作台：唯一主工作界面。默认与总指挥对话，从组织/任务钻入角色或群聊，面包屑返回。 */
import { useEffect, useRef, useState } from 'react'
import { useOutletContext, useParams } from 'react-router-dom'
import { api, type Organization, type Project, type RoleNode, type Task } from '../api'
import { useChatSession } from '../components/ChatSession'
import { MessageStream } from '../components/MessageStream'
import SidePanel from '../components/SidePanel'
import { RoleDrawer, TaskDrawer } from '../components/DetailDrawer'
import { Button, ErrorNote, StatusDot } from '../components/ui'
import { useAsync } from '../components/useAsync'
import './chat.css'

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

  const org = useAsync<Organization>(() => api.getOrganization(projectId), [projectId])
  const roles = (org.data?.roles ?? []).filter((role) => role.type !== 'commander')

  const sessionType = target?.groupId
    ? `group:${target.groupId}`
    : target?.role
      ? `role:${target.role.id}`
      : 'commander'
  // 首轮群聊把被 @ 的成员传给后端落库；后续轮次后端从首条消息读，不再重复传。
  const sendMembers = target?.groupId && !groupCreated ? target.members ?? [] : []
  const session = useChatSession(projectId, sessionType, sendMembers)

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

  const enterRole = (role: RoleNode, from: 'org' | 'task' = 'org') => {
    setDrawer(null)
    setTarget({ role, from })
    setPanelOpen(false)
    setPicked([])
    setMentionOpen(false)
    setGroupCreated(false)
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
    // 已存在的群，成员已在后端首条消息里，无需重传。
    setGroupCreated(true)
  }
  const backToCommander = () => {
    setTarget(null)
    setPicked([])
    setMentionOpen(false)
    setGroupCreated(false)
  }

  const togglePick = (id: string) => {
    setPicked((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id],
    )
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
      // 记下正文与目标会话类型，新会话加载完成后由上面的 effect 补发（避免用旧 sessionType 发出去）
      pendingSend.current = { type: `group:${gid}`, text }
      return
    }
    await session.send()
  }

  const title = target?.groupId
    ? `群聊 ${target.groupId.slice(0, 6)}`
    : target?.role
      ? target.role.title
      : '总指挥'
  const intro = target?.groupId
    ? `${target.members?.length ?? '多'} 个角色 · 总指挥主持，各角色按人格回复`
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
                <button className="on" onClick={backToCommander}>{title}</button>
              </>
            ) : null}
          </nav>
        </div>
        <div className="chat-meta">
          <span className="label mono">{session.model ?? '模型未配置'}</span>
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
          <span className="orch-members mono">成员：{target.members?.join('、') ?? '见对话记录'}</span>
        ) : null}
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
            bottom={session.bottom}
          />
          <div className="composer">
            <ErrorNote error={session.error} />
            <textarea
              value={session.draft}
              onChange={(event) => session.setDraft(event.target.value)}
              onKeyDown={session.onKeyDown}
              placeholder={session.running ? '上一轮还在跑…' : '说点什么（输入 @ 选角色开群聊 · Enter 发送）'}
              rows={3}
              aria-label="发消息"
            />
            {mentionOpen && roles.length ? (
              <div className="mention-pop" role="listbox" aria-label="选择群聊角色">
                <div className="mention-title">@ 选角色（多选，回车建群）</div>
                {roles.map((role) => (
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
              </div>
            ) : null}
            <div className="composer-foot">
              <span className="label">
                <button className="at-btn" onClick={() => setMentionOpen((value) => !value)} aria-label="选择角色开群聊">@</button>
                {picked.length ? `已选 ${picked.length} 个角色 · ` : ''}
                Enter 发送 · Shift+Enter 换行 · 中断 / 附件（即将支持）
              </span>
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
