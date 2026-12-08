/** 路由表。项目首页即总指挥对话，其余页面是「看清状态」与「做决定」的地方。 */
import { Navigate, Route, Routes } from 'react-router-dom'
import ProjectsPage from './pages/ProjectsPage'
import ProjectLayout from './pages/ProjectLayout'
import ChatPage from './pages/ChatPage'
import OrganizationPage from './pages/OrganizationPage'
import RolePage from './pages/RolePage'
import ProjectSettingsPage from './pages/ProjectSettingsPage'
import SettingsPage from './pages/SettingsPage'
import OpenDirectoryPage from './pages/OpenDirectoryPage'
import ProposalsPage from './pages/ProposalsPage'
import ProposalPage from './pages/ProposalPage'
import TasksPage from './pages/TasksPage'
import TaskDetailPage from './pages/TaskDetailPage'
import LessonsPage from './pages/LessonsPage'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<ProjectsPage />} />
      <Route path="/open" element={<OpenDirectoryPage />} />
      <Route path="/settings" element={<SettingsPage />} />
      <Route path="/projects/:projectId" element={<ProjectLayout />}>
        <Route index element={<ChatPage />} />
        <Route path="organization" element={<OrganizationPage />} />
        <Route path="roles/:roleId" element={<RolePage />} />
        <Route path="tasks" element={<TasksPage />} />
        <Route path="tasks/:taskId" element={<TaskDetailPage />} />
        <Route path="lessons" element={<LessonsPage />} />
        <Route path="proposals" element={<ProposalsPage />} />
        <Route path="proposals/:proposalId" element={<ProposalPage />} />
        <Route path="settings" element={<ProjectSettingsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
