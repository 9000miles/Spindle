/** 应用外壳：顶栏 + 内容区。侧栏太占空间，项目内导航收敛进对话工作台面板。 */
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import './shell.css'

export function Shell({
  children,
  projectName,
  flush,
}: {
  children: ReactNode
  /** 有项目名时顶栏显示项目切换器入口；首页/全局页不显示。 */
  projectName?: string
  /** 整屏页面（如对话工作台）自己管滚动与内边距。 */
  flush?: boolean
}) {
  return (
    <div className="shell">
      <header className="topbar">
        <Link to="/" className="brand">
          Spindle
        </Link>
        <span className="brand-sub">角色化协作</span>
        {projectName && (
          <Link to="/" className="topbar-project" title="切换项目">
            <span className="label">项目</span>
            {projectName}
          </Link>
        )}
        <div className="topbar-spacer" />
        <Link to="/settings" className="topbar-link">
          设置
        </Link>
      </header>
      <main className={flush ? 'canvas canvas-flush' : 'canvas'}>{children}</main>
    </div>
  )
}
