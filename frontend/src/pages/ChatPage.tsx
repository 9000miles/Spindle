/** 工作台：唯一主工作界面。默认与总指挥对话，从组织/任务钻入角色对话，面包屑返回。 */
import { useState } from 'react'
import { useOutletContext, useParams } from 'react-router-dom'
import type { Project, RoleNode, Task } from '../api'
import { useChatSession } from '../components/ChatSession'
import { MessageStream } from '../components/MessageStream'
import SidePanel from '../components/SidePanel'
import { RoleDrawer, TaskDrawer } from '../components/DetailDrawer'
import { Button, ErrorNote, StatusDot } from '../components/ui'
import './chat.css'

/** 进入角色对话的入口：from=task 时带「只看当前角色」过滤。 */
interface Target {
  role: RoleNode
  from: 'org' | 'task'
}

export default function ChatPage() {
  const project = useOutletContext<Project>()
  const { projectId = '' } = useParams()

  const [target, setTarget] = useState<Target | null>(null)
  const [panelOpen, setPanelOpen] = useState(false)
  const [drawer, setDrawer] = useState<{ kind: 'task'; task: Task } | { kind: 'role'; role: RoleNode } | null>(null)

  const sessionType = target ? `role:${target.role.id}` : 'commander'
  const session = useChatSession(projectId, sessionType)

  const enterRole = (role: RoleNode, from: 'org' | 'task' = 'org') => {
    setDrawer(null)
    setTarget({ role, from })
    setPanelOpen(false)
  }
  const enterRoleById = (roleId: string) => {
    enterRole({ id: roleId, title: roleId, reports_to: null, subordinates: [], type: null, mission: null, boundaries: {} }, 'task')
  }
  const backToCommander = () => setTarget(null)

  const blank = (
    <div className="chat-blank">
      <p>{target ? `和${target.role.title}说说具体要做什么。` : '和总指挥说说你想做什么。'}</p>
      <p className="empty">
        {project.framework === 'missing'
          ? '它还没有组织这个项目——先让它看一遍项目内容，再设计角色框架。'
          : '右侧面板可以看任务和组织；点任务或角色能看详情、直接对话。'}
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
                <button className="on" onClick={() => setTarget(null)}>{target.role.title}</button>
              </>
            ) : null}
          </nav>
        </div>
        <div className="chat-meta">
          <span className="label mono">{session.model ?? '模型未配置'}</span>
          <span className={session.running ? 'run-state running' : 'run-state'} aria-live="polite">
            {session.running ? '运行中' : '空闲'}
          </span>
          <StatusDot status={project.framework} />
        </div>
      </header>

      <div className="orch-bar">
        <span className="gate">◇</span>
        <span>
          {target
            ? '点名对话 · 消息先经总指挥编排，回复由该角色按自身人格撰写'
            : '总指挥是唯一入口 · 所有消息先到这里编排，再决定谁回复、派什么任务'}
        </span>
      </div>

      <div className="chat-body">
        <div className="chat-main">
          <MessageStream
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
              placeholder={session.running ? '上一轮还在跑…' : '说点什么（Enter 发送 · Shift+Enter 换行）'}
              rows={3}
              aria-label={target ? `给${target.role.title}发消息` : '给总指挥发消息'}
            />
            <div className="composer-foot">
              <span className="label">
                Enter 发送 · Shift+Enter 换行 · 中断本轮 / 附件（即将支持）
              </span>
              <Button
                variant="primary"
                onClick={() => void session.send()}
                disabled={session.running || !session.draft.trim()}
              >
                发送
              </Button>
            </div>
          </div>
        </div>

        <SidePanel
          projectId={projectId}
          open={panelOpen}
          onToggle={() => setPanelOpen((value) => !value)}
          roleFilter={target?.from === 'task' ? target.role.id : null}
          onClearRoleFilter={backToCommander}
          onOpenTask={(task) => setDrawer({ kind: 'task', task })}
          onOpenRole={(role) => setDrawer({ kind: 'role', role })}
          onEnterRole={(role) => enterRole(role, 'org')}
          onEnterRoleById={enterRoleById}
        />
      </div>

      {drawer?.kind === 'task' ? (
        <TaskDrawer
          task={drawer.task}
          onClose={() => setDrawer(null)}
          onEnterRole={enterRoleById}
        />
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
