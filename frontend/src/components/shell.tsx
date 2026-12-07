/** 应用外壳：左侧固定导航 + 右侧内容区。项目内页面复用同一外壳。 */
import type { ReactNode } from 'react'
import { Link, NavLink } from 'react-router-dom'
import './shell.css'

export function Shell({
  children,
  projectId,
  flush,
}: {
  children: ReactNode
  projectId?: string
  /** 整屏页面（如对话）自己管滚动与内边距，外壳不再加 padding。 */
  flush?: boolean
}) {
  const base = projectId ? `/projects/${projectId}` : ''
  const items = projectId
    ? [
        { to: base, label: '对话', end: true },
        { to: `${base}/organization`, label: '组织' },
        { to: `${base}/tasks`, label: '任务' },
        { to: `${base}/settings`, label: '设置' },
      ]
    : [{ to: '/', label: '项目', end: true }]

  return (
    <div className="shell">
      <aside className="rail">
        <Link to="/" className="brand">
          Spindle
        </Link>
        <span className="brand-sub">角色化协作</span>
        <nav className="rail-nav">
          {items.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => (isActive ? 'active' : '')}
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="rail-foot">
          <NavLink to="/settings" className={({ isActive }) => (isActive ? 'active' : '')}>
            全局设置
          </NavLink>
        </div>
      </aside>
      <main className={flush ? 'canvas canvas-flush' : 'canvas'}>{children}</main>
    </div>
  )
}
