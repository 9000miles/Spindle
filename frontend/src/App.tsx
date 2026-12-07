/** 路由表。对话页（项目首页）最后做，先接项目列表与打开目录。 */
import { Navigate, Route, Routes } from 'react-router-dom'
import ProjectsPage from './pages/ProjectsPage'
import ProjectLayout from './pages/ProjectLayout'
import OrganizationPage from './pages/OrganizationPage'
import RolePage from './pages/RolePage'
import ProjectSettingsPage from './pages/ProjectSettingsPage'
import SettingsPage from './pages/SettingsPage'
import OpenDirectoryPage from './pages/OpenDirectoryPage'
import ProposalsPage from './pages/ProposalsPage'
import ProposalPage from './pages/ProposalPage'
import PlaceholderPage from './pages/PlaceholderPage'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<ProjectsPage />} />
      <Route path="/open" element={<OpenDirectoryPage />} />
      <Route path="/settings" element={<SettingsPage />} />
      <Route path="/projects/:projectId" element={<ProjectLayout />}>
        <Route index element={<PlaceholderPage title="对话" milestone="M0 收尾" />} />
        <Route path="organization" element={<OrganizationPage />} />
        <Route path="roles/:roleId" element={<RolePage />} />
        <Route path="tasks" element={<PlaceholderPage title="任务" milestone="M1" />} />
        <Route path="proposals" element={<ProposalsPage />} />
        <Route path="proposals/:proposalId" element={<ProposalPage />} />
        <Route path="settings" element={<ProjectSettingsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
