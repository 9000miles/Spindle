import { useEffect, useState } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { ensureSession, errorMessage } from './api'
import Layout from './components/Layout'
import CommanderPage from './pages/CommanderPage'
import NotFoundPage from './pages/NotFoundPage'
import OrganizationPage from './pages/OrganizationPage'
import ProjectLayout from './pages/ProjectLayout'
import ProjectsPage from './pages/ProjectsPage'
import ProposalPage from './pages/ProposalPage'
import SettingsPage from './pages/SettingsPage'

function AuthGate({ children }: { children: React.ReactNode }) {
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    ensureSession()
      .then(() => {
        if (!cancelled) setReady(true)
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(errorMessage(reason))
      })
    return () => {
      cancelled = true
    }
  }, [])

  if (error) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
        <div className="max-w-md rounded-2xl border border-rose-200 bg-white p-8 shadow-sm">
          <h1 className="text-lg font-semibold text-rose-700">无法建立本地会话</h1>
          <p className="mt-3 text-sm text-slate-600">{error}</p>
          <p className="mt-3 text-sm text-slate-500">
            请确认后端已启动，并使用启动日志中带 #token= 的地址打开 Spindle。
          </p>
        </div>
      </div>
    )
  }

  if (!ready) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50">
        <div className="text-sm text-slate-500">正在连接本地服务…</div>
      </div>
    )
  }

  return <>{children}</>
}

export default function App() {
  return (
    <AuthGate>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<ProjectsPage />} />
          <Route path="projects/:projectId" element={<ProjectLayout />}>
            <Route index element={<CommanderPage />} />
            <Route path="organization" element={<OrganizationPage />} />
            <Route path="proposals/:proposalId" element={<ProposalPage />} />
            <Route path="settings" element={<SettingsPage />} />
          </Route>
          <Route path="projects" element={<Navigate to="/" replace />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </AuthGate>
  )
}
