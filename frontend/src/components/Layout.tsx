import { Link, Outlet } from 'react-router-dom'

export default function Layout() {
  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-4">
          <Link to="/" className="group flex items-baseline gap-3">
            <span className="text-xl font-semibold tracking-tight text-slate-900">Spindle</span>
            <span className="text-xs text-slate-400 group-hover:text-slate-500">
              面向角色编程
            </span>
          </Link>
          <div className="text-xs text-slate-400">本地模式 · 仅监听 127.0.0.1</div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-8">
        <Outlet />
      </main>
    </div>
  )
}
