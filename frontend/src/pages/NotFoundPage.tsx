import { Link } from 'react-router-dom'

export default function NotFoundPage() {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center shadow-sm">
      <p className="font-mono text-xs text-slate-400">404</p>
      <h1 className="mt-2 text-xl font-semibold text-slate-900">页面不存在</h1>
      <p className="mt-2 text-sm text-slate-500">这个地址没有对应的页面。</p>
      <Link
        to="/"
        className="mt-6 inline-block rounded-xl bg-slate-900 px-4 py-2 text-sm text-white hover:bg-slate-700"
      >
        返回项目列表
      </Link>
    </div>
  )
}
