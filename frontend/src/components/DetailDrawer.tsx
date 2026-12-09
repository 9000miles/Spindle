/** 详情抽屉：任务与角色共用外壳。任务显示派单原文，角色显示定义与记忆。 */
import { useEffect, useMemo } from 'react'
import { useParams } from 'react-router-dom'
import { useAsync } from './useAsync'
import { api, type Organization, type RoleDetail, type RoleNode, type Task } from '../api'
import { Button, ErrorNote, StatusDot } from './ui'
import './drawer.css'

export function TaskDrawer({
  task,
  onClose,
  onEnterRole,
}: {
  task: Task
  onClose: () => void
  onEnterRole: (roleId: string) => void
}) {
  // 抽屉由对话页打开，从路由参数取项目 id 拉组织，避免改调用方签名。
  const { projectId = '' } = useParams()
  const org = useAsync<Organization>(() => api.getOrganization(projectId), [projectId])
  const titleById = useMemo(
    () => new Map((org.data?.roles ?? []).map((role) => [role.id, role.title])),
    [org.data],
  )
  return (
    <DrawerShell title="任务详情" onClose={onClose}>
      <h2 className="drawer-title">{task.title}</h2>
      <div className="drawer-row">
        <StatusDot status={task.state} />
        <span className="mono label">{task.id}</span>
      </div>
      <dl className="drawer-facts">
        <dt>执行角色</dt>
        <dd title={task.assignee_role_id ?? undefined}>
          {task.assignee_role_id ? titleById.get(task.assignee_role_id) ?? task.assignee_role_id : '未指派'}
        </dd>
        <dt>执行时机</dt>
        <dd>{DISPATCH_TEXT[task.dispatch_mode] ?? task.dispatch_mode}</dd>
        <dt>验收标准</dt>
        <dd>{task.acceptance_criteria || '未填写'}</dd>
        <dt>产出文件</dt>
        <dd>{task.artifact_paths.length ? task.artifact_paths.join('、') : '暂无'}</dd>
      </dl>
      <section className="drawer-section">
        <h3>派单说明</h3>
        <p className="note-text">{task.dispatch_text || task.title}</p>
      </section>
      {task.summary ? (
        <section className="drawer-section">
          <h3>执行摘要</h3>
          <p className="note-text">{task.summary}</p>
        </section>
      ) : null}
      {task.assignee_role_id ? (
        <div className="drawer-actions">
          <Button variant="primary" onClick={() => onEnterRole(task.assignee_role_id!)}>
            进入执行角色对话 →
          </Button>
        </div>
      ) : null}
    </DrawerShell>
  )
}

const DISPATCH_TEXT: Record<string, string> = {
  now: '插队',
  piggyback: '捎带',
  queued: '排队',
  remember: '记着',
}

export function RoleDrawer({
  projectId,
  role,
  onClose,
  onEnterRole,
}: {
  projectId: string
  role: RoleNode
  onClose: () => void
  onEnterRole: (roleId: string) => void
}) {
  const detail = useAsync<RoleDetail>(() => api.getRole(projectId, role.id), [projectId, role.id])
  const data = detail.data
  return (
    <DrawerShell title="角色详情" onClose={onClose}>
      <h2 className="drawer-title">{data?.title ?? role.title}</h2>
      <div className="drawer-row">
        <span className="mono label">{role.id}</span>
        {data?.reports_to ? <span className="label">汇报给 {data.reports_to}</span> : null}
      </div>
      <ErrorNote error={detail.error} />
      {detail.loading && !data ? <p className="empty">载入中…</p> : null}
      {data ? (
        <>
          <dl className="drawer-facts">
            <dt>使命</dt>
            <dd>{String(data.definition?.mission ?? role.mission ?? '未定义')}</dd>
            <dt>写边界</dt>
            <dd>
              {((data.definition?.boundaries as { write?: string[] })?.write ?? []).join('、') || '只读'}
            </dd>
            <dt>直接下级</dt>
            <dd>{data.subordinates?.join('、') || '无'}</dd>
          </dl>
          {data.memory ? (
            <section className="drawer-section">
              <h3>角色记忆</h3>
              <pre className="memory mono">{data.memory}</pre>
            </section>
          ) : null}
          <div className="drawer-actions">
            <Button variant="primary" onClick={() => onEnterRole(role.id)}>
              进入这个角色的对话 →
            </Button>
          </div>
        </>
      ) : null}
    </DrawerShell>
  )
}

function DrawerShell({
  title,
  onClose,
  children,
}: {
  title: string
  onClose: () => void
  children: React.ReactNode
}) {
  // 监听 document 而非抽屉节点，焦点在抽屉外也能用 Escape 关闭。
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  return (
    <div className="drawer-backdrop" onClick={onClose} role="presentation">
      <aside
        className="drawer"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <header className="drawer-head">
          <span className="label">{title}</span>
          <button className="drawer-close" onClick={onClose} aria-label="关闭详情">×</button>
        </header>
        <div className="drawer-body">{children}</div>
      </aside>
    </div>
  )
}
